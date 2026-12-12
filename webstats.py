"""Data for the owners' W7 web pages (spec 22.9): Seen, Traffic and usage,
Channels and rooms, System, Settings, Audit.

Everything here only reads, except settings.save (which goes through
RoboDB.set, so it's logged like set_config.py). Charts are numbers here;
the templates draw them as inline SVG (no JavaScript, no CDN).
"""
from __future__ import annotations

import groupsettings
import json
import os
import re
import subprocess
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import webauth

ROOT = Path(__file__).resolve().parent
TYPES = {1: "chat", 2: "repeater", 3: "room server", 4: "sensor"}

# messages for the traffic chart: (kind, direction) by transport
IN_KINDS = ("cmd", "chan", "room", "lxmf")
OUT_KINDS = ("reply", "dm", "relay", "room", "chan", "playback", "webcode", "receipt", "welcome",
             "reboot-notice", "lxmf", "expiry")
AUDIT_KINDS = ("config", "role", "tag", "fields", "web", "member", "statrep", "profile", "ban", "room", "news")

# settings an owner changes elsewhere (or never on a web page)
READ_ONLY = {("bot", "allowed_senders"): "who the owners are: change with set_config.py on the Pi",
             ("lxmf", "owners"): "who the owners are: change with set_config.py on the Pi",
             ("lxmf", "owner_address"): "who the owners are: change with set_config.py on the Pi",
             ("statrep", "call_at"): "open and end a call on Reports in",
             ("web", "tunnel"): "opening the bot to the internet: change with set_config.py on the Pi",
             ("web", "outside"): "opening the bot to the internet: change with set_config.py on the Pi",
             ("web", "admin_host"): "opening the bot to the internet: change with set_config.py on the Pi",
             ("web", "outside_detail"): "opening the bot to the internet: change with set_config.py on the Pi",
             ("web", "lan_only"): "opening the bot to the internet: change with set_config.py on the Pi"}


def _now() -> int:
    return int(time.time())


# ---------------------------------------------------------------- Seen

def seen(db, transport: str = "", role: str = "", hours: int = 0, never_dmed: bool = False,
         viewer: int | None = None) -> dict:
    """Everyone the bot knows of: people (MeshCore adverts, people who DMed,
    Sideband, heard by another bot) and, apart, repeaters / room servers /
    sensors. Each person: name, call, role, tags, first seen, last heard,
    and how (badges)."""
    t0 = _now() - hours * 3600 if hours else 0
    people: dict = {}
    for uid, kind, name, addr, first, heard in db.state.execute(
            "SELECT id, kind, name, COALESCE(addr, ''), first_seen, last_heard FROM users"
            " WHERE kind IN ('meshcore', 'lxmf')"):
        people[addr or f"u{uid}"] = {
            "uid": uid, "name": name, "kind": kind, "first": first, "heard": heard, "dmed": True,
            "how": {"📻" if kind == "meshcore" else "🌐"}, "advert": None, "hops": None, "bots": []}
    others = []
    for pk, name, typ, uid, advert, hops in db.state.execute(
            "SELECT pubkey, name, type, user_id, last_advert, path_len FROM contacts_seen"):
        if typ in (2, 3, 4):
            others.append({"name": name or pk[:8], "type": TYPES.get(typ, "?"), "advert": advert, "hops": hops,
                           "key": pk[:8]})
            continue
        p = people.get(pk)
        if p is None:
            p = people[pk] = {"uid": uid, "name": name or pk[:8], "kind": "meshcore", "first": advert,
                              "heard": advert, "dmed": False, "how": set(), "advert": None, "hops": None, "bots": []}
        p["how"].add("📻")
        p["advert"], p["hops"] = advert, hops
        if advert and (p["heard"] or 0) < advert:
            p["heard"] = advert
    if _has(db, "fed_heard"):
        by_uid = {p["uid"]: p for p in people.values() if p["uid"]}
        for uid, bot, how, at in db.state.execute(
                "SELECT h.user_id, COALESCE(b.name, b.tag), h.how, h.at FROM fed_heard h"
                " JOIN bots b ON b.id = h.bot_id"):
            p = by_uid.get(uid)
            if p is not None:
                p["how"].add("🔗")
                p["bots"].append((bot, how, at))
    me = None
    try:  # spec 26.7 / 26.11: measured from the viewer; only people who share with them
        import places
        me = places.of_user(db, viewer) if _has(db, "positions") else None
        where = places.last_all(db, me) if _has(db, "positions") else {}
        vrole = webauth.role(db, viewer) if viewer else "guest"
    except Exception:
        where, vrole = {}, "guest"
    out = []
    for key, p in people.items():
        p["place"] = where.get(key)
        if p["place"] and not places.may_find(db, viewer, vrole, p["uid"]):
            p["place"], p["hidden"] = None, True
        p["role"] = webauth.role(db, p["uid"]) if p["uid"] else "unknown"
        p["call"] = _info(db, p["uid"], "call") if p["uid"] else ""
        p["tags"] = sorted(t for (t,) in db.state.execute("SELECT tag FROM user_tags WHERE user_id = ?",
                                                          (p["uid"],))) if p["uid"] else []
        if transport == "meshcore" and "📻" not in p["how"]:
            continue
        if transport == "lxmf" and "🌐" not in p["how"]:
            continue
        if transport == "fed" and "🔗" not in p["how"]:
            continue
        if role and p["role"] != role:
            continue
        if t0 and (p["heard"] or 0) < t0:
            continue
        if never_dmed and p["dmed"]:
            continue
        p["how"] = "".join(sorted(p["how"]))
        out.append(p)
    out.sort(key=lambda p: -(p["heard"] or 0))
    others.sort(key=lambda o: -(o["advert"] or 0))
    return {"people": out, "others": others, "me": me}


