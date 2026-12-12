"""STATREP: status reports from home (spec §22.5a-22.6, build step W2).

One report = one row of `statreps`: `overall` (G/Y/R) and `status_text`
are required, every other field optional (NULL = not answered). The
questions (wording, order, answers) are rows of `statrep_fields`.

    st g|y|r [a few words]    the required two in one DM ("ok" = st g)
    st                        my current status
    statrep                   step by step: the required two, then the
                              optional ones until "stop" (- skips, back)
    statrep same              repeat my last report, new time
    statrep 1y 3g 4y          answer by number (a new report)
    statrep me | NAME [n]     current status (details for owners and the
                              'statrep' tag); n = the last n reports
    statreps [all]            reds and yellows (all: greens too), counts
    statreps missing          who hasn't reported (owners, 'statrep' tag)
  owner:
    tag NAME TAG / untag NAME TAG / tags    groups ('statrep' sees details)

    statrep call [off]        owner: open a STATREP call for [statrep]
                              remind_h (24) hours: anyone (owners too) who
                              DMs the bot in that time without having
                              reported since the call gets one reminder;
                              after it, nobody is reminded

Alerts (spec 27): every yellow or red report filed on this bot (by radio,
Sideband or the web) is posted once to the room `statreps`, by this bot
only (not by the bots it syncs to); greens aren't. Over MeshCore the
colour is a ball (radio_text), over LXMF the letter. The room is made if
missing (ensure_alert_room); if it's closed, the owners are told.

Anyone may send and see the short form ([statrep] guests). Reports older
than [statrep] current_days (7) drop out of the summary.

Functions return reply text (str or list of parts) and need only
`db.state`, `db.get`, `db.get_int`, so the read-only Pi tool
(show_statreps.py) can use the views.
"""
from __future__ import annotations

import json
import re
import time

GYR = ("G", "Y", "R")
# The coloured balls MeshCore shows at the start of a statreps line (owner,
# 2026-12-12); Sideband has no coloured emoji, so LXMF keeps the letters.
BALL = {"G": "\U0001F7E2", "Y": "\U0001F7E1", "R": "\U0001F534"}
WORDS = {"g": "G", "green": "G", "y": "Y", "yellow": "Y", "r": "R", "red": "R"}
DEFAULT_TEXT = {"G": "OK", "Y": "some problems", "R": "need help"}
TAG_RE = re.compile(r"^[a-z0-9_-]{1,30}$")  # 30: share_location_searchteam (spec 26.11)
STOP = ("stop", "done", "end", "quit")
ALERT_ROOM = "statreps"                       # spec 27: yellow and red reports go here
ALERT_MARK = ("alerts", "statrep_last_id")    # per bot (not a group setting): the last report looked at
ALERT_RE = re.compile(r"^(\[" + ALERT_ROOM + r"\] [^:\n]{1,40}: STATREP )([RYG]) ")
DETAIL_TAG = "statrep"


def _now() -> int:
    return int(time.time())


def age(ts: int | None) -> str:
    if not ts:
        return "never"
    s = max(0, _now() - int(ts))
    if s < 3600:
        return f"{max(1, s // 60)}m"
    if s < 172800:
        return f"{s // 3600}h"
    return f"{s // 86400}d"


# ---------- definitions ----------

def questions(db, mesh_only: bool = True) -> list[dict]:
    cur = db.state.execute(
        "SELECT field, label, ask, type, choices, max_len, required FROM statrep_fields"
        " WHERE active = 1" + (" AND mesh = 1" if mesh_only else "") + " ORDER BY sort, field")
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def report_columns(db) -> list[str]:
    return [r[1] for r in db.state.execute("PRAGMA table_info(statreps)")]


def _choices(q: dict) -> str:
    if q["type"] == "gyr":
        return " ".join(c.strip() for c in q["choices"].split("|") if c.strip())
    if q["type"] == "choice":
        return "/".join(c.strip() for c in q["choices"].split(",") if c.strip())
    return ""


def ask_text(qs: list[dict], i: int, first: bool = False) -> str:
    q = qs[i]
    n_req = sum(1 for x in qs if x["required"])
    head = f"STATREP {i + 1}/{n_req} (required). " if q["required"] else f"{i + 1}/{len(qs)}. "
    tail = " (stop cancels)" if first else ""
    return (head + q["ask"] + (" " + _choices(q) if _choices(q) else "") + tail)[:150]


def parse_answer(q: dict, text: str) -> tuple[str | None, str | None]:
    """(value, error) for one answer; value None + error None = skipped."""
    t = " ".join(text.split())
    if t == "-":
        if q["required"]:
            return None, "That one is needed: " + (_choices(q) or "a few words")
        return None, None
    if q["type"] == "gyr":
        v = WORDS.get(t.lower().rstrip(".!"))
        return (v, None) if v else (None, "Answer G, Y or R (- to skip)")
    if q["type"] == "choice":
        opts = [c.strip() for c in q["choices"].split(",") if c.strip()]
        hit = [o for o in opts if o.lower() == t.lower()] or [o for o in opts if o.lower().startswith(t.lower())]
        return (hit[0], None) if len(hit) == 1 else (None, "Answer one of " + "/".join(opts))
    if q["type"] == "number":
        return (t, None) if re.fullmatch(r"\d+", t) else (None, "Answer with a number (- to skip)")
    if not t:
        return None, "A few words, please"
    if len(t.encode("utf-8")) > q["max_len"]:
        return None, f"Too long: {q['max_len']} bytes at most"
    return t, None


