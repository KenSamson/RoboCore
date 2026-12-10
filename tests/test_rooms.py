"""Rooms through the listener and the real engine: fan-out, places, held members, catch-up, summaries, admin.

Run: python tests/test_rooms.py   (or python tests/run_tests.py for all)
Uses a fake radio and a throwaway ROBOCORE_DATA folder; never touches real data.
"""
import os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("ROBOCORE_DATA", tempfile.mkdtemp(prefix="robocore-test-"))
import asyncio, os, sys, types, io, contextlib, time
from meshcore import EventType
import listener as L
KEYS = {"Owner": "0ef56ae89e98" + "a"*52, "Bob": "b"*64, "Carol": "c"*64, "Dave": "d"*64,
        "Eve": "e"*64, "Frank": "f"*64}
NAME = {k: n for n, k in KEYS.items()}
CONTACTS = {k: {"adv_name": n, "public_key": k, "type": 1} for n, k in KEYS.items()}
slots = {0: "Public", 1: "#test"}
class Radio:
    def __init__(s): s.sent=[]; s.deaf=set(); s.n=0
    def get_contact_by_key_prefix(s, p):
        return next((c for k, c in CONTACTS.items() if k.startswith(p.lower())), None)
    async def get_channel(s, i):
        if i >= 8: return types.SimpleNamespace(type=EventType.ERROR, payload="x")
        return types.SimpleNamespace(type=EventType.CHANNEL_INFO, payload={"channel_name": slots.get(i, "")})
    async def send_msg(s, dst, text, timestamp=None, attempt=0):
        k = dst if len(dst) == 64 else next(k for k in KEYS.values() if k.startswith(dst))
        s.sent.append((NAME[k], text)); s.n += 1; code = s.n.to_bytes(4, "big")
        if NAME[k] not in s.deaf:
            asyncio.get_running_loop().call_later(0.05, L.engine.on_ack, code.hex(), 50)
        return types.SimpleNamespace(type=EventType.MSG_SENT, payload={"expected_ack": code, "type": 0})
    async def reset_path(s, k): return types.SimpleNamespace(type=EventType.OK, payload={})
R = Radio()
mc = types.SimpleNamespace(commands=R, contacts=CONTACTS, get_contact_by_key_prefix=R.get_contact_by_key_prefix)
LOGBUF = io.StringIO(); n = 0
def got(name, since=0): return [t for who, t in R.sent[since:] if who == name]
async def settle(t=20):
    t0 = time.time()
    while time.time() - t0 < t:
        busy = L.db.state.execute("SELECT count(*) FROM deliveries d JOIN users u ON u.id=d.recipient_id WHERE d.state IN ('queued','inflight') AND u.parked = 0").fetchone()[0]
        if not busy: return
        await asyncio.sleep(0.05)
    raise AssertionError("queue didn't settle")
async def dm(who, text):
    global n; n += 1; mark = len(R.sent)
    with contextlib.redirect_stdout(LOGBUF):
        await L.handle_message(mc, types.SimpleNamespace(payload={"pubkey_prefix": KEYS[who][:12], "text": text, "sender_timestamp": n}))
        await settle()
    return " // ".join(got(who, mark)), mark
