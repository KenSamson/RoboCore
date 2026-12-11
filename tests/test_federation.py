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
FEDS = [FA, FB]
def wire():
    """lxmf_bot on every side: hand 'fed' out rows to the bot they're for (or fail them)."""
    global n
    moved = 0
    for me in list(DBS):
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
        for f in FEDS: f.step()
        wire()
    for f in FEDS: f.step()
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
LX = "lxmf:" + "f" * 32
FA.heard(LX, "Bob_p", "rns-net"); pump()
bob = state(B, "SELECT kind, name, role, last_heard FROM users WHERE addr = ?", LX)
ok(bob == [("lxmf", "Bob_p", "guest", None)], "a Sideband person who messaged One: Two knows them by name (a guest)", bob)
ok(FB.route(LX) is None, "... and Two still reaches them itself (LXMF people are reached from here)")
FA.heard_sent.clear(); FA.heard(LX, "Bob phone", "rns-net"); pump()
ok(state(B, "SELECT name FROM users WHERE addr = ?", LX)[0][0] == "Bob phone", "a new name follows while Two hasn't heard them itself")
B.state.execute("UPDATE users SET last_heard = 1, name = 'Bobby' WHERE addr = ?", (LX,))
FA.heard_sent.clear(); FA.heard(LX, "Other", "rns-net"); pump()
ok(state(B, "SELECT name FROM users WHERE addr = ?", LX)[0][0] == "Bobby", "once Two has heard them itself, its own name wins")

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

# parked on One, then heard by Two: the waiting relay moves to Two
K["Eve"] = "7" * 64
A.state.execute("INSERT INTO users (kind, pubkey, name, role, last_heard) VALUES ('meshcore', ?, 'Eve', 'user', ?)",
                (K["Eve"], int(time.time()) - 3600))
eve_a = FA.user_id(K["Eve"])
EA.enqueue_many(K["Eve"], "Eve", ["[Ann] are you there?"], "relay", author_id=ann_a_id) if (ann_a_id := FA.user_id(K["Ann"])) else None
EA.enqueue(K["Eve"], "Eve", "some reply", "reply")
A.state.execute("UPDATE messages SET created_at = created_at - 7200 WHERE id IN (SELECT message_id FROM deliveries WHERE recipient_id = ?)", (eve_a,))
FB.heard(K["Eve"], "Eve"); pump()
ok(not state(B, "SELECT 1 FROM deliveries d JOIN users u ON u.id = d.recipient_id WHERE u.pubkey = ?", K["Eve"]),
   "not parked on One: nothing handed over (One's radio still has a go)")
A.state.execute("UPDATE users SET parked = 1 WHERE id = ?", (eve_a,))
A.state.execute("UPDATE deliveries SET state = 'parked' WHERE recipient_id = ? AND id = (SELECT MIN(id) FROM deliveries WHERE recipient_id = ?)", (eve_a, eve_a))
FB.heard_sent.clear(); B.state.execute("UPDATE fed_heard SET at = 0"); FB.heard(K["Eve"], "Eve"); pump()
eb = state(B, "SELECT m.text, COALESCE(m.log_kind, m.kind), a.name FROM deliveries d JOIN messages m ON m.id = d.message_id JOIN users u ON u.id = d.recipient_id"
              " LEFT JOIN users a ON a.id = m.author_id WHERE u.pubkey = ?", K["Eve"])
ea = dict(state(A, "SELECT COALESCE(m.log_kind, m.kind), d.state FROM deliveries d JOIN messages m ON m.id = d.message_id WHERE d.recipient_id = ?", eve_a))
ok(len(eb) == 1 and eb[0][0].endswith("[Ann] are you there?") and eb[0][0][0].isdigit() and eb[0][1] == "relay" and eb[0][2] == "Ann",
   "parked on One, heard by Two: the relay goes to Two, from Ann, with its time", eb)