# ---------- saving ----------

def _where(db, uid: int) -> dict:
    rows = dict(db.state.execute(
        "SELECT field, value FROM user_info WHERE user_id = ? AND field IN ('loc', 'grid', 'latlon')",
        (uid,)).fetchall())
    return {k: rows.get(k) for k in ("loc", "grid", "latlon")}


def save(db, uid: int, values: dict, via: str, entered_by: str | None = None) -> int:
    """A new report (overall + status_text required); returns its id."""
    cols = set(report_columns(db))
    vals = {k: v for k, v in values.items() if k in cols and v is not None}
    vals.update(_where(db, uid))
    vals.update(user_id=uid, via=via, entered_by=entered_by, created_at=_now())
    keys = list(vals)
    rid = db.state.execute(f"INSERT INTO statreps ({', '.join(keys)}) VALUES ({', '.join('?' * len(keys))})",
                           [vals[k] for k in keys]).lastrowid
    _event(db, uid, f"STATREP #{rid}: {vals['overall']} {vals['status_text']}", via)
    return rid


def _event(db, uid: int, text: str, via: str) -> None:
    ev = getattr(db, "event", None)
    if ev is None:
        return
    row = db.state.execute("SELECT name, COALESCE(addr, '') FROM users WHERE id = ?", (uid,)).fetchone()
    try:
        ev("statrep", "in", peer_name=row[0] if row else None, peer_key=(row[1] if row else "")[:12],
           text=text, transport={"lxmf": "lxmf", "web": "web", "owner": "web"}.get(via, "meshcore"))
    except Exception:
        pass


# ---------- the web form (W5) ----------

ICONS = {"overall": "", "people": "👪", "power": "⚡", "water": "💧", "food": "🍞", "shelter": "🏠",
         "phone": "📱", "internet": "🌐", "roads": "🛣️", "fuel": "⛽", "medical": "🩺",
         "needs": "📦", "can_help": "🤝", "note": "📝"}


def web_questions(db) -> list[dict]:
    """The questions the web form shows, in order, each with its options."""
    cur = db.state.execute(
        "SELECT field, label, ask, type, choices, max_len, required FROM statrep_fields"
        " WHERE active = 1 AND web = 1 ORDER BY sort, field")
    cols = [c[0] for c in cur.description]
    out = []
    for r in cur.fetchall():
        q = dict(zip(cols, r))
        if q["type"] == "gyr":
            opts = dict(p.split("=", 1) for p in q["choices"].split("|") if "=" in p)
            q["options"] = [(c, opts.get(c, c).strip()) for c in GYR]
        elif q["type"] == "choice":
            q["options"] = [(c.strip(), c.strip()) for c in q["choices"].split(",") if c.strip()]
        else:
            q["options"] = []
        q["icon"] = ICONS.get(q["field"], "")
        out.append(q)
    return out


def from_form(db, form: dict) -> tuple[dict, dict]:
    """Check a web form: (values to save, {field: error}). Empty = not answered."""
    vals, errors = {}, {}
    for q in web_questions(db):
        t = " ".join(str(form.get(q["field"]) or "").split())
        if not t:
            if q["required"]:
                errors[q["field"]] = ("Pick one." if q["type"] == "gyr" else "A few words, please.")
            continue
        if q["type"] in ("gyr", "choice"):
            hit = [c for c, _ in q["options"] if c.lower() == t.lower()]
            if not hit:
                errors[q["field"]] = "Pick one of the choices."
                continue
            vals[q["field"]] = hit[0]
        elif q["type"] == "number":
            if not re.fullmatch(r"\d+", t):
                errors[q["field"]] = "A whole number."
                continue
            vals[q["field"]] = t
        else:
            if len(t.encode("utf-8")) > q["max_len"]:
                errors[q["field"]] = f"Too long: {q['max_len']} characters at most."
                continue
            vals[q["field"]] = t
    return vals, errors


def save_web(db, uid: int, form: dict, via: str = "web", entered_by: str | None = None) -> tuple[int | None, dict]:
    """A STATREP from the web form: (report id, {}) or (None, errors)."""
    vals, errors = from_form(db, form)
    if errors:
        return None, errors
    end_session(db, uid)  # a mesh conversation in progress is replaced by this report
    return save(db, uid, vals, via, entered_by), {}


def last_values(db, uid: int) -> dict:
    """The newest report's answers (to start the form from), or {}."""
    cols = [q["field"] for q in web_questions(db)]
    cur = db.state.execute(f"SELECT {', '.join(cols)} FROM statreps WHERE user_id = ?"
                           " ORDER BY created_at DESC, id DESC LIMIT 1", (uid,))
    row = cur.fetchone()
    return {k: v for k, v in zip(cols, row) if v is not None} if row else {}


def history(db, uid: int, limit: int = 20, before: int | None = None) -> list[dict]:
    """A person's reports, newest first, every field, for their history page."""
    cur = db.state.execute(
        "SELECT * FROM statreps WHERE user_id = ?" + (" AND id < ?" if before else "")
        + " ORDER BY created_at DESC, id DESC LIMIT ?", (uid, before, limit) if before else (uid, limit))
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


