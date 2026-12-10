"""Playback: last / days / stop, caps, packing, rights, rate limit, late prefix.

Run: python tests/test_playback.py   (or python tests/run_tests.py for all)
Uses a fake radio and a throwaway ROBOCORE_DATA folder; never touches real data.
"""
import os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("ROBOCORE_DATA", tempfile.mkdtemp(prefix="robocore-test-"))
import asyncio, os, sys, time, types
from meshcore import EventType
from robodb import RoboDB
from delivery import DeliveryEngine, short_time
import playback as P

db = RoboDB(log=lambda m: None); assert db.open()
db.set("federation", "near_h", "0", "t")  # the near_h rule is tested in test_engine
db.sync_radio("RoboCore-One", "/dev/x", {})
chans = {0: "Public", 1: "#test", 2: "Geeks", 3: "#quiet"}
db.sync_channels(chans)
db.set("channel:#quiet", "logged", "no", "t")
find = lambda a: next(((i, n) for i, n in chans.items() if n.lower() in (a.lower(), "#" + a.lower().lstrip("#"))), None)
now = int(time.time())
for i in range(600):   # #test: 600 messages over the last 20 days
    db.event("chan", "in", channel="#test", peer_name=f"user{i%5}", text=f"message {i}", ts=now - (600 - i) * 2880 + 5)  # +5 s: not on a day boundary
db.event("chan", "in", channel="Geeks", peer_name="Ann", text="secret geek talk", ts=now - 60)
for i in range(3): db.remember("#quiet", "Zed", f"ram {i}")
E = DeliveryEngine(db, print, lambda *a, **k: None)
ok_all = []
def ok(c, m): print(("PASS " if c else "FAIL ") + m); ok_all.append(bool(c))
ann = E.user_id("a"*64, "Ann"); bob = E.user_id("b"*64, "Bob")
req = lambda mode, text, role="user", uid=bob: P.request(db, mode=mode, words=text.split(), find_channel=find, role=role, user_id=uid)

p = req("last", "#test"); ok(p.shown == 10 and "last 10 of 600" in p.reply, f"default 10: {p.reply!r}")
ok(p.messages[0].startswith(short_time(now - 10*2880 + 5)) and "user0: message 590" in p.messages[0], f"oldest first, time + name: {p.messages[0].splitlines()[0]!r}")
ok(all(len(m.encode()) <= 150 for m in p.messages), "every DM <= 150 bytes")
ok(len(p.messages) < 10, f"packed: 10 lines in {len(p.messages)} DMs")
ok(p.messages[-1].endswith("end of #test (10)"), "footer at the end")
p = req("last", "test 250"); ok(p.shown == 250, f"explicit 250 honoured ({p.shown})")
p = req("last", "#test 900"); ok(p.shown == 500 and "500 is the most" in p.reply, f"900 -> 500 with note: {p.reply!r}")
p = req("last", "#test all"); ok(p.shown == 500, "all -> keep 500")
p = req("days", "#test 2"); ok(p.shown == 60, f"days 2 -> 60 msgs ({p.shown}) {p.reply!r}")
p = req("days", "#test 7"); ok(p.shown == 100 and "newest 100 of 210" in p.reply and "days #test 7 all" in p.reply, f"days 7 capped at 100: {p.reply!r}")
p = req("days", "#test 7 all"); ok(p.shown == 210, f"days 7 all -> 210 ({p.shown})")
p = req("days", "#test 30"); ok("14 is the most" in p.reply, f"days capped at 14: {p.reply!r}")
p = req("last", "Geeks"); ok(not p.messages and "private" in p.reply, f"private: user refused: {p.reply!r}")
p = req("last", "Geeks", role="owner"); ok(p.shown == 1, "private: owner allowed")
db.state.execute("INSERT INTO channel_members (channel_id, user_id, via) SELECT id, ?, 'owner' FROM channels WHERE name='Geeks'", (ann,))
p = req("last", "Geeks", uid=ann); ok(p.shown == 1, "private: member allowed")
db.set("channel:#test", "playback", "no", "t", ) if False else db.state.execute("INSERT INTO config (topic, field, value) VALUES ('channel:#test','playback','no')")
p = req("last", "#test"); ok("off" in p.reply and not p.messages, f"playback = no: {p.reply!r}")
db.state.execute("DELETE FROM config WHERE topic='channel:#test' AND field='playback'")
p = req("last", "#quiet"); ok(p.shown == 3 and "RAM only" in p.reply, f"unlogged from RAM: {p.reply!r}")
p = req("last", ""); ok("Which channel" in p.reply, "no channel -> hint")
p = req("last", "#nope"); ok("No channel" in p.reply, "unknown channel")
p = req("last", "#test ten"); ok("Didn't understand" in p.reply, "bad number")
# long line is cut
db.event("chan", "in", channel="#test", peer_name="Long", text="x" * 140, ts=now)
p = req("last", "#test 1"); ok(p.messages[0].splitlines()[0].endswith("...") and len(p.messages[0].splitlines()[0].encode()) <= 150, "long line cut with ...")
# rate limit
for _ in range(4):
    p = req("last", "#test 1"); P.record(db, bob, p)
