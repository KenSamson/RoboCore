"""Profile commands (spec section 14): what people choose to tell the bot.

    me                      my info, role, channels I'm a member of
    fields                  the fields I can set
    set FIELD VALUE         e.g. set call KA0XXX / set loc Lawrence KS
    clear FIELD | all       remove one field / all of them
    vis FIELD private|local|shared   who may see a field
    share on|off            list me to peer bots (stored; used once bots federate)
    whois NAME              someone's visible info
    forget me [yes]         delete my profile, alias and memberships
  owner:
    user NAME               everything about someone, private fields too
    setinfo NAME FIELD VALUE|-   set or clear a field for someone

Info is optional and only what people give. The fields are described in
the `profile_fields` table (state DB v10, spec 22.4: label, type, length,
default visibility, and whether it can be set over the mesh; phone,
email, address, medical needs and emergency contact are web only). A
field an owner adds to the old `[user-fields]` config topic still works as
plain text (max `[users] info_max_len`). Visibility: private = the person and
the owner; local (default, `[users] default_visibility`) = anyone on this
bot; shared = also peer bots, once those exist. In a federation group a
profile is the group's (F4, groupsettings.py: on every bot of it), so
local and shared both mean anyone in the group; private stays private.

Every function returns reply text; nothing here sends anything. All take
`db` (RoboDB) and work with `users.id`.
"""
from __future__ import annotations

import re
import time

VIS = ("private", "local", "shared")
SEED_ORDER = ["name", "call", "loc", "gear", "note"]  # then the owner's own, A-Z
GRID_RE = re.compile(r"^[A-R]{2}[0-9]{2}([A-X]{2})?$", re.I)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def ago(ts: int | None) -> str:
    if not ts:
        return "never"
    s = int(time.time() - ts)
    if s < 120:
        return "just now"
    if s < 7200:
        return f"{s // 60}m ago"
    if s < 172800:
        return f"{s // 3600}h ago"
    return f"{s // 86400}d ago"


def field_defs(db) -> dict[str, dict]:
    """Active profile fields, in order: field -> its definition (profile_fields;
    [user-fields] entries not in that table are plain text fields)."""
    if db.state is None:
        return {}
    out: dict[str, dict] = {}
    try:
        cur = db.state.execute(
            "SELECT field, label, help, type, choices, max_len, default_vis, grp, mesh FROM profile_fields"
            " WHERE active = 1 ORDER BY sort, field")
        cols = [c[0] for c in cur.description]
        for r in cur.fetchall():
            d = dict(zip(cols, r))
            d["field"] = d["field"].lower()
            out[d["field"]] = d
    except Exception:
        pass  # before v10
    maxlen = db.get_int("users", "info_max_len", 60)
    extra = {f.lower(): (v or f) for f, v in db.state.execute(
        "SELECT field, value FROM config WHERE topic = 'user-fields'")}
    for f in [f for f in SEED_ORDER if f in extra] + sorted(set(extra) - set(SEED_ORDER)):
        out.setdefault(f, {"field": f, "label": extra[f], "help": "", "type": "text", "choices": "",
                           "max_len": maxlen, "default_vis": None, "grp": "Other", "mesh": 1})
    return out


def fields(db) -> dict[str, str]:
    """Allowed field -> label (in order)."""
    return {f: d["label"] for f, d in field_defs(db).items()}


def check_value(d: dict, value: str) -> tuple[str | None, str]:
    """(error, cleaned value) for one field's definition."""
    t, ch = d["type"], [c.strip() for c in (d["choices"] or "").split(",") if c.strip()]
    if t == "grid":
        if not GRID_RE.match(value):
            return "A grid square is 4 or 6 characters, e.g. EM28 or EM28pv", value
        return None, value[:4].upper() + value[4:].lower()
    if len(value) > d["max_len"]:
        return f"Too long ({len(value)}); {d['max_len']} characters at most.", value
    if t == "number":
        v = value.replace(",", "")
        if not re.fullmatch(r"\d+(\.\d+)?", v):
            return f"{d['field']} is a number, e.g. set {d['field']} 3", value
        return None, v
    if t == "email" and not EMAIL_RE.match(value):
        return "That doesn't look like an email address.", value
    if t == "phone" and not re.fullmatch(r"[0-9+()./ -]{7,30}", value):
        return "That doesn't look like a phone number.", value
    if t == "yesno":
        v = value.lower()
        if v not in ("yes", "no"):
            return f"{d['field']} is yes or no", value
        return None, v
    if t in ("choice", "multi") and ch:
        low = {c.lower(): c for c in ch}
        picks = [p.strip() for p in value.split(",")] if t == "multi" else [value.strip()]
        bad = [p for p in picks if p.lower() not in low]
        if bad or not picks:
            return f"{d['field']}: pick {'one' if t == 'choice' else 'any'} of {', '.join(ch)}"[:140], value
        return None, ", ".join(dict.fromkeys(low[p.lower()] for p in picks))
    if d["field"] == "call":
        return None, value.upper()
    return None, value


