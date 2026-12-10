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

Info is optional and only what people give. The allowed fields are the
`[user-fields]` topic in the config table (seeded: name, call, loc, gear,
note; the owner can add more with set_config.py). Values are at most
`[users] info_max_len` (60) characters. Visibility: private = the person and
the owner; local (default, `[users] default_visibility`) = anyone on this
bot; shared = also peer bots, once those exist.

Every function returns reply text; nothing here sends anything. All take
`db` (RoboDB) and work with `users.id`.
"""
from __future__ import annotations

import time

VIS = ("private", "local", "shared")
SEED_ORDER = ["name", "call", "loc", "gear", "note"]  # then the owner's own, A-Z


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


def fields(db) -> dict[str, str]:
    """Allowed field -> description, from [user-fields]."""
    if db.state is None:
        return {}
    rows = {f.lower(): (v or "") for f, v in db.state.execute(
        "SELECT field, value FROM config WHERE topic = 'user-fields'")}
    first = [f for f in SEED_ORDER if f in rows]
    return {f: rows[f] for f in first + sorted(set(rows) - set(first))}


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
    q = "SELECT id, name, COALESCE(addr, '') FROM users WHERE "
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
    return parts


def list_fields(db) -> list[str]:
    fs = fields(db)
    maxlen = db.get_int("users", "info_max_len", 60)
    return [f"{f} = {d}" for f, d in fs.items()] + [
        f"set FIELD VALUE (max {maxlen}), clear FIELD, vis FIELD private|local|shared"]


def set_field(db, uid: int, field: str, value: str, by: str) -> str:
    fs = fields(db)
    field = field.lower()
    if field not in fs:
        return f"No field '{field[:15]}'. Fields: {', '.join(fs)}"
    value = " ".join(value.split())  # one line, single spaces
    if not value:
        return f"set {field} WHAT? e.g. set {field} ..."
    maxlen = db.get_int("users", "info_max_len", 60)
    if len(value) > maxlen:
        return f"Too long ({len(value)}); {maxlen} characters at most."
    vis = db.get("users", "default_visibility", "local")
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
    who = {"private": "only you and the owner see it", "local": "anyone here can see it (whois)",
           "shared": "anyone here and on peer bots can see it"}[cur]
    return f"Saved {field}: {value} - {who}. vis {field} private to hide it."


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
