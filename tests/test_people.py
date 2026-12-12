"""People group-wide (people.py; backlog B3 F2, spec 23.4): roles, tags,
share, receipts, names and group owners follow a person to every bot of
the group; the one-time merge (dry run, then yes); the audit's people
area. Bots on a fake LXMF wire, each with its own DB. No Reticulum.

Run: python tests/test_people.py   (or python tests/run_tests.py for all)
"""
import os, sys, tempfile, json, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
base = os.environ.get("ROBOCORE_DATA") or tempfile.mkdtemp(prefix="robocore-test-")
os.environ["ROBOCORE_CLOCK"] = "synced"
import robodb, federation, fedsync, fedaudit, people, statrep, profiles, relay, lxmfq as Q

LOG, REPORT = [], []
NAMES = ["One", "Two", "Three", "Four"]
ADDR = {n: c * 32 for n, c in zip(NAMES, "abcd")}
DBS, FED, SY, AU, PP = {}, {}, {}, {}, {}
T = [float(int(time.time()) // 60 * 60 + 3600)]  # an hour ahead of the real clock: SQL stamps (real time) are older
BOB, ALICE, RMA, RMA_P, CAROL = "b0" * 32, "a1" * 32, "0ef56ae89e98" + "11" * 26, "lxmf:" + "5" * 32, "c2" * 32

def mk(tag):
    d = robodb.RoboDB(Path(base) / tag, log=lambda *a: None); d.open()
    d.set("federation", "tag", tag, "t")
    lg = lambda t, tag=tag: LOG.append(f"{tag}: {t}")
    f = federation.Federation(d, log=lg)
    s = fedsync.FedSync(f, log=lg); s.now = lambda: T[0]
    a = fedaudit.FedAudit(f, s, log=lg); a.now = lambda: T[0]
    p = people.People(d, f, s, a, log=lg); p.now = lambda: T[0]
    d.on_role = p.role_changed
    d.on_person = lambda addr, fl, v, by, p=p: p.changed(addr, fl, v, by)
    DBS[tag], FED[tag], SY[tag], AU[tag], PP[tag] = d, f, s, a, p

n = 0
sent = []
def wire():
    global n
    for me in list(DBS):
        for row in Q.take_out(DBS[me].state):
            to = next((t for t, a in ADDR.items() if a == row["peer"]), None)
            if to is None:
                Q.mark(DBS[me].state, row["id"], "failed"); continue
            n += 1
            sent.append((me, to, json.loads(row["text"])["t"]))
            Q.put_in(DBS[to].state, ADDR[me], row["text"], f"w{n}", kind="fed")
            Q.mark(DBS[me].state, row["id"], "delivered")
def pump(rounds=12):
    for _ in range(rounds):
        for t in DBS:
            FED[t].step()
        wire()
def tick(s=60, rounds=6):
    T[0] += s; pump(rounds)
def who(tag, addr):
    r = DBS[tag].state.execute("SELECT name, role, share, receipts, group_owner, COALESCE(alias, '') FROM users"
                               " WHERE addr = ?", (addr,)).fetchone()
    return tuple(r) if r else None
def tags(tag, addr):
    return sorted(t for (t,) in DBS[tag].state.execute("SELECT t.tag FROM user_tags t JOIN users u ON u.id = t.user_id"
                                                         " WHERE u.addr = ?", (addr,)))
def uid(tag, addr):
    return DBS[tag].state.execute("SELECT id FROM users WHERE addr = ?", (addr,)).fetchone()[0]
def people_of(tag):
    return sorted(DBS[tag].state.execute("SELECT addr, name, role, share, receipts, group_owner FROM users"
                                         " WHERE addr IS NOT NULL").fetchall())
res = []
def ok(c, m, g=""): print(("PASS " if c else "FAIL ") + m + (f"\n     {g!r}" if g != "" else "")); res.append(bool(c))

for t in ("One", "Two"):
    mk(t)
# --- before the group: each bot has its own people (the state today) ---
DBS["One"].user_heard(RMA, "RadioManAlpha", owner=True)
DBS["One"].user_heard(BOB, "Bob"); DBS["One"].set_role(BOB, "Bob", "user", "owner", at=int(T[0] - 9000))
DBS["One"].user_heard(ALICE, "Alice")
statrep.tag(DBS["One"], uid("One", ALICE), "Alice", "statrep", "owner", True)
DBS["Two"].state.execute("INSERT INTO users (kind, lxmf_hash, name, role) VALUES ('lxmf', ?, 'RadioManAlpha_p', 'user')", (RMA_P[5:],))
DBS["Two"].user_heard(BOB, "Bob"); DBS["Two"].set_role(BOB, "Bob", "blocked", "owner", at=int(T[0] - 5000))
DBS["Two"].user_heard(CAROL, "Carol")
DBS["One"].state.execute("UPDATE users SET alias = 'bobby1' WHERE addr = ?", (BOB,))
DBS["Two"].state.execute("UPDATE users SET alias = 'bob2' WHERE addr = ?", (BOB,))
profiles.share(DBS["Two"], uid("Two", BOB), "on")
ok(not DBS["One"].state.execute("SELECT 1 FROM person_versions").fetchone(), "no group yet: nothing versioned")
for a, b in (("One", "Two"), ("Two", "One")):
    FED[a].add_peer(b, ADDR[b], "owner")
pump(); FED["One"].set_group("Fed0", "owner"); pump(20)
ok(FED["Two"].group()[0] == "Fed0", "One and Two in group Fed0")

# --- the merge: dry run first, nothing changes ---
before = (people_of("One"), people_of("Two"))
txt = PP["One"].merge_dry_run(REPORT.append); pump(10)
ok("Nothing changes until" in txt and len(REPORT) == 1, "dry run: asked Two, the report comes back", REPORT)
r = REPORT[0] if REPORT else ""
ok("Bob (b0b0b0b0b0b0) share: set only on Two (1) -> One gets it" in (Path(base) / "logs" / "merge-report.txt").read_text(encoding="utf-8"),
   "a field set on one side only is listed too")
ok("One has 4 people, Two 3" in r and "One gets 1 new" in r and "Two gets 2 new" in r and "1 field(s) differ" in r,
   "report: who gets whom, what differs (roles were already shared by ROLE)", r)
rep = (Path(base) / "logs" / "merge-report.txt").read_text(encoding="utf-8")
ok("Bob (b0b0b0b0b0b0) alias: One 'bobby1', Two 'bob2' -> " in rep
   and "One gets new person Carol" in rep and "Two gets new person Alice" in rep, "full list in logs/merge-report.txt", rep)
ok("Bob (b0b0b0b0b0b0) name: set only on" not in rep, "fields both have the same aren't listed")
ok((people_of("One"), people_of("Two")) == before, "...and nothing changed")
txt = PP["One"].merge(); pump(30)
ok(txt.startswith("Merging:"), "group merge yes", txt)
po = [(a, nm, r_, s_, rc, g) for a, nm, r_, s_, rc, g in people_of("One") if a != RMA]
pt = [(a, nm, r_, s_, rc, g) for a, nm, r_, s_, rc, g in people_of("Two") if a != RMA]
ok(po == pt and len(po) == 4, "after the merge both bots know the same people", (po, pt))
ok(who("One", BOB)[1] == "blocked" and who("One", BOB)[5] == who("Two", BOB)[5], "Bob: blocked on both, one alias on both")
ok(tags("Two", ALICE) == ["statrep"], "Alice's statrep tag reached Two")
ok(who("One", RMA)[1] == "owner" and who("Two", RMA)[1] != "owner", "One's Pi owner stays an owner on One only", who("Two", RMA))
ok(who("One", RMA_P) is not None and who("One", RMA_P)[0] == "RadioManAlpha_p" and who("One", RMA)[0] == "RadioManAlpha",
   "RadioManAlpha and RadioManAlpha_p stay two people")
ok(any("audit with One" in l or "audit:" in l for l in LOG if l.startswith("Two:")), "Two audited with One after the merge")

# --- changes after the merge travel ---
tick(400)
DBS["Two"].set_role(CAROL, "Carol", "user", "owner")
statrep.tag(DBS["One"], uid("One", BOB), "Bob", "net", "owner", True)
profiles.share(DBS["Two"], uid("Two", ALICE), "on")
relay.set_receipts(DBS["One"], uid("One", CAROL), "on")
pump()
ok(who("One", CAROL)[1] == "user", "a role set on Two shows on One")
ok(tags("Two", BOB) == ["net"], "a tag set on One shows on Two")
ok(who("One", ALICE)[2] == 1 and who("Two", CAROL)[3] == 1, "share and receipts travel")
T[0] += 5; statrep.tag(DBS["Two"], uid("Two", BOB), "Bob", "net", "owner", False); pump()
ok(tags("One", BOB) == [], "a tag removed on Two is removed on One")
import places
T[0] += 5; places.set_sharing(DBS["One"], uid("One", BOB), "Bob", "searchteam", "Bob"); pump()
ok(tags("Two", BOB) == ["share_location_searchteam"], "location sharing (a 25-character tag, spec 26.11) reaches Two", tags("Two", BOB))
T[0] += 5; places.set_sharing(DBS["Two"], uid("Two", BOB), "Bob", "off", "Bob"); pump()
ok(tags("One", BOB) == [], "...and turning it off on Two turns it off on One")
DBS["Two"].user_heard(BOB, "Bobby"); pump()
ok(who("One", BOB)[0] == "Bobby", "a new advert name travels")
ok(not any(t == "ROLE" for a, b, t in sent), "no old ROLE messages between bots of one group")

# --- the same field changed on both, the later wins everywhere ---
DBS["One"].set_role(ALICE, "Alice", "user", "owner"); T[0] += 5
DBS["Two"].set_role(ALICE, "Alice", "blocked", "owner"); pump()
ok(who("One", ALICE)[1] == who("Two", ALICE)[1] == "blocked", "both changed Alice: the later (blocked) wins on both")

# --- a third bot joins: brought up with everyone ---
mk("Three")
FED["Three"].add_peer("One", ADDR["One"], "o3"); FED["One"].add_peer("Three", ADDR["Three"], "owner")
for _ in range(10):
    tick(61, 4)
p3 = [x for x in people_of("Three") if x[0] != RMA]
ok(p3 == [x for x in people_of("Two") if x[0] != RMA], "new bot Three: the same people (change log + its first audit)", p3)

# --- the audit repairs a field changed by hand ---
DBS["Three"].state.execute("UPDATE users SET share = 0 WHERE addr = ?", (ALICE,))
tick(400); AU["Three"].start(FED["Three"].peer("One")["id"]); pump(30)
ok(who("Three", ALICE)[2] == who("One", ALICE)[2], "a field changed by hand: the audit makes both the same (people area)")

# --- group owners ---
r = PP["One"].set_group_owner(BOB, "Bobby", True, by_group_owner=False, by_pi_owner=False)
ok("Only this bot's own owners" in r, "not a Pi owner: can't name the first group owner", r)
T[0] += 5; r = PP["One"].set_group_owner(BOB, "Bobby", True, by_group_owner=False, by_pi_owner=True); pump()
ok("now a group owner" in r and PP["Two"].is_group_owner(BOB[:12]) and PP["Three"].is_group_owner(BOB[:12]),
   "the first group owner, named by a Pi owner: a group owner on every bot", r)
r = PP["Two"].set_group_owner(CAROL, "Carol", True, by_group_owner=False, by_pi_owner=True)
ok("Only a group owner" in r, "once there is one, a Pi owner can't name more", r)
T[0] += 5; r = PP["Two"].set_group_owner(CAROL, "Carol", True, by_group_owner=True, by_pi_owner=False); pump()
ok(PP["One"].is_group_owner(CAROL[:12]), "a group owner names another (on Two; seen on One)")
T[0] += 5; PP["One"].set_group_owner(CAROL, "Carol", False, by_group_owner=True, by_pi_owner=False); pump()
r = PP["Two"].set_group_owner(BOB, "Bobby", False, by_group_owner=True, by_pi_owner=False)
ok("last group owner" in r and not PP["Three"].is_group_owner(CAROL[:12]), "the last group owner can't be removed", r)
ok(PP["One"].is_group_owner("lxmf:" + "9" * 32) is False, "is_group_owner: unknown = no")

# --- clock not synced: not shared ---
os.environ["ROBOCORE_CLOCK"] = "unsynced"; import clock; clock._cache = None
statrep.tag(DBS["One"], uid("One", CAROL), "Carol", "late", "owner", True); pump()
ok(tags("Two", "c2" * 32) == [] and any("not shared: clock not synced" in l for l in LOG), "clock not synced: kept here, not shared")
os.environ["ROBOCORE_CLOCK"] = "synced"; clock._cache = None

print(f"\n{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