# ---------- owner pages on the web (W6) ----------

def _profile(db, uid: int, fields=("call", "loc", "county")) -> dict:
    return dict(db.state.execute(
        f"SELECT field, value FROM user_info WHERE user_id = ? AND field IN ({','.join('?' * len(fields))})",
        (uid, *fields)).fetchall())


def board(db) -> dict:
    """The short form for everyone: counts and each person's ball, words, age."""
    cur = current(db)
    have = {d["user_id"] for d in cur}
    n = {c: sum(1 for d in cur if d["overall"] == c) for c in GYR}
    return {"rows": cur, "n": n, "none": sum(1 for u in expected(db) if u not in have),
            "days": db.get_int("statrep", "current_days", 7), "call": call_open(db)}


def matrix(db, area: str = "", tag: str = "", bad_only: bool = False, since_call: bool = False) -> list[dict]:
    """The full matrix: each current report with every category, filtered.
    Each row also gets the person's area (report loc, profile county) and tags."""
    at = call_open(db) if since_call else None
    out = []
    for d in current(db):
        if bad_only and d["overall"] == "G":
            continue
        if at and d["at"] < at:
            continue
        prof = _profile(db, d["user_id"])
        loc = db.state.execute("SELECT loc FROM statreps WHERE id = ?", (d["id"],)).fetchone()[0]
        d = dict(d, loc=loc or prof.get("loc") or "", county=prof.get("county") or "",
                 tags=sorted(tags_of(db, d["user_id"])), web=is_web(db, d["user_id"]))
        if area and area.lower() not in f"{d['loc']} {d['county']}".lower():
            continue
        if tag and tag.lower() not in d["tags"]:
            continue
        out.append(d)
    return out


def areas(db) -> list[str]:
    """Towns and counties people report from, for the matrix filter."""
    rows = db.state.execute("SELECT DISTINCT value FROM user_info WHERE field IN ('loc', 'county')"
                            " AND value <> '' ORDER BY value COLLATE NOCASE").fetchall()
    return [r[0] for r in rows]


def reports_in(db) -> dict:
    """Who has and hasn't reported: since the call (or the last 24 h), 1-7
    days ago, longer, never; and who's marked not expected."""
    at = call_open(db)
    t0 = at or _now() - 86400
    week = _now() - 7 * 86400
    groups: dict[str, list] = {"done": [], "week": [], "old": [], "never": []}
    for uid in expected(db):
        last = db.state.execute("SELECT id, created_at, overall, status_text, via FROM statreps WHERE user_id = ?"
                                " ORDER BY created_at DESC, id DESC LIMIT 1", (uid,)).fetchone()
        u = db.state.execute("SELECT name, kind, last_heard FROM users WHERE id = ?", (uid,)).fetchone()
        prof = _profile(db, uid)
        row = {"user_id": uid, "label": _label(db, uid), "kind": u[1], "last_heard": u[2],
               "area": prof.get("loc") or prof.get("county") or "", "last": last}
        key = ("never" if not last else "done" if last[1] >= t0 else "week" if last[1] >= week else "old")
        groups[key].append(row)
    off = [(u, _label(db, u)) for (u,) in db.state.execute(
        "SELECT user_id FROM statrep_expect WHERE expected = 0")]
    total = sum(len(v) for v in groups.values())
    return {"call": at, "t0": t0, "groups": groups, "total": total, "done": len(groups["done"]),
            "not_expected": off, "remind_h": db.get_int("statrep", "remind_h", 24)}


def set_expected(db, uid: int, on: bool) -> None:
    db.state.execute("INSERT INTO statrep_expect (user_id, expected) VALUES (?, ?)"
                     " ON CONFLICT(user_id) DO UPDATE SET expected = excluded.expected", (uid, 1 if on else 0))


def review(db, uid: int | None = None, colour: str = "", field: str = "", days: int = 7,
           limit: int = 50) -> list[dict]:
    """Every report as a card: newest first, filtered by person, overall
    colour, a category that isn't green, and age."""
    where, args = ["created_at >= ?"], [_now() - max(1, days) * 86400]
    if uid:
        where.append("user_id = ?")
        args.append(uid)
    if colour.upper() in GYR:
        where.append("overall = ?")
        args.append(colour.upper())
    if field and field in {q["field"] for q in questions(db, False) if q["type"] == "gyr"}:
        where.append(f"{field} IN ('Y', 'R')")
    cur = db.state.execute(f"SELECT * FROM statreps WHERE {' AND '.join(where)}"
                           " ORDER BY created_at DESC, id DESC LIMIT ?", (*args, limit))
    cols = [c[0] for c in cur.description]
    rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    for r in rows:
        r["label"] = _label(db, r["user_id"])
    return rows


def csv_rows(db, rows: list[dict]) -> list[list]:
    """The matrix as spreadsheet rows (header first)."""
    qs = questions(db, False)
    head = ["name", "overall", "status", "when", "area", "county"] + [q["label"] for q in qs if not q["required"]]
    out = [head]
    for d in rows:
        vals = {**{f: v for f, (v, _) in d["cats"].items()}, **{f: v for f, (v, _) in d["extra"].items()}}
        out.append([d["label"], d["overall"], d["text"], time.strftime("%Y-%m-%d %H:%M", time.localtime(d["at"])),
                    d["loc"], d["county"]] + [vals.get(q["field"], "") for q in qs if not q["required"]])
    return out


