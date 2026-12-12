"""Bot-hosted rooms (spec sections 7 and 15).

A room is like a MeshCore room server, kept by the bot: members post with
`>lobby text` (or plain text after `use lobby`), and every other member gets
the post by DM through the delivery engine - ACKed, in order, held for
people who are away (parked) and sent when they're heard again. Posts are
numbered per room; each member has a place (`last_delivered_seq`) that moves
on as posts are ACKed, so someone who leaves and comes back is caught up.

Posts live in `room_posts` (the last `[room:*] keep`), so catch-up and
`last lobby 20` work whether or not the room is logged. `logged` decides
only whether the text goes in the permanent event log.

Roles in a room: owner (post, even in a read-only room), member (post and
read), reader (read only). Bot owners can do anything.

A post too long for one MeshCore DM (e.g. typed in Sideband) becomes up
to `max_parts` posts of its own, each ending `(i/n)`: numbered in order,
caught up and played back like any post; the author's summary comes after
the last part only.

Settings `[room:<name>]` / `[room:*]`: description, logged, playback
(members/no), ttl_days, max_members, keep, catchup_max, summary
(all/held/no: tell the author how their post went), max_parts (4).
"""
from __future__ import annotations

import re
import secrets
import time

import members
from delivery import fit, short_time
from relay import PART_RE, split_text

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,19}$")
COLS = "id, name, pw_hash, pw_salt, invite_only, read_only, max_members, next_seq"


def setting(db, room: str, field: str, default=None):
    v = db.get(f"room:{room}", field)
    if v is None or v == "":
        v = db.get("room:*", field, default)
    return v


def setting_int(db, room: str, field: str, default: int) -> int:
    try:
        return int(setting(db, room, field, default))
    except (TypeError, ValueError):
        return default


def row(db, name: str):
    """A room hosted here and open: dict or None. Accepts '>lobby' too."""
    if db.state is None or not name:
        return None
    r = db.state.execute(f"SELECT {COLS} FROM rooms WHERE name = ? COLLATE NOCASE"
                         " AND home_bot_id IS NULL AND closed_at IS NULL",
                         (name.lstrip(">"),)).fetchone()
    return dict(zip([c.strip() for c in COLS.split(",")], r)) if r else None


def membership(db, room_id: int, uid: int):
    """(role, last_delivered_seq, left_at, muted_until) or None."""
    return db.state.execute(
        "SELECT role, last_delivered_seq, left_at, muted_until FROM room_members"
        " WHERE room_id = ? AND user_id = ?", (room_id, uid)).fetchone()


def is_in(db, room_id: int, uid: int) -> str | None:
    m = membership(db, room_id, uid)
    return m[0] if m and m[2] is None else None


def _count(db, room_id: int) -> int:
    return db.state.execute("SELECT count(*) FROM room_members WHERE room_id = ?"
                            " AND left_at IS NULL", (room_id,)).fetchone()[0]


def _log(db, text: str, room: str, by: str, uid: int | None = None) -> None:
    name, key = members._name(db, uid) if uid else (None, None)
    db.event("member", "sys", peer_name=name, peer_key=key, room=room, text=text,
             info={"by": by})


# ---------- owner: create, close, settings ----------

def create(db, name: str, by_uid: int | None, by: str, channel_names: list[str]) -> str:
    name = name.lower().lstrip(">")
    if not NAME_RE.match(name):
        return "Room names: 1-20 of a-z 0-9 _ - (e.g. lobby)."
    if any(c.lower().lstrip("#") == name for c in channel_names):
        return f"'{name}' is already a channel name; pick another."
    old = db.state.execute("SELECT id, closed_at FROM rooms WHERE name = ? COLLATE NOCASE"
                           " AND home_bot_id IS NULL", (name,)).fetchone()
    if old and old[1] is None:
        return f"Room {name} already exists."
    if old:  # reopen: members, places and posts are kept
        db.state.execute("UPDATE rooms SET closed_at = NULL WHERE id = ?", (old[0],))
        _log(db, f"room {name} reopened", name, by)
        return f"Room {name} reopened ({_count(db, old[0])} members)."
    cur = db.state.execute("INSERT INTO rooms (name, created_by) VALUES (?, ?)", (name, by_uid))
    if by_uid:
        db.state.execute("INSERT INTO room_members (room_id, user_id, role) VALUES (?, ?, 'owner')",
                         (cur.lastrowid, by_uid))
    _log(db, f"room {name} created", name, by)
    return (f"Room {name} created; you're its owner. Post: >{name} hello. "
            f"Lock it: rpw {name} <password>, or rset {name} invite on")