def info(db, uid: int) -> list[tuple[str, str, str]]:
    """(field, value, visibility) for one person, in [user-fields] order."""
    order = list(fields(db))
    rows = db.state.execute(
        "SELECT field, value, visibility FROM user_info WHERE user_id = ?", (uid,)).fetchall()
    return sorted(rows, key=lambda r: order.index(r[0].lower()) if r[0].lower() in order else 99)


def person(db, uid: int):
    return db.state.execute(
        "SELECT id, name, pubkey, role, alias, share, parked, first_seen, last_heard"
        " FROM users WHERE id = ?", (uid,)).fetchone()


def find_users(db, arg: str) -> list[tuple[int, str, str]]:
    """People the bot knows (users table) by key prefix, alias, exact name,
    then name start. (id, name, pubkey)."""
    arg = arg.strip()
    if not arg or db.state is None:
        return []
    # names typed on the web STATREP form (remote_id web:N) aren't people to pick
    q = "SELECT id, name, COALESCE(addr, '') FROM users WHERE COALESCE(remote_id, '') NOT LIKE 'web:%' AND "
    low = arg.lower()
    if low.startswith("lxmf:"):
        low = low[5:]
    if len(low) >= 6 and all(c in "0123456789abcdef" for c in low):
        hits = db.state.execute(q + "pubkey >= ? AND pubkey < ?", (low, low + "g")).fetchall()
        hits += db.state.execute(q + "lxmf_hash >= ? AND lxmf_hash < ?", (low, low + "g")).fetchall()
        if hits:
            return hits
    for cond in ("alias = ? COLLATE NOCASE", "name = ? COLLATE NOCASE"):
        hits = db.state.execute(q + cond, (arg,)).fetchall()
        if hits:
            return hits
    return db.state.execute(q + "name LIKE ? ORDER BY last_heard DESC LIMIT 6",
                            (arg.replace("%", "") + "%",)).fetchall()


def pick(db, arg: str) -> tuple[tuple | None, str | None]:
    """One person for a name, or an error message."""
    hits = find_users(db, arg)
    if not hits:
        return None, f"I don't know '{arg[:20]}'. They need to DM me or advert first."
    if len(hits) > 1:
        return None, ("More than one: " + ", ".join(f"{n} {k.removeprefix('lxmf:')[:8]}" for _, n, k in hits[:5])
                      + ". Use a key prefix.")
    return hits[0], None


def _fmt(rows, show_vis: bool) -> str:
    return " | ".join(f"{f} {v}" + (f" ({vis})" if show_vis and vis != "local" else "")
                      for f, v, vis in rows)


def channels_of(db, uid: int) -> list[str]:
    return [r[0] for r in db.state.execute(
        "SELECT c.name FROM channel_members m JOIN channels c ON c.id = m.channel_id"
        " WHERE m.user_id = ? ORDER BY c.name", (uid,))]


# ---------- commands for oneself ----------

def me(db, uid: int, role: str) -> list[str]:
    p = person(db, uid)
    rows = info(db, uid)
    head = f"You: {p[1]}, {role}" + (f", alias {p[4]}" if p[4] else "")
    parts = [head, _fmt(rows, True) if rows else "no profile info (fields, then set FIELD VALUE)"]
    chans = channels_of(db, uid)
    if chans:
        parts.append("member of " + ", ".join(chans))
    from rooms import rooms_of
    rms = rooms_of(db, uid)
    if rms:
        parts.append("rooms " + ", ".join(rms))
    parts.append(f"share {'on' if p[5] else 'off'}")
    try:
        import statrep
        parts.append(statrep.current_line(db, uid, mine=True) + " statrep me for details")
    except Exception:
        pass  # before v10
    return parts