# ---------- STATREPs from the web without signing in (spec 22.9b) ----------

WEB_PREFIX = "web:"   # users.remote_id of a person who only typed a name on the web form


def is_web(db, uid: int) -> bool:
    r = db.state.execute("SELECT remote_id FROM users WHERE id = ?", (uid,)).fetchone()
    return bool(r and r[0] and r[0].startswith(WEB_PREFIX))


def known_person(db, name: str) -> tuple[int, str] | None:
    """Someone the bot already knows by this name, alias, callsign or web
    username (they should sign in, or use the mesh)."""
    n = " ".join(name.split())
    if not n:
        return None
    row = db.state.execute(
        "SELECT u.id, u.name FROM users u WHERE u.kind IN ('meshcore', 'lxmf') AND (u.name = ?1 COLLATE NOCASE"
        " OR u.alias = ?1 COLLATE NOCASE"
        " OR EXISTS (SELECT 1 FROM user_info i WHERE i.user_id = u.id AND i.field = 'call' AND i.value = ?1 COLLATE NOCASE)"
        " OR EXISTS (SELECT 1 FROM web_accounts a WHERE a.user_id = u.id AND a.username = ?1 COLLATE NOCASE))"
        " ORDER BY u.last_heard DESC LIMIT 1", (n,)).fetchone()
    return (row[0], row[1]) if row else None


def web_person(db, name: str) -> int:
    """The web-only person row for this typed name (made the first time)."""
    n = " ".join(name.split())
    row = db.state.execute("SELECT id FROM users WHERE kind = 'remote' AND remote_id LIKE 'web:%'"
                           " AND name = ? COLLATE NOCASE", (n,)).fetchone()
    if row:
        return row[0]
    nxt = db.state.execute("SELECT COUNT(*) FROM users WHERE remote_id LIKE 'web:%'").fetchone()[0] + 1
    while db.state.execute("SELECT 1 FROM users WHERE remote_id = ?", (f"{WEB_PREFIX}{nxt}",)).fetchone():
        nxt += 1
    return db.state.execute("INSERT INTO users (kind, remote_id, name, role, last_heard) VALUES"
                            " ('remote', ?, ?, 'guest', unixepoch())", (f"{WEB_PREFIX}{nxt}", n)).lastrowid


def save_anonymous(db, name: str, form: dict) -> tuple[int | None, dict, tuple | None]:
    """A STATREP from someone not signed in: (report id, errors, known person).
    A name the bot already knows isn't saved: they're asked to sign in."""
    n = " ".join((name or "").split())
    errors = {}
    if not 2 <= len(n) <= 40:
        errors["who"] = "Your name or callsign, please (2-40 characters)."
    vals, errs = from_form(db, form)
    errors.update(errs)
    if errors:
        return None, errors, None
    known = known_person(db, n)
    if known:
        return None, {}, known
    uid = web_person(db, n)
    rid = save(db, uid, vals, "web")
    return rid, {}, None


def unverified(db) -> list[tuple[int, str, int]]:
    """Web-only people with reports: (id, name, how many)."""
    return db.state.execute(
        "SELECT u.id, u.name, (SELECT count(*) FROM statreps s WHERE s.user_id = u.id) FROM users u"
        " WHERE u.kind = 'remote' AND u.remote_id LIKE 'web:%' ORDER BY u.name COLLATE NOCASE").fetchall()


def link(db, web_uid: int, to_uid: int, by: str) -> str:
    """An owner says who a web-only person really is: their reports move to
    that person and the web-only row goes."""
    if not is_web(db, web_uid):
        return "That isn't a web-only name."
    to = db.state.execute("SELECT name, kind FROM users WHERE id = ?", (to_uid,)).fetchone()
    if not to or to[1] not in ("meshcore", "lxmf"):
        return "Pick someone the bot knows."
    name = db.state.execute("SELECT name FROM users WHERE id = ?", (web_uid,)).fetchone()[0]
    n = db.state.execute("UPDATE statreps SET user_id = ?, entered_by = COALESCE(entered_by, ?) WHERE user_id = ?",
                         (to_uid, f"web, as {name}", web_uid)).rowcount
    db.state.execute("DELETE FROM users WHERE id = ?", (web_uid,))
    ev = getattr(db, "event", None)
    if ev:
        ev("statrep", "sys", peer_name=to[0], text=f"linked {n} web report(s) typed as '{name}' to {to[0]}",
           transport="web", info={"by": by})
    return f"{n} report(s) from '{name}' are now {to[0]}'s."


