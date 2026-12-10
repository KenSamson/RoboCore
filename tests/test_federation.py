"""Federation (federation.py): two bots, each with its own DB, joined by a
fake LXMF wire (lxmf_queue 'fed' rows moved from one DB to the other).
No Reticulum needed. See docs/federation-build.md."""
import os, sys, tempfile, time, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
base = os.environ.get("ROBOCORE_DATA") or tempfile.mkdtemp(prefix="robocore-test-")
import robodb, federation, lxmfq as Q

LOG = []
def mk(name, tag):
    d = robodb.RoboDB(Path(base) / name, log=lambda *a: None); d.open()
    d.set("federation", "tag", tag, "t")
    return d, federation.Federation(d, log=lambda t: LOG.append(f"{tag}: {t}"))
A, FA = mk("a", "One")
B, FB = mk("b", "Two")
ADDR = {"One": "aa" * 16, "Two": "bb" * 16}
DBS = {"One": A, "Two": B}
offline = set()
n = 0
def wire():
    """lxmf_bot on both sides: hand 'fed' out rows to the other bot (or fail them)."""
    global n
    moved = 0
    for me, other in (("One", "Two"), ("Two", "One")):
        for row in Q.take_out(DBS[me].state):
            if row["kind"] != "fed":
                continue
            to = next((t for t, a in ADDR.items() if a == row["peer"]), None)
            if to is None or to in offline:
                Q.mark(DBS[me].state, row["id"], "failed"); continue
            n += 1
            Q.put_in(DBS[to].state, ADDR[me], row["text"], f"w{n}", kind="fed")
            Q.mark(DBS[me].state, row["id"], "delivered"); moved += 1
    return moved
def pump(rounds=6):
    for _ in range(rounds):
        FA.step(); FB.step(); wire()
    FA.step(); FB.step()
res = []
def ok(c, m, g=""): print(("PASS " if c else "FAIL ") + m + (f"\n     {g!r}" if g != "" else "")); res.append(bool(c))
def state(db, sql, *a): return db.state.execute(sql, a).fetchall()

got = []
FB.on("TEST", lambda bot, m: got.append((bot["tag"], m["x"])))

# --- peering ---
ok(FA.listing()[0].startswith("This bot is One. No peers"), "no peers yet", FA.listing())
r = FA.add_peer("Two", "<" + ADDR["Two"] + ">", "owner")
ok("Peer Two added" in r and "peer add One" in r, "peer add (address in <> is fine)", r)
ok("32 hex" in FA.add_peer("X", "nothex", "o") and "own tag" in FA.add_peer("one", "cc" * 16, "o"), "bad address / own tag refused")
pump()
ok(any("not a peer: ignored" in l and l.startswith("Two:") for l in LOG), "Two hasn't added One: One's hello ignored there", LOG[-3:])
FB.add_peer("One", ADDR["One"], "owner2")
pump()
pa, pb = FA.peer("Two"), FB.peer("One")
ok(pa["version"] == "1" and pb["version"] == "1" and pa["last_seen"] and pb["last_seen"], "hellos both ways: version and last seen", (pa, pb))
ok(FA.listing()[0].startswith("This bot is One. Peers: Two: up"), "peers: Two is up", FA.listing())
ok(state(A, "SELECT count(*) FROM bots WHERE is_self = 1")[0][0] == 1, "own bots row made once")

# --- messages, offline, retry, seen again ---
FA.send(pa["id"], "TEST", x=1); pump()
ok(got == [("One", 1)], "a message arrives once, handler gets it", got)
offline.add("Two")
FA.send(pa["id"], "TEST", x=2); pump()
row = state(A, "SELECT state, attempts, next_try_at FROM fed_out WHERE body LIKE '%\"x\":2%'")[0]
ok(row[0] == "queued" and row[1] == 1 and row[2] > time.time(), "peer away: back in the queue with a retry time", row)
pump()
ok(state(A, "SELECT attempts FROM fed_out WHERE type = 'TEST' AND state = 'queued'")[0][0] == 1, "not resent before the retry time")
ok("1 queued" in FA.listing()[0], "peers shows what's queued", FA.listing())
offline.clear()
A.state.execute("UPDATE bots SET last_seen = ? WHERE id = ?", (int(time.time()) + 1, pa["id"]))  # its announce
pump()
ok(got == [("One", 1), ("One", 2)], "seen again (announce): sent at once", got)
# duplicate on the wire: same message id twice
body = state(A, "SELECT body FROM fed_out WHERE body LIKE '%\"x\":1%'")[0][0]
Q.put_in(B.state, ADDR["One"], body, "dup-1", kind="fed"); pump()
ok(got == [("One", 1), ("One", 2)], "the same message id again: ignored", got)
# from a stranger
Q.put_in(B.state, "cc" * 16, json.dumps({"v": 1, "id": "x1", "from": "Evil", "t": "TEST", "x": 9}), "s1", kind="fed"); pump()
ok(got[-1] == ("One", 2) and any("Evil" in l and "not a peer" in l for l in LOG), "from a non-peer: ignored and logged", LOG[-2:])
ok(not state(B, "SELECT 1 FROM lxmf_queue WHERE kind = 'fed' AND dir = 'in' AND state = 'new'"), "nothing left unread")
# chat rows aren't taken by federation, fed rows aren't taken by the chat path
Q.put_in(B.state, "dd" * 16, "hello human", "c1")
ok([r["text"] for r in Q.take_in(B.state)] == ["hello human"] and Q.take_in(B.state) == [], "chat and fed rows kept apart")

