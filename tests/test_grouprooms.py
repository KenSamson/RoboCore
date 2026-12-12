"""Rooms group-wide (grouprooms.py; backlog B3 F6): rooms, members, posts,
bans and read positions on every bot of the federation group; exactly one
bot delivers a post to a person; reading on one bot isn't replayed on
another. Bots on a fake LXMF wire, each with its own DB and a real
delivery queue (nothing is sent). No Reticulum.

Run: python tests/test_grouprooms.py   (or python tests/run_tests.py for all)
"""
import os, sys, tempfile, json, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
base = os.environ.get("ROBOCORE_DATA") or tempfile.mkdtemp(prefix="robocore-test-")
os.environ["ROBOCORE_CLOCK"] = "synced"
import robodb, federation, fedsync, fedaudit, people, groupsettings as GS, grouprooms, groupweb, groupheard, places, webauth, rooms, members, fedrooms
import lxmfq as Q
from delivery import DeliveryEngine

LOG = []
NAMES = ["One", "Two"]
ADDR = {n: c * 32 for n, c in zip(NAMES, "ab")}
DBS, FED, SY, AU, PP, ST, GR, EN, FR = {}, {}, {}, {}, {}, {}, {}, {}, {}
T = [float(int(time.time()) // 60 * 60 + 3600)]  # an hour ahead of the real clock: SQL stamps (real time) are older
CUT = [False]
ALICE, BOB, CAROL = "a1" * 32, "b0" * 32, "c2" * 32


def mk(tag):
    d = robodb.RoboDB(Path(base) / tag, log=lambda *a: None); d.open()
    d.set("federation", "tag", tag, "t")
    lg = lambda t, tag=tag: LOG.append(f"{tag}: {t}")
    f = federation.Federation(d, log=lg)
    s = fedsync.FedSync(f, log=lg); s.now = lambda: T[0]
    a = fedaudit.FedAudit(f, s, log=lg); a.now = lambda: T[0]
    p = people.People(d, f, s, a, log=lg); p.now = lambda: T[0]
    g = GS.GroupSettings(d, f, s, a, log=lg); g.now = lambda: T[0]
    p.settings = g
    e = DeliveryEngine(d, lg, lambda *a, **k: None)
    r = grouprooms.GroupRooms(d, f, s, g, e, log=lg); r.now = lambda: T[0]
    fr = fedrooms.FedRooms(d, f, e, log=lg)
    groupweb.GroupWeb(d, f, g, log=lg)
    groupheard.GroupHeard(d, f, s, g, log=lg)
    DBS[tag], FED[tag], SY[tag], AU[tag], PP[tag], ST[tag], GR[tag], EN[tag], FR[tag] = d, f, s, a, p, g, r, e, fr


n = 0
def wire():
    global n
    if CUT[0]:
        return
    for me in list(DBS):
        for row in Q.take_out(DBS[me].state):
            to = next((t for t, a in ADDR.items() if a == row["peer"]), None)
            if to is None:
                Q.mark(DBS[me].state, row["id"], "failed"); continue
            n += 1
            Q.put_in(DBS[to].state, ADDR[me], row["text"], f"w{n}", kind="fed")
            Q.mark(DBS[me].state, row["id"], "delivered")
def pump(rounds=12):
    for _ in range(rounds):
        for t in DBS:
            FED[t].step()
        wire()
def tick(s=60, rounds=6):
    T[0] += s; pump(rounds)
res = []
def ok(c, m, g=""): print(("PASS " if c else "FAIL ") + m + (f"\n     {g!r}" if g != "" else "")); res.append(bool(c))

def uid(tag, addr, name=None):
    return FED[tag].user_id(addr, name)
def heard(tag, addr, name, at):
    u = uid(tag, addr, name)
    DBS[tag].state.execute("UPDATE users SET last_heard = ?, role = CASE role WHEN 'guest' THEN 'user' ELSE role END"
                           " WHERE id = ?", (int(at), u))
    return u
def told_heard(tag, by, addr, at):
    """`by` heard this person (as HEARD would say) on `tag`'s books."""
    u = uid(tag, addr)
    bid = FED[tag].peer(by)["id"]
    DBS[tag].state.execute("INSERT INTO fed_heard (user_id, bot_id, how, at) VALUES (?, ?, 'meshcore', ?)"
                           " ON CONFLICT DO UPDATE SET at = excluded.at", (u, bid, int(at)))
def post(tag, addr, name, room, text):
    u = uid(tag, addr, name)
    err, plan = rooms.post(DBS[tag], u, name, "user", room, text, 150)
    if err:
        return err
    DBS[tag].state.execute("UPDATE room_posts SET ts = ? WHERE room_id = ? AND seq >= ?", (int(T[0]), plan["room_id"], plan["seq"]))
    if GR[tag].active():
        GR[tag].fanout(plan, u)
    else:
        for s, t in plan["posts"]:
            EN[tag].enqueue_room(plan["room_id"], s, t, u, name, plan["recipients"], plan["ttl_s"])
    return plan["seq"]
def queued(tag, addr):
    return [t for (t,) in DBS[tag].state.execute(
        "SELECT g.text FROM deliveries d JOIN messages g ON g.id = d.message_id JOIN users u ON u.id = d.recipient_id"
        " WHERE u.addr = ? AND g.room_id IS NOT NULL ORDER BY g.created_at, g.room_seq", (addr,))]
def ack_all(tag, addr):
    """Everything queued here for this person was delivered (as the engine's ack does)."""
    for did, rid, seq, u in DBS[tag].state.execute(
            "SELECT d.id, g.room_id, g.room_seq, d.recipient_id FROM deliveries d JOIN messages g ON g.id = d.message_id"
            " JOIN users u ON u.id = d.recipient_id WHERE u.addr = ? AND d.state != 'acked' AND g.room_id IS NOT NULL",
            (addr,)).fetchall():
        DBS[tag].state.execute("UPDATE deliveries SET state = 'acked' WHERE id = ?", (did,))
        DBS[tag].state.execute("UPDATE room_members SET last_delivered_seq = MAX(last_delivered_seq, ?)"
                               " WHERE room_id = ? AND user_id = ?", (seq, rid, u))
def texts(tag, room):
    r = rooms.row(DBS[tag], room)
    rows, _ = rooms.playback_rows(DBS[tag], r, None, 100)
    return [t for _, _, t in rows]
def members_of(tag, room):
    return sorted((a, role, left is not None) for a, role, left in DBS[tag].state.execute(
        "SELECT u.addr, m.role, m.left_at FROM room_members m JOIN rooms r ON r.id = m.room_id JOIN users u"
        " ON u.id = m.user_id WHERE r.name = ? AND r.home_bot_id IS NULL", (room,)))


for t in NAMES:
    mk(t)

# --- apart: each bot has its own lxtest (as on 2026-12-11) ---
heard("One", ALICE, "Alice", T[0] - 100); heard("One", CAROL, "Carol", T[0] - 100)
heard("Two", BOB, "Bob", T[0] - 100)
print("  ", rooms.create(DBS["One"], "lxtest", uid("One", ALICE), "Alice", []))
rooms.join(DBS["One"], uid("One", CAROL), "user", "lxtest", None)
print("  ", rooms.create(DBS["Two"], "lxtest", uid("Two", BOB), "Bob", []))
heard("Two", ALICE, "Alice", T[0] - 100)
T[0] += 5; rooms.join(DBS["Two"], uid("Two", ALICE), "user", "lxtest", None)   # later, as a plain member (as on air)
T[0] += 1; post("One", ALICE, "Alice", "lxtest", "one: first")
T[0] += 1; post("Two", BOB, "Bob", "lxtest", "two: first")
DBS["One"].state.execute("UPDATE room_posts SET ts = ?", (int(T[0]) - 30,))   # One's post is older
DBS["Two"].state.execute("UPDATE room_posts SET ts = ?", (int(T[0]) - 20,))
ok(len(texts("One", "lxtest")) == 1 and len(texts("Two", "lxtest")) == 1, "apart: each bot's lxtest has its own post")
gid1 = DBS["One"].state.execute("SELECT gid FROM room_posts").fetchone()[0]
ok(gid1 == SY["One"].origin() + ":1", "a post's group id is <origin>:<number>", gid1)

# as on air (2026-12-11): these rooms are older than the v25 triggers, so nothing of them is waiting to be
# shared; `group merge` is what joins them (a bot that makes rooms apart *after* v25 shares them on joining,
# last change wins: a known limit, spec 23.5)
for t in NAMES:
    DBS[t].state.execute("DELETE FROM setting_dirty WHERE key LIKE 'room%'")
# --- into one group; the proxies of M4 go ---
for a, b in (("One", "Two"), ("Two", "One")):
    FED[a].add_peer(b, ADDR[b], "owner")
pump()
DBS["One"].state.execute("INSERT INTO rooms (name, home_bot_id, remote_room_id) VALUES ('lxtest', ?, 'lxtest')",
                         (FED["One"].peer("Two")["id"],))   # One's M4 proxy of Two's lxtest
FED["One"].set_group("Fed0", "owner")
for _ in range(6):
    tick(61, 4)
ok(not DBS["One"].state.execute("SELECT 1 FROM rooms WHERE home_bot_id IS NOT NULL").fetchone(),
   "in a group: the proxy row of Two's room is removed on One")
FR["Two"]._offer(FED["Two"].peer("One"), {"room": "lxtest"})
ok(not DBS["Two"].state.execute("SELECT 1 FROM rooms WHERE home_bot_id IS NOT NULL").fetchone(),
   "a ROOM_OFFER from a bot of the same group is ignored (no new proxy)")
ok("Group Fed0 has every room" in FR["One"].set_federate("lxtest", "yes", "owner"),
   "rset ROOM federate in a group says it's only for peers outside", FR["One"].set_federate("lxtest", "yes", "owner"))

# --- the merge joins the two lxtest rooms ---
PP["One"].merge_dry_run(lambda t: None); pump(10)
r = PP["One"].merge(); print('  ', r); pump(30); tick(61, 10)
ok(texts("One", "lxtest") == texts("Two", "lxtest") == ["one: first", "two: first"],
   "after group merge both bots' lxtest has both posts, in time order", (texts("One", "lxtest"), texts("Two", "lxtest")))
ok(members_of("One", "lxtest") == members_of("Two", "lxtest") and len(members_of("One", "lxtest")) == 3,
   "...and all the members (Alice, Carol, Bob)", (members_of("One", "lxtest"), members_of("Two", "lxtest")))
ok(DBS["Two"].state.execute("SELECT 1 FROM room_posts WHERE gid = ?", (gid1,)).fetchone(), "posts keep their group id on the other bot")
ok((ALICE, "owner", False) in members_of("One", "lxtest") and (ALICE, "owner", False) in members_of("Two", "lxtest")
   and (BOB, "owner", False) in members_of("One", "lxtest"),
   "the merge keeps each person's higher room role (Alice owned One's lxtest, joined Two's later as a member)",
   (members_of("One", "lxtest"), members_of("Two", "lxtest")))

# --- one bot delivers: the one that heard the person last ---
told_heard("One", "Two", BOB, T[0] - 50); told_heard("Two", "One", CAROL, T[0] - 50); told_heard("Two", "One", ALICE, T[0] - 50)
for t in NAMES:
    for a in (ALICE, BOB, CAROL):
        DBS[t].state.execute("DELETE FROM deliveries WHERE recipient_id = (SELECT id FROM users WHERE addr = ?)", (a,))
tick(1)
post("One", ALICE, "Alice", "lxtest", "hello all"); tick(5); tick(5)
ok(any("hello all" in x for x in queued("One", CAROL)) and not any("hello all" in x for x in queued("Two", CAROL)),
   "Alice posts on One: Carol (heard by One) gets it from One, not from Two", (queued("One", CAROL), queued("Two", CAROL)))
ok(any("hello all" in x for x in queued("Two", BOB)) and not any("hello all" in x for x in queued("One", BOB)),
   "...and Bob (heard by Two) gets it from Two, not from One", (queued("One", BOB), queued("Two", BOB)))
ok("hello all" in texts("Two", "lxtest"), "the post is in Two's lxtest too")
ok(not queued("One", ALICE) and not queued("Two", ALICE), "the author gets no copy")

# --- read positions merge: read on One, nothing replayed on Two ---
ack_all("One", CAROL); tick(10); tick(10)
m1 = json.loads(DBS["One"].state.execute("SELECT m.read_marks FROM room_members m JOIN users u ON u.id = m.user_id"
                                         " WHERE u.addr = ?", (CAROL,)).fetchone()[0])
m2 = json.loads(DBS["Two"].state.execute("SELECT m.read_marks FROM room_members m JOIN users u ON u.id = m.user_id"
                                         " WHERE u.addr = ?", (CAROL,)).fetchone()[0])
ok(m1 == m2 and m1.get(SY["One"].origin()), "Carol's read position ({origin: #}) is the same on both", (m1, m2))
heard("Two", CAROL, "Carol", T[0]); told_heard("One", "Two", CAROL, T[0])   # Carol moves to Two
tick(700, 4); tick(70, 4)
ok(not any("hello all" in x or "first" in x for x in queued("Two", CAROL)),
   "Carol now heard by Two: what she read via One isn't sent again", queued("Two", CAROL))

# --- moved: the new bot sends what's unread in the group ---
post("One", ALICE, "Alice", "lxtest", "while you were away"); tick(5); tick(5)
ok(not any("away" in x for x in queued("One", CAROL)), "a new post: One doesn't queue it for Carol (Two hears her now)")
ok(any("away" in x for x in queued("Two", CAROL)), "...Two does", queued("Two", CAROL))
ack_all("Two", CAROL); tick(10); tick(10)
heard("One", CAROL, "Carol", T[0]); told_heard("Two", "One", CAROL, T[0])   # and back to One
tick(700, 4); tick(70, 4)
ok(not any("away" in x for x in queued("One", CAROL)), "back on One: what she got via Two isn't replayed", queued("One", CAROL))
CUT[0] = True
post("Two", BOB, "Bob", "lxtest", "unread by carol")
tick(5); CUT[0] = False; tick(5); tick(5)
# One delivers it (it heard Carol last); suppose that never got through and Carol shows up at Two again
DBS["One"].state.execute("DELETE FROM deliveries WHERE recipient_id = (SELECT id FROM users WHERE addr = ?)", (CAROL,))
heard("Two", CAROL, "Carol", T[0]); told_heard("One", "Two", CAROL, T[0])
tick(700, 4); tick(70, 4)
ok(any("unread by carol" in x for x in queued("Two", CAROL)), "a post nobody gave Carol: the bot that hears her now sends it (catch-up)",
   queued("Two", CAROL))

# --- cut off, both sides post; they merge in time order ---
CUT[0] = True
T[0] += 10; post("One", ALICE, "Alice", "lxtest", "cut: one")
T[0] += 10; post("Two", BOB, "Bob", "lxtest", "cut: two")
T[0] += 10; post("One", ALICE, "Alice", "lxtest", "cut: one again")
pump(4)
CUT[0] = False; tick(5); tick(5)
want = ["cut: one", "cut: two", "cut: one again"]
ok(texts("One", "lxtest")[-3:] == want and texts("Two", "lxtest")[-3:] == want,
   "posted on both while cut off: after reconnecting both show all, in time order", (texts("One", "lxtest")[-3:], texts("Two", "lxtest")[-3:]))

# --- membership, password, flags, bans travel ---
rooms.leave(DBS["Two"], uid("Two", BOB), "lxtest"); tick(5)
ok((BOB, "owner", True) in members_of("One", "lxtest"), "Bob leaves on Two: left on One too", members_of("One", "lxtest"))
rooms.set_password(DBS["One"], "lxtest", "s3cret", "Alice"); tick(5)
h1 = DBS["One"].state.execute("SELECT pw_hash FROM rooms WHERE name = 'lxtest' AND home_bot_id IS NULL").fetchone()[0]
h2 = DBS["Two"].state.execute("SELECT pw_hash FROM rooms WHERE name = 'lxtest' AND home_bot_id IS NULL").fetchone()[0]
ok(h1 and h1 == h2, "a room password set on One works on Two (same hash; never in clear)")
DAVE = "d3" * 32; heard("Two", DAVE, "Dave", T[0])
rep, _ = rooms.join(DBS["Two"], uid("Two", DAVE), "user", "lxtest", "s3cret")
ok("joined" in rep.lower() or "welcome" in rep.lower() or "you're in" in rep.lower(), "Dave joins on Two with that password", rep)
tick(5)
ok((DAVE, "member", False) in members_of("One", "lxtest"), "...and is a member on One", members_of("One", "lxtest"))
rooms.set_flag(DBS["Two"], "lxtest", "readonly", "on", "Bob"); tick(5)
ok(DBS["One"].state.execute("SELECT read_only FROM rooms WHERE name = 'lxtest' AND home_bot_id IS NULL").fetchone()[0] == 1,
   "read-only set on Two: read-only on One")
rooms.set_flag(DBS["Two"], "lxtest", "readonly", "off", "Bob"); tick(5)
print("  ", members.ban(DBS["One"], uid("One", DAVE), None, ["ban", "Dave", "lxtest"], None, "Alice") if False else "")
DBS["One"].state.execute("INSERT INTO bans (user_id, scope, room_id, reason) VALUES (?, 'room', ?, 'spam')",
                         (uid("One", DAVE), rooms.row(DBS["One"], "lxtest")["id"]))
tick(5)
ok(members.active_ban(DBS["Two"], uid("Two", DAVE), None, rooms.row(DBS["Two"], "lxtest")["id"]),
   "banned from lxtest on One: banned there on Two too")
DBS["One"].set("room:lxtest", "keep", "300", "Alice"); tick(5)
ok(DBS["Two"].get("room:lxtest", "keep") == "300", "a room's own settings ([room:lxtest]) are the group's now")

# --- a room made on one bot is on the other ---
print("  ", rooms.create(DBS["Two"], "newroom", uid("Two", BOB), "Bob", [])); tick(5)
ok(rooms.row(DBS["One"], "newroom") is not None and (BOB, "owner", False) in members_of("One", "newroom"),
   "a room created on Two is on One, with its owner")
ok("already exists" in rooms.create(DBS["One"], "newroom", uid("One", ALICE), "Alice", []),
   "...so the same name can't be made again on One")

# --- the audit brings back what a bot lost ---
DBS["Two"].state.execute("DELETE FROM room_members WHERE user_id = (SELECT id FROM users WHERE addr = ?)", (CAROL,))
DBS["Two"].state.execute("DELETE FROM setting_dirty")
DBS["Two"].state.execute("DELETE FROM setting_versions WHERE key LIKE 'room_member:%' AND key LIKE ?", (f"%{CAROL}",))
tick(400); AU["Two"].start(FED["Two"].peer("One")["id"]); pump(30)
ok(any(a == CAROL for a, _, _ in members_of("Two", "lxtest")), "the audit's rooms area brings a lost membership back",
   members_of("Two", "lxtest"))
ok(any(k.startswith("room_post:") for k, *_ in ST["One"].proposed()), "the merge covers rooms and posts")

# --- a record that arrives overwrites all of the shared value (on air 2026-12-11: joined_at kept, copies never agreed) ---
rid2 = rooms.row(DBS["Two"], "lxtest")["id"]
DBS["Two"].state.execute("UPDATE room_members SET joined_at = joined_at + 5000 WHERE room_id = ? AND user_id = ?", (rid2, uid("Two", ALICE)))
DBS["Two"].state.execute("DELETE FROM setting_dirty")
k = f"room_member:lxtest {ALICE}"
DBS["One"].state.execute("INSERT INTO setting_dirty (key) VALUES (?) ON CONFLICT DO NOTHING", (k,)); tick(5)
ok(ST["One"].value(k) == ST["Two"].value(k), "a member record from One overwrites Two's copy, joined time too", (ST["One"].value(k), ST["Two"].value(k)))

# ===== F7: web accounts are the group's =====
EVE = "e4" * 32
heard("One", EVE, "Eve", T[0])
webauth.invite(DBS["One"], uid("One", EVE), "Alice"); tick(5)
ok(webauth.account(DBS["Two"], uid("Two", EVE)) and webauth.account(DBS["Two"], uid("Two", EVE))["state"] == "invited",
   "webinvite on One: Eve's invitation is on Two too")
DBS["One"].state.execute("UPDATE web_accounts SET username = 'eve', pw_hash = ?, pw_set_at = ?, state = 'active' WHERE user_id = ?",
                         (webauth.hash_pw("correct horse 1"), int(T[0]), uid("One", EVE)))   # as setup() does
tick(5)
u2, why = webauth.login(DBS["Two"], "eve", "correct horse 1")
ok(u2 == uid("Two", EVE), "Eve set her password on One's pages: she signs in on Two's with it", why)
print("  ", webauth.change_pw(DBS["Two"], uid("Two", EVE), "correct horse 1", "battery staple 22", "battery staple 22")); tick(5)
ok(webauth.login(DBS["One"], "eve", "battery staple 22")[0] == uid("One", EVE) and webauth.login(DBS["One"], "eve", "correct horse 1")[0] is None,
   "she changes it on Two: the new one works on One, the old one doesn't")
for _ in range(webauth.LOCK_FAILS):
    webauth.login(DBS["One"], "eve", "wrong")
tick(5)
ok("Too many" in webauth.login(DBS["Two"], "eve", "battery staple 22")[1], "locked after wrong passwords on One: locked on Two too")
DBS["Two"].state.execute("UPDATE web_accounts SET locked_until = NULL WHERE user_id = ?", (uid("Two", EVE),)); tick(5)
webauth.disable(DBS["One"], uid("One", EVE), "Alice"); tick(5)
ok(webauth.login(DBS["Two"], "eve", "battery staple 22")[0] is None, "disabled on One: can't sign in on Two")
tok, _ = webauth.start_session(DBS["One"], uid("One", EVE)); tick(5)
ok(webauth.session(DBS["Two"], tok) is None, "sessions stay on the site they were made on")
diff, only, lines = ST["One"].compare("One", "Two", [[k, 0, "x", {"username": "eve", "pw_hash": "scrypt$x", "state": "active"}]
                                                    for k in ["web_account:" + EVE]])
ok(not any("scrypt" in l for l in lines) and any("eve" in l for l in lines), "the merge report shows the username, never the hash", lines)

# ===== F8: who heard whom, and places, by the group layer =====
SENT = []
for t in DBS:
    _send = FED[t].send
    FED[t].send = lambda bid, typ, _s=_send, _t=t, **b: (SENT.append((_t, typ)), _s(bid, typ, **b))[1]
DAVE, FRED = "d4" * 32, "f6" * 32
heard("One", DAVE, "Dave", T[0])
places.record(DBS["One"], DAVE, 51.5, -0.12, "advert", at=int(T[0]))   # a made-up place
FED["One"].heard(DAVE, "Dave"); tick(5)
row = DBS["Two"].state.execute("SELECT b.tag, h.how FROM fed_heard h JOIN bots b ON b.id = h.bot_id WHERE h.user_id = ?",
                               (uid("Two", DAVE),)).fetchall()
ok(row == [("One", "meshcore")], "One heard Dave: Two knows (fed_heard) by the group layer", row)
ok(not any(t == "HEARD" for _, t in SENT), "no HEARD message between bots of the group", SENT[:3])
pl = DBS["Two"].state.execute("SELECT source FROM positions WHERE pubkey = ?", (DAVE,)).fetchall()
ok(pl == [("via One",)], "...with his place (share_places yes), kept as via One", pl)
ok(DBS["Two"].state.execute("SELECT name FROM users WHERE addr = ?", (DAVE,)).fetchone()[0] == "Dave", "...and his name")
# a newer position goes to the group at once, not after the 30-min heard limit (owner 2026-12-12)
def two_dave(): return DBS["Two"].state.execute("SELECT round(lat, 3), last_at FROM positions WHERE pubkey = ? ORDER BY last_at DESC LIMIT 1", (DAVE,)).fetchone()
t0 = int(T[0])
places.record(DBS["One"], DAVE, 51.5001, -0.12, "telemetry", at=t0 + 400)   # the same stay, a newer fix
FED["One"].heard(DAVE, "Dave"); tick(5)
ok(two_dave() == (51.5, t0 + 400), "a newer fix of the same place reaches Two at once (seconds after the last heard)", two_dave())
places.record(DBS["One"], DAVE, 51.5001, -0.12, "advert", at=t0 + 500)
FED["One"].heard(DAVE, "Dave"); tick(5)
ok(two_dave() == (51.5, t0 + 400), "...but not again within 5 min when he hasn't moved", two_dave())
places.record(DBS["One"], DAVE, 51.6, -0.12, "advert", at=t0 + 520)   # 11 km on
FED["One"].heard(DAVE, "Dave"); tick(5)
ok(two_dave() == (51.6, t0 + 520), "a move goes at once", two_dave())
DBS["Two"].set("federation", "share_places", "no", "t"); tick(5)
ok(DBS["One"].get("federation", "share_places") == "no", "share_places is a group setting: off on Two, off on One")
heard("One", FRED, "Fred", T[0])
places.record(DBS["One"], FRED, 52.0, 0.5, "advert", at=int(T[0]))
FED["One"].heard(FRED, "Fred"); tick(5)
ok(DBS["Two"].state.execute("SELECT 1 FROM fed_heard WHERE user_id = ?", (uid("Two", FRED),)).fetchone()
   and not DBS["Two"].state.execute("SELECT 1 FROM positions WHERE pubkey = ?", (FRED,)).fetchone(),
   "places off: Fred heard on Two's books, no place sent")
DBS["Two"].set("federation", "share_places", "yes", "t"); tick(5)
ok([r[0] for r in DBS["One"].state.execute("SELECT origin FROM group_heard ORDER BY origin")]
   == [r[0] for r in DBS["Two"].state.execute("SELECT origin FROM group_heard ORDER BY origin")], "group_heard the same on both")
tick(400)   # past audit_settle_s: recent changes are left out of audits
DBS["Two"].state.execute("DELETE FROM group_heard"); DBS["Two"].state.execute("DELETE FROM fed_heard"); DBS["Two"].state.execute("DELETE FROM setting_versions WHERE key LIKE 'heard:%'")   # as an older backup
AU["One"].start(FED["One"].peer("Two")["id"]); tick(5, 30)
ok(DBS["Two"].state.execute("SELECT count(*) FROM fed_heard WHERE user_id IN (?, ?)", (uid("Two", DAVE), uid("Two", FRED))).fetchone()[0] == 2,
   "lost on Two: the audit brings who-heard-whom back", [l for l in LOG[-6:] if "audit" in l])

tick(400)
keys = {k for t in NAMES for (k,) in DBS[t].state.execute("SELECT key FROM setting_versions")}
odd = [k for k in sorted(keys) if GS.is_group_key(k) and ST["One"].value(k) != ST["Two"].value(k)]
ok(not odd, "every shared key reads the same on both bots at the end", odd[:3])
bad = [n for n in AU["One"].areas if AU["One"].entries(n) != AU["Two"].entries(n)]
ok(not bad, "...and every audit area matches (keys, versions, content)", bad)

print(f"\n{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
