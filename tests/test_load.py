"""Load and rebuild (backlog B3 F9): three bots of one federation group, 100
people and a busy week (people heard, roles, profiles, STATREPs, room posts
and deliveries, group settings, web accounts), on a fake LXMF wire. Writes
down the bytes per day between the bots. Then Two is wiped (a new, empty
database: SD card lost, no backup) and rebuilt: it peers again, joins the
group by itself, comes up to speed by one full sync, and must hold exactly
what the others hold, area by area, with no errors logged. New changes flow
both ways afterwards. The owner's runbook for this is docs/rebuild-a-bot.md.

Run: python tests/test_load.py   (or python tests/run_tests.py --full)
"""
TIER = "full"
import os, sys, tempfile, time, random, shutil
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
base = os.environ.get("ROBOCORE_DATA") or tempfile.mkdtemp(prefix="robocore-test-")
os.environ["ROBOCORE_CLOCK"] = "synced"
import robodb, federation, fedsync, fedaudit, people, groupsettings as GS, grouprooms, groupweb, groupheard
import rooms, profiles, statrep, webauth, places
import lxmfq as Q
from delivery import DeliveryEngine

random.seed(7)
LOG = []
NAMES = ["One", "Two", "Zero"]
ADDR = {n: c * 32 for n, c in zip(NAMES, "abc")}
DBS, FED, SY, AU, PP, ST, GR, GH, EN = {}, {}, {}, {}, {}, {}, {}, {}, {}
T = [float(int(time.time()) // 60 * 60 + 3600)]
BYTES = [0, 0]   # bytes, messages on the wire


def mk(tag, gen=0):
    d = robodb.RoboDB(Path(base) / f"{tag}{gen}", log=lambda *a: None); d.open()
    d.set("federation", "tag", tag, "t")
    lg = lambda t, tag=tag: LOG.append(f"{tag}: {t}")
    f = federation.Federation(d, log=lg)
    s = fedsync.FedSync(f, log=lg); s.now = lambda: T[0]
    a = fedaudit.FedAudit(f, s, log=lg); a.now = lambda: T[0]
    p = people.People(d, f, s, a, log=lg); p.now = lambda: T[0]
    g = GS.GroupSettings(d, f, s, a, log=lg); g.now = lambda: T[0]
    p.settings = g
    d.on_role = p.role_changed   # as the listener wires them
    d.on_person = lambda addr, fl, v, by, p=p: p.changed(addr, fl, v, by)
    e = DeliveryEngine(d, lg, lambda *a, **k: None)
    r = grouprooms.GroupRooms(d, f, s, g, e, log=lg); r.now = lambda: T[0]
    groupweb.GroupWeb(d, f, g, log=lg)
    h = groupheard.GroupHeard(d, f, s, g, log=lg)
    DBS[tag], FED[tag], SY[tag], AU[tag], PP[tag], ST[tag], GR[tag], GH[tag], EN[tag] = d, f, s, a, p, g, r, h, e


def wire():
    for me in list(DBS):
        for row in Q.take_out(DBS[me].state):
            to = next((t for t, a in ADDR.items() if a == row["peer"]), None)
            if to is None or to not in DBS:
                Q.mark(DBS[me].state, row["id"], "failed"); continue
            BYTES[0] += len(row["text"].encode()); BYTES[1] += 1
            Q.put_in(DBS[to].state, ADDR[me], row["text"], f"w{BYTES[1]}", kind="fed")
            Q.mark(DBS[me].state, row["id"], "delivered")
def pump(rounds=8):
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


PEOPLE = [(f"{i:02x}" * 32, f"P{i:02d}") for i in range(1, 101)]
def hear(tag, addr, name):
    DBS[tag].user_heard(addr, name)
    FED[tag].heard_sent.pop(addr, None)
    FED[tag].heard(addr, name)
def post(tag, addr, name, room, text):
    u = uid(tag, addr, name)
    err, plan = rooms.post(DBS[tag], u, name, "user", room, text, 150)
    if err:
        return err
    DBS[tag].state.execute("UPDATE room_posts SET ts = ? WHERE room_id = ? AND seq >= ?", (int(T[0]), plan["room_id"], plan["seq"]))
    GR[tag].fanout(plan, u)
def deliver_all(tag):
    """Everything queued on this bot was delivered (as the engine's ack does)."""
    for did, rid, seq, u in DBS[tag].state.execute(
            "SELECT d.id, g.room_id, g.room_seq, d.recipient_id FROM deliveries d JOIN messages g ON g.id = d.message_id"
            " WHERE d.state != 'acked' AND g.room_id IS NOT NULL").fetchall():
        DBS[tag].state.execute("UPDATE deliveries SET state = 'acked' WHERE id = ?", (did,))
        DBS[tag].state.execute("UPDATE room_members SET last_delivered_seq = MAX(last_delivered_seq, ?)"
                               " WHERE room_id = ? AND user_id = ?", (seq, rid, u))


def same_everywhere():
    """Every audit area, key by key (version and content hash), on all bots."""
    bad = []
    for area in AU["One"].areas:
        ref = AU["One"].entries(area)
        for t in NAMES[1:]:
            e = AU[t].entries(area)
            if e != ref:
                diff = sorted(set(ref.items()) ^ set(e.items()))[:3]
                bad.append((area, t, len(ref), len(e), diff))
    return bad
def counts(tag):
    q = lambda sql: DBS[tag].state.execute(sql).fetchone()[0]
    return dict(people=q("SELECT count(*) FROM users WHERE role IN ('user', 'owner')"),
                posts=q("SELECT count(*) FROM room_posts"), statreps=q("SELECT count(*) FROM statreps"),
                profiles=q("SELECT count(*) FROM user_info"), web=q("SELECT count(*) FROM web_accounts"),
                heard=q("SELECT count(*) FROM group_heard"),
                shared_places=len(shared_places(tag)))
def shared_places(tag):
    """People with a place in the group's heard rows (what the group shares) that have a position here."""
    have = {k for (k,) in DBS[tag].state.execute("SELECT DISTINCT pubkey FROM positions")}
    want = {a for (a,) in DBS[tag].state.execute("SELECT u.addr FROM group_heard h JOIN users u ON u.id = h.user_id"
                                                 " WHERE h.place IS NOT NULL")}
    return want & have


for t in NAMES:
    mk(t)
for a in NAMES:
    for b in NAMES:
        if a != b:
            FED[a].add_peer(b, ADDR[b], "owner")
pump()
FED["One"].set_group("Fed0", "owner")
for _ in range(10):
    tick(61, 4)
ok(all(FED[t].group()[0] == "Fed0" for t in NAMES), "three bots in group Fed0")

# --- a busy week ---
home = {a: NAMES[i % 3] for i, (a, _) in enumerate(PEOPLE)}       # the bot each person is near
for a, nm in PEOPLE:
    hear(home[a], a, nm)
    DBS[home[a]].set_role(a, nm, "user", "owner")
    if random.random() < 0.5:
        places.record(DBS[home[a]], a, 40 + random.random(), -100 + random.random(), "advert", at=int(T[0]))  # made-up places
pump(20)
for t, room in zip(NAMES, ("net", "ops", "chat")):
    owner = next(a for a, _ in PEOPLE if home[a] == t)
    rooms.create(DBS[t], room, uid(t, owner), dict(PEOPLE)[owner], [])
tick(61, 10)
for i, (a, nm) in enumerate(PEOPLE):
    t = home[a]
    rooms.join(DBS[t], uid(t, a), "user", ("net", "ops", "chat")[i % 3], None)
tick(61, 10)
field = DBS["One"].state.execute("SELECT field FROM profile_fields WHERE mesh = 1 AND type = 'text' ORDER BY sort LIMIT 1").fetchone()[0]
per_day = []
for day in range(7):
    b0 = BYTES[0]
    for hour in range(24):
        for _ in range(3):   # people move about and are heard
            a, nm = random.choice(PEOPLE)
            hear(random.choice(NAMES), a, nm)
        if 7 <= hour <= 22:
            for _ in range(4):   # room talk
                i = random.randrange(100); a, nm = PEOPLE[i]
                post(home[a], a, nm, ("net", "ops", "chat")[i % 3], f"d{day}h{hour} {nm} says hello to the room")
        if hour == 9:
            for a, nm in random.sample(PEOPLE, 12):   # STATREPs
                statrep.quick(DBS[home[a]], uid(home[a], a), [random.choice("gyr"), "all", "fine", "here"], "lxmf")
            for a, nm in random.sample(PEOPLE, 6):    # profiles
                profiles.set_field(DBS[home[a]], uid(home[a], a), field, f"K{day}{nm}", nm)
        if hour == 12:
            a, nm = random.choice(PEOPLE)
            webauth.invite(DBS[home[a]], uid(home[a], a), "owner")
            random.choice(list(DBS.values())).set("statrep", "current_days", str(3 + day % 3), "owner")
        if hour == 18:
            a, nm = random.choice(PEOPLE)
            DBS[home[a]].set_role(a, nm, random.choice(("user", "guest")), "owner")
        T[0] += 3600; pump(6)
        for t in NAMES:
            deliver_all(t)
    per_day.append(BYTES[0] - b0)
for _ in range(15):
    tick(61, 6)
T[0] += 600; pump(10)
print(f"   wire: {BYTES[1]} messages, {BYTES[0] // 1024} KB in the week; per day KB: {[b // 1024 for b in per_day]}")
c = {t: counts(t) for t in NAMES}
print("   ", c["One"])
ok(c["One"] == c["Two"] == c["Zero"], "after a busy week: people, posts, STATREPs, profiles, web accounts, heard the same on all three", c)
ok(c["One"]["posts"] > 400 and c["One"]["statreps"] >= 70 and c["One"]["people"] >= 90, "...and it was busy", c["One"])
ok(max(per_day) < 3 * 1024 * 1024, "bytes per day between the bots stay modest (under 3 MB for 100 people)", per_day)
bad = same_everywhere()
ok(not bad, "every audit area holds the same keys, versions and content on all three", bad[:2])
dup = DBS["One"].state.execute("SELECT count(*) FROM deliveries d JOIN messages g ON g.id = d.message_id WHERE g.room_id IS NOT NULL").fetchone()[0] \
    + sum(DBS[t].state.execute("SELECT count(*) FROM deliveries d JOIN messages g ON g.id = d.message_id WHERE g.room_id IS NOT NULL").fetchone()[0] for t in NAMES[1:])
ok(dup <= c["One"]["posts"] * 40, "room posts delivered once, not once per bot (deliveries across the bots)", (dup, c["One"]["posts"]))
errs = [l for l in LOG if "Traceback" in l or "error" in l.lower()]
ok(not errs, "no errors logged in the week", errs[:3])

# --- Two is wiped and rebuilt (SD card gone, no backup) ---
old_origin = SY["Two"].origin()
DBS["Two"].close() if hasattr(DBS["Two"], "close") else None
for k in (DBS, FED, SY, AU, PP, ST, GR, GH, EN):
    k.pop("Two")
mark = len(LOG)
T[0] += 3600; pump(4)   # the group carries on without it
a, nm = PEOPLE[0]; post(home[a], a, nm, "net", "while Two was down")
pump(10)
mk("Two", gen=1)           # a fresh database, the same LXMF identity (address) and tag
for p in ("One", "Zero"):
    FED["Two"].add_peer(p, ADDR[p], "owner")    # the owner's `peer add` on the rebuilt bot; One and Zero still know it
for _ in range(40):
    tick(61, 6)
T[0] += 600; pump(10)
new_log = LOG[mark:]
ok(FED["Two"].group()[0] == "Fed0", "rebuilt Two joins group Fed0 by itself", FED["Two"].group())
ok(SY["Two"].origin() != old_origin, "...with a new origin id (the old one's changes stay valid)")
fulls = [l for l in new_log if l.startswith("Two: ") and "full sync from" in l and "started" in l]
ok(len(fulls) == 1, "...and comes up to speed by one full sync", fulls)
done_full = next((i for i, l in enumerate(new_log) if l.startswith("Two: ") and "full sync with" in l and ("ok" in l or "repaired" in l)), len(new_log))
early = [l for l in new_log[:done_full] if l.startswith("Two: ") and "change(s) from" in l]
ok(not early, "...the change log is held back until that full sync is done (nothing replayed twice)", early[:3])
c2 = {t: counts(t) for t in NAMES}
ok(c2["Two"] == c2["One"] == c2["Zero"], "rebuilt Two holds the same people, posts, STATREPs, profiles, web accounts, heard", c2)
bad = same_everywhere()
ok(not bad, "...area by area: keys, versions and content match the others", bad[:2])
ok("while Two was down" in [t for _, _, t in rooms.playback_rows(DBS["Two"], rooms.row(DBS["Two"], "net"), None, 1000)[0]],
   "a post made while it was down is there")
errs = [l for l in new_log if "Traceback" in l or "error" in l.lower()]
ok(not errs, "no errors logged during the rebuild", errs[:3])
i = next(i for i, p in enumerate(PEOPLE) if home[p[0]] == "Two")
a, nm = PEOPLE[i]; room2 = ("net", "ops", "chat")[i % 3]
ok(post("Two", a, nm, room2, "after the rebuild, from Two") is None, "a person near Two posts in their room through Two")
DBS["One"].set("statrep", "current_days", "7", "owner")
for _ in range(5):
    tick(61, 6)
ok("after the rebuild, from Two" in [t for _, _, t in rooms.playback_rows(DBS["Zero"], rooms.row(DBS["Zero"], room2), None, 1000)[0]]
   and DBS["Two"].get("statrep", "current_days") == "7", "afterwards changes flow both ways (a post from Two, a setting from One)")
T[0] += 86400; T[0] = time.mktime(time.localtime(T[0])[:3] + (4, 0, 5, 0, 0, -1))
for d in DBS.values():
    d.state.execute("DELETE FROM sync_audits")
for _ in range(70):
    T[0] += 60; pump(2)
st = {t: AU[t].status() for t in NAMES}
st = {t: [x for x in st[t] if not x.startswith("full sync")] for t in NAMES}
ok(all(all(" ok " in s for s in st[t]) and len(st[t]) == 2 for t in NAMES), "the next nightly audit: all pairs ok, nothing to repair", st)

print(f"\n{sum(res)}/{len(res)} passed")
