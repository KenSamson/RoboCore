"""Talk from the web (spec 22.13): posts to rooms and channels that people
ask for on the web pages. The web only writes a request (`web_actions`);
the listener runs it as if the person had sent it over the mesh, so every
rule (membership, bans, read-only, parts, federation, logging, airtime)
stays in one place, and writes back the state and the reply.

Used by both processes; nothing here touches the radio.
"""
from __future__ import annotations

import re
import time

KINDS = ("room", "channel", "read", "join", "leave", "locate")
MAX_TEXT = 1000                      # rooms split long posts into parts; channels refuse > 130 bytes
_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def clean(text: str) -> str:
    """One line of plain text: control characters out, spaces squeezed."""
    return " ".join(_CTRL.sub(" ", text or "").split())


def request(db, uid: int, kind: str, target: str, text: str) -> tuple[int | None, str]:
    """Queue a post for the listener: (id, '') or (None, why)."""
    if kind not in KINDS:
        return None, "Unknown kind."
    target = (target or "").strip()[:64]
    if kind in ("read", "leave", "locate"):
        text = kind
    elif kind == "join":
        text = (text or "").strip()[:64]  # a room password or nothing; blanked once run
    else:
        text = clean(text)
    if not target:
        return None, f"Which {kind}?"
    if not text and kind != "join":
        return None, "Nothing to post."
    if len(text) > MAX_TEXT:
        return None, f"Too long ({len(text)} characters; at most {MAX_TEXT})."
    rid = db.state.execute("INSERT INTO web_actions (user_id, kind, target, text) VALUES (?, ?, ?, ?)",
                           (uid, kind, target, text)).lastrowid
    return rid, ""


def get(db, rid: int) -> dict | None:
    cur = db.state.execute("SELECT * FROM web_actions WHERE id = ?", (rid,))
    row = cur.fetchone()
    return dict(zip([c[0] for c in cur.description], row)) if row else None


def wait(db, rid: int, timeout: float = 3.0) -> dict | None:
    """The request once the listener has run it, or as it is after timeout."""
    end = time.monotonic() + timeout
    while True:
        row = get(db, rid)
        if row is None or row["state"] not in ("queued", "running") or time.monotonic() >= end:
            return row
        time.sleep(0.2)


def take(db, limit: int = 5) -> list[dict]:
    """The listener: queued requests, oldest first, marked running."""
    cur = db.state.execute("SELECT * FROM web_actions WHERE state = 'queued' ORDER BY id LIMIT ?", (limit,))
    cols = [c[0] for c in cur.description]
    rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    for r in rows:
        db.state.execute("UPDATE web_actions SET state = 'running' WHERE id = ? AND state = 'queued'", (r["id"],))
    return rows


def finish(db, rid: int, state: str, result: str, full: bool = False) -> None:
    """full: keep the whole result (channel lines for a read), else 500 chars.
    A join's password is blanked here."""
    db.state.execute("UPDATE web_actions SET state = ?, result = ?, done_at = unixepoch(),"
                     " text = CASE WHEN kind = 'join' THEN '' ELSE text END WHERE id = ?",
                     (state, result or "" if full else (result or "")[:500], rid))


def read_channel(db, uid: int, channel: str, timeout: float = 4.0) -> tuple[list[dict] | None, str]:
    """The web: a channel's newest lines as `last` gives them, from the
    listener. (lines, '') or (None, why). The answer is deleted once read."""
    import json
    rid, why = request(db, uid, "read", channel, "")
    if rid is None:
        return None, why
    a = wait(db, rid, timeout)
    db.state.execute("DELETE FROM web_actions WHERE id = ?", (rid,))
    if a is None or a["state"] in ("queued", "running"):
        return None, "The bot didn't answer in time; try again in a moment."
    if a["state"] != "done":
        return None, a["result"] or "Not allowed."
    return [{"ts": ts, "who": w, "text": t} for ts, w, t in json.loads(a["result"] or "[]")], ""


def channels_for(db, uid: int, role: str) -> list[dict]:
    """Channels on the bot's radio this person may see listed: public and
    hashtag ones, private ones they're a member of (owners: all)."""
    from robodb import YES
    out = []
    for name, kind in db.state.execute(
            "SELECT name, kind FROM channels WHERE active = 1 AND slot IS NOT NULL ORDER BY slot"):
        if kind == "private" and role != "owner" and not db.state.execute(
                "SELECT 1 FROM channel_members m JOIN channels c ON c.id = m.channel_id"
                " WHERE m.user_id = ? AND c.name = ?", (uid, name)).fetchone():
            continue
        out.append({"name": name, "kind": kind,
                    "web_post": str(db.chan(name, "web_post", "no")).strip().lower() in YES})
    return out


def recover(db) -> int:
    """After a listener restart: anything left running goes back to queued."""
    return db.state.execute("UPDATE web_actions SET state = 'queued' WHERE state = 'running'").rowcount


def tidy(db, keep_s: int = 86400) -> int:
    return db.state.execute("DELETE FROM web_actions WHERE created_at < ?", (int(time.time()) - keep_s,)).rowcount


# ---------- channel airtime (counted from what was actually sent) ----------

def sent_by(db, uid: int, since: int) -> list[int]:
    """When this person's web channel posts went out since `since` (newest first)."""
    return [t for (t,) in db.state.execute(
        "SELECT done_at FROM web_actions WHERE user_id = ? AND kind = 'channel' AND state = 'done'"
        " AND done_at >= ? ORDER BY done_at DESC", (uid, since))]


