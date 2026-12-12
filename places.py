"""Where people have been (owner's ask 2026-12-10).

Positions come only from people whose own device shares them: a MeshCore
advert with a location, a telemetry answer the owner asked for (their
radio has to allow telemetry/location for the bot), or the location
Sideband attaches to a message when its telemetry sharing is on (key
`lxmf:<address>`). Each stay at one place
is one row of `positions` (first_at .. last_at, times heard); moving more
than `[places] same_m` (100 m) starts a new row, so the rows say whether
someone stays put. Deleted after `[places] keep_days` (90).

Spec 26: every distance and heading shown is from the one asking (or the
signed-in owner on the web), never from a bot, in `[places] units` (km or
mi). Spec 26.11: a person's place is shown to others only if they share it
(tags share_location_everyone / share_location_searchteam; the searchteam
tag, owners always). Recording doesn't depend on the tags.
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


# --- spec 26: every distance is from the one asking, in the group's units ---

KM_PER_MI = 1.609344


def units(db) -> str:
    """[places] units: km (default) or mi; a group setting."""
    u = (db.get("places", "units") or "km").strip().lower()
    return "mi" if u in ("mi", "mile", "miles") else "km"


def dist_text(km: float, unit: str = "km") -> str:
    """'2.3 km' / '350 m' (under 1 km), or '1.4 mi' / '120 yd' (under 0.1 mi)."""
    if unit == "mi":
        mi = km / KM_PER_MI
        return f"{mi:.1f} mi" if mi >= 0.1 else f"{round(mi * 1760)} yd"
    return f"{km:.1f} km" if km >= 1 else f"{round(km * 1000)} m"


def leg(me: dict, them: dict, unit: str = "km") -> str:
    """'2.3 km at 205 deg SW' from me to them; always with the heading, even
    close by ('30 m at 268 deg W'; owner 2026-12-12: a heading on every
    distance between two devices)."""
    a = (me["lat"], me["lon"], them["lat"], them["lon"])
    if (a[0], a[1]) == (a[2], a[3]):
        return "same place as you"   # e.g. yourself: no direction at all
    return f"{dist_text(km_between(*a), unit)} at {degrees(*a)} deg {bearing(*a)}"


def fmt_age(ts, now: float | None = None) -> str:
    """'5m ago', '3h ago', and from 2 days on the date and time: '12-10 14:05'."""
    s = max(0, int((now or time.time()) - (ts or 0)))
    if s < 3600:
        return f"{s // 60}m ago"
    if s < 172800:
        return f"{s // 3600}h ago"
    return time.strftime("%m-%d %H:%M", time.localtime(ts))


# --- spec 26.11: who may find whom ---

EVERYONE = "share_location_everyone"
TEAM_SHARE = "share_location_searchteam"
TEAM = "searchteam"
LEVELS = {"everyone": EVERYONE, "searchteam": TEAM_SHARE, "team": TEAM_SHARE, "off": None}


def _tags(db, uid) -> set[str]:
    if uid is None or db.state is None:
        return set()
    return {t.lower() for (t,) in db.state.execute("SELECT tag FROM user_tags WHERE user_id = ?", (uid,))}


def sharing(db, uid) -> str:
    """'everyone', 'searchteam' or 'off': how a person shares their location."""
    t = _tags(db, uid)
    return "everyone" if EVERYONE in t else "searchteam" if TEAM_SHARE in t else "off"


def on_team(db, uid, role: str) -> bool:
    """Owners always count as the search team (they get the tag too)."""
    return role == "owner" or TEAM in _tags(db, uid)


def may_find(db, asker_uid, asker_role: str, target_uid) -> bool:
    """May the asker see the target's location? Yourself: always. Others only
    as they share: everyone (users and owners) or the search team. Never
    guests; nobody, owners included, when they share nothing."""
    if asker_uid is not None and asker_uid == target_uid:
        return True
    if asker_role not in ("user", "owner") or target_uid is None:
        return False
    t = _tags(db, target_uid)
    return EVERYONE in t or (TEAM_SHARE in t and on_team(db, asker_uid, asker_role))


def set_sharing(db, uid: int, name: str, level: str, by: str) -> str:
    """share location everyone|searchteam|off (the person, or an owner)."""
    import statrep
    level = level.strip().lower()
    if level not in LEVELS:
        return (f"Location sharing: {sharing(db, uid)}. share location everyone|searchteam|off"
                " (who may use where on you)")
    want = LEVELS[level]
    for tag in (EVERYONE, TEAM_SHARE):
        has = tag in _tags(db, uid)
        if has != (tag == want):
            statrep.tag(db, uid, name, tag, by, tag == want)
    who = {"everyone": "anyone with access can", "searchteam": "the search team can", "team": "the search team can"}
    return (f"Location sharing for {name}: off. Nobody else can find them with where." if want is None else
            f"Location sharing for {name}: {sharing(db, uid)}. {who[level].capitalize()} find them with where.")


# --- bots' own positions (spec 26.8): [places] bot_<tag> = lat,lon,unix time ---

def bot_key(tag: str) -> str:
    return f"bot_{tag.strip().lower()}"


def bot_place(db, tag: str) -> dict | None:
    v = db.get("places", bot_key(tag)) or ""
    try:
        lat, lon, at = v.split(",")
        return {"lat": float(lat), "lon": float(lon), "last_at": int(at)}
    except ValueError:
        return None


def note_bot(db, tag: str, lat, lon, at: int | None = None) -> bool:
    """This bot's radio position into [places] bot_<tag> (group-wide, so the
    other bots know it): when it moved more than same_m or a day went by."""
    if not tag or not has_loc(lat, lon):
        return False
    at = int(at or time.time())
    old = bot_place(db, tag)
    if old and km_between(old["lat"], old["lon"], lat, lon) <= db.get_int("places", "same_m", 100) / 1000 \
            and at - old["last_at"] < 86400:
        return False
    db.set("places", bot_key(tag), f"{lat:.5f},{lon:.5f},{at}", "the bot's radio position")
    return True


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
        # the same stay; the newest fix says which device it came from now
        db.state.execute("UPDATE positions SET source = CASE WHEN ? >= last_at THEN ? ELSE source END,"
                         " last_at = MAX(last_at, ?), times = times + 1,"
                         " alt = COALESCE(?, alt), user_id = COALESCE(?, user_id) WHERE id = ?",
                         (at, source, at, alt, uid[0] if uid else None, last[0]))
        return last[0]
    return db.state.execute("INSERT INTO positions (pubkey, user_id, lat, lon, alt, source, first_at, last_at)"
                            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                            (pubkey, uid[0] if uid else None, float(lat), float(lon), alt, source, at, at)).lastrowid


def _row(cur) -> list[dict]:
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def home(db) -> dict | None:
    """The bot's own position (its radio's), if it has one. Only for `where
    bot` (spec 26.8): nothing else measures from a bot."""
    rows = _row(db.state.execute("SELECT lat, lon, last_at FROM positions WHERE source = 'self'"
                                 " ORDER BY last_at DESC LIMIT 1"))
    return rows[0] if rows else None


def describe(db, p: dict, me: dict | None = None) -> dict:
    """Add the grid and, when `me` (the one looking) is given, the distance
    and heading from them: km, dir, deg, leg ('2.3 km at 205 deg SW')."""
    p = dict(p)
    p["grid"] = grid(p["lat"], p["lon"])
    if me:
        p["km"] = km_between(me["lat"], me["lon"], p["lat"], p["lon"])
        p["dir"] = bearing(me["lat"], me["lon"], p["lat"], p["lon"])
        p["deg"] = degrees(me["lat"], me["lon"], p["lat"], p["lon"])
        p["leg"] = leg(me, p, units(db))
    return p


def last(db, pubkey: str, me: dict | None = None) -> dict | None:
    """Their newest position from any source (advert, telemetry, Sideband,
    via a peer bot); never the bot's own."""
    rows = _row(db.state.execute("SELECT * FROM positions WHERE pubkey = ? AND source != 'self'"
                                 " ORDER BY last_at DESC, id DESC LIMIT 1", (pubkey,)))
    return describe(db, rows[0], me) if rows else None


