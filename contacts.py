"""Contact management: keep room on the radio's contact list.

The companion radio holds about 100 contacts (`max_contacts` from the device
query). When it is full, a new person's advert isn't stored, and the radio can't
decrypt a DM from someone it doesn't hold, so a newcomer can't reach the bot at
all. The firmware's own "overwrite oldest" mode would drop whoever is oldest,
members included. So the bot does it itself:

  * keep `[contacts] free` slots empty (default 10) by dropping the people
    who matter least first: blocked people, then repeaters/rooms/sensors and
    strangers who never talked to the bot, then guests, oldest first;
  * never drop owners, users, channel/room members, anyone with messages
    waiting, the radio's favourites, or names/keys in `[contacts] keep`;
  * put people back from the database when the bot needs to message them
    (relay, room posts, replies): `ensure()`; and when a new person's advert
    couldn't be stored because the radio was full, add them after making room.

Everything is recorded in `contacts_seen` (on_radio 0/1), so nobody is lost
when they're dropped from the radio. Drops and re-adds are logged as events
of kind 'contact'.
"""
import time

CHAT, REPEATER, ROOM, SENSOR = 1, 2, 3, 4
TYPE_NAME = {CHAT: "person", REPEATER: "repeater", ROOM: "room server", SENSOR: "sensor"}
DAY = 86400

_max: int | None = None  # from the device query, cached


def setting_int(db, field: str, default: int) -> int:
    return db.get_int("contacts", field, default)


def kept_names(db) -> list[str]:
    """`[contacts] keep`: names or key prefixes the owner pinned."""
    return [k.strip() for k in (db.get_list("contacts", "keep", []) or []) if k.strip()]


async def max_contacts(mc, db) -> int:
    """How many contacts the radio holds (device query, else [contacts] max)."""
    global _max
    if _max is None:
        try:
            r = await mc.commands.send_device_query()
            n = (getattr(r, "payload", None) or {}).get("max_contacts")
            if n:
                _max = int(n)
        except Exception:
            pass
    return _max or setting_int(db, "max", 100)


def _protected(db, owners: set[str]) -> dict[str, str]:
    """pubkey -> why it stays on the radio."""
    out: dict[str, str] = {}
    q = db.state.execute
    for k, why in q("SELECT pubkey, role FROM users WHERE pubkey IS NOT NULL"
                    " AND role IN ('owner', 'user', 'admin')"):
        out[k] = why
    for (k,) in q("SELECT DISTINCT u.pubkey FROM room_members m JOIN users u ON u.id = m.user_id"
                  " WHERE m.left_at IS NULL AND u.pubkey IS NOT NULL"):
        out.setdefault(k, "room member")
    for (k,) in q("SELECT DISTINCT u.pubkey FROM channel_members m JOIN users u ON u.id = m.user_id"
                  " WHERE m.via != 'seen' AND u.pubkey IS NOT NULL"):
        out.setdefault(k, "channel member")
    for (k,) in q("SELECT DISTINCT u.pubkey FROM deliveries d JOIN users u ON u.id = d.recipient_id"
                  " WHERE d.state IN ('queued', 'inflight', 'parked') AND u.pubkey IS NOT NULL"):
        out.setdefault(k, "messages waiting")
    for o in owners:
        for k in list(_keys_like(db, o)):
            out[k] = "owner"
    return out


def _keys_like(db, prefix: str):
    p = prefix.lower()
    for (k,) in db.state.execute("SELECT pubkey FROM users WHERE pubkey >= ? AND pubkey < ?",
                                 (p, p + "g")):
        yield k


def _pinned(c: dict, pins: list[str]) -> bool:
    key, name = c.get("public_key", ""), (c.get("adv_name") or "").lower()
    return any(name == p.lower() or (len(p) >= 6 and key.startswith(p.lower())) for p in pins)


