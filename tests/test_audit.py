"""Audit and full sync (fedaudit.py; backlog B3 F1a, spec 23.2a): bots in
one federation group, each with its own DB and a test data area, joined
by a fake LXMF wire. No Reticulum needed.

Run: python tests/test_audit.py   (or python tests/run_tests.py for all)
"""
import os, sys, tempfile, json, sqlite3, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
base = os.environ.get("ROBOCORE_DATA") or tempfile.mkdtemp(prefix="robocore-test-")
os.environ["ROBOCORE_CLOCK"] = "synced"
import robodb, federation, fedsync, fedaudit, lxmfq as Q

LOG, TOLD = [], []
NAMES = ["One", "Two", "Three", "Four"]
ADDR = {n: c * 32 for n, c in zip(NAMES, "abcd")}
DBS, FED, SY, AU = {}, {}, {}, {}
T = [time.mktime((2026, 12, 11, 12, 0, 0, 0, 0, -1))]   # fake time: noon, local
KEEP = [10**9]   # the test area keeps records newer than this many seconds

def area_for(tag):
    con = lambda: DBS[tag].state
    def rows():
        return [(k, [at, o], json.loads(b)) for k, at, o, b in
                con().execute("SELECT key, at, origin, body FROM t_notes WHERE at > ?", (T[0] - KEEP[0],))]
    def get(k):
        r = con().execute("SELECT at, origin, body FROM t_notes WHERE key = ?", (k,)).fetchone()
        return ([r[0], r[1]], json.loads(r[2])) if r else None
    def put(k, v, c):
        con().execute("INSERT INTO t_notes (key, at, origin, body) VALUES (?, ?, ?, ?) ON CONFLICT(key) DO UPDATE"
                      " SET at = excluded.at, origin = excluded.origin, body = excluded.body", (k, v[0], v[1], json.dumps(c)))
    return fedaudit.Area("notes", rows, get, put)

def mk(tag):
    d = robodb.RoboDB(Path(base) / tag, log=lambda *a: None); d.open()
    d.set("federation", "tag", tag, "t")
    d.state.execute("CREATE TABLE IF NOT EXISTS t_notes (key TEXT PRIMARY KEY, at INTEGER, origin TEXT, body TEXT)")
    lg = lambda t, tag=tag: LOG.append(f"{tag}: {t}")
    f = federation.Federation(d, log=lg); f.notify = lambda text, tag=tag: TOLD.append((tag, text))
    s = fedsync.FedSync(f, log=lg); s.now = lambda: T[0]
    a = fedaudit.FedAudit(f, s, log=lg); a.now = lambda: T[0]
    ar = area_for(tag); a.add_area(ar)
    def apply(c, ar=ar):   # the change log's applier for the same data (last change wins)
        cur = ar.get(c["key"])
        if cur is None or (c["at"], c["origin"]) > tuple(cur[0]):
            ar.put(c["key"], [c["at"], c["origin"]], c["body"])
    s.on_apply("test.note", apply)
    DBS[tag], FED[tag], SY[tag], AU[tag] = d, f, s, a

def note(tag, key, n):
    """A change on this bot: stored here, then shared through the change log."""
    AU[tag].areas["notes"].put(key, [int(T[0]), SY[tag].origin()], {"n": n})
    SY[tag].record("test.note", key, {"n": n})

offline = set()
n = 0
sent = []
def wire():
    global n
    for me in list(DBS):
        for row in Q.take_out(DBS[me].state):
            to = next((t for t, a in ADDR.items() if a == row["peer"]), None)
            if to is None or to in offline or me in offline:
                Q.mark(DBS[me].state, row["id"], "failed"); continue
            n += 1
            sent.append((me, to, json.loads(row["text"])["t"]))
            Q.put_in(DBS[to].state, ADDR[me], row["text"], f"w{n}", kind="fed")
            Q.mark(DBS[me].state, row["id"], "delivered")
def pump(rounds=12):
    for _ in range(rounds):
        for t in DBS:
            if t not in offline:
                FED[t].step()
        wire()
def later(s=61, rounds=6):
    T[0] += s; pump(rounds)
def notes(tag):
    return sorted(DBS[tag].state.execute("SELECT key, at, origin, body FROM t_notes").fetchall())
def last(tag, peer, area=""):
    return DBS[tag].state.execute("SELECT a.state, a.fixed, a.detail FROM sync_audits a JOIN bots b ON b.id = a.bot_id"
                                  " WHERE b.tag = ? AND a.area = ?", (peer, area)).fetchone()
res = []
def ok(c, m, g=""): print(("PASS " if c else "FAIL ") + m + (f"\n     {g!r}" if g != "" else "")); res.append(bool(c))
def pid(a, b): return FED[a].peer(b)["id"]

for t in ("One", "Two", "Three"):
    mk(t)
for a in ("One", "Two", "Three"):
    for b in ("One", "Two", "Three"):
        if a != b: FED[a].add_peer(b, ADDR[b], "owner")
pump(); FED["One"].set_group("Fed0", "owner"); pump(20)
for t in DBS:   # the older scenarios below jump days at a time (no monthly full syncs): see "full sync first" at the end
    DBS[t].set("federation", "full_sync_days", "365", "t")