def close(db, name: str, by: str) -> str:
    r = row(db, name)
    if r is None:
        return f"No room {name[:20]}."
    db.state.execute("UPDATE rooms SET closed_at = unixepoch() WHERE id = ?", (r["id"],))
    db.state.execute("UPDATE users SET current_room_id = NULL WHERE current_room_id = ?", (r["id"],))
    gone = db.state.execute(
        "UPDATE deliveries SET state = 'cancelled', last_error = 'room closed'"
        " WHERE state IN ('queued', 'parked') AND message_id IN"
        " (SELECT id FROM messages WHERE room_id = ?)", (r["id"],)).rowcount
    _log(db, f"room {r['name']} closed", r["name"], by)
    return (f"Room {r['name']} closed" + (f"; {gone} unsent post(s) cancelled" if gone else "") +
            f". radd {r['name']} reopens it with its members.")


def set_password(db, name: str, pw: str | None, by: str) -> str:
    r = row(db, name)
    if r is None:
        return f"No room {name[:20]}."
    if not pw or pw == "-":
        db.state.execute("UPDATE rooms SET pw_hash = NULL, pw_salt = NULL WHERE id = ?", (r["id"],))
        _log(db, "password removed", r["name"], by)
        return f"{r['name']}: password removed" + (" (still invite-only)." if r["invite_only"] else
                                                   "; anyone allowed may join.")
    if len(pw) < 4 or len(pw) > 40:
        return "Password: 4 to 40 characters, no spaces."
    salt = secrets.token_bytes(16)
    db.state.execute("UPDATE rooms SET pw_hash = ?, pw_salt = ? WHERE id = ?",
                     (members._hash(pw, salt), salt.hex(), r["id"]))
    _log(db, "password set", r["name"], by)
    return f"{r['name']}: password set. People join with: join {r['name']} <password>"


FLAGS = {"invite": "invite_only", "readonly": "read_only"}


def set_flag(db, name: str, flag: str, value: str, by: str) -> str:
    r = row(db, name)
    if r is None:
        return f"No room {name[:20]}."
    col = FLAGS.get(flag.lower())
    on = value.lower() in ("on", "yes", "1")
    if col is None or value.lower() not in ("on", "off", "yes", "no", "1", "0"):
        return "rset ROOM invite|readonly on|off"
    db.state.execute(f"UPDATE rooms SET {col} = ? WHERE id = ?", (int(on), r["id"]))
    _log(db, f"{flag} {'on' if on else 'off'}", r["name"], by)
    what = {"invite_only": ("only the owner adds members", "people may join"),
            "read_only": ("only room owners post", "members post")}[col]
    return f"{r['name']}: {flag} {'on' if on else 'off'} ({what[0] if on else what[1]})."


# ---------- joining and leaving ----------

def _enter(db, r: dict, uid: int, role: str) -> int | None:
    """Add or bring back a member. Returns their old place when they come
    back (to catch up from), None when they're new."""
    m = membership(db, r["id"], uid)
    if m is None:
        db.state.execute("INSERT INTO room_members (room_id, user_id, role, last_delivered_seq)"
                         " VALUES (?, ?, ?, ?)", (r["id"], uid, role, r["next_seq"] - 1))
        return None
    db.state.execute("UPDATE room_members SET left_at = NULL, role = ?, joined_at = unixepoch()"
                     " WHERE room_id = ? AND user_id = ?",
                     (role if role != "member" or m[0] == "reader" else m[0], r["id"], uid))
    return m[1]