def _info(db, uid: int, field: str) -> str:
    r = db.state.execute("SELECT value FROM user_info WHERE user_id = ? AND field = ?", (uid, field)).fetchone()
    return r[0] if r else ""


def _has(db, table: str, con=None) -> bool:
    return bool((con or db.state).execute("SELECT 1 FROM sqlite_master WHERE name = ?", (table,)).fetchone())


# ---------------------------------------------------------------- Traffic

def _days(n: int) -> list[str]:
    today = date.today()
    return [(today - timedelta(days=i)).isoformat() for i in range(n - 1, -1, -1)]


def traffic(db, days: int = 30) -> dict:
    """Numbers for the Traffic and usage page, from stats_daily (counts
    only) and, for relays and hours, the log's events."""
    days = max(1, min(days, 365))
    ds = _days(days)
    d0 = ds[0]
    log = db.logdb
    if not _has(db, "stats_daily", log):
        return {"days": ds, "empty": True}

    def series(kinds, direction, transport):
        q = ("SELECT day, sum(n) FROM stats_daily WHERE day >= ? AND direction = ? AND transport = ?"
             f" AND kind IN ({','.join('?' * len(kinds))}) GROUP BY day")
        got = dict(log.execute(q, (d0, direction, transport, *kinds)).fetchall())
        return [got.get(d, 0) for d in ds]

    def top(kind, direction=None, limit=10):
        q = "SELECT name, sum(n) FROM stats_daily WHERE day >= ? AND kind = ? AND name <> ''"
        args = [d0, kind]
        if direction:
            q += " AND direction = ?"
            args.append(direction)
        return log.execute(q + " GROUP BY name ORDER BY 2 DESC LIMIT ?", (*args, limit)).fetchall()

    msgs = {"MeshCore in": series(IN_KINDS, "in", "meshcore"), "Sideband in": series(IN_KINDS, "in", "lxmf"),
            "MeshCore out": series(OUT_KINDS, "out", "meshcore"), "Sideband out": series(OUT_KINDS, "out", "lxmf")}
    # LXMF <-> MeshCore relays, per day and per person (info.from_t / to_t, 2026-12-10 on)
    t0 = int(datetime.fromisoformat(d0).timestamp())
    rel = {"Sideband → radio": [0] * days, "radio → Sideband": [0] * days, "same side": [0] * days}
    per_person: dict = {}
    idx = {d: i for i, d in enumerate(ds)}
    for ts, info, who in log.execute("SELECT ts, info, peer_name FROM events WHERE kind = 'relay'"
                                     " AND direction = 'out' AND ts >= ?", (t0,)):
        try:
            i = json.loads(info or "{}")
        except ValueError:
            i = {}
        key = ("Sideband → radio" if (i.get("from_t"), i.get("to_t")) == ("lxmf", "meshcore") else
               "radio → Sideband" if (i.get("from_t"), i.get("to_t")) == ("meshcore", "lxmf") else "same side")
        d = datetime.fromtimestamp(ts).date().isoformat()
        if d in idx:
            rel[key][idx[d]] += 1
        per_person[who or "?"] = per_person.get(who or "?", 0) + 1
    hours = [0] * 24
    for (h, n) in log.execute("SELECT CAST(strftime('%H', ts, 'unixepoch', 'localtime') AS INTEGER), count(*)"
                              " FROM events WHERE ts >= ? AND direction = 'in' GROUP BY 1", (t0,)):
        hours[h] = n
    acks = sum(series(("ack",), "in", "meshcore"))
    noacks = sum(series(("noack",), "out", "meshcore"))
    retries = sum(series(("retry",), "out", "meshcore"))
    deliv = top("delivery", "sys")
    return {"days": ds, "empty": False, "msgs": msgs, "totals": {k: sum(v) for k, v in msgs.items()},
            "relays": rel, "relay_people": sorted(per_person.items(), key=lambda x: -x[1])[:10],
            "commands": top("cmd", "in"), "channels": top("chan", "in"), "rooms": top("room", "in"),
            "delivery": deliv, "acks": acks, "noacks": noacks, "retries": retries,
            "ack_rate": round(100 * acks / (acks + noacks)) if acks + noacks else None, "hours": hours,
            "expired": {"MeshCore": series(("expired",), "out", "meshcore"), "Sideband": series(("expired",), "out", "lxmf")},
            "expired_people": top("expired", "out")}