ok(ea.get("relay") == "cancelled" and ea.get("reply") in ("queued", "parked"), "... cancelled on One; a command reply stays", ea)

# --- M4: federated rooms ---
import rooms, fedrooms
FRA = fedrooms.FedRooms(A, FA, EA, log=lambda t: LOG.append(f"One: {t}"))
FRB = fedrooms.FedRooms(B, FB, EB, log=lambda t: LOG.append(f"Two: {t}"))
rooms.create(A, "lobby", None, "owner", []); rooms.create(A, "local1", None, "owner", [])
ok(not FRA.federated("lobby"), "rooms are local by default")
r = FRA.set_federate("lobby", "yes", "owner"); pump()
ok("offered to 1 peer" in r and FRB.remote("lobby")["label"] == "lobby@One" and FRB.listing() == ["lobby@One"],
   "federate yes: offered; Two lists lobby@One", (r, FRB.listing()))
ok("only its home bot" in FRB.set_federate("lobby", "yes", "x"), "a peer can't federate a room it doesn't host")
rr = FRB.remote("lobby@one")
def queued(db, key): return [t for (t,) in state(db, "SELECT m.text FROM deliveries d JOIN messages m ON m.id = d.message_id"
                                                   " JOIN users u ON u.id = d.recipient_id WHERE u.addr = ? AND d.state = 'queued' ORDER BY d.id", key)]
FRB.forward(rr, "join", K["Dan"], "Dan"); pump()
lob = rooms.row(A, "lobby")
dan_a = state(A, "SELECT id FROM users WHERE pubkey = ?", K["Dan"])[0][0]
ok(rooms.is_in(A, lob["id"], dan_a) and any("You're in lobby" in t for t in queued(B, K["Dan"])),
   "join from Two: Dan is a member at One; the answer reaches Dan on Two", queued(B, K["Dan"])[-1:])
ann_a = FA.user_id(K["Ann"], "Ann"); rooms.join(A, ann_a, "user", "lobby", None)
err, plan = rooms.post(A, ann_a, "Ann", "user", "lobby", "hello all", 150)
ok(FRA.fanout(plan, ann_a, "Ann") == 1 and not queued(A, K["Dan"]), "Ann's post: Dan is near Two, so not queued on One")
pump()
ok(queued(B, K["Dan"])[-1] == "[lobby@One] Ann: hello all", "... Two delivers it to Dan, labelled lobby@One", queued(B, K["Dan"])[-1:])
seq_dan = state(A, "SELECT last_delivered_seq FROM room_members WHERE room_id = ? AND user_id = ?", lob["id"], dan_a)[0][0]
ok(seq_dan == plan["seq"], "Dan's place at One moves on (Two has it)", seq_dan)
FRB.forward(rr, "post", K["Dan"], "Dan", text="hi from Two"); pump()
ok(queued(A, K["Ann"])[-1:] == ["[lobby] Dan: hi from Two"], "Dan posts from Two: One stores it and Ann gets it", queued(A, K["Ann"])[-2:])
FRB.forward(rr, "who", K["Dan"], "Dan"); pump()
ok(any(t.startswith("lobby@One (2)") for t in queued(B, K["Dan"])), "who from Two answered by One", queued(B, K["Dan"])[-1:])
FRB.forward(rr, "mute", K["Dan"], "Dan", arg="2h"); pump()
mu = state(A, "SELECT muted_until FROM room_members WHERE room_id = ? AND user_id = ?", lob["id"], dan_a)[0][0]
ok(mu and mu > time.time() + 3600, "mute lobby 2h from Two: kept at One", (mu, queued(B, K["Dan"])[-1:]))
FRB.forward(rr, "mute", K["Dan"], "Dan", arg="off"); pump()
FRB.forward(rr, "leave", K["Dan"], "Dan"); pump()
for t in ("missed 1", "missed 2"):
    err, plan = rooms.post(A, ann_a, "Ann", "user", "lobby", t, 150); FRA.fanout(plan, ann_a, "Ann")