def join(db, uid: int, bot_role: str, name: str, pw: str | None) -> tuple[str, int | None]:
    """(reply, place to catch up from or None)."""
    r = row(db, name)
    if r is None:
        return f"No room {name[:20]}. Try: rooms", None
    rid, rname = r["id"], r["name"]
    ban = members.active_ban(db, uid, None, rid)
    if ban and bot_role != "owner":
        return members.ban_text(ban, rname), None
    if is_in(db, rid, uid):
        return f"You're already in {rname}. Post: >{rname} text", None
    if bot_role != "owner":
        if r["invite_only"]:
            return f"{rname} is invite-only: ask its owner.", None
        if r["pw_hash"]:
            if not pw:
                return f"{rname} needs its password: join {rname} <password>", None
            key = (uid, -rid)  # rooms share the lockout table with channels
            now = time.time()
            fails = [t for t in members._pw_fails.get(key, []) if now - t < 3600]
            if len(fails) >= members.MAX_PW_TRIES:
                return f"Too many wrong passwords for {rname}. Try again in an hour.", None
            if not members._pw_ok((None, None, None, r["pw_hash"], r["pw_salt"]), pw):
                members._pw_fails[key] = fails + [now]
                _log(db, f"wrong password for {rname}", rname, "self", uid)
                return f"Wrong password for {rname}.", None
            members._pw_fails.pop(key, None)
        cap = r["max_members"] or setting_int(db, rname, "max_members", 32)
        if _count(db, rid) >= cap:
            return f"{rname} is full ({cap} members).", None
    old = _enter(db, r, uid, "owner" if bot_role == "owner" else "member")
    _log(db, f"joined {rname}", rname, "self", uid)
    back = f" Welcome back; catching you up." if old is not None and old < r["next_seq"] - 1 else ""
    return (f"You're in {rname} ({_count(db, rid)} members). Post: >{rname} text, or "
            f"use {rname} to post plain text.{back}", old)


def add(db, uid: int, name: str, role: str, by: str) -> tuple[str, int | None]:
    """Owner adds someone (invite-only rooms too); role member/reader/owner."""
    r = row(db, name)
    if r is None:
        return f"No room {name[:20]}.", None
    who, _ = members._name(db, uid)
    if members.active_ban(db, uid, None, r["id"]):
        return f"{who} is banned from {r['name']}; unban first.", None
    was = is_in(db, r["id"], uid)
    if was:
        db.state.execute("UPDATE room_members SET role = ? WHERE room_id = ? AND user_id = ?",
                         (role, r["id"], uid))
        _log(db, f"{who} now {role}", r["name"], by, uid)
        return f"{who} is now {role} in {r['name']}.", None
    old = _enter(db, r, uid, role)
    _log(db, f"{who} added as {role}", r["name"], by, uid)
    return f"{who} added to {r['name']} as {role}.", old


def leave(db, uid: int, name: str, by: str = "self") -> str:
    r = row(db, name)
    if r is None:
        return f"No room {name[:20]}."
    n = db.state.execute("UPDATE room_members SET left_at = unixepoch() WHERE room_id = ?"
                         " AND user_id = ? AND left_at IS NULL", (r["id"], uid)).rowcount
    if not n:
        return f"Not in {r['name']}."
    db.state.execute("UPDATE users SET current_room_id = NULL WHERE id = ? AND current_room_id = ?",
                     (uid, r["id"]))
    db.state.execute(  # nothing more of this room for them
        "UPDATE deliveries SET state = 'cancelled', last_error = 'left room'"
        " WHERE recipient_id = ? AND state IN ('queued', 'parked') AND message_id IN"
        " (SELECT id FROM messages WHERE room_id = ?)", (uid, r["id"]))
    who, _ = members._name(db, uid)
    _log(db, f"{who} {'left' if by == 'self' else 'removed'}", r["name"], by, uid)
    return (f"You left {r['name']}. join {r['name']} to come back (you'll be caught up)."
            if by == "self" else f"{who} removed from {r['name']}.")


def use(db, uid: int, name: str | None) -> str:
    if not name or name == "-":
        db.state.execute("UPDATE users SET current_room_id = NULL WHERE id = ?", (uid,))
        return "No current room: plain text is commands again."
    r = row(db, name)
    if r is None or not is_in(db, r["id"], uid):
        return f"You're not in a room called {name[:20]}. rooms lists them."
    db.state.execute("UPDATE users SET current_room_id = ? WHERE id = ?", (r["id"], uid))
    return (f"Plain text now posts to {r['name']} (commands still work). "
            f"use - to stop.")


def current(db, uid: int) -> str | None:
    r = db.state.execute(  # a room on another bot (federation proxy) reads 'lobby@One'
        "SELECT r.name || COALESCE('@' || b.tag, '') FROM users u JOIN rooms r ON r.id = u.current_room_id"
        " LEFT JOIN bots b ON b.id = r.home_bot_id WHERE u.id = ? AND r.closed_at IS NULL", (uid,)).fetchone()
    return r[0] if r else None


DURATION_RE = re.compile(r"^(\d+)([mhdw])$", re.I)