def plan(db, contacts: dict, owners: set[str]) -> tuple[dict[str, str], list[dict]]:
    """(kept: key -> reason, droppable in drop order) for the radio's contacts."""
    prot = _protected(db, owners)
    pins = kept_names(db)
    roles = {k: (r, h) for k, r, h in db.state.execute(
        "SELECT pubkey, role, last_heard FROM users WHERE pubkey IS NOT NULL")}
    kept, cand = {}, []
    now = time.time()
    for k, c in contacts.items():
        if k in prot:
            kept[k] = prot[k]
            continue
        if (c.get("flags") or 0) & 1:
            kept[k] = "favourite"
            continue
        if _pinned(c, pins):
            kept[k] = "pinned"
            continue
        role, heard = roles.get(k, (None, None))
        t = c.get("type") or CHAT
        if role == "blocked":
            tier, what = 0, "blocked"
        elif t != CHAT:
            tier, what = 1, TYPE_NAME.get(t, f"type {t}")
        elif not heard:
            tier, what = 1, "never talked"
        else:
            tier, what = 2, "guest"
        last = max(c.get("lastmod") or 0, heard or 0)
        cand.append({"key": k, "name": c.get("adv_name") or k[:12], "tier": tier,
                     "what": what, "last": last,
                     "days": int((now - last) / DAY) if last else None})
    cand.sort(key=lambda x: (x["tier"], x["last"]))
    return kept, cand


def _log(db, text: str, key: str = "", name: str = "") -> None:
    try:
        db.event("contact", "sys", text=text, peer_name=name or None, peer_key=key[:12] or None)
    except Exception:
        pass


def _err(r) -> bool:
    """An ERROR reply from the radio (or none at all)."""
    t = getattr(r, "type", None)
    return t is None or getattr(t, "name", str(t)) == "ERROR"


def _mark(db, key: str, on: int) -> None:
    try:
        db.state.execute("UPDATE contacts_seen SET on_radio = ?, updated_at = ? WHERE pubkey = ?",
                         (on, int(time.time()), key))
    except Exception:
        pass


def sync(db, contacts: dict) -> None:
    """contacts_seen.on_radio matches what the radio holds."""
    try:
        if db.radio_id is None:
            return
        on = set(contacts)
        rows = db.state.execute("SELECT pubkey, on_radio FROM contacts_seen WHERE radio_id = ?",
                                (db.radio_id,)).fetchall()
        for k, was in rows:
            if was and k not in on:
                _mark(db, k, 0)
        state = dict(rows)
        for k, c in contacts.items():
            if not state.get(k):  # new to the DB, or back on the radio
                db.contact_heard(c)
    except Exception:
        pass


async def drop(mc, db, key: str, name: str, why: str) -> bool:
    try:
        r = await mc.commands.remove_contact(key)
    except Exception as exc:
        _log(db, f"drop failed: {exc}", key, name)
        return False
    if _err(r):
        _log(db, f"drop failed: {r.payload}", key, name)
        return False
    (mc.contacts or {}).pop(key, None)
    _mark(db, key, 0)
    _log(db, f"dropped from radio ({why})", key, name)
    return True


async def tidy(mc, db, owners: set[str], need: int = 0, log=None) -> list[str]:
    """Drop contacts until [contacts] free (+ need) slots are empty.
    Returns the names dropped."""
    contacts = dict(mc.contacts or {})
    limit = await max_contacts(mc, db)
    free = max(setting_int(db, "free", 10), need)
    over = len(contacts) - (limit - free)
    if over <= 0:
        return []
    over = min(over, max(setting_int(db, "max_drop", 20), need))
    _, cand = plan(db, contacts, owners)
    dropped = []
    for c in cand[:over]:
        why = c["what"] + (f", {c['days']}d" if c["days"] is not None else "")
        if await drop(mc, db, c["key"], c["name"], why):
            dropped.append(c["name"])
    if log and dropped:
        log(f"contacts: dropped {len(dropped)} to keep {free} free: {', '.join(dropped)}")
    if log and len(dropped) < over and len(contacts) - len(dropped) >= limit:
        log(f"contacts: radio full ({limit}) and nobody left to drop")
    return dropped


def _record(db, key: str) -> dict | None:
    """What we know about someone, to put them back on the radio."""
    row = db.state.execute(
        "SELECT name, type, last_advert, lat, lon FROM contacts_seen WHERE pubkey = ?"
        " ORDER BY updated_at DESC LIMIT 1", (key,)).fetchone()
    u = db.state.execute("SELECT name FROM users WHERE pubkey = ?", (key,)).fetchone()
    if row is None and u is None:
        return None
    name, t, adv, lat, lon = row if row else (u[0], CHAT, 0, None, None)
    return {"public_key": key, "type": t or CHAT, "flags": 0, "out_path_len": -1,
            "out_path": "", "out_path_hash_mode": 0, "adv_name": _cut(name or (u[0] if u else key[:12])),
            "last_advert": adv or 0, "adv_lat": lat or 0.0, "adv_lon": lon or 0.0}


