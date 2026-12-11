"""Delivery engine: round robin, priorities, retry ladder, parking, resume, late ACKs, expiry.

Run: python tests/test_engine.py   (or python tests/run_tests.py for all)
Uses a fake radio and a throwaway ROBOCORE_DATA folder; never touches real data.
"""
import os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("ROBOCORE_DATA", tempfile.mkdtemp(prefix="robocore-test-"))
import asyncio, os, sys, time, types
from meshcore import EventType
from robodb import RoboDB
from delivery import DeliveryEngine
import tier

LOG = []
def log(m): LOG.append(m); print("   log:", m)
OUT = []
def msglog(d, k, peer, key, text, info="", **ev): OUT.append((d, k, peer, text, info)); print(f"   {d} {k:8} {peer:6} {text[:28]!r:32} {info}")

KEYS = {n: (c * 64) for n, c in [("Bob", "b"), ("Carol", "c"), ("Dave", "d"), ("Owner", "0")]}
class Radio:
    def __init__(s): s.sent=[]; s.ackers=set(); s.fail=set(); s.n=0; s.engine=None; s.resets=[]
    def get_contact_by_key_prefix(s, p):
        for n,k in KEYS.items():
            if k.startswith(p): return {"adv_name": n, "public_key": k}
    async def send_msg(s, dst, text, timestamp=None, attempt=0):
        name = next(n for n,k in KEYS.items() if k==dst)
        s.sent.append((name, text, timestamp, attempt))
        if name in s.fail: return types.SimpleNamespace(type=EventType.ERROR, payload="radio busy")
        s.n += 1; code = s.n.to_bytes(4,"big")
        if name in s.ackers:
            asyncio.get_running_loop().call_later(0.3, s.engine.on_ack, code.hex(), 300)
        return types.SimpleNamespace(type=EventType.MSG_SENT, payload={"expected_ack": code, "type": 1 if attempt==2 else 0})
    async def reset_path(s, k):
        s.resets.append(k); return types.SimpleNamespace(type=EventType.OK, payload={})
R = Radio(); mc = types.SimpleNamespace(commands=R, get_contact_by_key_prefix=R.get_contact_by_key_prefix)

db = RoboDB(log=lambda m: None); assert db.open()
db.set("federation", "near_h", "0", "t")  # off for the old cases; the rule is tested at the end
for f,v in [("tick_ms","200"),("retry_after_s","1"),("flood_after_s","1"),("park_after_s","1")]:
    db.set("delivery", f, v, "test")
E = DeliveryEngine(db, log, msglog); R.engine = E
def q(n, t, kind="reply"): assert E.enqueue(KEYS[n], n, t, kind)
def states(): return dict(db.state.execute("SELECT state, count(*) FROM deliveries GROUP BY state").fetchall())

async def until(cond, timeout=15):
    t=time.time()
    while not cond():
        if time.time()-t > timeout: raise AssertionError("timeout")
        await asyncio.sleep(0.05)

