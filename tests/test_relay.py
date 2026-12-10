"""DM relay through the listener and the real engine: names, re, away/delivered notes, receipts, limits, restart.

Run: python tests/test_relay.py   (or python tests/run_tests.py for all)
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
    L.db.set("federation", "near_h", "0", "t"); L.engine.load_settings()  # the near_h rule has its own tests (test_engine)
    for f, v in [("tick_ms", "50"), ("retry_after_s", "1"), ("flood_after_s", "1"), ("park_after_s", "1")]:
        L.db.set("delivery", f, v, "t")
    L.db.set("bot", "user_commands", "ping, info, help, me, relay, re, receipts", "t")
    L.db.set("relay", "per_hour", "7", "t")
    L.load_settings(); L.engine.load_settings(); L.db.sync_radio("RoboCore-One", "/dev/x", {})
    await L.load_channels(mc)
    CONTACTS[KEYS["Bob"]]["adv_name"] = "Bob Smith"; NAME[KEYS["Bob"]] = "Bob"
    for nm in ("Bob", "Carol", "Dave"): L.db.set_role(KEYS[nm], "Bob Smith" if nm == "Bob" else nm, "user", "t")
    L.db.user_heard(KEYS["Eve"], "Eve")  # a guest
    L.engine.on_relay = L.on_relay; L.engine.on_room_done = L.on_room_done
    task = asyncio.create_task(L.engine.run(mc)); await asyncio.sleep(0.1)
    r, m = await dm("Carol", "@Bob Smith are you on tonight?")
    ok(r == "", "sender gets no reply when delivered (ACK is enough)", r)
    ok(got("Bob", m) == ["[Carol] are you on tonight?"], "name with a space: Bob gets it", R.sent[m:])
    r, m = await dm("Bob", "re sure, 7pm"); ok(got("Carol", m) == ["[Bob Smith] sure, 7pm"], "re goes back to Carol", R.sent[m:])
    r, m = await dm("Carol", "@bob again"); ok(got("Bob", m) == ["[Carol] again"], "unique name start (@bob)", R.sent[m:])
    r, m = await dm("Carol", "@dddddddd by key"); ok(got("Dave", m) == ["[Carol] by key"], "key prefix", R.sent[m:])
    r, _ = await dm("Carol", "@Carol me"); ok("That's you" in r, "not to yourself", r)
    r, _ = await dm("Carol", "@Zed hi"); ok("don't know 'Zed'" in r, "unknown name", r)
    r, _ = await dm("Carol", "@Bob"); ok("Nothing to send" in r, "empty text", r)
    r, m = await dm("Owner", "@Dave " + "x" * 140); await settle()
    ok([t[-5:] for t in got("Dave", m)] == ["(1/2)", "(2/2)"] and all(len(t.encode()) <= 138 for t in got("Dave", m)),
       "too long for one DM: split into numbered parts, in order", got("Dave", m))
    r, _ = await dm("Owner", "@Dave " + "word " * 120); ok("Too long" in r and "at most 4 parts" in r, "more than max_parts: refused", r)
    del CONTACTS[KEYS["Frank"]]; L.db.user_heard(KEYS["Frank"], "Frank")
    r, _ = await dm("Carol", "@Frank hi"); ok(r == "", "off the radio but known: accepted (put back when sent)", r)
    await settle(); ok(got("Frank")[-1:] == ["[Carol] hi"], "and Frank gets it", R.sent[-2:])
    r, m = await dm("Carol", "@Eve hello guest"); ok(got("Eve", m) == ["[Carol] hello guest"], "guests can receive", R.sent[m:])
    r, _ = await dm("Eve", "@Carol hi back"); ok(r == "", "guests can't send (ignored)", r)
    # away -> held note -> delivered note
    R.deaf = {"Dave"}
    r, m = await dm("Carol", "@Dave ping me when back")
    await asyncio.sleep(4); await settle()
    ok(any("Dave is away" in t for t in got("Carol", m)), "sender told Dave is away", got("Carol", m))
    r, m2 = await dm("Carol", "@Dave second one"); await asyncio.sleep(0.5)
    ok(not any("Dave is away" in t for t in got("Carol", m2)), "no second 'away' note within the hour", got("Carol", m2))
    R.deaf = set(); mark = len(R.sent)
    await dm("Dave", "ping")
    ok([t for t in got("Dave", mark) if t.startswith("[Carol]")] == ["[Carol] ping me when back", "[Carol] second one"], "Dave heard: both, in order", got("Dave", mark))
    await settle(); await asyncio.sleep(0.3)
    ok(any(t.startswith("Delivered to Dave") and "(was held)" in t and "ping me when back" in t for t in got("Carol", mark)), "sender told when the held one got through", got("Carol", mark))
    # receipts
    r, _ = await dm("Bob", "receipts"); ok("Receipts off" in r, "receipts default off", r)
    r, _ = await dm("Bob", "receipts on"); ok("Receipts on" in r, "receipts on", r)
    r, m = await dm("Bob", "@Carol with receipt"); await settle(); await asyncio.sleep(0.3)
    ok(any(t.startswith("Delivered to Carol") and "with receipt" in t for t in got("Bob", m)), "receipt for an ordinary delivery", got("Bob", m))
    r, m = await dm("Bob", "@Carol " + " ".join(f"w{i:03d}" for i in range(40))); await settle(); await asyncio.sleep(0.3)
    notes = [t for t in got("Bob", m) if t.startswith("Delivered")]
    ok(len(got("Carol", m)) == 2 and len(notes) == 1 and "(2 parts)" in notes[0] and "w000" in notes[0],
       "a split relay: one receipt, when the last part arrives", (got("Carol", m), notes))
    # rate limit (7/hour for the test); Carol has sent 7
    r, _ = await dm("Carol", "@Bob one more"); ok("relays this hour (limit 7)" in r, "per-hour limit", r)
    r, m = await dm("Owner", "@Bob owner unlimited"); ok(got("Bob", m) == ["[Owner] owner unlimited"], "owner not limited", R.sent[m:])
    # blocked + ban all
    L.db.set_role(KEYS["Dave"], "Dave", "blocked", "t")
    r, _ = await dm("Bob", "@Dave hi"); ok("can't reach Dave" in r, "no relay to blocked people", r)
    L.db.set_role(KEYS["Dave"], "Dave", "user", "t")
    r, _ = await dm("Owner", "ban Bob all"); r, _ = await dm("Bob", "@Dave hi"); ok("banned" in r, "banned-from-everything can't relay", r)
    r, _ = await dm("Owner", "unban Bob")
    # Bob's re now: last relayed to him was Owner
    r, m = await dm("Bob", "re thanks"); ok(got("Owner", m) and got("Owner", m)[-1] == "[Bob Smith] thanks", "re follows the latest sender", R.sent[m:])
    # restart while a relay is parked: a new engine (as after a reboot) on the same DB
    R.deaf = {"Dave"}
    r, m = await dm("Owner", "@Dave across a restart")
    await asyncio.sleep(4); await settle()
    ok(L.db.state.execute("SELECT count(*) FROM deliveries WHERE state='parked'").fetchone()[0] >= 1, "relay parked in the DB")
    task.cancel()
    from delivery import DeliveryEngine
    L.engine = DeliveryEngine(L.db, L.log, L.msglog)
    L.engine.load_settings(); L.engine.on_relay = L.on_relay; L.engine.on_room_done = L.on_room_done
    task = asyncio.create_task(L.engine.run(mc)); await asyncio.sleep(0.3)
    R.deaf = set(); mark = len(R.sent)
    await dm("Dave", "ping"); await settle(); await asyncio.sleep(0.3)
    ok("[Owner] across a restart" in got("Dave", mark), "after the restart Dave is heard and gets it", got("Dave", mark))
    ok(any("Delivered to Dave" in t and "across a restart" in t for t in got("Owner", mark)), "and the sender is told", got("Owner", mark))
    task.cancel()
    print(f"\n{sum(res)}/{len(res)} passed")
asyncio.run(main())
