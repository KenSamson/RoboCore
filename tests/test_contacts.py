"""Contact management: keeping room on the radio, who's kept, drop order,
re-adding on send (relay, rooms), newcomers when full, the contacts command.

Run: python tests/test_contacts.py   (or python tests/run_tests.py for all)
Uses a fake radio (20 contacts) and a throwaway ROBOCORE_DATA folder.
"""
import os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("ROBOCORE_DATA", tempfile.mkdtemp(prefix="robocore-test-"))
import asyncio, types, io, contextlib, time
from meshcore import EventType
import listener as L
import contacts as C

MAX = 20
OWNER = "0ef56ae89e98" + "a" * 52


def key(i): return f"{i:02x}" * 32


# name -> (key, type, flags)
PEOPLE = {"Owner": (OWNER, 1, 0), "Bob": (key(0xb0), 1, 0), "Carol": (key(0xc0), 1, 0),
          "Dave": (key(0xd0), 1, 0), "Wendy": (key(0x77), 1, 0), "Fav": (key(0xfa), 1, 1),
          "Pinned": (key(0xe0), 1, 0), "Xena": (key(0x99), 1, 0)}
for i in range(1, 5):
    PEOPLE[f"Guest{i}"] = (key(0x10 + i), 1, 0)
for i in range(1, 4):
    PEOPLE[f"Rpt{i}"] = (key(0x20 + i), 2, 0)
for i in range(1, 5):
    PEOPLE[f"Stranger{i}"] = (key(0x30 + i), 1, 0)
KEYS = {n: k for n, (k, _, _) in PEOPLE.items()}
NAME = {k: n for n, k in KEYS.items()}
NOW = int(time.time())


def mk(n, age_days):
    k, t, f = PEOPLE[n]
    return {"adv_name": n, "public_key": k, "type": t, "flags": f, "out_path_len": -1,
            "out_path": "", "last_advert": NOW - age_days * 86400,
            "lastmod": NOW - age_days * 86400, "adv_lat": 0.0, "adv_lon": 0.0}


RADIO = {}  # the radio's contact table (also mc.contacts)
slots = {0: "Public", 1: "#test"}


class Radio:
    def __init__(s): s.sent = []; s.n = 0; s.adds = []; s.removes = []
    def get_contact_by_key_prefix(s, p):
        return next((c for k, c in RADIO.items() if k.startswith(p.lower())), None)
    async def get_channel(s, i):
        if i >= 8: return types.SimpleNamespace(type=EventType.ERROR, payload="x")
        return types.SimpleNamespace(type=EventType.CHANNEL_INFO, payload={"channel_name": slots.get(i, "")})
    async def send_device_query(s):
        return types.SimpleNamespace(type=EventType.DEVICE_INFO, payload={"max_contacts": MAX})
    async def remove_contact(s, k):
        if k not in RADIO: return types.SimpleNamespace(type=EventType.ERROR, payload={"code": 2})
        del RADIO[k]; s.removes.append(NAME.get(k, k[:8]))
        return types.SimpleNamespace(type=EventType.OK, payload={})
    async def add_contact(s, c):
        if c["public_key"] not in RADIO and len(RADIO) >= MAX:
            return types.SimpleNamespace(type=EventType.ERROR, payload={"code": 3})  # table full
        RADIO[c["public_key"]] = dict(c); s.adds.append(c["adv_name"])
        return types.SimpleNamespace(type=EventType.OK, payload={})
    async def send_msg(s, dst, text, timestamp=None, attempt=0):
        k = dst if len(dst) == 64 else next(k for k in RADIO if k.startswith(dst))
        if k not in RADIO:  # the firmware can't send to someone it doesn't hold
            return types.SimpleNamespace(type=EventType.ERROR, payload={"code": 2})
        s.sent.append((NAME.get(k, k[:8]), text)); s.n += 1; code = s.n.to_bytes(4, "big")
        asyncio.get_running_loop().call_later(0.05, L.engine.on_ack, code.hex(), 50)
        return types.SimpleNamespace(type=EventType.MSG_SENT, payload={"expected_ack": code, "type": 0})
    async def reset_path(s, k): return types.SimpleNamespace(type=EventType.OK, payload={})


R = Radio()
mc = types.SimpleNamespace(commands=R, contacts=RADIO, get_contact_by_key_prefix=R.get_contact_by_key_prefix)
LOGBUF = io.StringIO(); n = 0
res = []