async def main():
    ok = lambda c, m: print(("PASS " if c else "FAIL ") + m) or c
    res = []
    task = asyncio.create_task(E.run(mc))
    # 1. round robin + one in flight per person + priority
    R.ackers = {"Bob", "Carol", "Dave"}
    for i in range(5): q("Bob", f"playback {i}", "playback")
    q("Carol", "carol reply"); q("Dave", "dave reply"); q("Dave", "dave reply 2")
    await until(lambda: states().get("acked", 0) == 8)
    order = [(n, t) for n, t, *_ in R.sent]
    print("   order:", order)
    res.append(ok(order[0][0] in ("Carol","Dave") and order[1][0] in ("Carol","Dave"), "replies (prio 0) before the playback backlog"))
    res.append(ok([t for n,t in order if n=="Bob"] == [f"playback {i}" for i in range(5)], "Bob's messages in order"))
    res.append(ok(all(a==0 for *_,a in R.sent), "no retries when ACKed"))
    gaps=[]
    # 2. ladder -> park -> heard -> resume
    R.sent.clear(); R.ackers = set()
    q("Bob", "will be parked", "dm"); q("Bob", "second, waits", "dm")
    await until(lambda: states().get("parked", 0) == 1, 20)
    att = [(t, a) for n,t,ts,a in R.sent]
    res.append(ok(att == [("will be parked",0),("will be parked",1),("will be parked",2)], f"ladder attempts 0,1,2 {att}"))
    res.append(ok(len({ts for *_,ts,_ in R.sent}) == 1, "same timestamp on every attempt"))
    res.append(ok(len(R.resets) == 1, "path reset before the flood attempt"))
    res.append(ok(any(k=="noack" for _,k,*_ in OUT), "noack logged"))
    res.append(ok(db.state.execute("SELECT parked FROM users WHERE pubkey=?", (KEYS["Bob"],)).fetchone()[0]==1, "Bob parked"))
    # others still flow while Bob is parked
    R.sent.clear(); R.ackers={"Carol"}
    q("Carol", "carol while bob parked"); q("Bob", "bob queued while parked", "dm")
    await until(lambda: any(n=="Carol" for n,*_ in R.sent)); await asyncio.sleep(1)
    res.append(ok(not any(n=="Bob" for n,*_ in R.sent), "nothing sent to parked Bob; Carol unaffected"))
    # heard again -> resumes in order
    R.ackers={"Bob"}; R.sent.clear()
    E.heard(KEYS["Bob"][:12])
    await until(lambda: states().get("parked",0)==0 and not db.state.execute("SELECT 1 FROM deliveries WHERE recipient_id=(SELECT id FROM users WHERE pubkey=?) AND state IN ('queued','inflight')",(KEYS["Bob"],)).fetchone())
    res.append(ok([t for n,t,*_ in R.sent] == ["will be parked","second, waits","bob queued while parked"], f"resumed in order {[t for n,t,*_ in R.sent]}"))
    # 3-4 are full-only (tests/tier.py): about 20 s of ACK timeouts; each ends with nothing queued
    if tier.FULL:
        # 3. stale reply dropped on resume; late ACK unparks
        R.ackers=set(); R.sent.clear()
        E.stale_reply_s = 0
        q("Dave", "old reply")
        await until(lambda: states().get("parked",0)==1, 20)
        q("Dave", "a dm for later", "dm")
        await asyncio.sleep(1.2)  # created_at must be older than the cutoff (0 s, whole seconds)
        R.ackers={"Dave"}; R.sent.clear()
        E.heard(KEYS["Dave"])
        await until(lambda: states().get("queued",0)==0 and states().get("inflight",0)==0)
        res.append(ok([t for n,t,*_ in R.sent]==["a dm for later"], f"stale reply dropped, dm sent {[t for n,t,*_ in R.sent]}"))
        E.stale_reply_s = 900
        R.ackers=set(); R.sent.clear()
        q("Carol", "late ack test", "dm")
        await until(lambda: states().get("parked",0)==1, 20)
        first_code = db.state.execute("SELECT ack_codes FROM deliveries WHERE state='parked'").fetchone()[0].split()[0]
        E.on_ack(first_code, 999)
        await asyncio.sleep(0.3)
        res.append(ok(states().get("parked",0)==0 and db.state.execute("SELECT parked FROM users WHERE pubkey=?", (KEYS["Carol"],)).fetchone()[0]==0, "late ACK to attempt 1 -> delivered + unparked"))
        # 4. send error counts as an attempt
        R.fail={"Owner"}; R.sent.clear()
        q("Owner", "radio error", "report")
        await until(lambda: states().get("parked",0)==1, 20)
        res.append(ok(len(R.sent)==3, f"errors walk the ladder too ({len(R.sent)} tries)"))
        R.fail=set(); R.ackers={"Owner"}; E.heard(KEYS["Owner"])
        await until(lambda: states().get("parked",0)==0 and states().get("queued",0)==0 and states().get("inflight",0)==0)
    else:
        tier.skip("engine 3-4: stale reply on resume, late ACK unparks, send errors walk the ladder")
    # 5. restart while in flight: ACK with the old code still counts
    R.ackers=set(); E.waits=[30,30,30]
    q("Bob", "in flight at restart", "dm")
    await until(lambda: states().get("inflight",0)==1)
    task.cancel()
    code = db.state.execute("SELECT ack_code FROM deliveries WHERE state='inflight'").fetchone()[0]
    E2 = DeliveryEngine(db, log, msglog); R.engine = E2
    task = asyncio.create_task(E2.run(mc)); await asyncio.sleep(0.3)
    E2.on_ack(code, 500); await asyncio.sleep(0.3)
    res.append(ok(states().get("inflight",0)==0, "after a restart, the ACK of the earlier send is matched"))
    # 6. early ACK (arrives before MSG_SENT is processed)
    R.sent.clear()
    E2.on_ack((R.n+1).to_bytes(4,"big").hex(), 42)
    q("Dave", "early ack", "dm")
    await until(lambda: states().get("inflight",0)==0 and states().get("queued",0)==0)
    res.append(ok(OUT[-1][1]=="ack" and "early ack" in OUT[-1][3], "early ACK matched"))
    # 7. expiry + max_inflight
    R.sent.clear(); R.ackers=set(); E2.waits=[30,30,30]
    for n in ["Bob","Carol","Dave","Owner"]: q(n, f"to {n}", "dm")
    await asyncio.sleep(1.5)
    res.append(ok(len(R.sent)==3, f"max_inflight=3: {len(R.sent)} people waiting on ACK, 4th held"))
    db.state.execute("UPDATE messages SET expires_at = 1")
    E2.last_house = 0; await asyncio.sleep(0.5)
    res.append(ok(states().get("expired",0) >= 4 and not states().get("queued") and not states().get("inflight"), f"expired: {states()}"))
    # 8. spec 10.1: the radio is only used for people heard here within near_h
    db.state.execute("DELETE FROM deliveries"); E2.waits=[1,1,1]
    db.set("federation", "near_h", "24", "t"); E2.load_settings()
    KEYS["Eve"] = "e" * 64; R.ackers = {"Eve"}; R.sent.clear()
    def eve(): return db.state.execute("SELECT d.state, d.last_error FROM deliveries d JOIN users u ON u.id = d.recipient_id"
                                       " WHERE u.pubkey = ? ORDER BY d.id DESC LIMIT 1", (KEYS["Eve"],)).fetchone()
    q("Eve", "hello eve", "dm"); await asyncio.sleep(1)
    res.append(ok(eve() == ("parked", "not heard here in ever") and not R.sent, f"never heard here: parked, nothing on air {eve()}"))
    db.user_heard(KEYS["Eve"], "Eve"); E2.heard(KEYS["Eve"])
    await until(lambda: eve()[0] == "acked")
    res.append(ok([t for n, t, *_ in R.sent if n == "Eve"] == ["hello eve"], "heard (a DM): resumed and delivered"))
    old = int(time.time()) - 25 * 3600
    db.state.execute("UPDATE users SET last_heard = ? WHERE pubkey = ?", (old, KEYS["Eve"]))
    db.state.execute("UPDATE deliveries SET delivered_at = ?", (old,)); R.sent.clear()
    q("Eve", "a day later", "dm"); await asyncio.sleep(1)
    res.append(ok(eve() == ("parked", "not heard here in 24h") and not R.sent, f"last heard 25 h ago: parked {eve()}"))
    real = mc.get_contact_by_key_prefix
    mc.get_contact_by_key_prefix = lambda p: dict(real(p) or {}, last_advert=int(time.time()))
    E2.heard(KEYS["Eve"]); await until(lambda: eve()[0] == "acked")
    res.append(ok(True, "the radio's own last_advert counts as heard"))
    db.set("federation", "near_h", "0", "t"); E2.load_settings()
    task.cancel()
    # 9. W6a (spec 22.9a): how each delivery ended is logged and counted
    ev = dict(db.logdb.execute("SELECT json_extract(info, '$.state'), count(*) FROM events"
                               " WHERE kind = 'delivery' GROUP BY 1").fetchall())
    res.append(ok(ev.get("acked", 0) >= 1 and ev.get("parked", 0) >= 1 and ev.get("expired", 0) >= 1,
                  f"delivery events: acked, parked, expired logged {ev}"))
    row = db.logdb.execute("SELECT peer_name, json_extract(info, '$.kind'), json_extract(info, '$.rtt_ms') IS NOT NULL"
                           " FROM events WHERE kind = 'delivery' AND json_extract(info, '$.state') = 'acked'"
                           " AND peer_name = 'Eve' LIMIT 1").fetchone()
    res.append(ok(row == ("Eve", "dm", 1), f"an acked one: who, kind, round trip {row}"))
    st = dict(db.logdb.execute("SELECT name, sum(n) FROM stats_daily WHERE kind = 'delivery' GROUP BY name").fetchall())
    res.append(ok(st.get("acked", 0) == ev.get("acked") and st.get("expired", 0) >= 4,
                  f"stats_daily counts them (expired by how many) {st}"))
    # 10. owner's ask 2026-12-10: an expired relay / room post tells its sender; counts per person
    db.state.execute("DELETE FROM deliveries")
    oid = db.state.execute("SELECT id FROM users WHERE pubkey = ?", (KEYS["Owner"],)).fetchone()[0]
    for n in ("Bob", "Bob", "Carol"):
        assert E2.enqueue(KEYS[n], n, f"to {n}", "relay", author_id=oid)
    assert E2.enqueue(KEYS["Dave"], "Dave", "bot's own reply", "reply")
    db.state.execute("UPDATE messages SET expires_at = 1"); E2.housekeeping()
    note = db.state.execute("SELECT m.text, d.state FROM deliveries d JOIN messages m ON m.id = d.message_id"
                            " WHERE m.log_kind = 'expiry'").fetchall()
    res.append(ok(len(note) == 1 and note[0][1] == "queued"
                  and note[0][0] == "3 messages not delivered in 7 days, deleted: to Bob (2), Carol",
                  f"one notice to the sender, who it was for {note}"))
    db.state.execute("UPDATE messages SET expires_at = 1"); E2.housekeeping()
    n2 = db.state.execute("SELECT count(*) FROM messages WHERE log_kind = 'expiry'").fetchone()[0]
    res.append(ok(n2 == 1, f"an expired notice isn't itself warned about ({n2} notice)"))
    st = dict(db.logdb.execute("SELECT name, sum(n) FROM stats_daily WHERE kind = 'expired' GROUP BY name").fetchall())
    # section 7 already expired one to each of the four
    res.append(ok(st == {"Bob": 3, "Carol": 2, "Dave": 2, "Owner": 2}, f"deleted counts per person in the log stats {st}"))
    db.set("delivery", "expiry_notice", "no", "t")
    assert E2.enqueue(KEYS["Bob"], "Bob", "again", "relay", author_id=oid)
    db.state.execute("UPDATE messages SET expires_at = 1"); E2.housekeeping()
    n3 = db.state.execute("SELECT count(*) FROM messages WHERE log_kind = 'expiry'").fetchone()[0]
    res.append(ok(n3 == 1, "[delivery] expiry_notice no: counted, nobody told"))
    # 11. the airtime budget: per radio, and per person (owner can set one person's)
    import delivery as D
    res.append(ok(abs(D.lora_airtime(170) - 0.553) < 0.01 and D.lora_airtime(D.dm_bytes("ok")) < 0.15,
                  "airtime estimate (170 bytes at SF7/62.5 kHz = 0.55 s, as in the spec)"))
    db.state.execute("DELETE FROM deliveries"); db.state.execute("UPDATE users SET parked = 0")
    db.set("delivery", "airtime_s_per_10min", "10", "t"); db.set("delivery", "airtime_person_s_per_10min", "4", "t")
    E2.load_settings(); E2.spent.clear()
    uid = lambda n: db.state.execute("SELECT id FROM users WHERE pubkey = ?", (KEYS[n],)).fetchone()[0]
    def first(): 
        d = E2.pick(); return d and db.state.execute("SELECT u.name, m.log_kind FROM deliveries d JOIN users u ON u.id = d.recipient_id"
                                                  " JOIN messages m ON m.id = d.message_id WHERE d.id = ?", (d,)).fetchone()
    q("Bob", "relay b", "relay"); q("Carol", "relay 1", "relay")
    E2.spend(uid=uid("Bob"), seconds=5)
    picks = {first()[0] for _ in range(4)}
    res.append(ok(picks == {"Carol"}, f"Bob over his 4 s: only Carol is sent to {picks}"))
    db.set(f"user:{KEYS['Bob'][:12]}", "airtime_s", "8", "t")
    picks = {first()[0] for _ in range(4)}
    res.append(ok(picks == {"Bob", "Carol"}, f"Bob's own limit 8 s: he's sent to again {picks}"))
    db.set(f"user:{KEYS['Bob'][:12]}", "airtime_s", "0", "t")
    res.append(ok(E2.person_limit(uid("Bob")) == 0, "a person's limit 0 = no limit"))
    E2.spend(uid=uid("Dave"), seconds=6)   # the radio: 11 s of 10
    res.append(ok(first() is None, "the radio over its 10 s: playback and relays wait"))
    q("Dave", "a reply", "reply")
    res.append(ok(first() == ("Dave", "reply"), "...but a reply still goes"))
    E2.spent = [(t - 601, s_, u) for t, s_, u in E2.spent]
    res.append(ok(first() is not None and E2.airtime_used() == 0, "ten minutes later: back under, all go"))
    db.set("delivery", "airtime_s_per_10min", "60", "t"); db.set("delivery", "airtime_person_s_per_10min", "20", "t")
    print(f"\n{sum(res)}/{len(res)} passed")
asyncio.run(main())