for i in range(30):
    note(["One", "Two", "Three"][i % 3], f"k{i}", i)
    T[0] += 60
pump(20); later(400)
ok(notes("One") == notes("Two") == notes("Three") and len(notes("One")) == 30, "30 notes everywhere by the change log")

# --- same data: one digest each, nothing more ---
mark = len(sent)
AU["One"].start(pid("One", "Two")); pump()
types = {t for _, _, t in sent[mark:]}
ok(last("One", "Two") == ("ok", 0, "") and last("Two", "One") == ("ok", 0, ""), "same data: audit ok on both sides", last("One", "Two"))
ok(types <= {"AUDIT", "AUDIT_R"}, "...with only AUDIT and AUDIT_R (no lists, no records)", types)

# --- a record changed by hand (same version) ---
DBS["Three"].state.execute("UPDATE t_notes SET body = '{\"n\": 999}' WHERE key = 'k4'")
DBS["Two"].state.execute("DELETE FROM t_notes WHERE key = 'k7'")
mark = len(sent)
AU["Two"].start(pid("Two", "Three")); pump(20)
ok(notes("Two") == notes("Three"), "changed by hand (same version) on Three, deleted on Two: both identical after")
ok(dict((k, b) for k, _, _, b in notes("Two"))["k7"] == '{"n": 7}', "the lost record is back on Two")
st = last("Two", "Three")
ok(st[0] == "repaired" and st[1] == 2, "logged: repaired 2", st)
ok(last("Two", "Three", "notes")[0] == "repaired", "...per area too")
ok("KEYS" in {t for _, _, t in sent[mark:]} and "ADVANCE" not in {t for _, _, t in sent[mark:]}, "buckets compared (KEYS); no ADVANCE in a plain audit")
k4 = [b for k, _, _, b in notes("Two") if k == "k4"][0]
AU["One"].start(pid("One", "Two")); pump(20)
ok([b for k, _, _, b in notes("One") if k == "k4"][0] == k4, "One picks the same winner for k4 (version, then hash)")

# --- in-flight changes aren't flagged ---
offline.add("Three")
note("One", "fresh", 1)
pump()
mark = len(sent)
DBS["Three"].state  # Three is off: One-Two audit with a change seconds old on both
AU["One"].start(pid("One", "Two")); pump()
ok(last("One", "Two")[0] == "ok", "a change seconds old: left out, audit ok")
offline.discard("Three"); later(400, 12)

# --- records past the area's keep aren't compared ---
DBS["Two"].state.execute("INSERT INTO t_notes VALUES ('ancient', ?, 'zz', '{\"n\": 0}')", (int(T[0] - 400 * 86400),))
KEEP[0] = 300 * 86400
AU["One"].start(pid("One", "Two")); pump(20)
ok(last("One", "Two")[0] == "ok" and not any(k == "ancient" for k, *_ in notes("One")),
   "a record past the keep window (on Two only): not compared, not copied")
KEEP[0] = 10**9
DBS["Two"].state.execute("DELETE FROM t_notes WHERE key = 'ancient'")

# --- a bot restored from a 2-month-old backup ---
saved = sqlite3.connect(":memory:"); DBS["Two"].state.backup(saved)
two_seq = SY["Two"].vec()[SY["Two"].origin()]
for i in range(60):   # 60 days of changes, Two's too
    note(["One", "Two", "Three"][i % 3], f"d{i}", i)
    T[0] += 86400; pump(6)
pump(20)
want = notes("One")
ok(notes("Two") == want == notes("Three"), "60 days on: all hold the same")
for t in ("One", "Three"):
    SY[t].trim()
offline.add("Two")
saved.backup(DBS["Two"].state)   # Two's SD card restored from the backup
SY["Two"].peer_vec.clear(); SY["Two"].pending.clear()
offline.discard("Two"); FED["Two"].hello_sent = False
for _ in range(40):
    later(61, 4)
ok(notes("Two") == want, "restored Two: all data back (full sync)", len(notes("Two")))
ok(any("Two: " in l and "full sync" in l for l in LOG), "...after a peer said it's behind the log (FULL_PLEASE)")
ok(SY["Two"].vec().get(SY["Two"].origin(), 0) > two_seq, "Two's own numbering carries on after what the peers hold", SY["Two"].vec())
ok(any("restored from a backup" in l for l in LOG), "...logged")
ok(SY["Two"].vec() == SY["One"].vec(), "the change log carries on from the peer's marks (ADVANCE)", (SY["Two"].vec(), SY["One"].vec()))
note("Two", "after", 1); pump(20)
ok(("after" in {k for k, *_ in notes("One")}) and SY["One"].vec() == SY["Two"].vec(), "a new change on Two flows normally again")

# --- a brand-new bot brought up ---
mk("Four")
for t in ("One", "Two", "Three"):
    FED[t].add_peer("Four", ADDR["Four"], "owner"); FED["Four"].add_peer(t, ADDR[t], "o4")
for _ in range(40):
    later(61, 4)
