"""Where people have been (places.py, positions, `where NAME`, the web's
Seen and Person pages). Owner's ask 2026-12-10.

Run: python tests/test_places.py   (or python tests/run_tests.py for all)
Fake radio, throwaway ROBOCORE_DATA and ROBOCORE_SECRETS; never touches real data.
"""
import os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("ROBOCORE_DATA", tempfile.mkdtemp(prefix="robocore-test-"))
os.environ["ROBOCORE_SECRETS"] = tempfile.mkdtemp(prefix="robocore-secrets-")
import asyncio, types, io, contextlib, time, re
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
from meshcore import EventType
import listener as L
import places, webauth, webtalk
KEYS = {"Owner": "0ef56ae89e98" + "a"*52, "Bob": "b"*64, "Carol": "c"*64}
NAME = {k: n for n, k in KEYS.items()}
HOME = (45.00, 10.00)   # made-up places (the repo is public)
POS = {"Bob": (45.05, 10.05)}
CONTACTS = {k: {"adv_name": n, "public_key": k, "type": 1, "adv_lat": 0.0, "adv_lon": 0.0} for n, k in KEYS.items()}
class Radio:
    def __init__(s): s.sent = []; s.n = 0; s.asked = []
    def get_contact_by_key_prefix(s, p):
        return next((c for k, c in CONTACTS.items() if k.startswith(p.lower())), None)
    async def get_channel(s, i):
        return types.SimpleNamespace(type=EventType.ERROR, payload="x")
    async def send_msg(s, dst, text, timestamp=None, attempt=0):
        k = dst if len(dst) == 64 else next(k for k in KEYS.values() if k.startswith(dst))
        s.sent.append((NAME[k], text)); s.n += 1; code = s.n.to_bytes(4, "big")
        asyncio.get_running_loop().call_later(0.05, L.engine.on_ack, code.hex(), 50)
        return types.SimpleNamespace(type=EventType.MSG_SENT, payload={"expected_ack": code, "type": 0})
    async def req_telemetry_sync(s, contact, min_timeout=15):
        s.asked.append(contact["adv_name"])
        pos = POS.get(contact["adv_name"])
        if pos is None:
            return None
        return [{"type": "gps", "channel": 1, "value": {"latitude": pos[0], "longitude": pos[1], "altitude": 262}},
                {"type": "voltage", "channel": 1, "value": 4.1}]
    async def reset_path(s, k): return types.SimpleNamespace(type=EventType.OK, payload={})
    async def get_contacts(s, *a, **k): return types.SimpleNamespace(type=EventType.OK, payload=CONTACTS)
R = Radio()
mc = types.SimpleNamespace(commands=R, contacts=CONTACTS, get_contact_by_key_prefix=R.get_contact_by_key_prefix)
LOGBUF = io.StringIO(); n = 0
db = L.db
def got(name, since=0): return [t for who, t in R.sent[since:] if who == name]
async def settle(t=20):
    t0 = time.time()
    while time.time() - t0 < t:
        # radio deliveries only: ones to Sideband people wait for the LXMF bot, which doesn't run here
        if not db.state.execute("SELECT count(*) FROM deliveries d JOIN users u ON u.id = d.recipient_id"
                                " WHERE d.state IN ('queued','inflight') AND u.kind != 'lxmf'").fetchone()[0]:
            return
        await asyncio.sleep(0.05)
async def dm(who, text, wait=0.0):
    global n; n += 1; mark = len(R.sent)
    with contextlib.redirect_stdout(LOGBUF):
        await L.handle_message(mc, types.SimpleNamespace(payload={"pubkey_prefix": KEYS[who][:12], "text": text, "sender_timestamp": n}))
        await asyncio.sleep(wait); await settle()
    return " // ".join(got(who, mark)), mark
res = []
def ok(c, m, g=""): print(("PASS " if c else "FAIL ") + m + (f"\n     {g!r}" if g != "" else "")); res.append(bool(c))