pump(); before = len(queued(B, K["Dan"]))
FRB.forward(rr, "join", K["Dan"], "Dan"); pump()
q2 = queued(B, K["Dan"])[before:]
ok(any("2 missed post(s) coming" in t for t in q2) and "[lobby@One] Ann: missed 1" in q2 and "[lobby@One] Ann: missed 2" in q2 and any(">lobby@One text" in t for t in q2),
   "re-join from Two: the posts Dan missed come through Two", q2)
before = len(queued(B, K["Dan"]))
FRB.forward(rr, "last", K["Dan"], "Dan", words=["3"]); pump()
q3 = queued(B, K["Dan"])[before:]
kinds = {k for (k,) in state(B, "SELECT DISTINCT m.log_kind FROM deliveries d JOIN messages m ON m.id = d.message_id"
                                " JOIN users u ON u.id = d.recipient_id WHERE u.addr = ? AND d.state = 'queued'", K["Dan"])}
ok(any("missed 2" in t for t in q3) and any("end of lobby@One (3)" in t for t in q3) and any(t.startswith("lobby@One: last 3 of") for t in q3)
   and "playback" in kinds, "last lobby 3 from Two: One plays it back through Two (stop works there)", q3)
FRB.forward(rr, "last", K["Dan"], "Dan", words=["x", "y"]); pump()
ok(any(t.startswith("Didn't understand") for t in queued(B, K["Dan"])[-1:]), "a bad last from Two: the error comes back", queued(B, K["Dan"])[-1:])
FRB.forward(rr, "admin", K["Dan"], "Dan", words=["rset", "lobby", "readonly", "on"]); pump()
ok(any("Only lobby@One's owners" in t for t in queued(B, K["Dan"])[-1:]) and not rooms.row(A, "lobby")["read_only"],
   "rset from Two by a plain member: refused at One", queued(B, K["Dan"])[-1:])
A.state.execute("UPDATE room_members SET role = 'owner' WHERE room_id = ? AND user_id = ?", (lob["id"], dan_a))
FRB.forward(rr, "admin", K["Dan"], "Dan", words=["rset", "lobby", "readonly", "on"]); pump()
ok(rooms.row(A, "lobby")["read_only"], "rset lobby readonly on from Two by a room owner: done at One", queued(B, K["Dan"])[-1:])
FRB.forward(rr, "admin", K["Dan"], "Dan", words=["rset", "lobby", "readonly", "off"]); pump()
FRB.forward(rr, "admin", K["Dan"], "Dan", words=["kick", "Ann", "lobby"]); pump()
ok(not rooms.is_in(A, lob["id"], ann_a), "kick Ann lobby from Two (room owner): Ann is out at One", queued(B, K["Dan"])[-1:])
FRB.forward(rr, "admin", K["Dan"], "Dan", words=["member", "add", "lobby", "Ann"]); pump()
ok(rooms.is_in(A, lob["id"], ann_a), "member add lobby Ann from Two: Ann is back", queued(B, K["Dan"])[-1:])
A.state.execute("UPDATE room_members SET role = 'member' WHERE room_id = ? AND user_id = ?", (lob["id"], dan_a))
# post summaries across bots: Two reports how its copies went
EB.on_room_done = FRB.room_done
A.set("room:lobby", "summary", "all", "t")
err, plan = rooms.post(A, ann_a, "Ann", "user", "lobby", "summary test", 150)
FRA.fanout(plan, ann_a, "Ann"); pump()
mid = state(B, "SELECT m.id FROM messages m WHERE m.room_seq = ? AND m.room_id = ?", plan["seq"], rr["id"])
ok(mid and state(B, "SELECT origin_bot_id FROM messages WHERE id = ?", mid[0][0])[0][0] == pb["id"],
   "on Two the post is a message of the proxy room (from One)", mid)
