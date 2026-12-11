"""The replication core (fedsync.py; backlog B3 F1, spec 23.2): bots in
one federation group, each with its own DB, joined by a fake LXMF wire.
No Reticulum needed.

Run: python tests/test_sync.py   (or python tests/run_tests.py for all)
"""
import os, sys, tempfile, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
base = os.environ.get("ROBOCORE_DATA") or tempfile.mkdtemp(prefix="robocore-test-")
os.environ["ROBOCORE_CLOCK"] = "synced"
import robodb, federation, fedsync, clock, lxmfq as Q

LOG = []
NAMES = ["One", "Two", "Three", "Four"]
ADDR = {n: c * 32 for n, c in zip(NAMES, "abcd")}
DBS, FED, SY, GOT = {}, {}, {}, {}
T = [1_800_000_000.0]   # fake time for budgets and retries
def mk(tag):
    d = robodb.RoboDB(Path(base) / tag, log=lambda *a: None); d.open()
    d.set("federation", "tag", tag, "t")
    f = federation.Federation(d, log=lambda t, tag=tag: LOG.append(f"{tag}: {t}"))
    s = fedsync.FedSync(f, log=lambda t, tag=tag: LOG.append(f"{tag}: {t}"))
    s.now = lambda: T[0]
    GOT[tag] = []
    s.on_apply("test.note", lambda c, tag=tag: GOT[tag].append((c["key"], c["body"]["n"])))
    DBS[tag], FED[tag], SY[tag] = d, f, s
cut = set()        # pairs that can't reach each other, e.g. {("One", "Three")}
offline = set()
sent_bytes = []    # (from, to, type, bytes)
n = 0
def wire():
    global n
    for me in list(DBS):
        for row in Q.take_out(DBS[me].state):
            to = next((t for t, a in ADDR.items() if a == row["peer"]), None)
            if to is None or to in offline or me in offline or (me, to) in cut or (to, me) in cut:
                Q.mark(DBS[me].state, row["id"], "failed"); continue
            n += 1
            sent_bytes.append((me, to, json.loads(row["text"])["t"], len(row["text"])))
            Q.put_in(DBS[to].state, ADDR[me], row["text"], f"w{n}", kind="fed")
            Q.mark(DBS[me].state, row["id"], "delivered")
def pump(rounds=12):
    for _ in range(rounds):
        for t in DBS:
            if t not in offline:
                FED[t].step()
        wire()
def peer_all(names):
    for a in names:
        for b in names:
            if a != b:
                FED[a].add_peer(b, ADDR[b], "owner")
res = []
def ok(c, m, g=""): print(("PASS " if c else "FAIL ") + m + (f"\n     {g!r}" if g != "" else "")); res.append(bool(c))
def q(tag, sql, *a): return DBS[tag].state.execute(sql, a).fetchall()

for t in ("One", "Two", "Three"):
    mk(t)
peer_all(["One", "Two", "Three"])
pump()
# --- no group: nothing replicates ---
r = SY["One"].record("test.note", "k0", {"n": 0}); pump()
ok(r == 1 and GOT["Two"] == [] and not any(x[2] == "CHANGES" for x in sent_bytes),
   "no federation group yet: a change is logged but goes nowhere")
FED["One"].set_group("Fed0", "owner"); pump(20)
ok(all(FED[t].group()[0] == "Fed0" for t in ("One", "Two", "Three")), "all three in group Fed0")
ok(GOT["Two"] == [("k0", 0)] and GOT["Three"] == [("k0", 0)], "...and then the earlier change arrives everywhere", GOT)