def ok(c, m, g=""): print(("PASS " if c else "FAIL ") + m + (f"\n     {g!r}" if g != "" else "")); res.append(bool(c))
def got(name, since=0): return [t for who, t in R.sent[since:] if who == name]


async def settle(t=20):
    t0 = time.time()
    while time.time() - t0 < t:
        busy = L.db.state.execute("SELECT count(*) FROM deliveries d JOIN users u ON u.id=d.recipient_id"
                                  " WHERE d.state IN ('queued','inflight') AND u.parked = 0").fetchone()[0]
        if not busy: return
        await asyncio.sleep(0.05)
    raise AssertionError("queue didn't settle")


async def dm(who, text):
    global n; n += 1; mark = len(R.sent)
    with contextlib.redirect_stdout(LOGBUF):
        await L.handle_message(mc, types.SimpleNamespace(payload={"pubkey_prefix": KEYS[who][:12], "text": text, "sender_timestamp": n}))
        await settle()
    return " // ".join(got(who, mark)), mark


def on_radio(name): return KEYS[name] in RADIO


async def main():
    L.db.open(); L.db.set("logging", "tsv", "no", "t"); L.db.set("statrep", "remind_h", "0", "t")  # reminders: test_statrep
    L.db.set("federation", "near_h", "0", "t"); L.engine.load_settings()  # these people are never "heard"; the rule has its own tests (test_engine)
    for f, v in [("tick_ms", "50"), ("retry_after_s", "1"), ("flood_after_s", "1"), ("park_after_s", "1")]:
        L.db.set("delivery", f, v, "t")
    L.db.set("bot", "user_commands", "ping, help, relay, re, post, rooms, who, join, leave", "t")
    L.db.set("contacts", "free", "5", "t")
    L.load_settings(); L.engine.load_settings(); L.db.sync_radio("RoboCore-One", "/dev/x", {})
    await L.load_channels(mc)
    C._max = None
    # who is who
    ages = {"Owner": 30, "Bob": 40, "Carol": 2, "Dave": 50, "Wendy": 1, "Fav": 90, "Pinned": 80,
            "Xena": 3, "Guest1": 20, "Guest2": 5, "Guest3": 60, "Guest4": 1,
            "Rpt1": 10, "Rpt2": 70, "Rpt3": 1, "Stranger1": 15, "Stranger2": 45,
            "Stranger3": 2, "Stranger4": 8}
    for nm, a in ages.items():
        RADIO[KEYS[nm]] = mk(nm, a)
    ok(len(RADIO) == 19, "radio starts with 19 of 20", len(RADIO))
    L.db.set_role(OWNER, "Owner", "owner", "t")
    for nm in ("Bob", "Carol"): L.db.set_role(KEYS[nm], nm, "user", "t")
    L.db.set_role(KEYS["Xena"], "Xena", "blocked", "t")
    for nm in ("Dave", "Wendy", "Guest1", "Guest2", "Guest3", "Guest4"):
        L.db.user_heard(KEYS[nm], nm)
        L.db.state.execute("UPDATE users SET last_heard = ? WHERE pubkey = ?", (NOW - ages[nm] * 86400, KEYS[nm]))
    L.db.set("contacts", "keep", "Pinned", "t")
    C.sync(L.db, RADIO)
    ok(L.db.state.execute("SELECT count(*) FROM contacts_seen WHERE on_radio = 1").fetchone()[0] == 19,
       "sync records every radio contact in contacts_seen")
    # Dave: a guest but a room member. Wendy: a guest with a message waiting.
    L.engine.ensure_contact = lambda k: C.ensure(mc, L.db, k, L.owner_keys(), L.log)
    L.engine.on_relay = L.on_relay; L.engine.on_room_done = L.on_room_done
    task = asyncio.create_task(L.engine.run(mc)); await asyncio.sleep(0.1)
    r, _ = await dm("Owner", "radd ham")
    rid = L.db.state.execute("SELECT id FROM rooms WHERE name = 'ham'").fetchone()[0]
    dave = L.db.state.execute("SELECT id FROM users WHERE pubkey = ?", (KEYS["Dave"],)).fetchone()[0]
    L.db.state.execute("INSERT INTO room_members (room_id, user_id, role) VALUES (?, ?, 'member')", (rid, dave))
    wendy = L.db.state.execute("SELECT id FROM users WHERE pubkey = ?", (KEYS["Wendy"],)).fetchone()[0]
    L.db.state.execute("UPDATE users SET parked = 1 WHERE id = ?", (wendy,))  # away: held
    L.engine.enqueue(KEYS["Wendy"], "Wendy", "later", "dm")

    kept, cand = C.plan(L.db, RADIO, L.owner_keys())
    ok(kept.get(OWNER) == "owner" and kept.get(KEYS["Bob"]) == "user", "owners and users kept", kept)
    ok(kept.get(KEYS["Dave"]) == "room member", "room members kept (even guests)", kept.get(KEYS["Dave"]))
    ok(kept.get(KEYS["Wendy"]) == "messages waiting", "anyone with messages waiting kept", kept.get(KEYS["Wendy"]))
    ok(kept.get(KEYS["Fav"]) == "favourite" and kept.get(KEYS["Pinned"]) == "pinned", "favourites and pins kept")
    order = [c["name"] for c in cand]
    ok(order[0] == "Xena", "blocked people go first", order)
    ok(order[1:8] == ["Rpt2", "Stranger2", "Stranger1", "Rpt1", "Stranger4", "Stranger3", "Rpt3"],
       "then repeaters and strangers, oldest first", order)
    ok(order[8:] == ["Guest3", "Guest1", "Guest2", "Guest4"], "guests last, oldest first", order)

    r, _ = await dm("Owner", "contacts")
    ok(r.startswith("Contacts 19/20,") and "aim 5 free" in r and "Next out: Xena (blocked" in r, "contacts summary", r)
    r, _ = await dm("Bob", "contacts"); ok("is for the owner" in r, "users can't run contacts", r)

    # tidy: 19 on a 20 radio with 5 free wanted -> drop 4
    R.removes.clear()
    r, _ = await dm("Owner", "contacts tidy")
    ok(R.removes == ["Xena", "Rpt2", "Stranger2", "Stranger1"], "tidy drops the first four", R.removes)
    ok(r == "Dropped 4: Xena, Rpt2, Stranger2, Stranger1. Now 15/20.", "tidy reply", r)
    ok(L.db.state.execute("SELECT on_radio FROM contacts_seen WHERE pubkey = ?", (KEYS["Rpt2"],)).fetchone()[0] == 0,
       "dropped ones stay in the DB (on_radio 0)")
    ev = L.db.logdb.execute("SELECT count(*) FROM events WHERE kind = 'contact' AND text LIKE 'dropped%'").fetchone()[0]
    ok(ev == 4, "each drop logged as a contact event", ev)
    r, _ = await dm("Owner", "contacts tidy"); ok(r.startswith("Nothing to drop"), "second tidy: nothing", r)

    # relay to someone dropped -> put back, delivered
    r, _ = await dm("Owner", "contacts drop Carol")
    ok("Carol dropped" in r and "user" in r and not on_radio("Carol"), "owner can drop a kept person (with a note)", r)
    r, m = await dm("Bob", "@Carol you there?")
    ok(r == "" and got("Carol", m) == ["[Bob] you there?"], "relay to a dropped person: re-added and delivered", R.sent[m:])
    ok(on_radio("Carol"), "Carol is back on the radio")

    # fill the radio, then a re-add has to make room
    for i in range(5):
        k = key(0x40 + i); NAME[k] = f"Filler{i}"
        RADIO[k] = {"adv_name": f"Filler{i}", "public_key": k, "type": 1, "flags": 0, "lastmod": NOW - 100 * 86400}
    ok(len(RADIO) == 20, "radio full (20/20)", len(RADIO))
    await C.drop(mc, L.db, KEYS["Dave"], "Dave", "test")
    RADIO[key(0x45)] = {"adv_name": "Filler5", "public_key": key(0x45), "type": 1, "flags": 0, "lastmod": NOW - 100 * 86400}
    NAME[key(0x45)] = "Filler5"
    ok(len(RADIO) == 20 and not on_radio("Dave"), "full again, Dave (room member) off the radio")
    await dm("Bob", "join ham")
    R.removes.clear()
    r, m = await dm("Bob", ">ham net at 8")
    await settle(); await asyncio.sleep(0.3)
    ok(on_radio("Dave") and got("Dave", m) == ["[ham] Bob: net at 8"], "room post: Dave re-added on a full radio and gets it", R.sent[m:])
    ok(R.removes and R.removes[0].startswith("Filler"), "room was made by dropping the stalest", R.removes)
    ok(len(RADIO) <= 16, "and it tidied down to the free target (+ Dave)", len(RADIO))

    # a new person adverts while the radio is full
    while len(RADIO) < MAX:
        i = 0x50 + len(RADIO); k = key(i); NAME[k] = f"Old{i}"
        RADIO[k] = {"adv_name": f"Old{i}", "public_key": k, "type": 1, "flags": 0, "lastmod": NOW - 200 * 86400}
    newk = key(0xee); NAME[newk] = "Newbie"
    ev = types.SimpleNamespace(payload={"public_key": newk, "adv_name": "Newbie", "type": 1, "flags": 0,
                                        "out_path_len": -1, "out_path": "", "last_advert": NOW,
                                        "adv_lat": 0.0, "adv_lon": 0.0, "lastmod": NOW})
    # the handler lives inside main(); exercise the same steps it takes
    L.db.contact_heard(ev.payload, on_radio=0)
    ok(L.db.state.execute("SELECT on_radio FROM contacts_seen WHERE pubkey = ?", (newk,)).fetchone()[0] == 0,
       "a heard-but-not-stored advert is recorded with on_radio 0")
    added = await C.add(mc, L.db, ev.payload, L.owner_keys(), "new, radio was full", L.log)
    ok(added and newk in RADIO, "newcomer added after making room", len(RADIO))
    ok(L.db.state.execute("SELECT on_radio FROM contacts_seen WHERE pubkey = ?", (newk,)).fetchone()[0] == 1,
       "and marked on_radio 1")

    # protected people are never dropped by tidy, even when it can't reach its target
    saved = dict(RADIO); RADIO.clear()
    for nm in ("Owner", "Bob", "Carol", "Dave", "Wendy", "Fav", "Pinned"):
        RADIO[KEYS[nm]] = mk(nm, 300)
    L.db.set("contacts", "free", "19", "t")
    R.removes.clear()
    gone = await C.tidy(mc, L.db, L.owner_keys())
    ok(gone == [] and len(RADIO) == 7, "tidy never drops kept people", R.removes)
    L.db.set("contacts", "free", "5", "t")
    RADIO.clear(); RADIO.update(saved)

    # add / keep commands
    r, _ = await dm("Owner", "contacts add Rpt2")
    ok("Rpt2 is back on the radio" in r and on_radio("Rpt2"), "contacts add NAME from the DB", r)
    r, _ = await dm("Owner", "contacts add Rpt2"); ok("already on the radio" in r, "add twice", r)
    r, _ = await dm("Owner", "contacts add Nobody"); ok("No contact 'Nobody' known" in r, "add unknown", r)
    r, _ = await dm("Owner", "contacts keep Rpt2"); ok("Rpt2 pinned" in r, "keep NAME", r)
    ok(C.plan(L.db, RADIO, L.owner_keys())[0].get(KEYS["Rpt2"]) == "pinned", "pinned is kept")
    r, _ = await dm("Owner", "contacts keep"); ok(r == "Kept by you: Pinned, Rpt2", "keep lists pins", r)
    r, _ = await dm("Owner", "contacts keep -Rpt2"); ok("unpinned" in r, "keep -NAME", r)
    r, _ = await dm("Owner", "contacts keep -Rpt2"); ok("isn't pinned" in r, "unpin twice", r)
    r, _ = await dm("Owner", "contacts drop Nobody"); ok("No contact 'Nobody' on the radio" in r, "drop unknown", r)
    r, _ = await dm("Owner", "contacts frob"); ok(r.startswith("Usage: contacts"), "usage", r)

    # readd off: no re-adding
    L.db.set("contacts", "readd", "no", "t")
    await C.drop(mc, L.db, KEYS["Carol"], "Carol", "test")
    ok(await C.ensure(mc, L.db, KEYS["Carol"], L.owner_keys()) is False and not on_radio("Carol"),
       "readd = no: not put back")
    L.db.set("contacts", "readd", "yes", "t")
    ok(await C.ensure(mc, L.db, KEYS["Carol"], L.owner_keys()) and on_radio("Carol"), "readd = yes: put back")
    ok(C._cut("x" * 40) == "x" * 31 and len(C._cut("é" * 20).encode()) <= 31, "names cut to 31 bytes on the radio")

    print(f"\n{sum(res)}/{len(res)} passed")


asyncio.run(main())
sys.exit(0 if all(res) else 1)