async def main():
    db.open(); db.set("logging", "tsv", "no", "t")
    for f, v in [("tick_ms", "50"), ("retry_after_s", "1"), ("flood_after_s", "1"), ("park_after_s", "60")]:
        db.set("delivery", f, v, "t")
    L.load_settings(); L.engine.load_settings(); db.sync_radio("RoboCore-One", "/dev/x", {})
    db.set_role(KEYS["Bob"], "Bob", "user", "t"); db.set_role(KEYS["Carol"], "Carol", "user", "t")
    task = asyncio.create_task(L.engine.run(mc)); await asyncio.sleep(0.1)
    bob = KEYS["Bob"]

    # --- helpers ---
    ok(places.grid(51.5, -0.12) == "IO91wm" and places.grid(-33.86, 151.21) == "QF56od", "Maidenhead grid squares")
    ok(abs(places.km_between(0, 0, 0, 1) - 111.19) < 0.1 and places.bearing(0, 0, 1, 1) == "NE", "distance and direction")
    ok([places.degrees(0, 0, *d) for d in ((1, 0), (0, 1), (-1, 0), (0, -1))] == [0, 90, 180, 270]
       and places.away(45.0, 10.0, 44.97, 9.985) == "3.5 km away at 199 degrees", "bearing in degrees: N 0, E 90, S 180, W 270; 'N km away at D degrees'")
    ok(places.record(db, bob, 0.0, 0.0, "advert") is None and places.record(db, "short", 1, 1, "advert") is None,
       "no position (0,0) or a bad key: nothing kept")

    # --- the bot's own place, adverts, stays ---
    places.record(db, KEYS["Owner"][:0] + "f" * 64, *HOME, "self")
    hm = places.home(db)
    ok(hm and (hm["lat"], hm["lon"]) == HOME and hm["last_at"], "the bot's own position is kept (source self)", hm)
    t = int(time.time())
    a = places.record(db, bob, 45.0500, 10.0500, "advert", at=t - 7200)
    b = places.record(db, bob, 45.0503, 10.0502, "advert", at=t - 3600)  # ~40 m away: the same stay
    ok(a == b and db.state.execute("SELECT times, first_at, last_at FROM positions WHERE id = ?", (a,)).fetchone() == (2, t - 7200, t - 3600),
       "a second advert within 100 m extends the stay (times, first..last)")
    c = places.record(db, bob, 45.20, 10.08, "advert", at=t - 60)
    ok(c != a, "a move of more than 100 m starts a new stay")
    h = places.history(db, bob)
    ok([r["id"] for r in h] == [c, a] and abs(h[0]["moved_km"] - 16.8) < 1 and h[0]["grid"] == places.grid(45.20, 10.08)
       and "km" not in h[0] and "leg" not in h[0], "history: newest first, how far each move was, grid; nothing from the bot (spec 26)", h[0])
    h = places.history(db, bob, me={"lat": 45.0, "lon": 10.0})
    ok(h[0]["leg"].endswith("deg N") and "km" in h[0], "history measured from a given viewer", h[0].get("leg"))
    ok(places.last(db, bob)["id"] == c and set(places.last_all(db)) == {bob}, "last place per person (the bot's own isn't listed)")
    db.state.execute("UPDATE positions SET last_at = last_at - 100 * 86400, first_at = first_at - 100 * 86400 WHERE id = ?", (a,))
    ok(places.tidy(db) == 1 and places.home(db), "tidy: stays older than keep_days go; the bot's own stays")

    # --- adverts without a position keep the last known one ---
    db.contact_heard({"public_key": bob, "adv_name": "Bob", "type": 1, "adv_lat": 45.2, "adv_lon": 10.08, "last_advert": t})
    db.contact_heard({"public_key": bob, "adv_name": "Bob", "type": 1, "adv_lat": 0.0, "adv_lon": 0.0, "last_advert": t + 5})
    row = db.state.execute("SELECT lat, lon, last_advert FROM contacts_seen WHERE pubkey = ?", (bob,)).fetchone()
    ok(row == (45.2, 10.08, t + 5), "an advert without a position doesn't wipe the last known one", row)

    # --- spec 26 helpers: from you to them, ages, units ---
    A, B = {"lat": 45.0, "lon": 10.0}, {"lat": 44.97, "lon": 9.985}
    ok(places.leg(A, B) == "3.5 km at 199 deg S" and places.leg(A, B, "mi") == "2.2 mi at 199 deg S",
       "leg: 'N km at D deg X', miles and tenths", places.leg(A, B, "mi"))
    near = {"lat": 45.0003, "lon": 10.0}   # ~33 m
    ok(places.leg(A, near) == "33 m at 0 deg N" and places.leg(A, near, "mi") == "36 yd at 0 deg N"
       and places.leg(A, {"lat": 45.0, "lon": 10.0063}) == "495 m at 90 deg E" and places.leg(A, {"lat": 45.0, "lon": 10.0127}, "mi") == "0.6 mi at 90 deg E",
       "close by: metres (yards in mi) and always a heading (owner 2026-12-12)", places.leg(A, near))
    ok(places.leg(A, dict(A)) == "same place as you", "the very same spot: no heading to give")
    now = time.time()
    ok(places.fmt_age(now - 300, now) == "5m ago" and places.fmt_age(now - 3 * 3600, now) == "3h ago"
       and re.fullmatch(r"\d\d-\d\d \d\d:\d\d", places.fmt_age(now - 3 * 86400, now)), "ages: 5m ago, 3h ago, from 2 days the date",
       places.fmt_age(now - 3 * 86400, now))
    ok(places.units(db) == "km", "units: km by default")

    # --- spec 26.11: who may find whom ---
    oid = db.state.execute("SELECT id FROM users WHERE pubkey = ?", (KEYS["Owner"],)).fetchone()
    r, _ = await dm("Owner", "ping"); L.ensure_searchteam()
    oid = db.state.execute("SELECT id FROM users WHERE pubkey = ?", (KEYS["Owner"],)).fetchone()[0]
    bid = db.state.execute("SELECT id FROM users WHERE pubkey = ?", (bob,)).fetchone()[0]
    cid = db.state.execute("SELECT id FROM users WHERE pubkey = ?", (KEYS["Carol"],)).fetchone()[0]
    import statrep
    ok("searchteam" in statrep.tags_of(db, oid) and "searchteam" not in statrep.tags_of(db, bid),
       "owners get the searchteam tag automatically, others don't")
    ok(places.sharing(db, bid) == "off" and not places.may_find(db, oid, "owner", bid) and places.may_find(db, bid, "user", bid),
       "sharing is off by default: not even an owner finds them; yourself always")
    asked = len(R.asked)
    r, _ = await dm("Owner", "where Bob", wait=0.5)
    ok(r == "Bob doesn't share their location with you." and len(R.asked) == asked, "where Bob, not shared: said so, their radio not asked", r)
    r, _ = await dm("Bob", "share location searchteam")
    ok("Location sharing: searchteam" in r and places.sharing(db, bid) == "searchteam", "share location searchteam (the person)", r)
    r, _ = await dm("Bob", "share location"); ok("Location sharing: searchteam" in r and "everyone|searchteam|off" in r, "share location: shows it and how", r)
    r, _ = await dm("Bob", "share location maybe"); ok("everyone|searchteam|off" in r and places.sharing(db, bid) == "searchteam", "a bad word changes nothing", r)
    ok(places.may_find(db, oid, "owner", bid) and not places.may_find(db, cid, "user", bid) and not places.may_find(db, None, "guest", bid),
       "searchteam sharing: owners (search team) yes, a user without the tag no, guests never")
    r, _ = await dm("Carol", "where Bob"); ok(r == "Bob doesn't share their location with you.", "...so Carol is refused", r)
    r, _ = await dm("Owner", "tag Carol searchteam"); ok(places.may_find(db, cid, "user", bid), "tag Carol searchteam: now she may", r)
    r, _ = await dm("Owner", "untag Carol searchteam")
    r, _ = await dm("Owner", "share location Carol everyone")
    ok(places.sharing(db, cid) == "everyone" and "Carol" in r, "an owner may turn on someone's sharing (for now, debugging)", r)
    ok(places.may_find(db, bid, "user", cid) and not places.may_find(db, None, "guest", cid), "everyone: any user; still never guests")
    r, _ = await dm("Carol", "share location searchteam")
    ok(places.sharing(db, cid) == "searchteam" and "share_location_everyone" not in statrep.tags_of(db, cid),
       "switching level removes the other tag", statrep.tags_of(db, cid))
    r, _ = await dm("Carol", "share location off"); ok(places.sharing(db, cid) == "off" and "Nobody else can find you" in r, "share location off", r)
    r, _ = await dm("Bob", "share location Carol everyone"); ok(places.sharing(db, cid) == "off", "a user can't set someone else's", r)
    r, _ = await dm("Owner", "tag Carol share_location_everyone")
    ok("tagged share_location_everyone" in r and places.sharing(db, cid) == "everyone", "the 23-character tag works with tag (limit 30)", r)
    r, _ = await dm("Owner", "untag Carol share_location_everyone")

    # --- where NAME (Bob shares with the search team), measured from you ---
    r, m = await dm("Owner", "where Bob", wait=2.5)
    ok(r.startswith("Bob: radio advert ") and places.grid(45.20, 10.08) + " 45.20000,10.08000" in r
       and "no position for you: send an advert with your location" in r and "asking their radio" in r
       and " km" not in r and "of me" not in r, "where Bob, no position for the owner: their place and how to get yours, then asks", r)
    later = got("Owner", m)
    ok(R.asked[-1:] == ["Bob"] and any(t_.startswith("Bob now: " + places.grid(45.05, 10.05) + " 45.05000,10.05000 | alt 262m | batt 4.10V") for t_ in later),
       "the live fix: grid and lat/long when there's nothing to measure from", later)
    ok(places.last(db, bob)["source"] == "telemetry" and places.last(db, bob)["alt"] == 262, "and is kept as a place (telemetry, altitude)")
    okey = KEYS["Owner"]
    places.record(db, okey, 45.0, 10.0, "advert", at=int(time.time()) - 600)
    r, m = await dm("Owner", "where Bob", wait=2.5); r = r.split(" // ")[0]
    ok(re.match(r"Bob: \d+\.\d km at \d{1,3} deg [NESW]{1,2} \| radio \dm ago \| " + places.grid(45.05, 10.05) + r" 45\.05000,10\.05000 \| you: radio advert 10m ago \| asking their radio\.\.\.$", r)
       and len(r.encode()) <= 150, "where Bob: distance and heading from you first, their device and age, grid, lat/long, yours", r)
    later = got("Owner", m)
    ok(any(re.match(r"Bob now: \d+\.\d km at \d+ deg [NESW]+ \| " + places.grid(45.05, 10.05) + r" \| alt 262m \| batt 4\.10V$", t_) for t_ in later),
       "the live fix measured from you, with the grid", later)
    ok(not any(w in r + " ".join(later) for w in ("of me", "from me", "km N of", "RoboCore-One:")), "nothing measured from the bot")
    db.state.execute("UPDATE positions SET last_at = ? WHERE pubkey = ?", (int(time.time()) - 3 * 3600, okey))
    r, _ = await dm("Owner", "where Bob", wait=2.5)
    ok("| you: radio advert 3h ago (old) |" in r, "your position over an hour old: says so", r)
    places.record(db, okey, 45.0502, 10.0501, "telemetry")
    r, _ = await dm("Owner", "where Bob", wait=2.5)
    ok(re.match(r"Bob: \d+ m at \d+ deg [NESW]+ \| radio ", r), "close together: metres, with the heading", r)
    db.set("places", "units", "mi", "t")
    r, _ = await dm("Owner", "where Bob", wait=2.5)
    ok(re.match(r"Bob: \d+ yd at \d+ deg [NESW]+", r), "...in miles: yards, with the heading", r)
    places.record(db, okey, 45.0, 10.0, "telemetry")
    r, m = await dm("Owner", "where Bob", wait=2.5)
    ok(re.match(r"Bob: \d+\.\d mi at \d+ deg", r) and any(re.match(r"Bob now: \d+\.\d mi at", t_) for t_ in got("Owner", m)),
       "[places] units mi: where and the live fix in miles", r)
    db.set("places", "units", "km", "t")
    db.state.execute("UPDATE positions SET last_at = ? WHERE pubkey = ?", (int(time.time()) - 5 * 86400, bob))
    r, _ = await dm("Owner", "where Bob", wait=2.5)
    ok(re.search(r"\| radio \d\d-\d\d \d\d:\d\d \|", r), "an old position: its date and time", r)
    r, m = await dm("Owner", "where Carol", wait=2.5); r = r.split(" // ")[0]
    ok(r == "Carol doesn't share their location with you.", "Carol shares nothing: the owner is refused too", r)
    db.state.execute("INSERT INTO user_tags (user_id, tag, set_by) VALUES (?, 'share_location_everyone', 't')", (cid,))
    r, m = await dm("Owner", "where Carol", wait=2.5)
    ok(r.startswith("Carol: no position yet | asking their radio"), "no position for them: said so, then asks", r)
    ok(any("no telemetry reply" in t_ and "allow telemetry" in t_ for t_ in got("Owner", m)), "no answer: told their radio must allow it", got("Owner", m))
    r, _ = await dm("Owner", "where Nobody"); ok("No contact" in r, "unknown name", r)
    # the 150-byte cut, with the longest MeshCore name
    long_ = "L" * 32; lkey = "e" * 64
    CONTACTS[lkey] = {"adv_name": long_, "public_key": lkey, "type": 1, "adv_lat": 0.0, "adv_lon": 0.0}
    KEYS[long_] = lkey; NAME[lkey] = long_
    db.set_role(lkey, long_, "user", "t")
    lid = db.state.execute("SELECT id FROM users WHERE pubkey = ?", (lkey,)).fetchone()[0]
    db.state.execute("INSERT INTO user_tags (user_id, tag, set_by) VALUES (?, 'share_location_everyone', 't')", (lid,))
    places.record(db, lkey, 45.123456, 10.654321, "advert", at=int(time.time()) - 3 * 86400)
    places.record(db, okey, 45.0, 10.0, "advert", at=int(time.time()) - 4 * 86400)
    r, _ = await dm("Owner", "where " + long_, wait=2.5)
    ok(len(r.split(" // ")[0].encode()) <= 150 and r.startswith(long_ + ": ") and "asking their radio..." in r
       and "45.12346" not in r and places.grid(45.123456, 10.654321) in r, "150 bytes: lat/long goes first, grid and 'asking' stay", r)
    del CONTACTS[lkey]

    # --- where (about yourself) ---
    r, m = await dm("Bob", "where", wait=2.5)
    ok(r.startswith("You: radio ") and places.grid(45.05, 10.05) in r and "| asking your radio..." in r and "km" not in r,
       "where: what the bot knows of you, then asks your radio; no distance", r)
    later = got("Bob", m)
    ok(any(t_ == "Telemetry: 45.05000,10.05000 alt 262m | batt 4.10V" for t_ in later), "your telemetry, nothing 'from me'", later)
    r, _ = await dm("Carol", "where", wait=2.5)
    ok(r.startswith("You: no position yet (send an advert with your location) | asking your radio"), "where with no position: how to get one", r)

    # an advert the radio kept by itself (newer than the bot's): taken in, the stay says so
    n_rows = db.state.execute("SELECT count(*) FROM positions WHERE pubkey = ?", (bob,)).fetchone()[0]
    CONTACTS[bob].update(adv_lat=45.0502, adv_lon=10.0501, last_advert=int(time.time()) + 5)
    r, _ = await dm("Bob", "where", wait=2.5)
    row = db.state.execute("SELECT source, last_at FROM positions WHERE pubkey = ? ORDER BY last_at DESC LIMIT 1", (bob,)).fetchone()
    ok(r.startswith("You: radio advert 0m ago") and row[1] == CONTACTS[bob]["last_advert"]
       and db.state.execute("SELECT count(*) FROM positions WHERE pubkey = ?", (bob,)).fetchone()[0] == n_rows,
       "the radio's newer advert is kept (same stay extended, its device now 'radio advert')", (r, row))
    CONTACTS[bob].update(adv_lat=0.0, adv_lon=0.0)

    # --- where bot / where TAG (spec 26.8) ---
    db.set("federation", "tag", "One", "t"); L.fed.self_id()
    db.state.execute("INSERT INTO bots (tag, name, trust) VALUES ('Two', 'RoboCore-Two', 'peer'), ('Zero', 'RoboCore-Zero', 'peer')")
    places.record(db, okey, 45.0, 10.0, "telemetry")
    r, _ = await dm("Bob", "where bot")
    ok(re.match(r"One: \d+\.\d km at \d+ deg [NESW]+ \| radio \dm ago \| " + places.grid(*HOME) + r" 45\.00000,10\.00000 \| you: radio( advert)? \dm ago$", r),
       "where bot: this bot's radio position measured from you (users too)", r)
    r, _ = await dm("Owner", "where one"); ok(r.startswith("One: same place as you | radio"), "where One (any case): the same (here at the very spot)", r)
    r, _ = await dm("Owner", "where Two"); ok(r == "Two: no position (no radio)", "a bot without a radio", r)
    ok(places.note_bot(db, "Two", 45.1, 10.1) and not places.note_bot(db, "Two", 45.1003, 10.1)
       and places.note_bot(db, "Two", 45.2, 10.1), "[places] bot_<tag>: written when moved more than same_m", db.get("places", "bot_two"))
    r, _ = await dm("Owner", "where Two")
    ok(re.match(r"Two: \d+\.\d km at \d+ deg N \| radio 0m ago \| " + places.grid(45.2, 10.1), r), "where Two: another bot's position from the group setting", r)
    ok(("places", "*") in __import__("groupsettings").GROUP, "[places] is a group setting (bot_<tag> and units reach the other bots)")
    L.engine.user_id("lxmf:" + "f" * 32, "Zero")
    r, _ = await dm("Owner", "where Zero"); ok(r == "Zero: no position (no radio)", "a bot's tag wins over a person of that name", r)
    r, _ = await dm("Bob", "where Zero_x"); ok("No contact" in r, "not a tag: looked up as a person", r)

    # --- Sideband: the location in its telemetry; where over LXMF ---
    import struct, lxmfq
    def sb(lat, lon, alt=250.0):  # as Sideband packs its location sensor
        return {2: [struct.pack("!i", round(lat * 1e6)), struct.pack("!i", round(lon * 1e6)),
                    struct.pack("!i", round(alt * 1e2)), struct.pack("!I", 0), struct.pack("!i", 0),
                    struct.pack("!H", 500), int(time.time())]}
    loc = lxmfq.sideband_location(sb(45.03, 10.02))
    ok(loc and abs(loc[0] - 45.03) < 1e-6 and abs(loc[1] - 10.02) < 1e-6 and abs(loc[2] - 250) < 0.01,
       "Sideband's packed location decoded", loc)
    try:
        from RNS.vendor import umsgpack
        ok(lxmfq.sideband_location(umsgpack.packb(sb(45.03, 10.02)))[:2] == loc[:2], "...from the msgpack bytes of the field")
    except ImportError:
        print("NOTE RNS isn't installed here: msgpack case skipped")
    ok(lxmfq.sideband_location(b"junk") is None and lxmfq.sideband_location({1: 5}) is None
       and lxmfq.sideband_location(sb(0, 0)) is None, "no location, junk or 0,0: nothing")
    ken = "lxmf:" + "a" * 32
    L.engine.user_id(ken, "Ken_p")
    db.set("lxmf", "owner_address", "a" * 32, "t")
    kid = db.state.execute("SELECT id FROM users WHERE addr = ?", (ken,)).fetchone()[0]
    L.ensure_searchteam()
    ok("searchteam" in statrep.tags_of(db, kid), "the Sideband owner gets searchteam too")
    async def lx(text, peer="a" * 32, name="Ken_p", wait=0.0):
        mark = db.state.execute("SELECT count(*) FROM messages").fetchone()[0]
        with contextlib.redirect_stdout(LOGBUF):
            r_ = await L.handle_lxmf(mc, {"id": 0, "peer": peer, "text": text, "name": name})
            await asyncio.sleep(wait)
        later = [t_ for (t_,) in db.state.execute("SELECT m.text FROM messages m JOIN deliveries d ON d.message_id = m.id"
                 " JOIN users u ON u.id = d.recipient_id WHERE u.lxmf_hash = ? ORDER BY m.created_at, d.id", ("a" * 32,))]
        return r_, later
    r, _ = await lx("where")
    ok("No position from your Sideband yet" in r and "telemetry" in r, "Sideband where with no position: how to turn it on", r)
    r, _ = await lx("where Bob", wait=2.5)
    ok(r.startswith("Bob: ") and "| no position for you: turn on Sideband telemetry |" in r, "Sideband owner with no position: the Sideband hint", r)
    places.record(db, ken, *loc[:2], "sideband", loc[2])
    r, _ = await lx("where")
    ok(r == "You: phone 0m ago | " + places.grid(45.03, 10.02) + " 45.03000,10.02000", "Sideband where: your place, no distance", r)
    places.record(db, bob, 45.05, 10.05, "telemetry")
    r, later = await lx("where Bob", wait=2.5)
    ok(re.match(r"Bob: \d\.\d km at \d+ deg [NESW]+ \| radio 0m ago \| \w+ 45\.05000,10\.05000 \| you: phone 0m ago \| asking their radio\.\.\.$", r),
       "owner on Sideband: measured from their phone (the identity that asked)", r)
    ok(any(re.match(r"Bob now: \d\.\d km at \d+ deg", t_) for t_ in later), "...and Bob's radio's live fix comes back on Sideband, from your phone", later[-1:])
    r, _ = await lx("where Ken_p")
    ok(r.startswith("Ken_p: same place as you | phone"), "where yourself by name: always allowed", r)
    # a bot without its radio (like Two): Bob is known from the users table, not
    # mistaken for a Sideband name that starts with his (Bob_p)
    L.engine.user_id("lxmf:" + "b" * 32, "Bob_p")
    places.record(db, "lxmf:" + "b" * 32, 45.2, 10.2, "sideband")
    with contextlib.redirect_stdout(LOGBUF):
        r = await L.handle_lxmf(None, {"id": 0, "peer": "a" * 32, "text": "where Bob", "name": "Ken_p"})
    ok(r.startswith("Bob: ") and "Bob_p" not in r and " km at " in r and "can't ask" in r,
       "no radio: where Bob finds the radio user Bob (not Bob_p), from you, the same answer as One", r)
    with contextlib.redirect_stdout(LOGBUF):
        r = await L.handle_lxmf(None, {"id": 0, "peer": "a" * 32, "text": "where Bob_p", "name": "Ken_p"})
    ok(r == "Bob_p doesn't share their location with you.", "...and Bob_p (a separate identity) shares nothing", r)
    with contextlib.redirect_stdout(LOGBUF):
        r = await L.handle_lxmf(None, {"id": 0, "peer": "a" * 32, "text": "where bot", "name": "Ken_p"})
    ok(r.startswith("One: ") and " km at " in r and "| you: phone" in r, "where bot from Sideband", r)
    r, _ = await lx("where Bob", peer="d" * 32, name="Dora_p")
    ok(not r or "Bob" not in r, "a Sideband guest gets nothing about Bob", r)

    r, _ = await dm("Owner", "peer places Nobody on"); ok("No peer 'Nobody'" in r, "peer places: unknown peer", r)
    r, _ = await dm("Owner", "peer"); ok("peer places TAG on|off" in r, "peer: usage lists places", r)

    # --- airtime command (owner) ---
    r, _ = await dm("Owner", "airtime"); ok(r.startswith("Airtime last 10 min:") and "of 60s" in r and "each person 20s" in r, "airtime: the radio's use", r)
    r, _ = await dm("Owner", "airtime Bob 45"); ok("limit 45s (their own)" in r and db.get(f"user:{bob[:12]}", "airtime_s") == "45", "airtime Bob 45: their own limit", r)
    r, _ = await dm("Owner", "airtime Bob default"); ok("limit 20s (default)" in r and db.get(f"user:{bob[:12]}", "airtime_s") is None, "airtime Bob default", r)
    r, _ = await dm("Bob", "airtime"); ok("is for the owner" in r, "users can't use it", r)

    # --- the radio gone: owners told over Sideband; DB size in the report ---
    db.set("lxmf", "owner_address", "a" * 32, "t")
    def notes(): return [t_ for (t_,) in db.state.execute("SELECT m.text FROM messages m JOIN deliveries d ON d.message_id = m.id"
                                                          " JOIN users u ON u.id = d.recipient_id WHERE u.lxmf_hash = ? AND m.log_kind = 'report' ORDER BY m.created_at", ("a" * 32,))]
    t0 = time.time()
    with contextlib.redirect_stdout(LOGBUF):
        L.radio_down_check(t0); L.radio_down_check(t0 + 300)
    ok(notes() == [], "radio gone 5 min: nobody told yet")
    with contextlib.redirect_stdout(LOGBUF):
        L.radio_down_check(t0 + 660); L.radio_down_check(t0 + 1200)
    ok(len(notes()) == 1 and "radio has been gone 11 min" in notes()[0] and len(notes()[0].encode()) <= 150,
       "after 10 min: the LXMF owner is told once", notes())
    with contextlib.redirect_stdout(LOGBUF):
        L.radio_up()
    ok(len(notes()) == 2 and "radio is back after" in notes()[1], "back: they're told", notes()[-1:])
    with contextlib.redirect_stdout(LOGBUF):
        L.radio_up(); L.radio_down_check(t0 + 2000)
    ok(len(notes()) == 2 and L._radio_down_since == t0 + 2000, "no repeat; a new outage starts its own clock")

    # --- the clock (backlog B3 F0): unsynced for 10 min -> owners told once (Sideband and radio), and when back ---
    def owner_notes(): return [t_ for (t_,) in db.state.execute("SELECT m.text FROM messages m JOIN deliveries d ON d.message_id = m.id"
                                                                " JOIN users u ON u.id = d.recipient_id WHERE u.pubkey = ? AND m.log_kind = 'report'"
                                                                " ORDER BY m.created_at", (KEYS["Owner"],))]
    real_status, n_lx, n_mc = L.clock.status, len(notes()), len(owner_notes())
    L.clock.status = lambda fresh=False: (False, "not synced (test)")
    with contextlib.redirect_stdout(LOGBUF):
        L.clock_watch(1000.0); L.clock_watch(1300.0)
    ok(len(notes()) == n_lx and "clock: not synced (test); shared (group-wide) changes wait for it" in LOGBUF.getvalue(),
       "clock unsynced 5 min: logged, nobody told yet")
    # the PC has no /proc or /sys: fixed readings (as test_lxmf); the fake radio has no battery
    L.cpu_temp_c = lambda: 45.0; L.uptime_text = lambda: "1h 2m"; L.load_1m = lambda: "0.10"
    L.mem_available_mb = lambda: 200; L.disk_used_pct = lambda: 20; L.throttled = lambda: "0x0"
    async def _bat(): return types.SimpleNamespace(type=EventType.ERROR, payload={})
    R.get_bat = _bat
    st = await L.status_text(mc)
    ok(st.endswith("clock NOT synced"), "status / report says so", st[-40:])
    with contextlib.redirect_stdout(LOGBUF):
        L.clock_watch(1000.0 + 601); L.clock_watch(1000.0 + 900)
    ok(len(notes()) == n_lx + 1 and "clock not synced for 10 min" in notes()[-1] and "internet" in notes()[-1]
       and len(owner_notes()) == n_mc + 1, "after 10 min: owners told once, on Sideband and over the radio", notes()[-1:])
    L.clock.status = lambda fresh=False: (True, "synced 0m ago")
    with contextlib.redirect_stdout(LOGBUF):
        L.clock_watch(2000.0); L.clock_watch(2100.0)
    ok(len(notes()) == n_lx + 2 and "Clock synced again" in notes()[-1] and "clock NOT" not in await L.status_text(mc),
       "synced again: told once, status clean", notes()[-1:])
    db.set("bot", "clock_alert_min", "0", "t")
    L.clock.status = lambda fresh=False: (False, "not synced (test)")
    with contextlib.redirect_stdout(LOGBUF):
        L.clock_watch(3000.0); L.clock_watch(9000.0)
    ok(len(notes()) == n_lx + 2, "[bot] clock_alert_min 0: never told")
    L.clock.status = real_status; L.clock_watch(); db.set("bot", "clock_alert_min", "10", "t")
    L.radio_up(); n_before = len(notes())
    saved = L.had_radio
    L.had_radio = lambda: False
    with contextlib.redirect_stdout(LOGBUF):
        L.radio_down_check(t0); L.radio_down_check(t0 + 3600)
    L.had_radio = saved; L.radio_up()
    ok(len(notes()) == n_before, "a bot that never had a radio (Two today) isn't alarmed about it")
    ok(L.db_size_mb() > 0, "database size for the report")

    # --- web: locate, Seen, Person ---
    oid = db.state.execute("SELECT id FROM users WHERE pubkey = ?", (KEYS["Owner"],)).fetchone()[0]
    bid = db.state.execute("SELECT id FROM users WHERE pubkey = ?", (bob,)).fetchone()[0]
    for u in (oid, bid):
        webauth.invite(db, u, "t"); db.state.execute("UPDATE web_accounts SET username = 'u' || user_id, state = 'active' WHERE user_id = ?", (u,))
    rid, _ = webtalk.request(db, oid, "locate", bob, "")
    with contextlib.redirect_stdout(LOGBUF):
        await L.web_actions_step(mc); await asyncio.sleep(0.3)
    a_ = webtalk.get(db, rid)
    ok(a_["state"] == "done" and "Asked Bob" in a_["result"] and R.asked[-1] == "Bob", "web 'ask their radio now': the listener asks", a_["result"])
    rid, _ = webtalk.request(db, bid, "locate", KEYS["Carol"], "")
    with contextlib.redirect_stdout(LOGBUF):
        await L.web_actions_step(mc)
    ok(webtalk.get(db, rid)["state"] == "refused", "a user can't ask for someone's position")
    db.state.execute("DELETE FROM user_tags WHERE user_id = ? AND tag LIKE 'share_location%'", (cid,))
    rid, _ = webtalk.request(db, oid, "locate", KEYS["Carol"], "")
    with contextlib.redirect_stdout(LOGBUF):
        await L.web_actions_step(mc)
    a_ = webtalk.get(db, rid)
    ok(a_["state"] == "refused" and "don't share" in a_["result"], "...nor an owner for someone who doesn't share", a_["result"])
    try:
        import flask  # noqa: F401
    except ImportError:
        print("NOTE flask isn't installed here: page tests skipped"); task.cancel(); print(f"\n{sum(res)}/{len(res)} passed"); return
    from web.app import app
    app.config["TESTING"] = True
    co = app.test_client(); co.set_cookie("rc_session", webauth.start_session(db, oid)[0])
    cb = app.test_client(); cb.set_cookie("rc_session", webauth.start_session(db, bid)[0])
    places.record(db, KEYS["Carol"], 45.3, 10.3, "advert")
    body = (await asyncio.to_thread(lambda: co.get("/seen"))).get_data(as_text=True)
    ok("Last place" in body and "📍 " + places.grid(45.05, 10.05) in body and re.search(r"\d+\.\d km at \d+ deg", body)
       and "no position for you" not in body, "Seen: last place, distance and heading from the signed-in owner", re.findall(r"📍 \w+", body))
    ok("📍 " + places.grid(45.3, 10.3) not in body and "doesn't share their location" in body, "Seen: someone who doesn't share shows no place")
    body = (await asyncio.to_thread(lambda: co.get(f"/people/{bid}"))).get_data(as_text=True)
    ok("📍 Places" in body and "openstreetmap.org/?mlat=45.05000" in body and "Ask their radio now" in body and "262 m" in body
       and "From you" in body and " deg " in body and "location sharing: searchteam" in body,
       "Person: stays with map links, altitude, from you, the ask button")
    body = (await asyncio.to_thread(lambda: co.get(f"/people/{cid}"))).get_data(as_text=True)
    ok("doesn't share their location with you" in body and "45.30000" not in body and "Ask their radio now" not in body,
       "Person: no places and no ask button for someone who doesn't share", )
    db.state.execute("DELETE FROM positions WHERE pubkey = ?", (KEYS["Owner"],))
    body = (await asyncio.to_thread(lambda: co.get("/seen"))).get_data(as_text=True)
    ok("no position for you" in body and "📍 " + places.grid(45.05, 10.05) in body and not re.search(r"\d+\.\d km at \d+ deg", body),
       "Seen with no position for the owner: grids only, and how to get one")
    ok((await asyncio.to_thread(lambda: cb.get(f"/people/{bid}"))).status_code == 403
       and (await asyncio.to_thread(lambda: cb.get("/seen"))).status_code == 403, "users can't see places (owners only)")
    task.cancel()
    print(f"\n{sum(res)}/{len(res)} passed")
asyncio.run(main())