res = []
def ok(c, m, g=""): print(("PASS " if c else "FAIL ") + m + (f"\n     {g!r}" if g != "" else "")); res.append(bool(c))
async def main():
    L.db.open(); L.db.set("logging", "tsv", "no", "t"); L.db.set("statrep", "remind_h", "0", "t")  # reminders: test_statrep
    for f, v in [("tick_ms", "50"), ("retry_after_s", "1"), ("flood_after_s", "1"), ("park_after_s", "1")]:
        L.db.set("delivery", f, v, "t")
    L.db.set("bot", "user_commands", "ping, info, help, me, join, leave, last, days, stop, post, rooms, who, use, mute", "t")
    L.db.set("bot", "welcome_on_allow", "no", "t")
    L.load_settings(); L.engine.load_settings(); L.db.sync_radio("RoboCore-One", "/dev/x", {})
    await L.load_channels(mc)
    for nm in ("Bob", "Carol", "Dave", "Eve", "Frank"): L.db.set_role(KEYS[nm], nm, "user", "t")
    L.engine.on_room_done = L.on_room_done
    task = asyncio.create_task(L.engine.run(mc))
    await asyncio.sleep(0.1)
    r, _ = await dm("Owner", "radd lobby"); ok("Room lobby created" in r, "owner creates a room", r)
    r, _ = await dm("Owner", "radd test"); ok("already a channel" in r, "room name can't clash with a channel", r)
    r, _ = await dm("Bob", "radd mine"); ok("for the owner" in r, "radd is owner-only", r)
    for p in ("Bob", "Carol", "Dave"):
        r, _ = await dm(p, "join lobby")
    ok("You're in lobby (4 members)" in r, "people join (owner + 3)", r)
    r, m = await dm("Bob", ">lobby hello all")
    ok(r == "", "author gets no reply (the radio ACK is enough)", r)
    ok(all(got(p, m) == ["[lobby] Bob: hello all"] for p in ("Carol", "Dave", "Owner")), "post reaches every other member", R.sent[m:])
    cur = dict(L.db.state.execute("SELECT u.name, m.last_delivered_seq FROM room_members m JOIN users u ON u.id=m.user_id").fetchall())
    ok(cur == {"RadioManAlpha": 1, "Bob": 1, "Carol": 1, "Dave": 1} or set(cur.values()) == {1}, "everyone's place moved to #1", cur)
    # Dave away: parked, Bob told, then Dave heard -> gets it
    R.deaf = {"Dave"}
    r, m = await dm("Bob", ">lobby second")
    await asyncio.sleep(4); await settle()
    ok(any("lobby #2: 2/3 delivered (Dave held)" in t for t in got("Bob", m)), "author told who's held", got("Bob", m))
    ok(L.db.state.execute("SELECT parked FROM users WHERE name='Dave'").fetchone()[0] == 1, "Dave parked")
    r, m = await dm("Carol", ">lobby third while Dave away")
    ok("[lobby] Carol: third while Dave away" not in got("Dave", m), "nothing sent to parked Dave")
    R.deaf = set(); mark = len(R.sent)
    r, _ = await dm("Dave", "ping")
    dave = got("Dave", mark)
    ok("[lobby] Bob: second" in dave and "[lobby] Carol: third while Dave away" in dave and dave.index("[lobby] Bob: second") < dave.index("[lobby] Carol: third while Dave away"), "Dave heard: both posts, in order", dave)
    ok(L.db.state.execute("SELECT last_delivered_seq FROM room_members m JOIN users u ON u.id=m.user_id WHERE u.name='Dave'").fetchone()[0] == 3, "Dave's place now #3")
    # use: plain text posts; commands still work
    r, _ = await dm("Carol", "use lobby"); ok("Plain text now posts to lobby" in r, "use lobby", r)
    r, m = await dm("Carol", "just typing here"); ok("[lobby] Carol: just typing here" in got("Bob", m), "plain text posted to current room", R.sent[m:])
    r, _ = await dm("Carol", "ping"); ok(r.startswith("pong"), "commands still commands", r)
    r, _ = await dm("Carol", "use -"); ok("commands again" in r, "use - stops", r)
    r, _ = await dm("Carol", "blah"); ok("Unknown" in r, "plain text is a command again", r)
    r, m = await dm("Bob", ">lobby " + " ".join(f"w{i:03d}" for i in range(40)))
    parts = [t for t in got("Carol", m) if t.startswith("[lobby] Bob:")]
    ok(len(parts) == 2 and parts[0].endswith("(1/2)") and parts[1].endswith("(2/2)") and all(len(t.encode()) <= 138 for t in parts)
       and " ".join(t.split(": ", 1)[1].rsplit(" (", 1)[0] for t in parts) == " ".join(f"w{i:03d}" for i in range(40)),
       "too long for one DM: two numbered posts, in order, nothing lost", parts)
    seqs = [q for (q,) in L.db.state.execute("SELECT seq FROM room_posts p JOIN rooms r ON r.id=p.room_id WHERE r.name='lobby' AND p.text LIKE '% (_/2)' ORDER BY seq")]
    ok(len(seqs) == 2 and seqs[1] == seqs[0] + 1, "each part is a post of its own (next numbers)", seqs)
    r, _ = await dm("Bob", ">lobby " + "word " * 120); ok("Too long for lobby" in r and "at most 4 parts" in r, "more than max_parts: refused", r)
    r, _ = await dm("Eve", ">lobby hi"); ok("not in lobby" in r, "non-member can't post", r)
    # password, invite, reader
    r, _ = await dm("Owner", "rpw lobby s3cret"); ok("password set" in r, "rpw", r)
    r, _ = await dm("Eve", "join lobby"); ok("needs its password" in r, "password needed", r)
    r, _ = await dm("Eve", "join lobby nope"); ok("Wrong password" in r, "wrong password", r)
    r, _ = await dm("Eve", "join lobby s3cret"); ok("You're in lobby" in r, "right password", r)
    r, _ = await dm("Owner", "rset lobby invite on"); ok("invite on" in r, "invite-only on", r)
    r, _ = await dm("Frank", "join lobby s3cret"); ok("invite-only" in r, "invite-only refuses join", r)
    r, _ = await dm("Owner", "member add lobby Frank reader"); ok("Frank added to lobby as reader" in r, "owner adds a reader", r)
    r, _ = await dm("Frank", ">lobby can I?"); ok("can read lobby but not post" in r, "reader can't post", r)
    # leave + catch-up
    r, _ = await dm("Carol", "leave lobby"); ok("You left lobby" in r, "leave", r)
    await dm("Bob", ">lobby missed one"); await dm("Dave", ">lobby missed two")
    r, m = await dm("Owner", "member add lobby Carol")
    carol = got("Carol", m)
    ok("2 missed post(s) coming" in r and carol == ["[lobby] Bob: missed one", "[lobby] Dave: missed two"], "rejoin catches up from her place", (r, carol))
    # mute
    r, _ = await dm("Dave", "mute lobby 1h"); ok("muted until" in r, "mute", r)
    r, m = await dm("Bob", ">lobby while muted"); ok(not got("Dave", m), "muted member not sent posts")
    r, _ = await dm("Dave", "mute lobby off"); ok("unmuted" in r, "unmute", r)
    # look
    r, m = await dm("Bob", "last lobby 3")
    ok("lobby: last 3 of" in r and any("Bob: while muted" in t and "end of lobby (3)" in t for t in got("Bob", m)), "last lobby 3 (playback from room_posts)", got("Bob", m))
    r, _ = await dm("Eve", "last lobby 2"); ok("last 2" in r, "member playback", r)
    r, _ = await dm("Bob", "rooms"); ok("lobby * (6, pw, invite)" in r, "rooms list", r)
    r, _ = await dm("Bob", "who lobby"); ok("Owner (owner)" in r and "Frank (reader)" in r, "who", r)
    r, _ = await dm("Bob", "info lobby"); ok(r.startswith("room lobby: 6 members"), "info lobby", r)
    r, _ = await dm("Bob", "me"); ok("rooms lobby" in r, "me shows rooms", r)
    # ban / kick / close
    r, _ = await dm("Owner", "ban Bob lobby 1d noise"); ok("banned from lobby" in r, "ban from a room", r)
    r, _ = await dm("Bob", ">lobby still here?"); ok("not in lobby" in r or "banned" in r, "banned can't post", r)
    r, _ = await dm("Bob", "join lobby s3cret"); ok("banned from lobby" in r, "banned can't rejoin", r)
    r, _ = await dm("Bob", "last lobby 2"); ok("banned" in r, "banned can't replay", r)
    r, _ = await dm("Owner", "unban Bob lobby"); ok("lifted" in r, "unban room", r)
    r, _ = await dm("Owner", "kick Eve lobby"); ok("Eve removed from lobby" in r, "kick", r)
    r, _ = await dm("Owner", "rdel lobby"); ok("Room lobby closed" in r, "close room", r)
    r, _ = await dm("Dave", ">lobby hello?"); ok("No room lobby" in r, "closed room refuses posts", r)
    r, _ = await dm("Owner", "radd lobby"); ok("reopened (4 members)" in r, "reopen keeps members", r)
    # restart-safe: deliveries/posts are in the DB
    ok(L.db.state.execute("SELECT count(*) FROM room_posts").fetchone()[0] == 9, "posts kept in room_posts (2 are the parts of a split post)")
    logtext = LOGBUF.getvalue()
    ok("s3cret" not in logtext, "room password never logged")
    task.cancel()
    print(f"\n{sum(res)}/{len(res)} passed")
asyncio.run(main())