p = req("last", "#test 1"); ok("limit 4" in p.reply, f"rate limit: {p.reply!r}")
p = req("last", "#test 1", role="owner"); ok(p.messages, "owner not rate limited")
# queue + stop
p = req("last", "#test 100", role="owner"); rid = P.record(db, ann, p)
n = E.enqueue_many("a"*64, "Ann", p.messages, "playback", request_id=rid)
ok(n == len(p.messages), f"queued {n} playback DMs")
c = E.cancel("a"*64, "playback"); ok(c == n, f"stop cancelled {c}")
ok(db.state.execute("SELECT state FROM playback_requests WHERE id=?", (rid,)).fetchone()[0] == "stopped", "request marked stopped")

# late prefix + queue time on air
class R:
    sent = []
    def get_contact_by_key_prefix(s, p): return None
    async def send_msg(s, dst, text, timestamp=None, attempt=0):
        R.sent.append((text, timestamp)); return types.SimpleNamespace(type=EventType.MSG_SENT, payload={"expected_ack": os.urandom(4), "type": 0})
    async def reset_path(s, k): return types.SimpleNamespace(type=EventType.OK, payload={})
async def late():
    r = R(); mc = types.SimpleNamespace(commands=r, get_contact_by_key_prefix=r.get_contact_by_key_prefix)
    E.mc = mc; E.wake = asyncio.Event()
    E.enqueue("c"*64, "Cat", "Report: fresh", "report")
    E.enqueue("c"*64, "Cat", "Report: old one", "report")
    E.enqueue("d"*64, "Dee", "playback line", "playback")
    old = now - 3600
    db.state.execute("UPDATE deliveries SET created_at=? WHERE message_id IN (SELECT id FROM messages WHERE text IN ('Report: old one','playback line'))", (old,))
    db.state.execute("UPDATE deliveries SET state='cancelled' WHERE state IN ('queued') AND recipient_id NOT IN (SELECT id FROM users WHERE pubkey IN (?,?))", ("c"*64, "d"*64))
    for did in [r[0] for r in db.state.execute("SELECT id FROM deliveries WHERE state='queued' ORDER BY id")]:
        await E.send(did)
    print("   sent:", R.sent)
    fresh = [x for x in R.sent if x[0] == "Report: fresh"]
    oldm = [x for x in R.sent if x[0].endswith("Report: old one")]
    pb = [x for x in R.sent if x[0] == "playback line"]
    ok(fresh and abs(fresh[0][1] - now) < 5, "on-time message: no prefix, timestamp = now")
    ok(oldm and oldm[0][0] == short_time(old) + " Report: old one" and oldm[0][1] == old, f"late: prefix + queue time on air {oldm}")
    ok(pb and pb[0][0] == "playback line", "playback: never prefixed")
    # a retry of the late one keeps the same text and timestamp
    did = db.state.execute("SELECT d.id FROM deliveries d JOIN messages m ON m.id=d.message_id WHERE m.text='Report: old one'").fetchone()[0]
    R.sent.clear(); await E.send(did)
    ok(R.sent[0] == oldm[0], f"retry reuses prefix and timestamp {R.sent}")
asyncio.run(late())
print(f"\n{sum(ok_all)}/{len(ok_all)} passed")