def bars(values: list, width: int = 600, height: int = 110) -> dict:
    """Bar geometry for a simple SVG chart: one series."""
    top = max(values) if values and max(values) > 0 else 1
    n = max(1, len(values))
    w = width / n
    return {"w": width, "h": height, "top": top,
            "bars": [{"x": round(i * w + 1, 1), "w": round(max(1.0, w - 2), 1), "v": v,
                      "y": round(height - (v / top) * (height - 14), 1),
                      "bh": round((v / top) * (height - 14), 1)} for i, v in enumerate(values)]}


def stacked(series: dict, width: int = 600, height: int = 130) -> dict:
    """Bar geometry, several series stacked per day (in the order given)."""
    names = list(series)
    n = len(next(iter(series.values()), []))
    totals = [sum(series[k][i] for k in names) for i in range(n)]
    top = max(totals) if totals and max(totals) > 0 else 1
    w = width / max(1, n)
    cols = []
    for i in range(n):
        y = height
        segs = []
        for j, k in enumerate(names):
            v = series[k][i]
            h = (v / top) * (height - 14)
            y -= h
            if v:
                segs.append({"y": round(y, 1), "h": round(h, 1), "c": j, "v": v, "name": k})
        cols.append({"x": round(i * w + 1, 1), "w": round(max(1.0, w - 2), 1), "segs": segs, "total": totals[i]})
    return {"w": width, "h": height, "top": top, "cols": cols, "names": names}


# ---------------------------------------------------------------- Channels and rooms