def _cut(name: str) -> str:
    """Contact names are 32 bytes on the radio (31 + NUL)."""
    b = name.encode()[:31]
    return b.decode("utf-8", "ignore")


async def add(mc, db, c: dict, owners: set[str], why: str, log=None) -> bool:
    """Put a contact on the radio, making room first if needed."""
    key = c["public_key"]
    if key in (mc.contacts or {}):
        return True
    contacts = mc.contacts or {}
    if len(contacts) >= await max_contacts(mc, db):
        await tidy(mc, db, owners, need=1, log=log)
    c = dict(c)
    c["adv_name"] = _cut(c.get("adv_name") or key[:12])
    if c.get("out_path_len") in (None, -1) or (c.get("out_path_hash_mode") or 0) < 0:
        c["out_path_len"], c["out_path"], c["out_path_hash_mode"] = -1, "", 0  # flood
    for f, v in (("type", CHAT), ("flags", 0), ("out_path_hash_mode", 0),
                 ("last_advert", 0), ("adv_lat", 0.0), ("adv_lon", 0.0)):
        if c.get(f) is None:
            c[f] = v
    try:
        r = await mc.commands.add_contact(c)
    except Exception as exc:
        _log(db, f"add failed: {exc}", key, c["adv_name"])
        return False
    if _err(r):
        _log(db, f"add failed: {r.payload}", key, c["adv_name"])
        if log:
            log(f"contacts: couldn't add {c['adv_name']}: {r.payload}")
        return False
    if mc.contacts is not None:
        mc.contacts[key] = c
    db.contact_heard(c)
    _log(db, f"added to radio ({why})", key, c["adv_name"])
    if log:
        log(f"contacts: added {c['adv_name']} ({why})")
    return True


async def ensure(mc, db, key: str, owners: set[str], log=None) -> bool:
    """The bot is about to message `key`: make sure the radio holds them."""
    if not key or len(key) != 64:
        return False
    if key in (mc.contacts or {}):
        return True
    if str(db.get("contacts", "readd", "yes")).strip().lower() not in ("yes", "on", "true", "1"):
        return False
    c = _record(db, key)
    return c is not None and await add(mc, db, c, owners, "needed to send", log)


def removed(mc, db, key: str) -> None:
    """The radio dropped a contact by itself (firmware 'overwrite oldest')."""
    (mc.contacts or {}).pop(key, None)
    _mark(db, key, 0)
    _log(db, "overwritten by the radio", key)


def known(db, key: str) -> bool:
    """Can the bot put this person on the radio if it has to?"""
    return bool(key) and len(key) == 64 and _record(db, key) is not None


def find(db, contacts: dict, arg: str) -> list[tuple[str, str, bool]]:
    """(key, name, on_radio) matching a name or key prefix, radio first, then DB."""
    a = arg.strip().lower()
    hits: dict[str, tuple[str, bool]] = {}
    for k, c in contacts.items():
        n = c.get("adv_name") or k[:12]
        if n.lower() == a or (len(a) >= 4 and k.startswith(a)):
            hits[k] = (n, True)
    for k, n in db.state.execute(
            "SELECT pubkey, name FROM contacts_seen WHERE name = ? COLLATE NOCASE"
            " UNION SELECT pubkey, name FROM users WHERE pubkey IS NOT NULL"
            " AND name = ? COLLATE NOCASE", (a, a)):
        hits.setdefault(k, (n, False))
    if not hits and len(a) >= 4:
        for k, n in db.state.execute(
                "SELECT pubkey, name FROM users WHERE pubkey >= ? AND pubkey < ?", (a, a + "g")):
            hits.setdefault(k, (n, k in contacts))
    if not hits:
        for k, c in contacts.items():
            n = c.get("adv_name") or ""
            if n.lower().startswith(a):
                hits[k] = (n, True)
    return [(k, n, on) for k, (n, on) in hits.items()]


def summary(db, contacts: dict, limit: int, owners: set[str], show: int = 4) -> str:
    kept, cand = plan(db, contacts, owners)
    free = setting_int(db, "free", 10)
    head = f"Contacts {len(contacts)}/{limit}, {len(kept)} kept, aim {free} free."
    if not cand:
        return head + " Nobody to drop."
    nxt = ", ".join(f"{c['name']} ({c['what']}" + (f" {c['days']}d)" if c["days"] is not None else ")")
                    for c in cand[:show])
    return f"{head} Next out: {nxt}"
