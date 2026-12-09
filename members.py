"""Channel membership, passwords, verification and bans (spec section 12).

Membership is the bot's own idea, separate from the channel key: the key
decides who can read and post on air; membership decides what the *bot*
does for someone (playback of a private channel now; relays and linked
channels later). A DM proves who someone is, not that they hold the key,
so a private channel needs one of:

- a **password** the owner set (`chanpw #ch <pw>`): `join #ch <pw>`
- **verify**: `verify #ch` -> the bot DMs a code -> post `!verify 1234` in
  the channel within 10 minutes (only someone with the key can)
- the **owner** adds them: `member add #ch NAME`

`[channel:<name>] join` (default `auto`): auto = open for Public/hashtag
channels (their key comes from the name anyway); for private ones, password
if one is set, else verify or owner. Or force: open / password / verify /
owner.

**Bans** bar someone from one channel or from everything (`all`), with an
optional expiry and reason, and remove the membership. They are kept after
being lifted, for history. A ban can't stop someone who holds a channel's key
from reading it on air: only a new key does that.

Passwords are stored as salted PBKDF2-SHA256 hashes, never in plain text,
and the listener masks them before logging the command.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time

from robodb import channel_kind

PBKDF2_ROUNDS = 60_000          # ~0.2 s on a Pi Zero 2: fine for an occasional join
VERIFY_TTL_S = 600
MAX_PW_TRIES = 5                # wrong passwords per person per channel per hour
_pw_fails: dict[tuple[int, int], list[float]] = {}


# ---------- lookups ----------

def channel_row(db, name: str):
    """(id, name, kind, pw_hash, pw_salt) of a channel on this radio."""
    if db.state is None:
        return None
    return db.state.execute(
        "SELECT id, name, kind, pw_hash, pw_salt FROM channels"
        " WHERE radio_id = ? AND name = ? COLLATE NOCASE", (db.radio_id, name)).fetchone()


def is_member(db, uid: int, chan_id: int) -> str | None:
    """How they became a member (owner/password/verified/seen), or None."""
    row = db.state.execute("SELECT via FROM channel_members WHERE channel_id = ? AND user_id = ?",
                           (chan_id, uid)).fetchone()
    return row[0] if row else None


def active_ban(db, uid: int, chan_id: int | None, room_id: int | None = None):
    """(id, scope, reason, expires_at) of a ban covering this channel (or
    room), or None."""
    return db.state.execute(
        "SELECT id, scope, reason, expires_at FROM bans WHERE user_id = ? AND lifted_at IS NULL"
        " AND (expires_at IS NULL OR expires_at > unixepoch())"
        " AND (scope = 'all' OR (scope = 'channel' AND channel_id = ?)"
        "      OR (scope = 'room' AND room_id = ?))"
        " ORDER BY scope = 'all' DESC LIMIT 1", (uid, chan_id or -1, room_id or -1)).fetchone()


def ban_text(ban, channel: str) -> str:
    where = "anything on this bot" if ban[1] == "all" else channel
    until = f" until {time.strftime('%m/%d %H:%M', time.localtime(ban[3]))}" if ban[3] else ""
    return f"You're banned from {where}{until}" + (f" ({ban[2]})" if ban[2] else "") + "."


def policy(db, channel: str, has_pw: bool) -> str:
    """open / password / verify / owner for this channel."""
    rule = str(db.chan(channel, "join", "auto")).strip().lower()
    if rule in ("open", "password", "verify", "owner"):
        return rule
    if channel_kind(channel) != "private":
        return "open"
    return "password" if has_pw else "verify"


def _add(db, chan_id: int, uid: int, via: str) -> None:
    db.state.execute(
        "INSERT INTO channel_members (channel_id, user_id, via) VALUES (?, ?, ?)"
        " ON CONFLICT(channel_id, user_id) DO UPDATE SET via = excluded.via",
        (chan_id, uid, via))


def _name(db, uid: int) -> tuple[str, str]:
    r = db.state.execute("SELECT name, COALESCE(pubkey, '') FROM users WHERE id = ?",
                         (uid,)).fetchone()
    return (r[0], r[1][:12]) if r else ("?", "")


def _log(db, uid: int, text: str, by: str, channel: str | None = None) -> None:
    name, key = _name(db, uid)
    db.event("member", "sys", peer_name=name, peer_key=key, channel=channel,
             text=text, info={"by": by})


# ---------- passwords ----------

def _hash(pw: str, salt: bytes) -> str:
    return hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, PBKDF2_ROUNDS).hex()


def set_password(db, channel: str, pw: str | None, by: str) -> str:
    row = channel_row(db, channel)
    if row is None:
        return f"No channel {channel[:20]}."
    if not pw or pw == "-":
        db.state.execute("UPDATE channels SET pw_hash = NULL, pw_salt = NULL, pw_set_at = NULL"
                         " WHERE id = ?", (row[0],))
        db.event("member", "sys", channel=row[1], text="password removed", info={"by": by})
        return f"{row[1]}: password removed."
    if len(pw) < 4 or len(pw) > 40:
        return "Password: 4 to 40 characters, no spaces."
    salt = secrets.token_bytes(16)
    db.state.execute("UPDATE channels SET pw_hash = ?, pw_salt = ?, pw_set_at = unixepoch()"
                     " WHERE id = ?", (_hash(pw, salt), salt.hex(), row[0]))
    db.event("member", "sys", channel=row[1], text="password set", info={"by": by})
    return (f"{row[1]}: password set. People join with: join {row[1]} <password>. "
            f"(join policy: {policy(db, row[1], True)})")


def _pw_ok(row, pw: str) -> bool:
    if not row[3] or not row[4]:
        return False
    return hmac.compare_digest(_hash(pw, bytes.fromhex(row[4])), row[3])


# ---------- what people send ----------

def join(db, uid: int, role: str, channel: str, pw: str | None) -> str:
    row = channel_row(db, channel)
    if row is None:
        return f"No channel {channel[:20]}. Try: info"
    chan_id, name = row[0], row[1]
    ban = active_ban(db, uid, chan_id)
    if ban and role != "owner":
        return ban_text(ban, name)
    via = is_member(db, uid, chan_id)
    if via:
        return f"You're already a member of {name} ({via})."
    if role == "owner":
        _add(db, chan_id, uid, "owner")
        _log(db, uid, f"joined {name} (owner)", "self", name)
        return f"You're a member of {name}."
    how = policy(db, name, bool(row[3]))
    if how == "open":
        _add(db, chan_id, uid, "seen")
        _log(db, uid, f"joined {name} (open)", "self", name)
        return f"You're a member of {name}. leave {name} to undo."
    if how == "password" and row[3]:
        if not pw:
            return f"{name} needs its password: join {name} <password>"
        now = time.time()
        fails = [t for t in _pw_fails.get((uid, chan_id), []) if now - t < 3600]
        if len(fails) >= MAX_PW_TRIES:
            return f"Too many wrong passwords for {name}. Try again in an hour."
        if not _pw_ok(row, pw):
            _pw_fails[(uid, chan_id)] = fails + [now]
            _log(db, uid, f"wrong password for {name}", "self", name)
            return f"Wrong password for {name}."
        _pw_fails.pop((uid, chan_id), None)
        _add(db, chan_id, uid, "password")
        _log(db, uid, f"joined {name} (password)", "self", name)
        return f"You're a member of {name}."
    if how == "owner":
        return f"{name}: the owner adds members. Ask them."
    return (f"{name} is private. If you have its key: verify {name} - I'll DM you a "
            f"code to post in the channel.")


def leave(db, uid: int, channel: str) -> str:
    row = channel_row(db, channel)
    if row is None:
        return f"No channel {channel[:20]}."
    n = db.state.execute("DELETE FROM channel_members WHERE channel_id = ? AND user_id = ?",
                         (row[0], uid)).rowcount
    if n:
        _log(db, uid, f"left {row[1]}", "self", row[1])
    return f"You left {row[1]}." if n else f"You're not a member of {row[1]}."


def start_verify(db, uid: int, role: str, channel: str) -> tuple[str, str | None]:
    """(reply, code or None)."""
    row = channel_row(db, channel)
    if row is None:
        return f"No channel {channel[:20]}.", None
    ban = active_ban(db, uid, row[0])
    if ban and role != "owner":
        return ban_text(ban, row[1]), None
    if is_member(db, uid, row[0]):
        return f"You're already a member of {row[1]}.", None
    if policy(db, row[1], bool(row[3])) == "owner":
        return f"{row[1]}: the owner adds members. Ask them.", None
    now = int(time.time())
    db.state.execute("UPDATE verify_codes SET expires_at = ? WHERE user_id = ? AND channel_id = ?"
                     " AND used_at IS NULL AND expires_at > ?", (now, uid, row[0], now))
    for _ in range(20):
        code = f"{secrets.randbelow(9000) + 1000}"
        try:
            db.state.execute("INSERT INTO verify_codes (channel_id, code, user_id, expires_at)"
                             " VALUES (?, ?, ?, ?)", (row[0], code, uid, now + VERIFY_TTL_S))
            break
        except Exception:
            continue  # code clash: pick another
    else:
        return "Couldn't make a code, try again.", None
    _log(db, uid, f"verify code issued for {row[1]}", "self", row[1])
    return (f"Post this in {row[1]} within 10 min: !verify {code} "
            f"(only someone with the channel's key can). I'll DM you when it works.", code)


VERIFY_RE = re.compile(r"^!verify\s+(\d{4})\b", re.I)


def channel_verify(db, channel: str, body: str) -> tuple[int, str] | None:
    """A channel post `!verify 1234`: if it matches a live code for this
    channel, make that person a member. Returns (user_id, channel name)."""
    m = VERIFY_RE.match(body.strip())
    row = channel_row(db, channel) if m else None
    if row is None:
        return None
    hit = db.state.execute(
        "SELECT user_id FROM verify_codes WHERE channel_id = ? AND code = ? AND used_at IS NULL"
        " AND expires_at > unixepoch()", (row[0], m.group(1))).fetchone()
    if not hit:
        return None
    uid = hit[0]
    db.state.execute("UPDATE verify_codes SET used_at = unixepoch() WHERE channel_id = ? AND code = ?",
                     (row[0], m.group(1)))
    if active_ban(db, uid, row[0]):
        return None
    _add(db, row[0], uid, "verified")
    _log(db, uid, f"joined {row[1]} (verified in channel)", "self", row[1])
    return uid, row[1]


# ---------- owner ----------

def member_add(db, uid: int, channel: str, by: str) -> str:
    row = channel_row(db, channel)
    if row is None:
        return f"No channel {channel[:20]}."
    name, _ = _name(db, uid)
    ban = active_ban(db, uid, row[0])
    if ban:
        return f"{name} is banned from {row[1] if ban[1] == 'channel' else 'everything'}; unban first."
    _add(db, row[0], uid, "owner")
    _log(db, uid, f"added to {row[1]}", by, row[1])
    return f"{name} is a member of {row[1]}."


def member_del(db, uid: int, channel: str, by: str) -> str:
    row = channel_row(db, channel)
    if row is None:
        return f"No channel {channel[:20]}."
    name, _ = _name(db, uid)
    n = db.state.execute("DELETE FROM channel_members WHERE channel_id = ? AND user_id = ?",
                         (row[0], uid)).rowcount
    if n:
        _log(db, uid, f"removed from {row[1]}", by, row[1])
    return f"{name} removed from {row[1]}." if n else f"{name} isn't a member of {row[1]}."


def members(db, channel: str) -> tuple[str | None, list[str]]:
    row = channel_row(db, channel)
    if row is None:
        return None, []
    names = [f"{n}" + ("" if via in ("owner", "seen") else f" ({via})") for n, via in
             db.state.execute(
                 "SELECT u.name, m.via FROM channel_members m JOIN users u ON u.id = m.user_id"
                 " WHERE m.channel_id = ? ORDER BY u.name COLLATE NOCASE", (row[0],))]
    return row[1], names


DURATION_RE = re.compile(r"^(\d+)([mhdw])$", re.I)
UNIT_S = {"m": 60, "h": 3600, "d": 86400, "w": 604800}


def ban(db, uid: int, channel: str | None, words: list[str], by_uid: int | None, by: str,
        room: tuple[int, str] | None = None) -> str:
    """channel and room None = everything; room = (id, name) for a room ban.
    words: optional duration (30m/12h/7d/2w), then reason."""
    expires = None
    if words and DURATION_RE.match(words[0]):
        m = DURATION_RE.match(words[0])
        expires = int(time.time()) + int(m.group(1)) * UNIT_S[m.group(2).lower()]
        words = words[1:]
    reason = " ".join(words)[:80] or None
    name, _ = _name(db, uid)
    room_id = None
    if room is not None:
        scope, chan_id, room_id, target = "room", None, room[0], room[1]
    elif channel is None:
        scope, chan_id, target = "all", None, "everything"
    else:
        row = channel_row(db, channel)
        if row is None:
            return f"No channel {channel[:20]}."
        scope, chan_id, target = "channel", row[0], row[1]
    db.state.execute("BEGIN")
    try:
        db.state.execute(  # replace an open ban of the same scope
            "UPDATE bans SET lifted_at = unixepoch(), lifted_by = ? WHERE user_id = ? AND scope = ?"
            " AND IFNULL(channel_id, 0) = IFNULL(?, 0) AND IFNULL(room_id, 0) = IFNULL(?, 0)"
            " AND lifted_at IS NULL", (by_uid, uid, scope, chan_id, room_id))
        db.state.execute(
            "INSERT INTO bans (user_id, scope, channel_id, room_id, reason, banned_by, expires_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)", (uid, scope, chan_id, room_id, reason, by_uid, expires))
        if scope == "room":
            gone = db.state.execute(
                "UPDATE room_members SET left_at = unixepoch() WHERE user_id = ? AND room_id = ?"
                " AND left_at IS NULL", (uid, room_id)).rowcount
        elif chan_id is None:
            gone = db.state.execute("DELETE FROM channel_members WHERE user_id = ?", (uid,)).rowcount
            gone += db.state.execute("UPDATE room_members SET left_at = unixepoch() WHERE user_id = ?"
                                     " AND left_at IS NULL", (uid,)).rowcount
        else:
            gone = db.state.execute("DELETE FROM channel_members WHERE user_id = ? AND channel_id = ?",
                                    (uid, chan_id)).rowcount
        db.state.execute("COMMIT")
    except Exception:
        db.state.execute("ROLLBACK")
        raise
    until = time.strftime(" until %m/%d %H:%M", time.localtime(expires)) if expires else ""
    _log(db, uid, f"banned from {target}{until}" + (f": {reason}" if reason else ""), by,
         target if chan_id is not None else None)
    return (f"{name} banned from {target}{until}" + (f" ({reason})" if reason else "") +
            (f"; removed from {gone} channel(s)/room(s)" if gone else "") +
            ". The bot won't let them join or replay it; it can't stop them reading on air.")


def unban(db, uid: int, channel: str | None, by_uid: int | None, by: str,
          room: tuple[int, str] | None = None) -> str:
    name, _ = _name(db, uid)
    if room is not None:
        n = db.state.execute("UPDATE bans SET lifted_at = unixepoch(), lifted_by = ?"
                             " WHERE user_id = ? AND scope = 'room' AND room_id = ?"
                             " AND lifted_at IS NULL", (by_uid, uid, room[0])).rowcount
        target = room[1]
    elif channel is None:
        n = db.state.execute("UPDATE bans SET lifted_at = unixepoch(), lifted_by = ?"
                             " WHERE user_id = ? AND lifted_at IS NULL", (by_uid, uid)).rowcount
        target = "everything"
    else:
        row = channel_row(db, channel)
        if row is None:
            return f"No channel {channel[:20]}."
        n = db.state.execute("UPDATE bans SET lifted_at = unixepoch(), lifted_by = ?"
                             " WHERE user_id = ? AND scope = 'channel' AND channel_id = ?"
                             " AND lifted_at IS NULL", (by_uid, uid, row[0])).rowcount
        target = row[1]
    if n:
        _log(db, uid, f"unbanned ({target}, {n})", by)
    return f"{name}: {n} ban(s) lifted." if n else f"{name} has no ban on {target}."


def bans(db) -> list[str]:
    return [f"{user} {target}" + (f" til {until[5:16]}" if until != "until lifted" else "")
            + (f" ({reason})" if reason else "")
            for user, target, reason, until in db.state.execute(
                "SELECT user, target, reason, until FROM v_bans ORDER BY user COLLATE NOCASE")]