def channels_rooms(db, days: int = 30) -> dict:
    d0 = _days(days)[0]
    log = db.logdb
    chan_n = dict(log.execute("SELECT name, sum(n) FROM stats_daily WHERE kind = 'chan' AND day >= ?"
                              " GROUP BY name", (d0,)).fetchall()) if _has(db, "stats_daily", log) else {}
    room_n = dict(log.execute("SELECT name, sum(n) FROM stats_daily WHERE kind = 'room' AND direction = 'in'"
                              " AND day >= ? GROUP BY name", (d0,)).fetchall()) if _has(db, "stats_daily", log) else {}
    chans = []
    for cid, name, kind, slot, active, heard in db.state.execute(
            "SELECT id, name, kind, slot, active, last_heard FROM channels ORDER BY active DESC, slot, name"):
        members = db.state.execute("SELECT via, count(*) FROM channel_members WHERE channel_id = ? GROUP BY via",
                                   (cid,)).fetchall()
        chans.append({"name": name, "kind": kind, "slot": slot, "active": active, "heard": heard,
                      "members": dict(members), "logged": _cfg(db, f"channel:{name}", "logged", "yes"),
                      "description": _cfg(db, f"channel:{name}", "description", ""),
                      "posts": chan_n.get(name, 0), "recorded": is_recorded(db, "channel", name),
                      "n_recorded": recorded_count(db, "channel", name),
                      "web_post": str(db.chan(name, "web_post", "no")).strip().lower() in YES})
    rooms = []
    for rid, name, home, pw, inv, ro, closed in db.state.execute(
            "SELECT r.id, r.name, (SELECT COALESCE(name, tag) FROM bots WHERE id = r.home_bot_id), r.pw_hash IS NOT NULL,"
            " r.invite_only, r.read_only, r.closed_at FROM rooms r ORDER BY r.closed_at IS NOT NULL, r.name"):
        n_mem = db.state.execute("SELECT count(*) FROM room_members WHERE room_id = ? AND left_at IS NULL",
                                 (rid,)).fetchone()[0]
        posts = db.state.execute("SELECT count(*), max(ts) FROM room_posts WHERE room_id = ?", (rid,)).fetchone()
        rooms.append({"name": name, "home": home, "password": bool(pw), "invite_only": inv, "read_only": ro,
                      "closed": closed, "members": n_mem, "posts": posts[0], "last_post": posts[1],
                      "recorded": is_recorded(db, "room", name), "n_recorded": recorded_count(db, "room", name),
                      "logged": _cfg(db, f"room:{name}", "logged", "yes"),
                      "federate": _cfg(db, f"room:{name}", "federate", "no"),
                      "summary": _cfg(db, f"room:{name}", "summary", "held"),
                      "description": _cfg(db, f"room:{name}", "description", ""),
                      "in_30d": room_n.get(name, 0)})
    return {"channels": chans, "rooms": rooms, "days": days}


YES = ("yes", "on", "1", "true")


def is_recorded(db, what: str, name: str) -> bool:
    """Is this channel / room logged (recorded) right now? Unlogged ones keep
    text in RAM only (channels) or only for catch-up (rooms): never shown."""
    if what == "channel":
        return db.chan_logged(name)
    if what == "room":
        return _cfg(db, f"room:{name}", "logged", _cfg(db, "room:*", "logged", "yes")).strip().lower() in YES
    return False


def set_recorded(db, what: str, name: str, on: bool, by: str) -> str:
    """Start or stop recording a channel or room on this bot (from now on;
    what was recorded stays, what wasn't is never recovered)."""
    if what == "channel":
        known = db.state.execute("SELECT name FROM channels WHERE name = ? COLLATE NOCASE", (name,)).fetchone()
    elif what == "room":
        known = db.state.execute("SELECT name FROM rooms WHERE name = ? COLLATE NOCASE AND closed_at IS NULL",
                                 (name,)).fetchone()
    else:
        known = None
    if not known:
        return f"No {what} {name}."
    name = known[0]
    if is_recorded(db, what, name) == on:
        return f"{name} is already {'recorded' if on else 'not recorded'}."
    db.set(f"{what}:{name}", "logged", "yes" if on else "no", by)
    return (f"{name} is recorded from now on." if on else
            f"{name} isn't recorded from now on (what was recorded before stays in the log).")