# a copy of the shared room on Two, for the web pages (newest 50)
import webtalk
dan_b = state(B, "SELECT id FROM users WHERE pubkey = ?", K["Dan"])[0][0]
copy = state(B, "SELECT seq, author_label, text FROM room_posts WHERE room_id = ? ORDER BY seq", rr["id"])
ok(("Ann", "hello all") in [(w, t) for _, w, t in copy] and ("Ann", "missed 2") in [(w, t) for _, w, t in copy]
   and copy[-1][2] == "summary test", "Two keeps a copy of lobby@One's posts it passed on (new and catch-up)", copy)
ok(not any(t.startswith("lobby@One:") or "end of lobby" in t for _, _, t in copy), "playback replies aren't kept as posts")
ok(state(B, "SELECT last_seq FROM shared_seen WHERE room_id = ? AND user_id = ?", rr["id"], dan_b)[0][0] == plan["seq"],
   "Two notes the newest post Dan was sent")
v = webtalk.shared_view(B, "lobby@One", dan_b)
ok(v["posts"] and v["posts"][-1]["text"] == "summary test" and v["posts"][-1]["who"] == "Ann" and not v["why"],
   "the web shows Dan the copy", v["posts"][-2:])
eve_b = FB.user_id("e" * 64, "Eve")
v = webtalk.shared_view(B, "lobby@One", eve_b)
ok(not v["posts"] and "lives on One" in v["why"], "someone Two never passed a post to sees none of it", v)
FRB.keep_copy(rr["id"], "lobby", [(1000 + i, f"[lobby] Ann: bulk {i}") for i in range(60)], [(K["Dan"], "Dan")])
nkept = state(B, "SELECT count(*), min(seq) FROM room_posts WHERE room_id = ?", rr["id"])[0]
ok(nkept == (50, 1010), "only the newest 50 are kept", nkept)
v = webtalk.shared_view(B, "lobby@ONE", dan_b)
ok(len(v["posts"]) == 50 and v["posts"][-1]["text"] == "bulk 59", "and the web shows those 50", len(v["posts"]))
B.state.execute("UPDATE deliveries SET state = 'parked' WHERE message_id = ?", (mid[0][0],))
EB._room_progress({"room_id": rr["id"], "message_id": mid[0][0]}); pump()
ok(f"lobby #{plan['seq']} via Two: 0/1 delivered (Dan held)" in queued(A, K["Ann"]),
   "Dan held on Two: Ann (at One) is told, via Two", queued(A, K["Ann"])[-2:])
A.set("room:lobby", "summary", "held", "t")
FA.send(pa["id"], "ROOM_OFFER", room="Bad Name!"); pump()
FB.send(pb["id"], "ROOM_CMD", op="join", room="local1", key=K["Dan"], name="Dan"); pump()
ok(any("not shared" in t for t in queued(B, K["Dan"])), "a room that isn't federated: refused", queued(B, K["Dan"])[-1:])
B.state.execute("UPDATE users SET current_room_id = ? WHERE pubkey = ?", (rr["id"], K["Dan"]))
ok(rooms.current(B, state(B, "SELECT id FROM users WHERE pubkey = ?", K["Dan"])[0][0]) == "lobby@One", "use on Two: current room reads lobby@One")
r = FRA.set_federate("lobby", "no", "owner"); pump()
ok("local only again" in r and FRB.remote("lobby") is None and FRB.listing() == []
   and state(B, "SELECT current_room_id FROM users WHERE pubkey = ?", K["Dan"])[0][0] is None, "federate no: closed on Two", r)
err, plan = rooms.post(A, ann_a, "Ann", "user", "lobby", "local again", 150)
before = len(queued(B, K["Dan"]))
FRA.fanout(plan, ann_a, "Ann"); pump()
ok(len(queued(B, K["Dan"])) == before, "not federated: nothing goes to Two")
FRA.set_federate("lobby", "yes", "owner"); B.state.execute("UPDATE rooms SET closed_at = 1 WHERE home_bot_id IS NOT NULL")
FB.send(pb["id"], "HELLO", name="b", version=1); pump()
ok(FRB.remote("lobby") is not None, "a hello brings the offers again (new or restarted peers)")

