"""The LXMF queue (state DB table lxmf_queue, schema v7): how lxmf_bot.py
(Reticulum) and the listener (commands) pass messages to each other, and
LXMF people in the users table. Plain sqlite, no Reticulum imports.

All functions take the state DB connection (robodb.RoboDB().state) and
never raise: on trouble they return None / 0 / [] and the caller goes on.
"""
import re
import sqlite3
import time

HEX32 = re.compile(r"^[0-9a-f]{32}$")
KEEP_DAYS = 7  # finished rows older than this are deleted (the event log keeps the text)


def is_addr(s) -> bool:
    return bool(s) and bool(HEX32.match(str(s).strip().strip("<>").lower()))


def addr(s) -> str:
    return str(s or "").strip().strip("<>").lower()


FED_TITLE = "robocore/1"  # LXMF title of bot <-> bot messages (federation.py)


FIELD_TELEMETRY = 0x02   # LXMF field: Sideband's telemetry (msgpack of {sensor id: data})
SID_LOCATION = 0x02      # Sideband's location sensor


def sideband_location(value) -> tuple[float, float, float | None] | None:
    """(lat, lon, altitude m) from a Sideband telemetry field, or None.
    Sideband packs location as big-endian ints: lat/lon x 1e6, altitude
    x 1e2 (sideband/sense.py); plain numbers are accepted too."""
    import struct
    try:
        if isinstance(value, (bytes, bytearray)):
            try:
                from RNS.vendor import umsgpack
            except ImportError:
                import msgpack as umsgpack  # type: ignore
            value = umsgpack.unpackb(bytes(value))
        if not isinstance(value, dict):
            return None
        loc = value.get(SID_LOCATION, value.get("location"))
        if not isinstance(loc, (list, tuple)) or len(loc) < 2:
            return None

        def num(v, scale):
            if isinstance(v, (bytes, bytearray)) and len(v) == 4:
                return struct.unpack("!i", bytes(v))[0] / scale
            if isinstance(v, (int, float)):
                return float(v)
            return None
        lat, lon = num(loc[0], 1e6), num(loc[1], 1e6)
        alt = num(loc[2], 1e2) if len(loc) > 2 else None
        if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat, lon) == (0, 0):
            return None
        return lat, lon, alt
    except Exception:
        return None


def put_in(con, peer: str, text: str, lxmf_id: str, name: str | None = None,
           kind: str = "chat") -> int | None:
    """A message from an LXMF address; None if it was a duplicate or failed.
    kind 'fed' = from another RoboCore (federation.py takes those)."""
    try:
        cur = con.execute(
            "INSERT INTO lxmf_queue (dir, peer, peer_name, text, lxmf_id, kind)"
            " VALUES ('in', ?, ?, ?, ?, ?) ON CONFLICT(lxmf_id) DO NOTHING",
            (addr(peer), name, text, lxmf_id, kind))
        return cur.lastrowid if cur.rowcount else None
    except sqlite3.Error:
        return None


def take_in(con, limit: int = 10, kind: str = "chat") -> list[dict]:
    """Claim waiting inbound messages (each is taken by one reader only)."""
    out = []
    try:
        rows = con.execute("SELECT id, peer, peer_name, text, created FROM lxmf_queue"
                           " WHERE dir = 'in' AND kind = ? AND state = 'new' ORDER BY id LIMIT ?",
                           (kind, limit)).fetchall()
        for i, peer, name, text, created in rows:
            if con.execute("UPDATE lxmf_queue SET state = 'taken', updated = ? WHERE id = ?"
                           " AND state = 'new'", (int(time.time()), i)).rowcount:
                out.append({"id": i, "peer": peer, "name": name, "text": text, "created": created})
    except sqlite3.Error:
        pass
    return out


def put_out(con, peer: str, text: str, reply_to: int | None = None,
            kind: str = "chat") -> int | None:
    try:
        cur = con.execute("INSERT INTO lxmf_queue (dir, peer, text, reply_to, kind)"
                          " VALUES ('out', ?, ?, ?, ?)", (addr(peer), text, reply_to, kind))
        if reply_to:
            mark(con, reply_to, "done")
        return cur.lastrowid
    except sqlite3.Error:
        return None


