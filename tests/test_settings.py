"""Group settings (groupsettings.py; backlog B3 F3): the STATREP settings
and questions, profile fields, room defaults, ... are the federation
group's; radio, delivery and the like stay per bot. Bots on a fake LXMF
wire, each with its own DB. No Reticulum.

Run: python tests/test_settings.py   (or python tests/run_tests.py for all)
"""
import os, sys, tempfile, json, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
base = os.environ.get("ROBOCORE_DATA") or tempfile.mkdtemp(prefix="robocore-test-")
os.environ["ROBOCORE_CLOCK"] = "synced"
import robodb, federation, fedsync, fedaudit, people, groupsettings as GS, clock, lxmfq as Q

LOG, REPORT = [], []
NAMES = ["One", "Two", "Three"]
ADDR = {n: c * 32 for n, c in zip(NAMES, "abc")}
DBS, FED, SY, AU, PP, ST = {}, {}, {}, {}, {}, {}
T = [float(int(time.time()) // 60 * 60 + 3600)]  # an hour ahead of the real clock: SQL stamps (real time) are older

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
    DBS[tag], FED[tag], SY[tag], AU[tag], PP[tag], ST[tag] = d, f, s, a, p, g

n = 0
def wire():
    global n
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
def cfg(tag, topic, field):
    r = DBS[tag].state.execute("SELECT value, updated_by FROM config WHERE topic = ? AND field = ?", (topic, field)).fetchone()
    return r
def ask(tag, field):
    r = DBS[tag].state.execute("SELECT ask FROM statrep_fields WHERE field = ?", (field,)).fetchone()
    return r[0] if r else None
def dirty(tag):
    return [k for (k,) in DBS[tag].state.execute("SELECT key FROM setting_dirty")]
res = []
def ok(c, m, g=""): print(("PASS " if c else "FAIL ") + m + (f"\n     {g!r}" if g != "" else "")); res.append(bool(c))

ok(GS.is_group("statrep", "guests") and GS.is_group("room:*", "keep") and GS.is_group("web", "trust_days")
   and not GS.is_group("web", "port") and not GS.is_group("delivery", "tick_ms") and not GS.is_group("bot", "allowed_senders"),
   "which settings are the group's (STATREP, room defaults, web policy) and which a bot's own (port, delivery, owners)")

for t in ("One", "Two"):
    mk(t)
# --- before the group: the bots ran apart ---
DBS["One"].set("statrep", "current_days", "5", "owner")
DBS["Two"].set("relay", "per_hour", "50", "owner")
T[0] += 10
DBS["Two"].set("statrep", "current_days", "3", "owner")
DBS["Two"].state.execute("UPDATE statrep_fields SET ask = 'How are things?' WHERE field = 'overall'")
pump()
ok("config:statrep.current_days" in dirty("One"), "no group yet: a change waits, marked")
ok(DBS["One"].set("statrep", "current_days", "6", "owner") and DBS["One"].set("statrep", "current_days", "5", "owner")
   and DBS["One"].set("room:lobby", "summary", "x", "o") and DBS["One"].unset("room:lobby", "summary", "o"),
   "the same setting changed again while marked: still saves (upsert in the trigger)")
DBS["One"].set("delivery", "tick_ms", "2000", "owner"); pump()
ok("config:delivery.tick_ms" not in dirty("One"), "a bot's own setting: just unmarked")
for a, b in (("One", "Two"), ("Two", "One")):
    FED[a].add_peer(b, ADDR[b], "owner")
pump(); FED["One"].set_group("Fed0", "owner")
for _ in range(10):
    tick(61, 4)
ok(cfg("One", "statrep", "current_days")[0] == cfg("Two", "statrep", "current_days")[0],
   "once in a group, the marked changes are shared: both agree", (cfg("One", "statrep", "current_days"), cfg("Two", "statrep", "current_days")))

# --- the merge also covers settings ---
mk("Three")
DBS["Three"].set("users", "open_signup", "yes", "owner")
FED["Three"].set_group("Fed0x", "o3")  # another group for now: nothing flows
PP["One"].merge_dry_run(REPORT.append); pump(10)
rep = (Path(base) / "logs" / "merge-report.txt").read_text(encoding="utf-8")
ok("Settings, profiles, STATREPs:" in REPORT[-1], "the merge dry run reports settings too", REPORT[-1])
ok("setting statrep_fields:overall: differs" in rep or "statrep_fields:overall" not in rep,
   "a question changed by hand on one side: listed (one is kept)", rep)
PP["One"].merge(); pump(30)
for _ in range(8):
    tick(400, 4)
ok(ask("One", "overall") == ask("Two", "overall"), "after the merge both ask the same question", (ask("One", "overall"), ask("Two", "overall")))
ok(cfg("One", "relay", "per_hour")[0] == "50", "a setting changed only on Two before: One gets it", cfg("One", "relay", "per_hour"))

# --- after: changes travel, whichever way they're made ---
tick(10)
DBS["One"].set("statrep", "guests", "no", "owner"); pump()
ok(cfg("Two", "statrep", "guests") == ("no", "peer:sync"), "set on One (a command / set_config.py): Two has it")
ok(dirty("Two") == [] and dirty("One") == [], "not sent back (no marks left)")
DBS["Two"].state.execute("UPDATE statrep_fields SET ask = 'Overall: all good?' WHERE field = 'overall'"); pump()
ok(ask("One", "overall") == "Overall: all good?", "a STATREP question changed on Two (even by hand in sqlite): asked on One")
DBS["Two"].state.execute("INSERT INTO statrep_fields (field, label, ask, type, sort) VALUES ('gen_fuel', 'Generator fuel', 'Generator fuel OK?', 'yesno', 95)"); pump()
ok(ask("One", "gen_fuel") == "Generator fuel OK?", "a new question on Two: One has it")
T[0] += 5; DBS["One"].state.execute("DELETE FROM statrep_fields WHERE field = 'gen_fuel'"); pump()
ok(ask("Two", "gen_fuel") is None, "deleted on One: gone on Two")
DBS["One"].set("room:*", "keep", "300", "owner"); pump()
ok(cfg("Two", "room:*", "keep")[0] == "300", "room defaults travel")
DBS["One"].state.execute("UPDATE profile_fields SET label = 'Call sign' WHERE field = (SELECT field FROM profile_fields LIMIT 1)"); pump()
f1 = DBS["One"].state.execute("SELECT field, label FROM profile_fields WHERE label = 'Call sign'").fetchone()
ok(f1 and DBS["Two"].state.execute("SELECT label FROM profile_fields WHERE field = ?", (f1[0],)).fetchone()[0] == "Call sign",
   "a profile field changed on One: Two has it")
DBS["One"].set("delivery", "tick_ms", "1700", "owner"); pump()
ok(cfg("Two", "delivery", "tick_ms")[0] != "1700", "a bot's own setting stays on that bot")

# --- both change it: the later wins on both ---
tick(10)
DBS["One"].set("statrep", "remind_h", "12", "owner"); FED["One"].step(); wire(); T[0] += 5
DBS["Two"].set("statrep", "remind_h", "6", "owner"); pump()   # One's change reaches Two before Two sent its own
ok(cfg("One", "statrep", "remind_h")[0] == cfg("Two", "statrep", "remind_h")[0] == "6", "both changed: the later (6 on Two) wins on both")

# --- clock not synced: the change waits, then goes ---
os.environ["ROBOCORE_CLOCK"] = "unsynced"; clock._cache = None
DBS["One"].set("statrep", "timeout_min", "20", "owner"); pump()
ok(cfg("Two", "statrep", "timeout_min")[0] != "20" and "config:statrep.timeout_min" in dirty("One"), "clock not synced: kept here, waits")
os.environ["ROBOCORE_CLOCK"] = "synced"; clock._cache = None; pump()
ok(cfg("Two", "statrep", "timeout_min")[0] == "20", "...and goes once it is")

# --- the audit repairs a missed change ---
DBS["Two"].state.execute("UPDATE config SET value = 'maybe', updated_by = 'peer:lost' WHERE topic = 'statrep' AND field = 'guests'")
tick(400); AU["One"].start(FED["One"].peer("Two")["id"]); pump(30)
ok(cfg("One", "statrep", "guests")[0] == cfg("Two", "statrep", "guests")[0], "an audit makes a setting the same on both (settings area)",
   (cfg("One", "statrep", "guests"), cfg("Two", "statrep", "guests")))
DBS["One"].set("statrep", "guests", "no", "owner"); pump()

# --- a new bot gets the group's settings ---
DBS["Three"].state.execute("DELETE FROM config WHERE topic = 'federation' AND field IN ('group', 'group_id')")
FED["Three"].add_peer("One", ADDR["One"], "o3"); FED["One"].add_peer("Three", ADDR["Three"], "owner")
for _ in range(12):
    tick(61, 4)
ok(FED["Three"].group()[0] == "Fed0" and cfg("Three", "statrep", "guests")[0] == "no" and ask("Three", "overall") == "Overall: all good?",
   "new bot Three joins: gets the group's settings and questions", (cfg("Three", "statrep", "guests"), ask("Three", "overall")))

# ===== F4: profiles (user_info) are the group's too =====
import profiles
BOB = "b0" * 32
def info(tag, addr):
    return sorted((f, v, vis) for f, v, vis in DBS[tag].state.execute(
        "SELECT i.field, i.value, i.visibility FROM user_info i JOIN users u ON u.id = i.user_id WHERE u.addr = ?", (addr,)))
def buid(tag):
    DBS[tag].user_heard(BOB, "Bob")
    return DBS[tag].state.execute("SELECT id FROM users WHERE addr = ?", (BOB,)).fetchone()[0]
field = DBS["One"].state.execute("SELECT field FROM profile_fields WHERE mesh = 1 AND type = 'text' ORDER BY sort LIMIT 1").fetchone()[0]
tick(10)
r = profiles.set_field(DBS["One"], buid("One"), field, "KA0TST", "Bob"); pump()
ok((field, "KA0TST", "local") in info("Two", BOB) and (field, "KA0TST", "local") in info("Three", BOB),
   "set FIELD on One: Two and Three have it (Bob new to them: made there)", (r, info("Two", BOB)))
ok("anyone in group Fed0 can see it" in r, "the reply says who sees it: anyone in the group", r)
tick(10); profiles.visibility(DBS["Two"], buid("Two"), field, "private"); pump()
ok((field, "KA0TST", "private") in info("One", BOB), "vis private on Two: private on One too")
tick(10); profiles.set_field(DBS["Two"], buid("Two"), field, "KA0NEW", "Bob"); pump()
ok((field, "KA0NEW", "private") in info("One", BOB), "changed on Two: One has the new value (visibility kept)", info("One", BOB))
tick(10); profiles.clear(DBS["One"], buid("One"), field, "Bob"); pump()
ok(info("Two", BOB) == [] and info("Three", BOB) == [], "clear on One: gone everywhere")
tick(10); profiles.set_field(DBS["Three"], buid("Three"), field, "KA0ABC", "Bob"); pump(); tick(10)
profiles.forget(DBS["Two"], buid("Two"), True, "Bob"); pump()
ok(info("One", BOB) == [] and info("Three", BOB) == [], "forget me on Two: the profile is gone on every bot")
tick(10); profiles.set_field(DBS["One"], buid("One"), field, "KA0ONE", "Bob"); pump()
DBS["Three"].state.execute("DELETE FROM user_info")   # as if Three never got it (no value, no version):
DBS["Three"].state.execute("DELETE FROM setting_dirty")
DBS["Three"].state.execute("DELETE FROM setting_versions WHERE key LIKE 'user_info:%'")
tick(400); AU["Three"].start(FED["Three"].peer("One")["id"]); pump(30)
ok((field, "KA0ONE", "local") in info("Three", BOB), "the audit's profiles area brings a lost field back", info("Three", BOB))
ok(any(k.startswith("user_info:") for k, *_ in ST["One"].proposed()), "the merge covers profiles too")

# ===== F5: STATREPs (and who's expected) are the group's =====
import statrep
def reps(tag, who=BOB):
    return [(o, t) for o, t in DBS[tag].state.execute(
        "SELECT s.overall, s.status_text FROM statreps s JOIN users u ON u.id = s.user_id WHERE u.addr = ? OR u.name = ?"
        " ORDER BY s.created_at, s.gid", (who, who))]
tick(30)
r = statrep.quick(DBS["Two"], buid("Two"), ["y", "power", "out"], "lxmf"); pump(); tick(30)
ok(reps("One") == [("Y", "power out")] and reps("Three") == [("Y", "power out")], "st y on Two: One and Three have it", (r, reps("One")))
gid = DBS["Two"].state.execute("SELECT gid FROM statreps").fetchone()[0]
ok(gid.startswith(SY["Two"].origin() + ":") and DBS["One"].state.execute("SELECT 1 FROM statreps WHERE gid = ?", (gid,)).fetchone(),
   "the report keeps its group id (Two's origin:number) on every bot", gid)
ok(any("power out" in l for l in statrep.summary(DBS["One"], show_green=True)), "statreps on One lists Bob's report from Two",
   statrep.summary(DBS["One"], show_green=True))
statrep.start(DBS["One"], buid("One"), "mesh")
statrep.answer(DBS["One"], buid("One"), "r"); statrep.answer(DBS["One"], buid("One"), "flooded")
pump()
ok(("R", "flooded") not in reps("Two"), "a report still being answered waits (not sent mid-conversation)")
q = DBS["One"].state.execute("SELECT field FROM statrep_fields WHERE active = 1 AND mesh = 1 AND type = 'gyr' ORDER BY sort LIMIT 1 OFFSET 1").fetchone()[0]
statrep.answer(DBS["One"], buid("One"), "y"); tick(30); tick(30)
row = DBS["Two"].state.execute(f"SELECT overall, status_text, {q} FROM statreps WHERE status_text = 'flooded'").fetchone()
ok(row == ("R", "flooded", "Y"), "once quiet, the whole report goes, with the later answers", (q, row))
ok(not DBS["Two"].state.execute("SELECT 1 FROM statrep_sessions").fetchone(), "the question flow stays on the bot asked (no session on Two)")
statrep.set_expected(DBS["Three"], buid("Three"), False); tick(30)
ok(DBS["One"].state.execute("SELECT e.expected FROM statrep_expect e JOIN users u ON u.id = e.user_id WHERE u.addr = ?", (BOB,)).fetchone() == (0,),
   "not expected (set on Three): the same on One")
rid, errs, known = statrep.save_anonymous(DBS["One"], "Carol Web", {"overall": "G", "status_text": "fine here"}); tick(30); tick(30)
ok(reps("Two", "Carol Web") == [("G", "fine here")], "a web report by someone not signed in travels (by the typed name)", (rid, errs, reps("Two", "Carol Web")))
statrep.delete_web(DBS["One"], rid=rid, by="owner"); tick(30); tick(30)
ok(reps("Two", "Carol Web") == [] and reps("Three", "Carol Web") == [], "deleted on One (spam): gone everywhere")
DBS["Three"].state.execute("DELETE FROM statreps"); DBS["Three"].state.execute("DELETE FROM setting_dirty")
DBS["Three"].state.execute("DELETE FROM setting_versions WHERE key LIKE 'statrep:%'")
tick(400); AU["Three"].start(FED["Three"].peer("One")["id"]); pump(30)
ok(sorted(reps("Three")) == sorted(reps("One")) and len(reps("One")) == 2, "the audit's statreps area brings lost reports back", reps("Three"))
ok(any(k.startswith("statrep:") for k, *_ in ST["One"].proposed()), "the merge covers STATREPs")

print(f"\n{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