ok(notes("Four") == notes("One") and len(notes("Four")) > 90, "new bot Four: every record, by full sync", len(notes("Four")))
ok(SY["Four"].vec() == SY["One"].vec(), "...and the change log carries on from there")
fulls = [l for l in LOG if l.startswith("Four: ") and "full sync from" in l and "started" in l]
ok(len(fulls) == 1, "one full sync, not one per peer", fulls)
first_full = next((i for i, l in enumerate(LOG) if l.startswith("Four: ") and "full sync from" in l), len(LOG))
early = [l for l in LOG[:first_full] if ("audit with Four started" in l) or (l.startswith("Four: ") and "audit with" in l and "started" in l)]
ok(not early, "the new bot comes up to speed by a full sync first, whatever its origin id: no plain audit before it", early)

# --- ADVANCE nobody asked for is ignored ---
v = SY["Three"].vec()
FED["One"].send(pid("One", "Three"), "ADVANCE", rid="bogus", marks={"x" * 16: 99}); pump()
ok(SY["Three"].vec() == v, "an ADVANCE nobody asked for: ignored")

# --- a big repair tells the owners; a failed audit too ---
DBS["Three"].state.execute("DELETE FROM t_notes WHERE key LIKE 'd%'")
TOLD.clear()
AU["Three"].start(pid("Three", "One")); pump(30)
ok(last("Three", "One")[1] >= 60 and any("repaired" in x for _, x in TOLD), "repairing more than audit_tell: owners told", TOLD[:1])
TOLD.clear(); offline.add("One")
AU["Two"].start(pid("Two", "One")); pump(); T[0] += 3700; pump(2)
ok(last("Two", "One")[0] == "failed" and any("failed" in x for _, x in TOLD), "no answer within the time: failed, owners told", last("Two", "One"))
offline.discard("One")

# --- nightly ---
for t in DBS: DBS[t].state.execute("DELETE FROM sync_audits")
day = time.localtime(T[0])
T[0] = time.mktime((day.tm_year, day.tm_mon, day.tm_mday + 1, 4, 0, 5, 0, 0, -1))
mark = len(sent)
for _ in range(70):
    T[0] += 60; pump(2)
pairs = {tuple(sorted((a, b))) for a, b, t in sent[mark:] if t == "AUDIT"}
audits = [(a, b) for a, b, t in sent[mark:] if t == "AUDIT"]
ok(len(pairs) == 6 and len(audits) == 6, "at audit_hour: each pair of the 4 bots audited once", audits)
ok(all(last(t, p)[0] == "ok" for t in DBS for p in DBS if p != t), "...all ok")

st = AU["One"].status()
st = [x for x in st if not x.startswith("full sync")]
ok(len(st) == 3 and all(" ok " in x for x in st), "status for `sync`: the last audit per peer", st)

# --- full sync first (owner, 2026-12-11): no audits without a full sync within full_sync_days ---
for t in DBS:
    DBS[t].set("federation", "full_sync_days", "30", "t")
    DBS[t].state.execute("DELETE FROM sync_audits")
T[0] += 40 * 86400   # everyone's last full sync ran out (nobody was up at audit_hour for 40 days, say)
ok(not any(AU[t].ready() for t in DBS), "40 days without a full sync: no bot is ready", {t: AU[t].full_at() for t in DBS})
ok(any("waiting for a full sync" in x for x in AU["Two"].status()), "...`sync` says it waits for a full sync", AU["Two"].status())
day = time.localtime(T[0])
T[0] = time.mktime((day.tm_year, day.tm_mon, day.tm_mday + 1, 3, 50, 0, 0, 0, -1))
mark, TOLD[:] = len(sent), []
for _ in range(120):
    T[0] += 60; pump(2)
low = min(DBS, key=lambda t: SY[t].origin())
ok(any(l.startswith(f"{low}: ") and "counts as the good one" in l for l in LOG), "every peer said NOT_READY: the lowest origin counts as the good copy", low)
ok(any("good copy" in x for _, x in TOLD), "...owners told", TOLD[:1])
ok(all(AU[t].ready() for t in DBS), "...and the others full-sync from it: all ready again", {t: AU[t].ready() for t in DBS})
first_full = min((i for i, (a, b, t) in enumerate(sent) if i >= mark and t == "ADVANCE"), default=len(sent))
plain = [(a, b) for i, (a, b, t) in enumerate(sent) if mark <= i < first_full and t == "AUDIT"]
T[0] += 28 * 86400
day = time.localtime(T[0])
T[0] = time.mktime((day.tm_year, day.tm_mon, day.tm_mday, 4, 0, 5, 0, 0, -1))
mark_log = len(LOG)
for _ in range(70):
    T[0] += 60; pump(2)
ok(any("monthly full sync from" in l for l in LOG[mark_log:]), "28 days on, at audit_hour: the monthly full sync (before it runs out)",
   [l for l in LOG[mark_log:] if "full" in l][:3])
ok(all(AU[t].ready() and T[0] - AU[t].full_at() < 86400 for t in DBS), "...every bot's full sync is fresh again",
   {t: int(T[0] - AU[t].full_at()) for t in DBS})

print(f"\n{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