import relay
A.set("relay", "per_hour", "2", "t")
err, _ = relay.check(A, ann_a, "user", (dan_a, "Dan", K["Dan"]), "one more", 150, True)
ok(err and "3 relays this hour" in err, "relay limit counts what Ann sent through Two (2 parts to Dan + 1 handed over to Eve)", err)
A.set("relay", "per_hour", "100", "t")

# --- places shared with peers (owner's ask 2026-12-10): with HEARD, per-peer switch ---
import places
pos = lambda db, k: state(db, "SELECT source, round(lat, 4), round(lon, 4) FROM positions WHERE pubkey = ? ORDER BY last_at DESC, id DESC", k)
places.record(A, K["Carol"], 45.10, 10.10, "advert")
FA.heard_sent.clear(); FA.heard(K["Carol"], "Carol"); pump()
ok(pos(B, K["Carol"]) == [("via One", 45.1, 10.1)], "One's place for Carol reaches Two with HEARD (via One)", pos(B, K["Carol"]))
FB.heard_sent.clear(); FB.heard(K["Carol"], "Carol"); pump()
ok(pos(A, K["Carol"]) == [("advert", 45.1, 10.1)], "a place a peer passed on isn't sent back (no echo)", pos(A, K["Carol"]))
LXP = "lxmf:" + "cd" * 16
places.record(B, LXP, 45.20, 10.20, "sideband")
FB.heard_sent.clear(); FB.heard(LXP, "Ken_p", "rns-net"); pump()
ok(pos(A, LXP) == [("via Two", 45.2, 10.2)], "a Sideband person's position goes too", pos(A, LXP))
ok(FA.share_places(pa) and "Places shared with Two: off" in FA.set_share_places("two", False, "t")
   and not FA.share_places(pa), "peer places Two off (per peer; on by default)")
places.record(A, K["Carol"], 45.30, 10.30, "telemetry")
FA.heard_sent.clear(); FA.heard(K["Carol"], "Carol"); pump()
ok(pos(B, K["Carol"])[0][1:] == (45.1, 10.1), "off: none sent", pos(B, K["Carol"]))
places.record(B, LXP, 45.40, 10.40, "sideband")
FB.heard_sent.clear(); FB.heard(LXP, "Ken_p", "rns-net"); pump()
ok(pos(A, LXP)[0][1:] == (45.2, 10.2), "off: none taken from them either", pos(A, LXP))
FA.set_share_places("Two", True, "t"); A.set("federation", "share_places", "no", "t")
ok(FA.share_places(pa), "the per-peer setting wins over [federation] share_places")
A.unset("peer:two", "share_places", "t")
ok(not FA.share_places(pa), "without one, [federation] share_places decides")
A.set("federation", "share_places", "yes", "t")
# --- federation groups (owner's ask 2026-12-11; backlog B1) ---
NOTES = {"One": [], "Two": [], "Three": []}
FA.notify = NOTES["One"].append; FB.notify = NOTES["Two"].append
ok(FA.peer("Two")["group_state"] == "none" and FB.peer("One")["group_state"] == "none"
   and "no federation group yet" in FA.group_text(), "no groups yet: peers marked 'none', still working", FA.group_text())
ok("1-20 letters" in FA.set_group("bad name!", "owner") and "1-20 letters" in FA.set_group("x" * 21, "owner"),
   "group name rules")
r = FA.set_group("Fed0", "owner"); pump()
gA, gB = FA.group(), FB.group()
ok(r == "Group Fed0 started. Peers Two join it." and gB == gA and gA[0] == "Fed0" and len(gA[1]) == 32,
   "group set on One with a peer: Two joins it by itself (same name and random id)", (r, gA, gB))