def list_fields(db, which: str | None = None) -> list[str]:
    """fields: the field names by section; fields NAME: what that one takes."""
    defs = field_defs(db)
    if which:
        d = defs.get(which.lower())
        if d is None:
            return [f"No field '{which[:15]}'. fields lists them."]
        what = {"multi": "pick several, comma-separated: ", "choice": "pick one: "}.get(d["type"], "")
        bits = [f"{d['field']}: {d['label']}"]
        if d["help"]:
            bits.append(d["help"])
        if d["type"] in ("choice", "multi"):
            bits.append(what + d["choices"].replace(",", ", "))
        bits.append(f"max {d['max_len']}, {d['default_vis'] or 'local'} by default"
                    + ("" if d["mesh"] else "; web only (not over the air)"))
        return [". ".join(bits)]
    groups: dict[str, list[str]] = {}
    for f, d in defs.items():
        groups.setdefault(d["grp"], []).append(f + ("" if d["mesh"] else "*"))
    return [f"{g}: {' '.join(fs)}" for g, fs in groups.items()] + [
        "set FIELD VALUE, fields FIELD for one, clear FIELD, vis FIELD private|local|shared."
        " * = web only"]


def set_field(db, uid: int, field: str, value: str, by: str, mesh: bool = True) -> str:
    defs = field_defs(db)
    field = field.lower()
    if field not in defs:
        return f"No field '{field[:15]}'. fields lists them."
    d = defs[field]
    if mesh and not d["mesh"]:
        return f"{field} is set on the web only, so it never goes over the air."
    value = " ".join(value.split())  # one line, single spaces
    if not value:
        return f"set {field} WHAT? fields {field} says what it takes."
    err, value = check_value(d, value)
    if err:
        return err
    vis = d["default_vis"] or db.get("users", "default_visibility", "local")
    vis = vis if vis in VIS else "local"
    old = db.state.execute("SELECT value FROM user_info WHERE user_id = ? AND field = ?",
                           (uid, field)).fetchone()
    db.state.execute(
        "INSERT INTO user_info (user_id, field, value, visibility, updated_at)"
        " VALUES (?, ?, ?, ?, unixepoch())"
        " ON CONFLICT(user_id, field) DO UPDATE SET value = excluded.value,"
        "  updated_at = excluded.updated_at", (uid, field, value, vis))
    _log(db, uid, f"{field} = {value}" + (f" (was {old[0]})" if old else ""), by)
    cur = db.state.execute("SELECT visibility FROM user_info WHERE user_id = ? AND field = ?",
                           (uid, field)).fetchone()[0]
    group = (db.get("federation", "group") or "").strip()
    who = {"private": "only you and the owner see it",
           "local": f"anyone in group {group} can see it (whois)" if group else "anyone here can see it (whois)",
           "shared": f"anyone in group {group} can see it" if group else "anyone here and on peer bots can see it"}[cur]
    return f"Saved {field}: {value} - {who}. vis {field} private to hide it."


def save_form(db, uid: int, form: dict[str, tuple[str, str | None]], by: str) -> tuple[int, dict[str, str]]:
    """The web profile form (W4): field -> (value, visibility). An empty value
    clears the field; web-only fields are allowed here. Fields not in the
    form are left alone. Returns (fields changed, {field: error}); the good
    ones are saved even when others have errors. Private values aren't
    written to the log, only that they changed."""
    defs = field_defs(db)
    cur = {f.lower(): (v, vis) for f, v, vis in info(db, uid)}
    default = db.get("users", "default_visibility", "local")
    changed, errors = 0, {}
    for f, d in defs.items():
        if f not in form:
            continue
        value, vis = form[f]
        value = " ".join((value or "").split())
        vis = vis if vis in VIS else None
        old = cur.get(f)
        if not value:
            if old:
                db.state.execute("DELETE FROM user_info WHERE user_id = ? AND field = ?", (uid, f))
                _log(db, uid, f"{f} cleared (web)", by)
                changed += 1
            continue
        err, value = check_value(d, value)
        if err:
            errors[f] = err
            continue
        vis = vis or (old[1] if old else (d["default_vis"] or default))
        vis = vis if vis in VIS else "local"
        if old and old == (value, vis):
            continue
        db.state.execute(
            "INSERT INTO user_info (user_id, field, value, visibility, updated_at)"
            " VALUES (?, ?, ?, ?, unixepoch())"
            " ON CONFLICT(user_id, field) DO UPDATE SET value = excluded.value,"
            "  visibility = excluded.visibility, updated_at = excluded.updated_at", (uid, f, value, vis))
        shown = "(private, not logged)" if vis == "private" else value
        _log(db, uid, f"{f} = {shown} [{vis}] (web)", by)
        changed += 1
    return changed, errors


def by_section(db, uid: int, viewer_full: bool = True) -> list[tuple[str, list[dict]]]:
    """A person's profile for a page: [(section, [{field, label, value, vis, web_only}])]."""
    defs = field_defs(db)
    vals = {f.lower(): (v, vis) for f, v, vis in info(db, uid)}
    out: dict[str, list[dict]] = {}
    for f, d in defs.items():
        if f not in vals or (not viewer_full and vals[f][1] == "private"):
            continue
        out.setdefault(d["grp"], []).append({"field": f, "label": d["label"], "value": vals[f][0],
                                             "vis": vals[f][1], "web_only": not d["mesh"]})
    return list(out.items())