def mute(db, uid: int, name: str, arg: str | None) -> str:
    r = row(db, name)
    if r is None or not is_in(db, r["id"], uid):
        return f"You're not in {name[:20]}."
    if arg and arg.lower() in ("off", "-"):
        db.state.execute("UPDATE room_members SET muted_until = NULL WHERE room_id = ? AND user_id = ?",
                         (r["id"], uid))
        return f"{r['name']} unmuted."
    m = DURATION_RE.match(arg or "")
    if not m:
        return "mute ROOM 30m|2h|1d|1w, or mute ROOM off"
    until = int(time.time()) + int(m.group(1)) * members.UNIT_S[m.group(2).lower()]
    db.state.execute("UPDATE room_members SET muted_until = ? WHERE room_id = ? AND user_id = ?",
                     (until, r["id"], uid))
    return (f"{r['name']} muted until {time.strftime('%m/%d %H:%M', time.localtime(until))}. "
            f"Posts meanwhile aren't sent; last {r['name']} shows them.")


# ---------- posting ----------

def header(room: str, author: str) -> str:
    return f"[{room}] {author}: "


def post(db, uid: int, author: str, bot_role: str, name: str, text: str,
         max_bytes: int) -> tuple[str | None, dict | None]:
    """Store a post (several numbered ones if it's too long for one MeshCore
    DM). Returns (error, None) or (None, plan) where plan has room_id,
    room, posts [(seq, text as delivered)], recipients, ttl_s; seq and
    text are the first post's."""
    r = row(db, name)
    if r is None:
        return f"No room {name[:20]}. Try: rooms", None
    rname = r["name"]
    role = is_in(db, r["id"], uid)
    if not role:
        if bot_role != "owner":
            return f"You're not in {rname}: join {rname}", None
        role = "owner"
    ban = members.active_ban(db, uid, None, r["id"])
    if ban and bot_role != "owner":
        return members.ban_text(ban, rname), None
    if role == "reader":
        return f"You can read {rname} but not post.", None
    if r["read_only"] and role != "owner" and bot_role != "owner":
        return f"{rname} is read-only: only its owners post.", None
    text = " ".join(text.split())
    if not text:
        return f"Nothing to post. >{rname} your text", None
    head = header(rname, author)
    room_for = max_bytes - len(head.encode("utf-8")) - 12  # 12: a late "12/9 2:25p "
    pieces = [text]
    if len(text.encode("utf-8")) > room_for:
        most = max(1, setting_int(db, rname, "max_parts", 4))
        pieces = split_text(text, room_for - len(f" ({most}/{most})"))
        if len(pieces) > most:
            return (f"Too long for {rname}: {len(text.encode('utf-8'))} bytes; at most {most} "
                    f"parts of ~{room_for} bytes. Not sent.", None)
        pieces = [f"{p} ({i}/{len(pieces)})" for i, p in enumerate(pieces, 1)]
    posts = []
    db.state.execute("BEGIN")
    try:
        for piece in pieces:
            seq = db.state.execute("UPDATE rooms SET next_seq = next_seq + 1 WHERE id = ?"
                                   " RETURNING next_seq - 1", (r["id"],)).fetchone()[0]
            db.state.execute("INSERT INTO room_posts (room_id, seq, author_id, author_label, text)"
                             " VALUES (?, ?, ?, ?, ?)", (r["id"], seq, uid, author, piece))
            posts.append((seq, piece))
        keep = setting_int(db, rname, "keep", 500)
        db.state.execute("DELETE FROM room_posts WHERE room_id = ? AND seq <= ?",
                         (r["id"], seq - keep))
        now = int(time.time())
        to = [u for (u,) in db.state.execute(
            "SELECT m.user_id FROM room_members m JOIN users u ON u.id = m.user_id"
            " WHERE m.room_id = ? AND m.left_at IS NULL AND m.user_id != ?"
            " AND (m.muted_until IS NULL OR m.muted_until < ?) AND u.addr IS NOT NULL"
            " AND u.role != 'blocked'", (r["id"], -1 if uid is None else uid, now))]  # None: the bot
        # the author has it already: their place moves on
        db.state.execute("UPDATE room_members SET last_delivered_seq = MAX(last_delivered_seq, ?)"
                         " WHERE room_id = ? AND user_id = ?", (seq, r["id"], uid))
        db.state.execute("COMMIT")
    except Exception:
        db.state.execute("ROLLBACK")
        raise
    logged = str(setting(db, rname, "logged", "yes")).strip().lower() in ("yes", "on", "1", "true")
    db.event("room", "in", room=rname, peer_name=author, text=text if logged else None,
             info={"seq": posts[0][0], "to": len(to), **({"parts": len(posts)} if len(posts) > 1 else {})})
    return None, {"room_id": r["id"], "room": rname, "seq": posts[0][0], "text": head + posts[0][1],
                  "posts": [(s, head + t) for s, t in posts],
                  "recipients": to, "ttl_s": setting_int(db, rname, "ttl_days", 15) * 86400}