def last_all(db, me: dict | None = None) -> dict[str, dict]:
    """pubkey -> latest position, for the Seen page (measured from `me`)."""
    rows = _row(db.state.execute(
        "SELECT p.* FROM positions p JOIN (SELECT pubkey, max(last_at) m FROM positions WHERE source != 'self'"
        " GROUP BY pubkey) x ON x.pubkey = p.pubkey AND x.m = p.last_at WHERE p.source != 'self'"))
    return {r["pubkey"]: describe(db, r, me) for r in rows}


def history(db, pubkey: str, limit: int = 100, me: dict | None = None) -> list[dict]:
    """Stays, newest first, each with how far it was from the one before."""
    rows = [describe(db, r, me) for r in _row(db.state.execute(
        "SELECT * FROM positions WHERE pubkey = ? AND source != 'self' ORDER BY last_at DESC, id DESC LIMIT ?",
        (pubkey, limit)))]
    for a, b in zip(rows, rows[1:]):
        a["moved_km"] = km_between(b["lat"], b["lon"], a["lat"], a["lon"])
    return rows


def of_user(db, uid) -> dict | None:
    """The newest position of a person (users.id): the signed-in owner on the
    web pages measures from it (spec 26.7)."""
    row = db.state.execute("SELECT addr FROM users WHERE id = ?", (uid,)).fetchone() if uid else None
    return last(db, row[0]) if row and row[0] else None


def tidy(db) -> int:
    keep = db.get_int("places", "keep_days", 90)
    return db.state.execute("DELETE FROM positions WHERE source != 'self' AND last_at < ?",
                            (int(time.time()) - keep * 86400,)).rowcount