def history(db, what: str, name: str, q: str = "", before: int | None = None, days: int = 0,
            limit: int = 100) -> list[dict]:
    """What the log recorded in a channel or room, newest first: only for one
    that is recorded now, and only events whose text was written down."""
    if not is_recorded(db, what, name):
        return []
    if what == "channel":
        sql = ("SELECT id, ts, direction, peer_name, text, snr, path_len FROM events WHERE kind = 'chan'"
               " AND channel = ? COLLATE NOCASE AND text IS NOT NULL AND text <> ''")
    else:
        sql = ("SELECT id, ts, direction, peer_name, text, snr, path_len FROM events WHERE kind = 'room'"
               " AND direction = 'in' AND room = ? COLLATE NOCASE AND text IS NOT NULL AND text <> ''")
    args: list = [name]
    if q:
        sql += " AND (text LIKE ? OR peer_name LIKE ?)"
        args += [f"%{q}%", f"%{q}%"]
    if days:
        sql += " AND ts >= ?"
        args.append(_now() - days * 86400)
    if before:
        sql += " AND id < ?"
        args.append(before)
    rows = db.logdb.execute(sql + " ORDER BY id DESC LIMIT ?", (*args, limit)).fetchall()
    return [{"id": i, "ts": ts, "dir": d, "who": who or "?", "text": t, "snr": snr, "hops": hops}
            for i, ts, d, who, t, snr, hops in rows]


def recorded_count(db, what: str, name: str) -> int:
    if not is_recorded(db, what, name):
        return 0
    if what == "channel":
        q = "SELECT count(*) FROM events WHERE kind = 'chan' AND channel = ? COLLATE NOCASE AND text IS NOT NULL AND text <> ''"
    else:
        q = ("SELECT count(*) FROM events WHERE kind = 'room' AND direction = 'in' AND room = ? COLLATE NOCASE"
             " AND text IS NOT NULL AND text <> ''")
    return db.logdb.execute(q, (name,)).fetchone()[0]


def _cfg(db, topic: str, field: str, default: str) -> str:
    r = db.state.execute("SELECT value FROM config WHERE topic = ? AND field = ?", (topic, field)).fetchone()
    return r[0] if r else default


# ---------------------------------------------------------------- System

LINE = re.compile(r"^\s+(ok|PROBLEM|WARN|info)\s+(.*)$")
_sys = {"at": 0.0, "out": None}


def parse_check(text: str) -> dict:
    """check_live.sh output -> sections of tiles (state, text, fix)."""
    head, sections, cur = "", [], None
    total = ""
    for line in text.splitlines():
        if line.startswith("== "):
            title = line[3:].strip()
            if not sections and not cur and ("  " in title):
                head = title
                continue
            cur = {"title": title, "tiles": []}
            sections.append(cur)
            continue
        m = LINE.match(line)
        if m and cur is not None:
            what, _, fix = m.group(2).partition("  -> ")
            cur["tiles"].append({"state": m.group(1).lower(), "text": what.strip(), "fix": fix.strip()})
        elif "problem(s)" in line:
            total = line.strip()
    return {"head": head, "sections": sections, "total": total}