def clear(db, uid: int, field: str, by: str) -> str:
    field = field.lower()
    if field == "all":
        n = db.state.execute("DELETE FROM user_info WHERE user_id = ?", (uid,)).rowcount
        if n:
            _log(db, uid, f"cleared all ({n} fields)", by)
        return f"Cleared {n} field(s)." if n else "You have no profile info."
    n = db.state.execute("DELETE FROM user_info WHERE user_id = ? AND field = ?",
                         (uid, field)).rowcount
    if n:
        _log(db, uid, f"{field} cleared", by)
    return f"Cleared {field}." if n else f"You have no {field[:15]} set."


def visibility(db, uid: int, field: str, vis: str) -> str:
    field, vis = field.lower(), vis.lower()
    if vis not in VIS:
        return "vis FIELD private|local|shared (private = you and the owner)"
    n = db.state.execute("UPDATE user_info SET visibility = ?, updated_at = unixepoch()"
                         " WHERE user_id = ? AND field = ?", (vis, uid, field)).rowcount
    return f"{field} is now {vis}." if n else f"You have no {field[:15]} set."


def share(db, uid: int, on: str) -> str:
    on = on.lower()
    if on not in ("on", "off"):
        p = person(db, uid)
        return f"share is {'on' if p[5] else 'off'}. share on|off (list you to peer bots)"
    db.state.execute("UPDATE users SET share = ? WHERE id = ?", (int(on == "on"), uid))
    db.person_changed(uid, "share", int(on == "on"))
    return (f"share {on}." + (" (No peer bots yet; this takes effect when there are.)"
                              if on == "on" else ""))


def forget(db, uid: int, confirmed: bool, by: str) -> str:
    n = len(info(db, uid))
    m = len(channels_of(db, uid))
    if not confirmed:
        return (f"This deletes your profile ({n} field(s)), alias and {m} channel "
                f"membership(s). The message log is kept. Send: forget me yes")
    with_tx = db.state
    with_tx.execute("BEGIN")
    try:
        with_tx.execute("DELETE FROM user_info WHERE user_id = ?", (uid,))
        with_tx.execute("DELETE FROM channel_members WHERE user_id = ?", (uid,))
        with_tx.execute("UPDATE users SET alias = NULL, share = 0 WHERE id = ?", (uid,))
        with_tx.execute("COMMIT")
    except Exception:
        with_tx.execute("ROLLBACK")
        raise
    _log(db, uid, f"forget me: {n} fields, {m} memberships removed", by)
    db.person_changed(uid, "alias", None, by)
    db.person_changed(uid, "share", 0, by)
    return ("Done: your profile, alias and memberships are deleted. Your role stays, "
            "and the message log (kept forever) still has your past messages.")


# ---------- about others ----------

def whois(db, arg: str, viewer_uid: int | None, viewer_role: str) -> str:
    p, err = pick(db, arg)
    if err:
        return err
    uid, name, key = p
    full = viewer_role == "owner" or uid == viewer_uid
    rows = [r for r in info(db, uid) if full or r[2] != "private"]
    pr = person(db, uid)
    head = f"{name} ({key[:8]})" + (f" aka {pr[4]}" if pr[4] else "")
    body = _fmt(rows, full) if rows else "no profile info"
    return f"{head}: {body} | heard {ago(pr[8])}"


def user_full(db, arg: str) -> list[str]:
    """Owner: everything about someone."""
    p, err = pick(db, arg)
    if err:
        return [err]
    uid = p[0]
    pr = person(db, uid)
    rows = info(db, uid)
    parts = [f"{pr[1]} {pr[2][:12]}", f"role {pr[3]}",
             f"first {ago(pr[7])}, heard {ago(pr[8])}"]
    if pr[6]:
        parts.append("PARKED")
    if pr[4]:
        parts.append(f"alias {pr[4]}")
    parts.append(_fmt(rows, True) if rows else "no profile info")
    chans = channels_of(db, uid)
    if chans:
        parts.append("member of " + ", ".join(chans))
    parts.append(f"share {'on' if pr[5] else 'off'}")
    return parts


def _log(db, uid: int, what: str, by: str) -> None:
    p = person(db, uid)
    db.event("profile", "sys", peer_name=p[1], peer_key=(p[2] or "")[:12],
             text=what, info={"by": by})