# --- heartbeat ---
for d in (A, B): d.set("federation", "heartbeat_min", "1", "t")
FA.started -= 100; FB.started -= 100
FA.last_ping.clear(); FB.last_ping.clear()
pump()
ok(state(A, "SELECT count(*) FROM fed_out WHERE type = 'PING' AND state = 'sent'")[0][0] >= 1
   and state(A, "SELECT count(*) FROM fed_seen WHERE bot_id = ?", pa["id"])[0][0] >= 1, "PING sent, PONG back")
A.state.execute("UPDATE bots SET last_seen = ? WHERE id = ?", (int(time.time()) - 400, pa["id"]))
FA.up[pa["id"]] = True; FA.last_ping[pa["id"]] = time.time()
FA.step()
ok(any("peer Two is DOWN" in l for l in LOG) and "Two: DOWN" in FA.listing()[0], "3 missed heartbeats: down, logged", FA.listing())
offline.add("Two")
FA.send(pa["id"], "PING"); pump()
ok(state(A, "SELECT count(*) FROM fed_out WHERE type = 'PING' AND state = 'queued'")[0][0] == 0, "PING not retried")
offline.clear(); FA.last_ping[pa["id"]] = 0; pump()
ok(any("peer Two is UP" in l for l in LOG), "back up: logged", LOG[-3:])

# --- M2: roles follow people; heard ---
A.on_role = FA.role_changed; B.on_role = FB.role_changed
K = {n: c * 64 for n, c in (("Bob", "1"), ("Own", "2"), ("Old", "3"), ("Carol", "4"))}
def role(db, k): r = state(db, "SELECT role, role_ts FROM users WHERE addr = ?", k); return r[0] if r else None
A.set_role(K["Bob"], "Bob", "user", "owner"); pump()
ok(role(B, K["Bob"])[0] == "user" and any("Bob: new -> user (from One)" in l for l in LOG), "allow on One: Bob is a user on Two too", LOG[-2:])
B.set_role(K["Bob"], "Bob", "blocked", "owner2", at=int(time.time()) + 5); pump()
ok(role(A, K["Bob"])[0] == "blocked", "block on Two: blocked on One too", role(A, K["Bob"]))
n_out = state(A, "SELECT count(*) FROM fed_out WHERE type = 'ROLE'")[0][0]
ok(n_out == 1, "a role from a peer isn't sent back (no loops)", n_out)
FA.send(pa["id"], "ROLE", key=K["Bob"], name="Bob", role="user", at=int(time.time()) - 100); pump()
ok(role(B, K["Bob"])[0] == "blocked", "an older change loses (last change wins)", role(B, K["Bob"]))
B.set_role(K["Own"], "Owner2", "owner", "setup")
FA.send(pa["id"], "ROLE", key=K["Own"], name="X", role="blocked", at=int(time.time()) + 50); pump()
ok(role(B, K["Own"])[0] == "owner", "a peer can't change an owner", role(B, K["Own"]))
A.set_role(K["Own"], "X", "owner", "t"); pump()
ok(not state(B, "SELECT 1 FROM users WHERE addr = ? AND role != 'owner'", K["Own"]), "owner roles never travel")
A.state.execute("INSERT INTO users (kind, pubkey, name, role) VALUES ('meshcore', ?, 'Old', 'user')", (K["Old"],))
FB.send(pb["id"], "HELLO", name="b", version=1); pump()  # a (re)started peer says hello
ok(role(B, K["Old"])[0] == "user" and any("roles from One" in l for l in LOG), "after a hello: the full list (pre-v9 roles too)", LOG[-3:])
FA.heard(K["Carol"], "Carol"); pump()
uid = state(B, "SELECT id, role, last_heard FROM users WHERE pubkey = ?", K["Carol"])
ok(uid and uid[0][1] == "guest" and uid[0][2] is None and FB.heard_by(uid[0][0])[0][:2] == ("One", "meshcore"),
   "HEARD: Two knows One heard Carol (a guest there; not heard by Two itself)", (uid, FB.heard_by(uid[0][0]) if uid else None))