# --- a change flows to every peer, applied once ---
SY["Two"].record("test.note", "k1", {"n": 1}); pump()
ok(GOT["One"][-1] == ("k1", 1) and GOT["Three"][-1] == ("k1", 1), "a change on Two reaches One and Three", GOT)
o2 = SY["Two"].origin()
ok(SY["One"].vec().get(o2) == 1 and SY["Three"].vec().get(o2) == 1, "everyone holds Two #1 (vec)")
ok(len([g for g in GOT["Three"] if g[0] == "k1"]) == 1, "applied once (One also offered it to Three)")
# the same batch delivered twice
row = q("Two", "SELECT body FROM fed_out WHERE type = 'CHANGES' ORDER BY created_at DESC LIMIT 1")[0][0]
m = json.loads(row); m["id"] = "replay1"
Q.put_in(DBS["One"].state, ADDR["Two"], json.dumps(m), "w-replay", kind="fed"); pump()
ok(len([g for g in GOT["One"] if g[0] == "k1"]) == 1, "the same changes sent again: ignored")
ok(q("One", "SELECT applied FROM changes WHERE origin = ? AND seq = 1", o2) == [(1,)], "marked applied")

# --- unknown kind: kept and passed on, not applied ---
SY["One"].record("future.kind", "x", {"a": 1}); pump()
ok(q("Three", "SELECT kind, applied FROM changes WHERE kind = 'future.kind'") == [("future.kind", 0)],
   "a kind this bot doesn't know: kept (not applied), so it can pass it on")

later = []
SY["Three"].on_apply("future.kind", lambda c: later.append(c["key"]))
ok(later == ["x"] and q("Three", "SELECT applied FROM changes WHERE kind = 'future.kind'") == [(1,)],
   "...and applied once the bot learns the kind (a later step)", later)

# --- clock not synced: no shared change ---
os.environ["ROBOCORE_CLOCK"] = "unsynced"; clock._cache = None
ok(SY["One"].record("test.note", "nope", {"n": 9}) is None and any("clock not synced" in l for l in LOG[-2:]),
   "clock not synced: record() refuses (F0)")
os.environ["ROBOCORE_CLOCK"] = "synced"; clock._cache = None

# --- Three off for 10 days, many changes meanwhile: catches up in order ---
offline.add("Three")
for i in range(40):
    SY["One" if i % 2 else "Two"].record("test.note", f"n{i}", {"n": i, "pad": "x" * 300})
    T[0] += 6 * 3600
pump()
offline.discard("Three")
before = len(GOT["Three"])
FED["Three"].hello_sent = False   # comes back: says hello again
for _ in range(10):
    T[0] += 61; pump(6)
got_now = [k for k, _ in GOT["Three"][before:]]
ok(sorted(got_now, key=lambda k: int(k[1:])) == [f"n{i}" for i in range(40)], "back after 10 days: all 40 caught up", len(got_now))
o1 = SY["One"].origin()
ok(SY["Three"].vec() == SY["One"].vec() == SY["Two"].vec(), "all three hold the same (vec)", SY["Three"].vec())
batches = [b for f_, t_, ty, b in sent_bytes if ty == "CHANGES" and t_ == "Three"]
ok(len(batches) > 1 and max(batches) < fedsync.BATCH_BYTES + 1500, "in several batches, each about BATCH_BYTES at most", (len(batches), max(batches)))
ones = [k for k, _ in GOT["Three"][before:] if int(k[1:]) % 2]
ok(ones == sorted(ones, key=lambda k: int(k[1:])), "each bot's changes in their order")

# --- budget per peer per minute ---
DBS["Two"].set("federation", "sync_bytes_per_min", "1000", "t")
DBS["One"].set("federation", "sync_bytes_per_min", "1000", "t")
offline.add("Three")
for i in range(10):
    SY["Two"].record("test.note", f"b{i}", {"n": i, "pad": "y" * 400})
pump()
offline.discard("Three"); FED["Three"].hello_sent = False
mark = len(sent_bytes)
pump(30)   # within one (fake) minute
sent = sum(b for f_, t_, ty, b in sent_bytes[mark:] if ty == "CHANGES" and t_ == "Three")
ok(0 < sent < 2 * 1000 + 2000, "budget: little goes to Three within a minute", sent)
for _ in range(20):
    T[0] += 61; pump(4)
