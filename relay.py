"""DM relay between people on this mesh (spec section 8, local part).

`@bob hello` from Alice reaches Bob as `[Alice] hello`, through the delivery
engine: ACKed, retried, held while Bob is away (parked) and sent when he's
heard again. Bob answers with `re text` (to whoever last relayed to him) or
`@alice text`.

Names: `@bob`, `@b0b0b0b0` (key prefix), an alias, or a name with spaces
(`@Bob Smith hi`: the longest exact name wins). Ambiguous = refused with
the choices.

The sender hears back only when it matters: Bob was held (away), and then
when the held message finally gets through. `receipts on` adds a note for
every delivery. Relays are refused to and from blocked people, from anyone
banned from everything, and to people the radio has no contact for.

Long relays to MeshCore people (more than one ~150-byte DM, e.g. typed in
Sideband) are split at word boundaries into numbered parts, `[Ann] ...
(1/3)`, up to `[relay] max_parts`; they go in order. Relays to LXMF people
go whole (no size limit).

Settings `[relay]`: per_hour (100 relay messages per sender per hour, each
part counts; 0 = no limit), held_notice (yes), max_parts (4).
"""
from __future__ import annotations

import re
import time

import members
import profiles
from delivery import short_time

MAX_NAME_WORDS = 4


def resolve(db, words: list[str]) -> tuple[tuple | None, list[str], str | None]:
    """['Bob', 'Smith', 'hi', 'there'] -> ((id, name, pubkey), ['hi', 'there'], None).
    Tries the longest exact name first, then the first word as a name,
    alias, key prefix or unique name start."""
    for k in range(min(MAX_NAME_WORDS, len(words)), 1, -1):
        cand = " ".join(words[:k])
        hits = [h for h in profiles.find_users(db, cand) if h[1].lower() == cand.lower()]
        if len(hits) == 1:
            return hits[0], words[k:], None
    if not words:
        return None, [], "Who to? @name text"
    p, err = profiles.pick(db, words[0])
    return p, words[1:], err


def label(db, uid: int) -> str:
    r = db.state.execute("SELECT COALESCE(alias, name) FROM users WHERE id = ?", (uid,)).fetchone()
    return (r[0] if r else "?")[:20]


PART_RE = re.compile(r" \((\d+)/(\d+)\)$")


def _nbytes(s: str) -> int:
    return len(s.encode("utf-8"))


def split_text(text: str, limit: int) -> list[str]:
    """Cut text into pieces of at most `limit` UTF-8 bytes, at spaces where
    possible (a word longer than a piece is cut)."""
    out, cur = [], ""
    for word in text.split():
        while _nbytes(word) > limit:  # one very long word
            if cur:
                out.append(cur); cur = ""
            cut = word.encode("utf-8")[:limit].decode("utf-8", "ignore")
            out.append(cut); word = word[len(cut):]
        if not word:
            continue
        if cur and _nbytes(cur) + 1 + _nbytes(word) > limit:
            out.append(cur); cur = word
        else:
            cur = f"{cur} {word}" if cur else word
    if cur:
        out.append(cur)
    return out


def check(db, uid: int, bot_role: str, to: tuple, text: str, max_bytes: int,
          has_contact: bool) -> tuple[str | None, list[str]]:
    """(error or None, the message(s) as delivered: several numbered parts
    when it's too long for one MeshCore DM)."""
    to_id, to_name, to_key = to
    if to_id == uid:
        return "That's you.", ""
    ban = members.active_ban(db, uid, None)
    if ban and ban[1] == "all" and bot_role != "owner":
        return members.ban_text(ban, "relays"), ""
    role = db.state.execute("SELECT role FROM users WHERE id = ?", (to_id,)).fetchone()
    reachable = to_key and (len(to_key) == 64 or to_key.startswith("lxmf:"))
    if not reachable or (role and role[0] == "blocked") or not has_contact:
        return (f"I can't reach {to_name}: they're not in my contacts. "
                f"They need to send an advert or DM me."), []
    text = " ".join(text.split())
    if not text:
        return f"Nothing to send. @{to_name.split()[0]} your text", []
    head = f"[{label(db, uid)}] "
    outs = [head + text]
    # 12 bytes kept free for the engine's late prefix ("12/9 12:25p ")
    room_for = max_bytes - 12 - _nbytes(head)
    if not to_key.startswith("lxmf:") and _nbytes(text) > room_for:
        most = max(1, db.get_int("relay", "max_parts", 4))
        pieces = split_text(text, room_for - _nbytes(f" ({most}/{most})"))
        if len(pieces) > most:
            return (f"Too long: {_nbytes(text)} bytes; {to_name} gets at most {most} parts of "
                    f"~{room_for} bytes. Not sent."), []
        outs = [f"{head}{p} ({i}/{len(pieces)})" for i, p in enumerate(pieces, 1)]
    limit = db.get_int("relay", "per_hour", 100)
    if bot_role != "owner" and limit > 0:  # 0 = no limit
        since = int(time.time()) - 3600
        n = db.state.execute(
            "SELECT count(*) FROM messages WHERE author_id = ? AND log_kind = 'relay'"
            " AND created_at > ?", (uid, since)).fetchone()[0]
        try:  # relays handed to another RoboCore (federation) count too
            n += db.state.execute(
                "SELECT COALESCE(SUM(json_array_length(json_extract(f.body, '$.texts'))), 0)"
                " FROM fed_out f, users u WHERE u.id = ? AND f.type = 'DM' AND f.created_at > ?"
                " AND json_extract(f.body, '$.kind') = 'relay'"
                " AND json_extract(f.body, '$.author_key') = u.addr", (uid, since)).fetchone()[0]
        except Exception:
            pass  # no federation tables (old DB)
        if n + len(outs) > limit:
            return f"That's {n} relays this hour (limit {limit}). Try later.", []
    return None, outs


