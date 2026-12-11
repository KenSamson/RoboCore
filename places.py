"""Where people have been (owner's ask 2026-12-10).

Positions come only from people whose own device shares them: a MeshCore
advert with a location, a telemetry answer the owner asked for (their
radio has to allow telemetry/location for the bot), or the location
Sideband attaches to a message when its telemetry sharing is on (key
`lxmf:<address>`). Each stay at one place
is one row of `positions` (first_at .. last_at, times heard); moving more
than `[places] same_m` (100 m) starts a new row, so the rows say whether
someone stays put. Owners only (web Person and Seen pages, `where NAME`);
deleted after `[places] keep_days` (90).
"""
from __future__ import annotations

import math
import time

SOURCES = ("advert", "telemetry", "sideband", "self")
LXMF = "lxmf:"


def has_loc(lat, lon) -> bool:
    return lat is not None and lon is not None and (lat, lon) != (0.0, 0.0)


def km_between(lat1, lon1, lat2, lon2) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def grid(lat: float, lon: float, chars: int = 6) -> str:
    """Maidenhead locator, e.g. EM28pw (6 characters: a few km)."""
    lon, lat = lon + 180, lat + 90
    out = chr(65 + int(lon // 20)) + chr(65 + int(lat // 10))
    lon, lat = lon % 20, lat % 10
    out += str(int(lon // 2)) + str(int(lat // 1))
    if chars >= 6:
        lon, lat = lon % 2, lat % 1
        out += chr(97 + int(lon * 12)) + chr(97 + int(lat * 24))
    return out


def degrees(lat1, lon1, lat2, lon2) -> int:
    """Bearing from 1 to 2 in whole degrees, 0-359, from true north (a map;
    a hand compass reads off by the local magnetic declination)."""
    p1, p2, dl = math.radians(lat1), math.radians(lat2), math.radians(lon2 - lon1)
    b = math.degrees(math.atan2(math.sin(dl) * math.cos(p2),
                                math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)))
    return round((b + 360) % 360) % 360


def bearing(lat1, lon1, lat2, lon2) -> str:
    """Compass point from 1 to 2 (N, NE, ...)."""
    b = degrees(lat1, lon1, lat2, lon2)
    return ("N", "NE", "E", "SE", "S", "SW", "W", "NW")[int((b + 22.5) // 45) % 8]


def away(lat1, lon1, lat2, lon2) -> str:
    """'3.7 km away at 205 degrees' from 1 to 2 (for finding people in the field)."""
    return f"{km_between(lat1, lon1, lat2, lon2):.1f} km away at {degrees(lat1, lon1, lat2, lon2)} degrees"


def record(db, pubkey: str, lat, lon, source: str, alt=None, at: int | None = None) -> int | None:
    """Note a position: extends the current stay, or starts a new one.
    Returns the row id (None if there's no position)."""
    key = pubkey or ""
    ok_key = len(key) == 64 or (key.startswith(LXMF) and len(key) == len(LXMF) + 32)
    if db.state is None or not ok_key or not has_loc(lat, lon) or not (source in SOURCES or source.startswith("via ")):
        return None
    at = int(at or time.time())
    same = db.get_int("places", "same_m", 100) / 1000
    uid = db.state.execute("SELECT id FROM users WHERE addr = ?", (key,)).fetchone()
    last = db.state.execute("SELECT id, lat, lon FROM positions WHERE pubkey = ? ORDER BY last_at DESC, id DESC"
                            " LIMIT 1", (pubkey,)).fetchone()
    if last and km_between(last[1], last[2], lat, lon) <= same:
        db.state.execute("UPDATE positions SET last_at = MAX(last_at, ?), times = times + 1,"
                         " alt = COALESCE(?, alt), user_id = COALESCE(?, user_id) WHERE id = ?",
                         (at, alt, uid[0] if uid else None, last[0]))
        return last[0]
    return db.state.execute("INSERT INTO positions (pubkey, user_id, lat, lon, alt, source, first_at, last_at)"
                            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                            (pubkey, uid[0] if uid else None, float(lat), float(lon), alt, source, at, at)).lastrowid


def _row(cur) -> list[dict]:
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def home(db) -> dict | None:
    """The bot's own position (its radio's), if it has one."""
    rows = _row(db.state.execute("SELECT lat, lon FROM positions WHERE source = 'self'"
                                 " ORDER BY last_at DESC LIMIT 1"))
    return rows[0] if rows else None


def describe(db, p: dict, me: dict | None = None) -> dict:
    """Add grid, distance and direction from the bot to a position row."""
    me = me if me is not None else home(db)
    p = dict(p)
    p["grid"] = grid(p["lat"], p["lon"])
    if me:
        p["km"] = km_between(me["lat"], me["lon"], p["lat"], p["lon"])
        p["dir"] = bearing(me["lat"], me["lon"], p["lat"], p["lon"])
        p["deg"] = degrees(me["lat"], me["lon"], p["lat"], p["lon"])
    return p


def last(db, pubkey: str) -> dict | None:
    rows = _row(db.state.execute("SELECT * FROM positions WHERE pubkey = ? AND source != 'self'"
                                 " ORDER BY last_at DESC, id DESC LIMIT 1", (pubkey,)))
    return describe(db, rows[0]) if rows else None


def last_all(db) -> dict[str, dict]:
    """pubkey -> latest position, for the Seen page."""
    me = home(db)
    rows = _row(db.state.execute(
        "SELECT p.* FROM positions p JOIN (SELECT pubkey, max(last_at) m FROM positions WHERE source != 'self'"
        " GROUP BY pubkey) x ON x.pubkey = p.pubkey AND x.m = p.last_at WHERE p.source != 'self'"))
    return {r["pubkey"]: describe(db, r, me) for r in rows}


def history(db, pubkey: str, limit: int = 100) -> list[dict]:
    """Stays, newest first, each with how far it was from the one before."""
    me = home(db)
    rows = [describe(db, r, me) for r in _row(db.state.execute(
        "SELECT * FROM positions WHERE pubkey = ? AND source != 'self' ORDER BY last_at DESC, id DESC LIMIT ?",
        (pubkey, limit)))]
    for a, b in zip(rows, rows[1:]):
        a["moved_km"] = km_between(b["lat"], b["lon"], a["lat"], a["lon"])
    return rows


def tidy(db) -> int:
    keep = db.get_int("places", "keep_days", 90)
    return db.state.execute("DELETE FROM positions WHERE source != 'self' AND last_at < ?",
                            (int(time.time()) - keep * 86400,)).rowcount