ok(FA.peer("Two")["group_state"] == "ok" and FB.peer("One")["group_state"] == "ok", "both ends: ok")
ok(any("joined federation group Fed0" in t for t in NOTES["Two"]) and not NOTES["One"], "Two's owners told it joined", NOTES)
ok(B.get("federation", "group") == "Fed0" and "joined group Fed0" in " ".join(LOG), "kept in Two's settings, logged")
ok(FA.group_text().startswith("Group Fed0 (id ") and "Two ok" in FA.group_text(), "group: name, id, peers ok", FA.group_text())
ok(FA.set_group("fed0", "o") == "Already in group Fed0.", "same name (any case): already")
r = FB.set_group("Other", "owner2")
ok("peer del them first" in r and "One" in r and FB.group()[0] == "Fed0", "change refused while peered, names the peers", r)
ok("peer del them first" in FB.leave_group("owner2"), "leave refused while peered")
ok("(group Fed0)" in FA.listing()[0], "peers says the group", FA.listing())
# a third bot in another group
C, FC = mk("c", "Three"); ADDR["Three"] = "cc" * 16; DBS["Three"] = C; FEDS.append(FC); FC.notify = NOTES["Three"].append
ok(FC.set_group("Other", "owner3") == "Group Other started.", "Three starts group Other (no peers)")
FA.add_peer("Three", ADDR["Three"], "owner"); FC.add_peer("One", ADDR["One"], "owner3"); pump()
p3, p1 = FA.peer("Three"), FC.peer("One")
ok(p3["group_state"] == "refused" and p1["group_state"] == "refused" and p3["fed_group"] == "Other",
   "another group: refused at both ends", (p3["group_state"], p1["group_state"]))
ok(any("Peer Three is in group Other; this bot is in group Fed0" in t for t in NOTES["One"])
   and any("Peer One is in group Fed0; this bot is in group Other" in t for t in NOTES["Three"]),
   "both owners told why", NOTES)
ok(FA.group() == gA and FC.group()[0] == "Other", "nobody changed group")
_t3 = {t for (t,) in state(A, "SELECT DISTINCT type FROM fed_out WHERE bot_id = ?", p3["id"])}
ok(_t3 <= {"HELLO", "PING"},
   "only HELLO (and a PING sent before its group was known) went to a bot in another group: no roles, rooms, places", _t3)
ok(FA.send(p3["id"], "TEST", x=9) is None, "send() to it: dropped")
got3 = []; FA.on("TEST", lambda bot, m: got3.append(m["x"]))
C.state.execute("UPDATE bots SET group_state = NULL WHERE id = ?", (p1["id"],))  # as if Three sent anyway
FC.send(p1["id"], "TEST", x=8); pump()
ok(not got3 and any("TEST from Three ignored (group Other)" in l for l in LOG), "...and what it sends is ignored", LOG[-2:])
ok("Three: REFUSED (group Other)" in FA.listing()[0] and "Three REFUSED (Other)" in FA.group_text(), "peers / group show it", FA.listing())
n_notes = len(NOTES["One"]); FC.say_hello(p1["id"]); pump()
ok(len(NOTES["One"]) == n_notes, "told once, not on every hello")
# Three leaves its group (after removing its peer), peers again: joins Fed0
FC.del_peer("One", "owner3")
ok(FC.leave_group("owner3") == "Left group Other." and FC.group() == ("", ""), "leave once no peers")
FC.add_peer("One", ADDR["One"], "owner3"); pump()
ok(FC.group() == gA and FA.peer("Three")["group_state"] == "ok" and FC.peer("One")["group_state"] == "ok",
   "a bot with no group peers with a member: joins, accepted both ends", (FC.group(), FA.peer("Three")["group_state"]))
FA.del_peer("Three", "owner"); FC.del_peer("One", "owner3")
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