def take_out(con, limit: int = 10) -> list[dict]:
    """Answers waiting to be sent (marked 'sending')."""
    out = []
    try:
        rows = con.execute("SELECT id, peer, text, kind FROM lxmf_queue WHERE dir = 'out'"
                           " AND state = 'new' ORDER BY id LIMIT ?", (limit,)).fetchall()
        for i, peer, text, kind in rows:
            if con.execute("UPDATE lxmf_queue SET state = 'sending', updated = ? WHERE id = ?"
                           " AND state = 'new'", (int(time.time()), i)).rowcount:
                out.append({"id": i, "peer": peer, "text": text, "kind": kind})
    except sqlite3.Error:
        pass
    return out


def mark(con, row_id: int, state: str) -> None:
    try:
        con.execute("UPDATE lxmf_queue SET state = ?, updated = ? WHERE id = ?",
                    (state, int(time.time()), row_id))
    except sqlite3.Error:
        pass


def time_out(con, older_than_s: int) -> list[dict]:
    """Inbound messages nobody took in time (the listener isn't running)."""
    out = []
    try:
        cut = int(time.time()) - older_than_s
        rows = con.execute("SELECT id, peer, text FROM lxmf_queue WHERE dir = 'in' AND state = 'new'"
                           " AND created < ? ORDER BY id", (cut,)).fetchall()
        for i, peer, text in rows:
            if con.execute("UPDATE lxmf_queue SET state = 'timeout', updated = ? WHERE id = ?"
                           " AND state = 'new'", (int(time.time()), i)).rowcount:
                out.append({"id": i, "peer": peer, "text": text})
    except sqlite3.Error:
        pass
    return out


def resend_stuck(con, older_than_s: int = 600) -> int:
    """Answers left 'sending' by a stopped lxmf_bot go out again."""
    try:
        return con.execute("UPDATE lxmf_queue SET state = 'new' WHERE dir = 'out' AND state = 'sending'"
                           " AND updated <= ?", (int(time.time()) - older_than_s,)).rowcount
    except sqlite3.Error:
        return 0


def prune(con, days: int = KEEP_DAYS) -> int:
    try:
        return con.execute("DELETE FROM lxmf_queue WHERE created < ? AND state NOT IN ('new', 'sending')",
                           (int(time.time()) - days * 86400,)).rowcount
    except sqlite3.Error:
        return 0


SECRET_ARG = {"join": 2, "chanpw": 2, "rpw": 2}  # same as listener.SECRET_ARG


def redact(text: str) -> str:
    """Mask passwords before lxmf_bot logs a message (as the listener does)."""
    words = (text or "").split()
    i = SECRET_ARG.get(words[0].lower()) if words else None
    if i is not None and len(words) > i:
        return " ".join(words[:i] + ["****"])
    return text


# ---------- LXMF people (users.kind = 'lxmf') ----------

def heard(con, peer: str, name: str | None) -> int | None:
    """Record an LXMF person; returns users.id. New ones are guests."""
    p = addr(peer)
    try:
        con.execute("INSERT INTO users (kind, lxmf_hash, name, role, last_heard) VALUES ('lxmf', ?, ?, 'guest', ?)"
                    " ON CONFLICT(lxmf_hash) DO UPDATE SET last_heard = excluded.last_heard,"
                    " name = CASE WHEN ? IS NOT NULL THEN excluded.name ELSE users.name END",
                    (p, name or p[:12], int(time.time()), name))
        row = con.execute("SELECT id FROM users WHERE lxmf_hash = ?", (p,)).fetchone()
        return row[0] if row else None
    except sqlite3.Error:
        return None


def role(con, peer: str) -> str | None:
    try:
        row = con.execute("SELECT role FROM users WHERE lxmf_hash = ?", (addr(peer),)).fetchone()
        return row[0] if row else None
    except sqlite3.Error:
        return None


def name_of(con, peer: str) -> str | None:
    try:
        row = con.execute("SELECT name FROM users WHERE lxmf_hash = ?", (addr(peer),)).fetchone()
        return row[0] if row else None
    except sqlite3.Error:
        return None