def delete_web(db, web_uid: int | None = None, rid: int | None = None, by: str = "?") -> str:
    """Owners clean up spam: delete one web, not-verified report, or a web
    name with all its reports. Only web-only names; logged."""
    if rid is not None:
        row = db.state.execute("SELECT user_id FROM statreps WHERE id = ?", (rid,)).fetchone()
        if not row or not is_web(db, row[0]):
            return "Only web, not-verified reports can be deleted."
        web_uid = row[0]
        db.state.execute("DELETE FROM statreps WHERE id = ?", (rid,))
        what = f"report #{rid}"
        if not db.state.execute("SELECT 1 FROM statreps WHERE user_id = ?", (web_uid,)).fetchone():
            db.state.execute("DELETE FROM users WHERE id = ?", (web_uid,))
    else:
        if web_uid is None or not is_web(db, web_uid):
            return "Only web, not-verified names can be deleted."
        n = db.state.execute("DELETE FROM statreps WHERE user_id = ?", (web_uid,)).rowcount
        what = f"{n} report(s)"
        db.state.execute("DELETE FROM users WHERE id = ?", (web_uid,))
    ev = getattr(db, "event", None)
    if ev:
        ev("statrep", "sys", text=f"deleted web {what}", transport="web", info={"by": by})
    return f"Deleted {what}."


def _update(db, rid: int, field: str, value) -> None:
    if field in report_columns(db):
        db.state.execute(f"UPDATE statreps SET {field} = ? WHERE id = ?", (value, rid))


def quick(db, uid: int, words: list[str], via: str) -> str:
    """st g|y|r [text]  (and ok = st g)."""
    if not words:
        return current_line(db, uid, mine=True)
    colour = WORDS.get(words[0].lower())
    if colour is None:
        return "st g|y|r a few words, e.g. st y power out, on generator. statrep asks more."
    text = " ".join(words[1:]).strip() or DEFAULT_TEXT[colour]
    q = next((q for q in questions(db, False) if q["field"] == "status_text"), {"max_len": 60})
    if len(text.encode("utf-8")) > q["max_len"]:
        return f"Too long: the few words are {q['max_len']} bytes at most. Not saved."
    end_session(db, uid)
    rid = save(db, uid, {"overall": colour, "status_text": text}, via)
    return f"Saved STATREP #{rid}: {colour} \"{text}\". statrep for more detail."


# ---------- the mesh conversation ----------

def session(db, uid: int | None) -> dict | None:
    """The person's conversation in progress (None if none or timed out)."""
    if not uid or db.state is None:
        return None
    try:
        row = db.state.execute("SELECT statrep_id, step, draft, via, last_at FROM statrep_sessions"
                               " WHERE user_id = ?", (uid,)).fetchone()
    except Exception:
        return None  # before v10
    if not row:
        return None
    if _now() - row[4] > db.get_int("statrep", "timeout_min", 30) * 60:
        end_session(db, uid)
        return None
    return {"statrep_id": row[0], "step": row[1], "draft": json.loads(row[2] or "{}"), "via": row[3]}


def end_session(db, uid: int) -> None:
    db.state.execute("DELETE FROM statrep_sessions WHERE user_id = ?", (uid,))


def start(db, uid: int, via: str) -> str:
    qs = questions(db)
    db.state.execute("INSERT INTO statrep_sessions (user_id, step, draft, via) VALUES (?, 0, '{}', ?)"
                     " ON CONFLICT(user_id) DO UPDATE SET statrep_id = NULL, step = 0, draft = '{}',"
                     " via = excluded.via, started_at = unixepoch(), last_at = unixepoch()", (uid, via))
    return ask_text(qs, 0, first=True)


def answer(db, uid: int, text: str) -> str | list[str]:
    """One answer in a conversation (the caller checked session())."""
    s = session(db, uid)
    if s is None:
        return "No STATREP going on. st g|y|r a few words, or statrep."
    qs = questions(db)
    n_req = sum(1 for q in qs if q["required"])
    step, draft, rid = s["step"], s["draft"], s["statrep_id"]
    word = text.strip().lower()
    if word in STOP:
        end_session(db, uid)
        if rid is None:
            return "STATREP cancelled (nothing saved)."
        n = _answered(db, rid, qs)
        return f"Done: STATREP #{rid} with {n} of {len(qs)} answered. st to see it."
    if word == "back":
        step = max(0, step - 1)
        _store(db, uid, rid, step, draft)
        return ask_text(qs, step)
    q = qs[min(step, len(qs) - 1)]
    value, err = parse_answer(q, text)
    if err:
        return err + ". " + ask_text(qs, step)
    out: list[str] = []
    if rid is None:
        if value is not None:
            draft[q["field"]] = value
        if all(draft.get(x["field"]) for x in qs if x["required"]) and step + 1 >= n_req:
            rid = save(db, uid, draft, s["via"])
            draft = {}
            out.append(f"Saved STATREP #{rid}: {_get(db, rid, 'overall')} \"{_get(db, rid, 'status_text')}\"."
                       " More detail next; stop to finish, - to skip.")
    else:
        _update(db, rid, q["field"], value)
    step += 1
    if step >= len(qs):
        end_session(db, uid)
        out.append(f"Done: STATREP #{rid}, all {len(qs)} questions. Thanks. st to see it.")
    else:
        _store(db, uid, rid, step, draft)
        nxt = ask_text(qs, step)
        if out and len((out[-1] + " " + nxt).encode("utf-8")) <= 150:
            out[-1] += " " + nxt
        else:
            out.append(nxt)
    return out if len(out) > 1 else out[0]