ok(sum(1 for k, _ in GOT["Three"] if k.startswith("b")) == 10, "...and the rest over the next minutes")
for t in DBS: DBS[t].set("federation", "sync_bytes_per_min", "20000", "t")

# --- One-Three cut, both reach Two: One's changes reach Three through Two ---
cut.add(("One", "Three"))
SY["One"].record("test.note", "via", {"n": 77}); pump(20)
ok(("via", 77) in GOT["Three"], "One-Three link down: One's change reaches Three through Two")
three_from = {f_ for f_, t_, ty, b in sent_bytes if ty == "CHANGES" and t_ == "Three" and b and f_ != "One"}
ok("Two" in three_from, "...carried by Two")
cut.clear()

# --- out of order: high moves only over seqs held without a gap ---
o3 = "f" * 16
def inject(seq):
    msg = {"v": 1, "id": f"oo{seq}", "ts": int(T[0]), "from": "Two", "t": "CHANGES",
           "changes": [[o3, seq, int(T[0]), "test.note", f"oo{seq}", {"n": seq}]]}
    Q.put_in(DBS["One"].state, ADDR["Two"], json.dumps(msg), f"oo{seq}", kind="fed"); FED["One"].step()
inject(2)
ok(SY["One"].vec().get(o3, 0) == 0 and ("oo2", 2) in GOT["One"], "#2 before #1: applied, but high stays 0")
inject(1)
ok(SY["One"].vec().get(o3) == 2, "#1 arrives: high moves to 2")

# --- trimmed log: a bot further behind is told it needs a full sync ---
offline.add("Three")
for i in range(3):
    SY["One"].record("test.note", f"t{i}", {"n": i})
pump()
for t in ("One", "Two"):
    DBS[t].state.execute("UPDATE changes SET received_at = received_at - 40 * 86400")
    SY[t].trim()
ok(q("One", "SELECT count(*) FROM changes")[0][0] == 0 and SY["One"].vec().get(o1, 0) > 0,
   "older than log_keep_days: trimmed, the marks stay")
offline.discard("Three"); FED["Three"].hello_sent = False; pump(12)
ok(any("Three is missing" in l and "asking it to do a full sync" in l for l in LOG)
   and any(t_ == "Three" and ty == "FULL_PLEASE" for f_, t_, ty, b in sent_bytes),
   "Three is too far behind: logged, and asked to do a full sync (FULL_PLEASE; test_audit covers the rest)",
   [l for l in LOG if "missing" in l][-1:])
ok(not any(k.startswith("t") and k[1:].isdigit() for k, _ in GOT["Three"]), "...and nothing half-sent")

# --- a peer in another group gets nothing ---
mk("Four"); FED["Four"].set_group("Other", "o4")
FED["One"].add_peer("Four", ADDR["Four"], "owner"); FED["Four"].add_peer("One", ADDR["One"], "o4"); pump()
mark = len(sent_bytes)
SY["One"].record("test.note", "secret", {"n": 1}); pump()
ok(not any(t_ == "Four" and ty in ("CHANGES", "SYNC") for f_, t_, ty, b in sent_bytes[mark:]) and GOT["Four"] == [],
   "a bot in another group: no SYNC, no CHANGES")

# --- never a bot's own changes sent back to it ---
echo = []
for t in DBS:
    for (body,) in q(t, "SELECT body FROM fed_out WHERE type = 'CHANGES'"):
        to = q(t, "SELECT b.tag FROM fed_out f JOIN bots b ON b.id = f.bot_id WHERE f.body = ?", body)[0][0]
        if to in SY:
            echo += [(t, to) for c in json.loads(body)["changes"] if c[0] == SY[to].origin()]
ok(echo == [], "no bot was ever sent its own changes back", echo[:3])

# --- status for the owner ---
st = SY["One"].status_text()
ok(st.startswith("Changes held: ") and "One #" in st and "Two #" in st and "Peers:" in st, "sync: what's held and who lacks what", st)

print(f"\n{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
