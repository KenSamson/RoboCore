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

KINDS = ("room", "channel")
MAX_TEXT = 1000                      # rooms split long posts into parts; channels refuse > 130 bytes
_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def clean(text: str) -> str:
    """One line of plain text: control characters out, spaces squeezed."""
    return " ".join(_CTRL.sub(" ", text or "").split())


def request(db, uid: int, kind: str, target: str, text: str) -> tuple[int | None, str]:
    """Queue a post for the listener: (id, '') or (None, why)."""
    if kind not in KINDS:
        return None, "Unknown kind."
    target = (target or "").strip()[:40]
    text = clean(text)
    if not target:
        return None, f"Which {kind}?"
    if not text:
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


def finish(db, rid: int, state: str, result: str) -> None:
    db.state.execute("UPDATE web_actions SET state = ?, result = ?, done_at = unixepoch() WHERE id = ?",
                     (state, (result or "")[:500], rid))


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