def _store(db, uid, rid, step, draft) -> None:
    db.state.execute("UPDATE statrep_sessions SET statrep_id = ?, step = ?, draft = ?, last_at = unixepoch()"
                     " WHERE user_id = ?", (rid, step, json.dumps(draft), uid))


def _get(db, rid: int, field: str):
    return db.state.execute(f"SELECT {field} FROM statreps WHERE id = ?", (rid,)).fetchone()[0]


def _answered(db, rid: int, qs: list[dict]) -> int:
    row = db.state.execute(f"SELECT {', '.join(q['field'] for q in qs)} FROM statreps WHERE id = ?",
                           (rid,)).fetchone()
    return sum(1 for v in row if v is not None)


def same(db, uid: int, via: str) -> str:
    cols = [q["field"] for q in questions(db, False)]
    row = db.state.execute(f"SELECT id, {', '.join(cols)} FROM statreps WHERE user_id = ?"
                           " ORDER BY created_at DESC, id DESC LIMIT 1", (uid,)).fetchone()
    if not row:
        return "No earlier STATREP to repeat. st g|y|r a few words."
    rid = save(db, uid, dict(zip(cols, row[1:])), via)
    return f"Saved STATREP #{rid}, same as #{row[0]}: {row[1]} \"{row[2]}\"."


def by_number(db, uid: int, words: list[str], via: str) -> str:
    """statrep 1y 3g 4y: G/Y/R answers by question number (a new report)."""
    qs = questions(db)
    vals: dict = {}
    for w in words:
        m = re.fullmatch(r"(\d+)([a-z]+)", w.lower())
        if not m or not (1 <= int(m.group(1)) <= len(qs)):
            return f"Didn't understand '{w[:12]}'. e.g. statrep 1y 3g 4y (numbers from statrep)"
        q = qs[int(m.group(1)) - 1]
        if q["type"] != "gyr" or m.group(2) not in WORDS:
            return f"{m.group(1)} ({q['label']}) isn't a G/Y/R question; use statrep for it."
        vals[q["field"]] = WORDS[m.group(2)]
    if "overall" not in vals:
        return "Number 1 (overall) is needed, e.g. statrep 1y 3g 4y"
    vals["status_text"] = DEFAULT_TEXT[vals["overall"]]
    rid = save(db, uid, vals, via)
    return f"Saved STATREP #{rid}: {vals['overall']} with {len(vals) - 1} answer(s)."


# ---------- who sees what ----------

def tags_of(db, uid: int) -> set[str]:
    try:
        return {t.lower() for (t,) in db.state.execute("SELECT tag FROM user_tags WHERE user_id = ?", (uid,))}
    except Exception:
        return set()


def may_see_details(db, uid: int | None, role: str) -> bool:
    return role == "owner" or (uid is not None and DETAIL_TAG in tags_of(db, uid))


def tag(db, uid: int, name: str, t: str, by: str, on: bool) -> str:
    t = t.lower()
    if not TAG_RE.match(t):
        return "A tag is 1-30 letters, digits, - or _ (e.g. statrep)"
    if on:
        db.state.execute("INSERT INTO user_tags (user_id, tag, set_by) VALUES (?, ?, ?)"
                         " ON CONFLICT DO NOTHING", (uid, t, by))
        db.person_changed(uid, f"tag:{t}", 1, by)
        what = " (sees full STATREPs)" if t == DETAIL_TAG else ""
        return f"{name} tagged {t}{what}."
    n = db.state.execute("DELETE FROM user_tags WHERE user_id = ? AND tag = ?", (uid, t)).rowcount
    if n:
        db.person_changed(uid, f"tag:{t}", 0, by)
    return f"{name}: tag {t} removed." if n else f"{name} has no tag {t}."


def tag_list(db) -> list[str]:
    rows = db.state.execute("SELECT t.tag, u.name FROM user_tags t JOIN users u ON u.id = t.user_id"
                            " ORDER BY t.tag, u.name COLLATE NOCASE").fetchall()
    out: dict[str, list[str]] = {}
    for t, n in rows:
        out.setdefault(t, []).append(n)
    return [f"{t}: {', '.join(ns)}" for t, ns in out.items()] or ["No tags yet. tag NAME statrep"]


# ---------- views ----------

def _label(db, uid: int) -> str:
    row = db.state.execute("SELECT u.name, (SELECT value FROM user_info WHERE user_id = u.id"
                           " AND field = 'call'), COALESCE(u.remote_id, ''), COALESCE(u.group_owner, 0)"
                           " FROM users u WHERE u.id = ?", (uid,)).fetchone()
    name, call, rid, gowner = row
    if rid.startswith(WEB_PREFIX):
        return name + " (web, not verified)"
    # The role the way the listener decides it (owners come from [bot] allowed_senders,
    # not the stored role: a bot that never heard its owner on the radio stores "guest").
    import webauth
    guest = not gowner and webauth.role(db, uid) == "guest"
    return name + (f" {call}" if call and call.lower() not in name.lower() else "") + \
        (" (guest)" if guest else "")