def catchup(db, room_id: int, uid: int, since_seq: int) -> tuple[list[tuple[int, str]], int]:
    """Posts after since_seq for a member coming back: ([(seq, text)], skipped).
    The newest catchup_max within ttl_days, not their own."""
    name = db.state.execute("SELECT name FROM rooms WHERE id = ?", (room_id,)).fetchone()[0]
    cap = setting_int(db, name, "catchup_max", 100)
    oldest = int(time.time()) - setting_int(db, name, "ttl_days", 15) * 86400
    rows = db.state.execute(
        "SELECT seq, author_label, text FROM room_posts WHERE room_id = ? AND seq > ?"
        " AND ts >= ? AND IFNULL(author_id, 0) != ? ORDER BY seq", (room_id, since_seq, oldest, uid)
    ).fetchall()
    skipped = max(0, len(rows) - cap)
    return [(s, header(name, a) + t) for s, a, t in rows[skipped:]], skipped


def summary(db, message_id: str) -> tuple[str, str] | None:
    """(author pubkey, text) telling the author how a post went, or None
    (setting `summary`: all / held / no)."""
    m = db.state.execute(
        "SELECT r.name, m.room_seq, u.addr FROM messages m JOIN rooms r ON r.id = m.room_id"
        " JOIN users u ON u.id = m.author_id WHERE m.id = ?", (message_id,)).fetchone()
    if not m or not m[2]:
        return None
    rname, seq, pubkey = m
    gid = db.state.execute("SELECT p.gid FROM room_posts p JOIN messages m ON m.room_id = p.room_id"
                           " AND m.room_seq = p.seq WHERE m.id = ?", (message_id,)).fetchone()
    mine = str(db.get("federation", "origin_id") or "")
    if gid and gid[0] and mine and not gid[0].startswith(mine + ":"):
        return None  # a post made on another bot of the group (F6): that bot tells its author
    part = PART_RE.search(db.state.execute("SELECT text FROM messages WHERE id = ?",
                                           (message_id,)).fetchone()[0] or "")
    if part and part.group(1) != part.group(2):
        return None  # a split post: one summary, after its last part
    mode = str(setting(db, rname, "summary", "held")).strip().lower()
    if mode not in ("all", "held"):
        return None
    rows = db.state.execute(
        "SELECT d.state, u.name FROM deliveries d JOIN users u ON u.id = d.recipient_id"
        " WHERE d.message_id = ? AND d.state != 'cancelled'", (message_id,)).fetchall()
    if not rows:
        return None
    ok = sum(1 for s, _ in rows if s == "acked")
    held = [n for s, n in rows if s != "acked"]
    if mode == "held" and not held:
        return None
    tail = f" ({', '.join(held)} held)" if held else ""
    return pubkey, fit(f"{rname} #{seq}: {ok}/{len(rows)} delivered{tail}", 150)


# ---------- looking ----------

def listing(db, uid: int | None) -> list[str]:
    out = []
    for rid, name, pw, inv, ro in db.state.execute(
            "SELECT id, name, pw_hash IS NOT NULL, invite_only, read_only FROM rooms"
            " WHERE home_bot_id IS NULL AND closed_at IS NULL ORDER BY name"):
        flags = [f for f, on in (("pw", pw), ("invite", inv), ("read-only", ro)) if on]
        mine = " *" if uid and is_in(db, rid, uid) else ""
        desc = str(setting(db, name, "description", "") or "")
        desc = "" if desc.startswith("(no description") else f" {desc[:40]}"
        out.append(f"{name}{mine} ({_count(db, rid)}{', ' + ', '.join(flags) if flags else ''})"
                   f"{desc}")
    return out