def last_on(db, channel: str) -> int | None:
    """When the last web post went out on this channel."""
    row = db.state.execute("SELECT max(done_at) FROM web_actions WHERE kind = 'channel' AND state = 'done'"
                           " AND target = ? COLLATE NOCASE", (channel,)).fetchone()
    return row[0] if row else None


# ---------- what the web pages show (T2) ----------

def my_rooms(db, uid: int, role: str) -> list[dict]:
    """Rooms on this bot I can post to (owners: every open room), plus the
    shared rooms from peer bots; each with its newest post time."""
    rows = db.state.execute(
        "SELECT r.id, r.name, r.read_only, m.role, (SELECT max(ts) FROM room_posts p WHERE p.room_id = r.id),"
        " (SELECT count(*) FROM room_members x WHERE x.room_id = r.id AND x.left_at IS NULL)"
        " FROM rooms r LEFT JOIN room_members m ON m.room_id = r.id AND m.user_id = ? AND m.left_at IS NULL"
        " WHERE r.home_bot_id IS NULL AND r.closed_at IS NULL ORDER BY r.name", (uid,)).fetchall()
    out = [{"name": n, "read_only": bool(ro), "my_role": mr, "last": last, "members": cnt, "here": True}
           for _id, n, ro, mr, last, cnt in rows if mr or role == "owner"]
    try:
        far = db.state.execute(
            "SELECT r.name, b.tag FROM rooms r JOIN bots b ON b.id = r.home_bot_id"
            " WHERE r.closed_at IS NULL AND b.trust = 'peer' ORDER BY r.name").fetchall()
    except Exception:
        far = []
    out += [{"name": f"{n}@{t}", "read_only": False, "my_role": None, "last": None, "members": None, "here": False}
            for n, t in far]
    return out


def room_view(db, name: str, uid: int, role: str, limit: int = 50) -> dict | None:
    """A room's page: None if no such room. Posts only for its members, the
    same ones `last` gives over the mesh (ban and `playback no` apply)."""
    import rooms
    r = rooms.row(db, name)
    if r is None:
        far = [x for x in my_rooms(db, uid, role) if not x["here"] and x["name"].lower() == name.lower()]
        if not far:
            return None
        return shared_view(db, far[0]["name"], uid, limit)
    member = rooms.is_in(db, r["id"], uid)
    why = None if member else f"You're not in {r['name']}: its posts show here for members. Over the mesh: join {r['name']}"
    if member:
        why = rooms.may_play(db, r, uid, "user" if role != "owner" else "owner")
    posts, total = ([], 0) if why else rooms.playback_rows(db, r, None, limit)
    return {"name": r["name"], "here": True, "posts": [{"ts": ts, "who": w, "text": t} for ts, w, t in posts],
            "total": total, "why": why, "my_role": member, "read_only": bool(r["read_only"]),
            "password": bool(r["pw_hash"]), "invite_only": bool(r["invite_only"])}


def posts_this_hour(db, uid: int, kind: str) -> int:
    return db.state.execute("SELECT count(*) FROM web_actions WHERE user_id = ? AND kind = ? AND created_at >= ?",
                            (uid, kind, int(time.time()) - 3600)).fetchone()[0]


def shared_view(db, label: str, uid: int, limit: int = 50) -> dict:
    """A room on a peer bot ('net@Two'): the copy kept here (newest 50), up
    to the newest post this person was sent here; nothing for anyone else."""
    room, _, tag = label.partition("@")
    proxy = db.state.execute("SELECT r.id FROM rooms r JOIN bots b ON b.id = r.home_bot_id"
                             " WHERE r.name = ? COLLATE NOCASE AND b.tag = ? COLLATE NOCASE AND r.closed_at IS NULL",
                             (room, tag)).fetchone()
    seen = proxy and db.state.execute("SELECT last_seq FROM shared_seen WHERE room_id = ? AND user_id = ?",
                                      (proxy[0], uid)).fetchone()
    v = {"name": label, "here": False, "posts": [], "why": None, "my_role": None, "read_only": False, "total": 0}
    if not seen:
        v["why"] = (f"This room lives on {tag}. Its posts show here once this bot has passed some on to you;"
                    f" over the mesh: last {label}")
        return v
    rows = db.state.execute("SELECT ts, author_label, text FROM room_posts WHERE room_id = ? AND seq <= ?"
                            " ORDER BY seq DESC LIMIT ?", (proxy[0], seen[0], limit)).fetchall()[::-1]
    v["posts"] = [{"ts": ts, "who": w, "text": t} for ts, w, t in rows]
    v["total"] = len(rows)
    return v


def other_rooms(db, uid: int) -> list[dict]:
    """Open rooms on this bot I'm not in (to join), with what joining needs."""
    return [{"name": n, "password": bool(pw), "invite_only": bool(inv), "members": cnt}
            for n, pw, inv, cnt in db.state.execute(
                "SELECT r.name, r.pw_hash IS NOT NULL, r.invite_only,"
                " (SELECT count(*) FROM room_members x WHERE x.room_id = r.id AND x.left_at IS NULL)"
                " FROM rooms r WHERE r.home_bot_id IS NULL AND r.closed_at IS NULL AND NOT EXISTS"
                " (SELECT 1 FROM room_members m WHERE m.room_id = r.id AND m.user_id = ? AND m.left_at IS NULL)"
                " ORDER BY r.name", (uid,))]