def current(db, since_s: int | None = None) -> list[dict]:
    """Each person's current status: newest report in the window, plus each
    optional G/Y/R category's newest answer (value, when)."""
    window = since_s if since_s is not None else db.get_int("statrep", "current_days", 7) * 86400
    t0 = _now() - window
    qs = questions(db, False)
    cats = [q["field"] for q in qs if q["type"] == "gyr" and not q["required"]]
    texts = [q["field"] for q in qs if q["type"] != "gyr" and not q["required"]]
    out = []
    users = [u for (u,) in db.state.execute(
        "SELECT DISTINCT user_id FROM statreps WHERE created_at >= ?", (t0,)).fetchall()]
    for uid in users:
        rows = db.state.execute(
            f"SELECT id, created_at, overall, status_text, {', '.join(cats + texts)} FROM statreps"
            " WHERE user_id = ? AND created_at >= ? ORDER BY created_at DESC, id DESC", (uid, t0)).fetchall()
        top = rows[0]
        d = {"user_id": uid, "label": _label(db, uid), "id": top[0], "at": top[1], "overall": top[2],
             "text": top[3], "cats": {}, "extra": {}}
        for i, f in enumerate(cats + texts):
            for r in rows:
                if r[4 + i] is not None:
                    (d["cats"] if f in cats else d["extra"])[f] = (r[4 + i], r[1])
                    break
        out.append(d)
    order = {"R": 0, "Y": 1, "G": 2}
    return sorted(out, key=lambda d: (order[d["overall"]], -d["at"]))


def expected(db) -> list[int]:
    """People expected to report: allowed users and anyone who ever reported,
    minus those an owner marked not expected."""
    return [u for (u,) in db.state.execute(
        "SELECT id FROM users u WHERE (role IN ('user', 'admin', 'owner')"
        " OR EXISTS (SELECT 1 FROM statreps s WHERE s.user_id = u.id))"
        " AND COALESCE(remote_id, '') NOT LIKE 'web:%'"
        " AND NOT EXISTS (SELECT 1 FROM statrep_expect e WHERE e.user_id = u.id AND e.expected = 0)"
        " ORDER BY name COLLATE NOCASE")]


def _bad_cats(d: dict, labels: dict) -> str:
    return ", ".join(f"{labels.get(f, f)} {v}" for f, (v, _) in d["cats"].items() if v != "G")


def summary(db, show_green: bool = False, lxmf: bool = False) -> list[str]:
    """statreps: counts, then reds and yellows (and greens with all), one
    person per item: colour and age first (about the same width on every
    line, so the names start together even in Sideband's proportional
    font), then the name and the words. Over MeshCore the colour is a
    coloured ball; over LXMF (Sideband shows no coloured emoji) the letter
    G/Y/R. The listener packs the lines differently for each."""
    cur = current(db)
    have = {d["user_id"] for d in cur}
    none = [u for u in expected(db) if u not in have]
    n = {c: sum(1 for d in cur if d["overall"] == c) for c in GYR}
    head = f"STATREPs ({db.get_int('statrep', 'current_days', 7)}d): R{n['R']} Y{n['Y']} G{n['G']} none{len(none)}"
    items = [f"{d['overall'] if lxmf else BALL.get(d['overall'], d['overall'])} {age(d['at'])}  {d['label']}: {d['text']}"
             for d in cur if show_green or d["overall"] != "G"]
    return [head] + items


def missing(db) -> list[str]:
    """Expected people without a current report; during a STATREP call,
    without a report since the call opened."""
    at = call_open(db)
    cur = ({u for (u,) in db.state.execute("SELECT DISTINCT user_id FROM statreps WHERE created_at >= ?", (at,))}
           if at else {d["user_id"] for d in current(db)})
    out = []
    for uid in expected(db):
        if uid in cur:
            continue
        last = db.state.execute("SELECT MAX(created_at) FROM statreps WHERE user_id = ?", (uid,)).fetchone()[0]
        out.append(f"{_label(db, uid)} ({'last ' + age(last) if last else 'never'})")
    return out


def current_line(db, uid: int, mine: bool = False) -> str:
    d = next((d for d in current(db) if d["user_id"] == uid), None)
    if d is None:
        last = db.state.execute("SELECT MAX(created_at) FROM statreps WHERE user_id = ?", (uid,)).fetchone()[0]
        who = "You have" if mine else _label(db, uid) + " has"
        return f"{who} no current STATREP" + (f" (last {age(last)} ago)." if last else ".") + \
            (" st g|y|r a few words." if mine else "")
    return f"{'You' if mine else d['label']}: {d['overall']} {age(d['at'])} ago \"{d['text']}\" (#{d['id']})"


def where(db, rid: int, exact: bool = False) -> str:
    """Where a report was sent from (the profile's place at the time). Only
    for people allowed the details. Over the mesh: town/county and grid
    square; the exact spot (lat/long) only on the web (exact=True), never
    over the air. The street address is never stored in a report."""
    row = db.state.execute("SELECT loc, grid, latlon FROM statreps WHERE id = ?", (rid,)).fetchone()
    if not row:
        return ""
    bits = [b for b in (row[0], row[1], row[2] if exact else None) if b]
    return ("Where: " + ", ".join(bits)) if bits else ""


