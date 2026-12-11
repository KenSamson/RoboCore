"""Owner pages on the web (spec 22.9, W6): the people directory, one
person's page, role and tag changes, and the Fields page (reword, reorder,
retire profile fields and STATREP questions).

The listener's mesh commands do the same things (allow / deny / block,
tag / untag, webinvite); these functions keep the same rules: owners are
never changed, deny/block drop a personal command list, a role change goes
to the peer bots (federation.role_changed writes to fed_out, which the
listener sends), and every change is logged with who made it.
"""
from __future__ import annotations

import time

import profiles
import statrep
import webauth

ROLES = {"allow": "user", "deny": "guest", "block": "blocked"}


def people(db, q: str = "", role: str = "") -> list[dict]:
    """Everyone who has used this bot directly (MeshCore and Sideband), by
    last heard; q matches name, call or key prefix."""
    rows = db.state.execute(
        "SELECT u.id, u.kind, u.name, COALESCE(u.addr, ''), u.last_heard, u.first_seen,"
        " (SELECT value FROM user_info WHERE user_id = u.id AND field = 'call'),"
        " (SELECT value FROM user_info WHERE user_id = u.id AND field = 'loc'),"
        " (SELECT state FROM web_accounts WHERE user_id = u.id),"
        " (SELECT max(created_at) FROM statreps WHERE user_id = u.id)"
        " FROM users u WHERE u.kind IN ('meshcore', 'lxmf')"
        " ORDER BY COALESCE(u.last_heard, 0) DESC, u.name COLLATE NOCASE").fetchall()
    out = []
    ql = q.strip().lower()
    for uid, kind, name, addr, heard, first, call, loc, web, last_sr in rows:
        r = webauth.role(db, uid)
        if role and r != role:
            continue
        key = addr.removeprefix("lxmf:")
        if ql and not (ql in name.lower() or ql in (call or "").lower() or key.lower().startswith(ql)):
            continue
        out.append({"id": uid, "kind": kind, "name": name, "key": key[:8], "role": r, "last_heard": heard,
                    "first_seen": first, "call": call or "", "loc": loc or "", "web": web or "",
                    "tags": sorted(statrep.tags_of(db, uid)), "last_statrep": last_sr})
    return out


def person_page(db, uid: int) -> dict | None:
    """Everything about one person, for an owner."""
    p = webauth.person(db, uid)
    if p is None or p["kind"] not in ("meshcore", "lxmf"):
        return None
    heard_by = db.state.execute(
        "SELECT COALESCE(b.name, b.tag), h.how, h.at FROM fed_heard h JOIN bots b ON b.id = h.bot_id WHERE h.user_id = ?"
        " ORDER BY h.at DESC", (uid,)).fetchall() if _has(db, "fed_heard") else []
    exp = db.state.execute("SELECT expected FROM statrep_expect WHERE user_id = ?", (uid,)).fetchone()
    a = webauth.account(db, uid)
    return dict(p, role=webauth.role(db, uid), key=(p["addr"] or "").removeprefix("lxmf:"),
                tags=sorted(statrep.tags_of(db, uid)), sections=profiles.by_section(db, uid),
                share=db.state.execute("SELECT share FROM users WHERE id = ?", (uid,)).fetchone()[0],
                expected=(exp is None or exp[0] == 1), heard_by=heard_by,
                account=a, browsers=webauth.browsers(db, uid) if a else [])


def _has(db, table: str) -> bool:
    return bool(db.state.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (table,)).fetchone())


def set_role(db, uid: int, action: str, by: str, fed=None, engine=None) -> tuple[bool, str]:
    """allow / deny / block from the web; (changed, what to say)."""
    role = ROLES.get(action)
    p = webauth.person(db, uid)
    if role is None or p is None or not p["addr"]:
        return False, "Can't change that person."
    if webauth.role(db, uid) == "owner":
        return False, f"{p['name']} is an owner; not changed."
    if fed is not None and db.on_role is None:
        db.on_role = fed.role_changed
    old = db.set_role(p["addr"], p["name"], role, by)
    if old is None:
        return False, "Couldn't save it (database problem, see the logs)."
    if old == role:
        return False, f"{p['name']} is already {role}."
    if role != "user":
        db.unset(f"user:{p['addr'][:12]}", "commands", by)  # as the listener's change_role
    if role == "blocked":
        webauth.end_all(db, uid)
    if role == "user" and engine is not None and db.get_bool("bot", "welcome_on_allow", True):
        me = db.get("lxmf", "display_name") or "the bot"
        engine.enqueue(p["addr"], p["name"], f"Hi {p['name']}, you can now use {me}. Send help for commands,"
                       " info for channels.", "welcome")
    what = {"user": "allowed", "guest": "back to guest", "blocked": "blocked (the bot ignores them)"}[role]
    return True, f"{p['name']}: {what}."


def set_tag(db, uid: int, tag: str, on: bool, by: str) -> str:
    p = webauth.person(db, uid)
    if p is None:
        return "No such person."
    out = statrep.tag(db, uid, p["name"], tag.strip(), by, on)
    db.event("tag", "sys", peer_name=p["name"], text=out, transport="web", info={"by": by})
    return out


# ---------- the Fields page ----------

def field_lists(db) -> tuple[list[dict], list[dict]]:
    """(profile fields, STATREP questions), every one, retired ones too."""
    def rows(sql):
        cur = db.state.execute(sql)
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    return (rows("SELECT * FROM profile_fields ORDER BY sort, field"),
            rows("SELECT * FROM statrep_fields ORDER BY sort, field"))


def save_field(db, which: str, field: str, form: dict, by: str) -> str | None:
    """Reword / reorder / retire one field; None if fine, else the problem.
    Types, choices and new fields stay with the code (a STATREP question
    is a column of its own)."""
    table = {"profile": "profile_fields", "statrep": "statrep_fields"}.get(which)
    if table is None:
        return "Unknown list."
    cur = db.state.execute(f"SELECT * FROM {table} WHERE field = ?", (field,))
    row = cur.fetchone()
    if row is None:
        return "Unknown field."
    old = dict(zip([c[0] for c in cur.description], row))
    label = " ".join((form.get("label") or "").split())
    if not label or len(label) > 40:
        return "The label is 1-40 characters."
    try:
        sort = int(form.get("sort") or old["sort"])
    except ValueError:
        return "The order is a number."
    active = 1 if form.get("active") else 0
    new = {"label": label, "sort": sort, "active": active}
    if which == "statrep":
        ask = " ".join((form.get("ask") or "").split())
        if not ask or len(ask.encode("utf-8")) > 110:
            return "The question is 1-110 bytes (it goes over the air)."
        new["ask"] = ask
        if old["required"] and not active:
            return f"{old['label']} is required; it can't be retired."
    else:
        new["help"] = " ".join((form.get("help") or "").split())[:80]
    changed = {k: v for k, v in new.items() if old.get(k) != v}
    if not changed:
        return None
    sets = ", ".join(f"{k} = ?" for k in changed)
    db.state.execute(f"UPDATE {table} SET {sets} WHERE field = ?", (*changed.values(), field))
    db.event("fields", "sys", text=f"{which} field {field}: " + ", ".join(f"{k}={v}" for k, v in changed.items()),
             transport="web", info={"by": by})
    return None


def now() -> int:
    return int(time.time())