def who(db, name: str) -> tuple[str | None, list[str]]:
    r = row(db, name)
    if r is None:
        return None, []
    now = int(time.time())
    return r["name"], [
        n + {"owner": " (owner)", "reader": " (reader)"}.get(role, "") +
        (" (muted)" if mu and mu > now else "") + (" (away)" if parked else "")
        for n, role, mu, parked in db.state.execute(
            "SELECT u.name, m.role, m.muted_until, u.parked FROM room_members m"
            " JOIN users u ON u.id = m.user_id WHERE m.room_id = ? AND m.left_at IS NULL"
            " ORDER BY m.role = 'owner' DESC, u.name COLLATE NOCASE", (r["id"],))]


def rooms_of(db, uid: int) -> list[str]:
    return [n for (n,) in db.state.execute(
        "SELECT r.name FROM room_members m JOIN rooms r ON r.id = m.room_id WHERE m.user_id = ?"
        " AND m.left_at IS NULL AND r.closed_at IS NULL ORDER BY r.name", (uid,))]


def playback_plan(db, r: dict, uid: int, role: str, mode: str, words: list[str],
                  max_reply: int) -> tuple[str | None, list[str], int | None, str]:
    """`last ROOM n` / `days ROOM n` for a member: (error, DMs, request id,
    reply). Used here and for members on a peer bot (fedrooms)."""
    import playback
    _, num, explicit_all, err = playback.parse(words, mode)
    why = err or may_play(db, r, uid, role) or playback.rate_limited(db, uid, role)
    if why:
        return why, [], None, ""
    keep = setting_int(db, r["name"], "keep", 500)
    if mode == "last":
        n = keep if explicit_all else min(max(1, int(num)), keep) if num else \
            db.get_int("playback", "default_n", 10)
        rows, total = playback_rows(db, r, None, n)
        what = f"last {len(rows)} of {total}"
    else:
        days = min(int(num) if num else 1, db.get_int("playback", "max_days", 14))
        if days < 1:
            return f"days must be 1 or more, e.g. days {r['name']} 2", [], None, ""
        n = days
        rows, total = playback_rows(db, r, int(time.time()) - days * 86400,
                                    keep if explicit_all else db.get_int("playback", "max_messages", 100))
        what = f"{len(rows)} of {total} from the last {days} day{'s' if days != 1 else ''}"
    if not rows:
        return f"{r['name']}: nothing in that range.", [], None, ""
    dms = playback.lines_to_dms(lines(rows), max_reply)
    end = f"end of {r['name']} ({len(rows)})"
    if len((dms[-1] + "\n" + end).encode("utf-8")) <= max_reply:
        dms[-1] += "\n" + end
    else:
        dms.append(end)
    rid = db.state.execute(
        "INSERT INTO playback_requests (user_id, target_kind, room_id, mode, n, matched, queued,"
        " state) VALUES (?, 'room', ?, ?, ?, ?, ?, 'sending')",
        (uid, r["id"], mode, n, total, len(rows))).lastrowid
    reply = fit(f"{r['name']}: {what}, oldest first, {len(dms)} msg{'s' if len(dms) != 1 else ''}"
                + (". stop to cancel" if len(dms) > 3 else ""), max_reply)
    return None, dms, rid, reply


def playback_rows(db, r: dict, since: int | None, limit: int) -> tuple[list[tuple], int]:
    where, args = "room_id = ?", [r["id"]]
    if since is not None:
        where += " AND ts >= ?"
        args.append(since)
    total = db.state.execute(f"SELECT count(*) FROM room_posts WHERE {where}", args).fetchone()[0]
    rows = db.state.execute(f"SELECT ts, author_label, text FROM room_posts WHERE {where}"
                            " ORDER BY ts DESC, gid DESC, seq DESC LIMIT ?", (*args, limit)).fetchall()  # time order; ties the same on every bot (F6)
    return rows[::-1], total


def may_play(db, r: dict, uid: int | None, bot_role: str) -> str | None:
    if bot_role == "owner":
        return None
    if str(setting(db, r["name"], "playback", "members")).strip().lower() == "no":
        return f"Playback is off for {r['name']}."
    if uid is not None:
        ban = members.active_ban(db, uid, None, r["id"])
        if ban:
            return members.ban_text(ban, r["name"])
        if is_in(db, r["id"], uid):
            return None
    return f"{r['name']}: playback is for its members. join {r['name']}"


def lines(rows) -> list[str]:
    return [f"{short_time(ts)} {who}: {text}" for ts, who, text in rows]