def detail(db, uid: int, count: int = 1, full: bool = False, exact: bool = False) -> list[str]:
    """statrep NAME [n]: the current line, then (full: owners, the statrep
    tag, and the person themself) each category's newest answer and where
    it was sent from; with n > 1 the last n reports, newest first."""
    labels = {q["field"]: q["label"] for q in questions(db, False)}
    out = [current_line(db, uid)]
    d = next((d for d in current(db) if d["user_id"] == uid), None)
    if full and d:
        cats = " ".join(f"{labels.get(f, f)} {v}" + (f"({age(at)})" if at != d["at"] else "")
                        for f, (v, at) in d["cats"].items())
        if cats:
            out.append(cats)
        for f, (v, at) in d["extra"].items():
            out.append(f"{labels.get(f, f)}: {v}" + (f" ({age(at)})" if at != d["at"] else ""))
        w = where(db, d["id"], exact)
        if w:
            out.append(w)
    if count > 1:
        rows = db.state.execute("SELECT id, created_at, overall, status_text FROM statreps WHERE user_id = ?"
                                " ORDER BY created_at DESC, id DESC LIMIT ?", (uid, min(count, 20))).fetchall()
        out += [f"#{i} {age(t)}: {o} {x}" for i, t, o, x in rows]
    return out


# ---------- a STATREP call and its reminders ----------

def call_open(db) -> int | None:
    """When the current STATREP call opened, or None (no call, or it lapsed)."""
    at = db.get_int("statrep", "call_at", 0)
    h = db.get_int("statrep", "remind_h", 24)
    return at if at and h > 0 and _now() < at + h * 3600 else None


def call(db, words: list[str], by: str) -> str:
    """statrep call [off]: owner opens (or ends) a STATREP call."""
    h = db.get_int("statrep", "remind_h", 24)
    if words and words[0].lower() in ("off", "end", "stop", "close"):
        was = call_open(db)
        db.set("statrep", "call_at", "0", by)
        return "STATREP call ended: no more reminders." if was else "No STATREP call open."
    at = call_open(db)
    if at:
        n = db.state.execute("SELECT COUNT(DISTINCT user_id) FROM statreps WHERE created_at >= ?", (at,)).fetchone()[0]
        left = (at + h * 3600 - _now()) // 3600
        if not words:
            return (f"STATREP call open since {age(at)} ago ({left}h left): {n} reported."
                    " statreps missing / statrep call off / statrep call new")
        if words[0].lower() != "new":
            return "statrep call | statrep call new | statrep call off"
    db.set("statrep", "call_at", str(_now()), by)
    return (f"STATREP call open for {h}h: everyone (you too) who DMs me without a report since now gets"
            " one reminder. statreps missing shows who hasn't.")


def reminder(db, uid: int | None) -> str | None:
    """During a STATREP call: a one-line reminder for someone with no report
    since the call opened, once per call (marks them reminded); else None."""
    if not uid or db.state is None:
        return None
    try:
        t0 = call_open(db)
        if t0 is None or session(db, uid):
            return None
        if db.state.execute("SELECT 1 FROM statreps WHERE user_id = ? AND created_at >= ?", (uid, t0)).fetchone():
            return None
        row = db.state.execute("SELECT expected, last_reminded_at FROM statrep_expect WHERE user_id = ?",
                               (uid,)).fetchone()
        if row and (row[0] == 0 or (row[1] or 0) >= t0):
            return None
        db.state.execute("INSERT INTO statrep_expect (user_id, last_reminded_at) VALUES (?, ?)"
                         " ON CONFLICT(user_id) DO UPDATE SET last_reminded_at = excluded.last_reminded_at",
                         (uid, _now()))
    except Exception:
        return None  # before v10
    return "STATREP call: please send yours. st g|y|r a few words (ok = all fine), or statrep for more."


# ---------- alerts to the statreps room (spec 27) ----------

def alert_text(db, rid: int, uid: int, overall: str, text: str) -> str:
    """The post: colour (a letter here; a ball over MeshCore), who, their words."""
    return f"STATREP {overall} {_label(db, uid)}: {text} (#{rid})"


def radio_text(text: str) -> str:
    """A statreps-room alert as a MeshCore DM: the colour as a ball
    (owner, 2026-12-12). Anything else goes out unchanged."""
    return ALERT_RE.sub(lambda m: m.group(1) + BALL[m.group(2)] + " ", text, count=1)


def pending_alerts(db, origin: str) -> list[dict]:
    """Reports filed on this bot (their gid starts with this bot's origin; a
    report synced from a peer has the peer's) since the last look, every
    colour (the caller posts yellow and red and moves past green). The first look ever only notes where things are: reports
    from before alerts existed aren't posted."""
    last = db.get(*ALERT_MARK)
    if last is None or str(last).strip() == "":
        top = db.state.execute("SELECT COALESCE(MAX(id), 0) FROM statreps").fetchone()[0]
        db.set(*ALERT_MARK, str(top), "statrep alerts")
        return []
    rows = db.state.execute(
        "SELECT id, user_id, overall, status_text FROM statreps WHERE id > ?"
        " AND (gid IS NULL OR gid LIKE ?) ORDER BY id", (int(last), f"{origin}:%")).fetchall()
    return [{"id": r[0], "uid": r[1], "overall": r[2], "text": r[3] or DEFAULT_TEXT.get(r[2], "")}
            for r in rows]


def alert_done(db, rid: int) -> None:
    db.set(*ALERT_MARK, str(rid), "statrep alerts")