before = state(A, "SELECT count(*) FROM fed_out WHERE type = 'HEARD'")[0][0]
FA.heard(K["Carol"], "Carol"); FA.heard("short", "x")
ok(state(A, "SELECT count(*) FROM fed_out WHERE type = 'HEARD'")[0][0] == before, "same person again within 30 min: not sent")

# --- M3: relays to people near another bot ---
from delivery import DeliveryEngine
EA = DeliveryEngine(A, lambda *a, **k: None, lambda *a, **k: None); FA.engine = EA
EB = DeliveryEngine(B, lambda *a, **k: None, lambda *a, **k: None); FB.engine = EB
K.update(Ann="5" * 64, Dan="6" * 64)
FB.heard(K["Dan"], "Dan"); pump()
ok(FA.route(K["Dan"])["tag"] == "Two" and "heard by Two" in FA.where(K["Dan"])[2], "Dan heard only by Two: One routes to Two", FA.where(K["Dan"]))
A.state.execute("UPDATE users SET last_heard = ? WHERE pubkey = ?", (int(time.time()) + 60, K["Dan"]))
ok(FA.route(K["Dan"]) is None, "One heard Dan more recently: One delivers itself")
A.state.execute("UPDATE users SET last_heard = NULL WHERE pubkey = ?", (K["Dan"],))
ok(FA.route("lxmf:" + "e" * 32) is None and FA.route("") is None, "LXMF people and nobody: here")
FA.user_id(K["Ann"], "Ann")
FA.send_dm(pa, K["Dan"], "Dan", ["[Ann] hi Dan (1/2)", "[Ann] more (2/2)"], "relay", author_key=K["Ann"], author_name="Ann", receipts=True); pump()
rows = state(B, "SELECT m.text, m.origin_bot_id, m.author_id, d.state, d.transport FROM deliveries d JOIN messages m ON m.id = d.message_id"
               " JOIN users u ON u.id = d.recipient_id WHERE u.pubkey = ? ORDER BY d.id", K["Dan"])
ann_b = state(B, "SELECT id, role, receipts FROM users WHERE pubkey = ?", K["Ann"])[0]
ok([r[0] for r in rows] == ["[Ann] hi Dan (1/2)", "[Ann] more (2/2)"] and rows[0][1] == pb["id"] and rows[0][2] == ann_b[0]
   and rows[0][3] == "queued" and rows[0][4] == "meshcore", "DM from One: queued on Two in order, from Ann, origin One", rows)
ok(ann_b[1] == "guest" and ann_b[2] == 1, "Ann known on Two (guest) with her receipts setting", ann_b)
p2, _, how = FB.where(K["Ann"])
ok(p2 and p2["tag"] == "One" and how == "wrote via One", "re from Dan on Two goes back via One", (p2, how))
FB.send_dm(pb, K["Ann"], "Ann", ["Delivered to Dan 10:01p: hi Dan"], "receipt"); pump()
r = state(A, "SELECT m.text, m.kind, m.author_id FROM deliveries d JOIN messages m ON m.id = d.message_id"
             " JOIN users u ON u.id = d.recipient_id WHERE u.pubkey = ?", K["Ann"])
ok(r == [("Delivered to Dan 10:01p: hi Dan", "receipt", None)], "the receipt comes back to Ann on One", r)
FA.send(pa["id"], "DM", to_key="bad", texts=["x"]); pump()
ok(any("not deliverable here" in l for l in LOG), "a DM with a bad key: refused, logged", LOG[-2:])

# --- expiry, peer del ---
offline.add("Two")
FA.send(pa["id"], "TEST", x=3); pump()
A.state.execute("UPDATE fed_out SET created_at = created_at - 8 * 86400 WHERE state = 'queued'")
FA.last_house = 0; FA.step()
ok(not state(A, "SELECT 1 FROM fed_out WHERE state = 'queued'")
   and any("expired" in l for l in LOG), "away longer than ttl_days: expired", LOG[-2:])
offline.clear()
r = FB.del_peer("One", "owner2")
ok("removed" in r, "peer del", r)
FA.send(pa["id"], "TEST", x=4); pump()
ok(got[-1] == ("One", 2), "after peer del: ignored", got)
ok("Peers" not in FB.listing()[0], "peers no longer lists it", FB.listing())

print(f"\n{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