def system(max_age_s: int = 60) -> dict:
    """Run check_live.sh (read-only, a few seconds) at most once a minute."""
    if _sys["out"] is not None and time.monotonic() - _sys["at"] < max_age_s:
        return _sys["out"]
    script = ROOT / "check_live.sh"
    if os.name == "nt" or not script.exists():
        out = {"head": "", "sections": [], "total": "", "error": "check_live.sh runs on the Pi only."}
    else:
        try:
            r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=40, cwd=str(ROOT))
            out = parse_check(r.stdout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            out = {"head": "", "sections": [], "total": "", "error": f"check_live.sh didn't finish: {exc}"}
    out["at"] = _now()
    _sys.update(at=time.monotonic(), out=out)
    return out


def queue(db) -> dict:
    """The delivery queue and parked people, for System."""
    states = dict(db.state.execute("SELECT state, count(*) FROM deliveries WHERE state IN"
                                   " ('queued', 'inflight', 'parked', 'held') GROUP BY state").fetchall())
    parked = db.state.execute("SELECT u.name, count(d.id) FROM users u LEFT JOIN deliveries d ON d.recipient_id = u.id"
                              " AND d.state IN ('queued', 'parked') WHERE u.parked = 1 GROUP BY u.id"
                              " ORDER BY u.name").fetchall()
    peers = db.state.execute("SELECT tag, COALESCE(name, ''), trust, last_seen, version, COALESCE(fed_group, ''),"
                             " COALESCE(group_state, '') FROM bots WHERE is_self = 0 ORDER BY tag").fetchall()
    group = (db.get("federation", "group") or "").strip()
    gid = (db.get("federation", "group_id") or "").strip()
    audits: dict[str, list] = {}
    for tag, area, at, state, fixed, detail in db.state.execute(
            "SELECT b.tag, a.area, a.at, a.state, a.fixed, COALESCE(a.detail, '') FROM sync_audits a"
            " JOIN bots b ON b.id = a.bot_id ORDER BY b.tag, a.area"):
        audits.setdefault(tag, []).append({"area": area or "all", "at": at, "state": state, "fixed": fixed,
                                           "detail": detail})
    return {"states": states, "parked": parked, "peers": peers, "group": group, "group_id": gid[:8],
            "has_peers": any(p[2] == "peer" for p in peers), "audits": audits}


# ---------------------------------------------------------------- Settings

def settings(db) -> list[tuple[str, list[dict]]]:
    """The config table by topic (per-person command lists apart)."""
    groups: dict = {}
    for topic, field, value, note, at, by in db.state.execute(
            "SELECT topic, field, value, note, updated_at, updated_by FROM config"
            " ORDER BY topic COLLATE NOCASE, field COLLATE NOCASE"):
        groups.setdefault(topic, []).append({
            "topic": topic, "field": field, "value": value, "note": note or "", "at": at, "by": by or "",
            "locked": READ_ONLY.get((topic.lower(), field.lower())),
            "group": groupsettings.is_group(topic, field)})
    plain = [(t, rows) for t, rows in groups.items() if ":" not in t]
    special = [(t, rows) for t, rows in groups.items() if ":" in t]
    return plain + special


def save_setting(db, topic: str, field: str, value: str, by: str) -> str | None:
    row = db.state.execute("SELECT value FROM config WHERE topic = ? AND field = ?", (topic, field)).fetchone()
    if row is None:
        return "No such setting (new ones are added with set_config.py)."
    if READ_ONLY.get((topic.lower(), field.lower())):
        return f"[{topic}] {field} isn't changed here: {READ_ONLY[(topic.lower(), field.lower())]}."
    value = value.strip()
    if len(value) > 500:
        return "Too long (500 characters at most)."
    if value == row[0]:
        return None
    db.set(topic, field, value, by)
    return None


# ---------------------------------------------------------------- Audit

def audit(db, kind: str = "", before: int | None = None, limit: int = 100) -> list[dict]:
    """Who changed what: settings, roles, tags, fields, web sign-ins and
    failures, STATREP calls, membership, profiles. Newest first."""
    kinds = (kind,) if kind in AUDIT_KINDS else AUDIT_KINDS
    q = (f"SELECT id, ts, kind, direction, peer_name, text, info, transport FROM events WHERE kind IN"
         f" ({','.join('?' * len(kinds))}) AND direction = 'sys'")
    args: list = list(kinds)
    if before:
        q += " AND id < ?"
        args.append(before)
    rows = []
    for i, ts, k, d, who, text, info, tr in db.logdb.execute(q + " ORDER BY id DESC LIMIT ?", (*args, limit)):
        try:
            by = (json.loads(info) or {}).get("by", "") if info else ""
        except (ValueError, AttributeError):
            by = ""
        rows.append({"id": i, "ts": ts, "kind": k, "who": who or "", "text": text or "", "by": by, "via": tr or ""})
    return rows