def last_from(db, uid: int) -> tuple | None:
    """Who last relayed to this person (for `re`): (id, name, pubkey)."""
    return db.state.execute(
        "SELECT u.id, u.name, u.addr FROM deliveries d JOIN messages m ON m.id = d.message_id"
        " JOIN users u ON u.id = m.author_id WHERE d.recipient_id = ? AND m.log_kind = 'relay'"
        " ORDER BY d.id DESC LIMIT 1", (uid,)).fetchone()


def set_receipts(db, uid: int, arg: str | None) -> str:
    if arg is None:
        r = db.state.execute("SELECT receipts FROM users WHERE id = ?", (uid,)).fetchone()
        on = bool(r and r[0])
        return (f"Receipts {'on' if on else 'off'}: " +
                ("you hear about every relay delivered." if on else
                 "you hear only when someone's away (and when it gets through).") +
                " receipts on|off")
    if arg.lower() not in ("on", "off"):
        return "receipts on|off"
    db.state.execute("UPDATE users SET receipts = ? WHERE id = ?", (int(arg.lower() == "on"), uid))
    db.person_changed(uid, "receipts", int(arg.lower() == "on"))
    return (f"Receipts {arg.lower()}." + (" Each one is an extra DM to you."
                                          if arg.lower() == "on" else ""))


def notice(db, d: dict, event: str) -> tuple[str, str] | None:
    """What to tell the author when a relay is held or delivered:
    (author pubkey, text) or None. `d` is the engine's delivery row."""
    if not d.get("author_id"):
        return None
    a = db.state.execute("SELECT addr, receipts FROM users WHERE id = ?",
                         (d["author_id"],)).fetchone()
    if not a or not a[0]:
        return None
    pubkey, receipts = a
    to = d["name"]
    if event == "held":
        if str(db.get("relay", "held_notice", "yes")).lower() not in ("yes", "on", "1", "true"):
            return None
        # one 'away' note per sender and recipient per hour (kept in the DB:
        # messages.reported_at marks relays the sender was told about)
        told = db.state.execute(
            "SELECT 1 FROM messages m JOIN deliveries d ON d.message_id = m.id"
            " WHERE m.author_id = ? AND d.recipient_id = ? AND m.log_kind = 'relay'"
            " AND m.reported_at > unixepoch() - 3600 AND m.id != ? LIMIT 1",
            (d["author_id"], d["recipient_id"], d["message_id"])).fetchone()
        db.state.execute("UPDATE messages SET reported_at = unixepoch() WHERE id = ?",
                         (d["message_id"],))
        if told:
            return None
        days = db.get_int("delivery", "ttl_days", 7)
        return pubkey, (f"{to} is away: your message waits and goes when they're heard "
                        f"(up to {days} days).")
    if event == "acked":
        part = PART_RE.search(d["text"] or "")
        if part and part.group(1) != part.group(2):
            return None  # one note for a split relay: when its last part arrives
        held = db.state.execute("SELECT reported_at FROM messages WHERE id = ?",
                                (d["message_id"],)).fetchone()
        was_held = bool(held and held[0])
        if not (receipts or was_held):
            return None
        parts, first = "", d["text"] or ""
        if part:  # quote the start of the message: part 1, queued with this one
            parts = f" ({part.group(2)} parts)"
            row = db.state.execute(
                "SELECT m1.text FROM messages m1 JOIN deliveries d1 ON d1.message_id = m1.id"
                " JOIN messages m ON m.id = ? WHERE m1.author_id = m.author_id"
                " AND d1.recipient_id = ? AND m1.created_at = m.created_at AND m1.log_kind = 'relay'"
                " AND m1.text LIKE ? ORDER BY d1.id DESC LIMIT 1",
                (d["message_id"], d["recipient_id"], f"% (1/{part.group(2)})")).fetchone()
            first = row[0] if row else first
        return pubkey, (f"Delivered to {to} {short_time(int(time.time()))}{parts}"
                        + (" (was held)" if was_held else "") + ": "
                        + PART_RE.sub("", first.split("] ", 1)[-1])[:40])
    return None
