"""Web codes across the federation group (webauth.deliver_code, owner's ask
2026-12-11): a setup or reset code works on every bot of the group; once
used on one, the others drop it; the code DM goes the way that reaches the
person (Sideband from here, this radio, or the bot that heard them last; a
bot without a radio always hands MeshCore people over); the owner who
invites sees the code; the bot-to-bot copies are blanked once through.
Three bots on a fake LXMF wire (One has a radio, Two and Zero don't), each
with its own DB and a real delivery queue (nothing is sent). No Reticulum.

Run: python tests/test_webcodes.py   (or python tests/run_tests.py for all)
"""
import os, sys, tempfile, time, re
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
base = os.environ.get("ROBOCORE_DATA") or tempfile.mkdtemp(prefix="robocore-test-")
os.environ["ROBOCORE_CLOCK"] = "synced"
import robodb, federation, fedsync, fedaudit, people, groupsettings as GS, groupweb, groupheard, webauth as W
import lxmfq as Q
from delivery import DeliveryEngine

LOG = []
NAMES = ["One", "Two", "Zero"]
ADDR = {n: c * 32 for n, c in zip(NAMES, "abc")}
DBS, FED, SY, EN = {}, {}, {}, {}
T = [float(int(time.time()) // 60 * 60 + 3600)]
BOB, CAROL = "b0" * 32, "c2" * 32
PAT = "lxmf:" + "d4" * 16
PW = "correct horse battery"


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
    f.engine = e
    groupweb.GroupWeb(d, f, g, log=lg)
    groupheard.GroupHeard(d, f, s, g, log=lg)
    DBS[tag], FED[tag], SY[tag], EN[tag] = d, f, s, e


n = 0
def wire():
    global n
    for me in list(DBS):
        for row in Q.take_out(DBS[me].state):
            to = next((t for t, a in ADDR.items() if a == row["peer"]), None)
            if to is None:
                Q.mark(DBS[me].state, row["id"], "node"); continue   # a person over Sideband: "sent"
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
    u = uid(tag, addr)
    DBS[tag].state.execute("INSERT INTO fed_heard (user_id, bot_id, how, at) VALUES (?, ?, 'meshcore', ?)"
                           " ON CONFLICT DO UPDATE SET at = excluded.at", (u, FED[tag].peer(by)["id"], int(at)))
def code_msgs(tag, addr):
    return [t for (t,) in DBS[tag].state.execute(
        "SELECT g.text FROM deliveries d JOIN messages g ON g.id = d.message_id JOIN users u ON u.id = d.recipient_id"
        " WHERE u.addr = ? AND g.log_kind = 'webcode' ORDER BY d.id", (addr,))]
def code_in(text):
    m = re.search(r"code (\d{6})", text or "")
    return m.group(1) if m else None


for t in NAMES:
    mk(t)
DBS["One"].state.execute("INSERT INTO radios (name, port) VALUES ('RoboCore-One', '/dev/ttyACM0')")
for a in NAMES:
    for b in NAMES:
        if a != b:
            FED[a].add_peer(b, ADDR[b], "owner")
pump()
FED["One"].set_group("Fed0", "owner")
for _ in range(8):
    tick(61, 6)
ok(all(FED[t].same_group(FED[t].peer(o)) for t in NAMES for o in NAMES if o != t), "three bots in one group")
ok(W.has_radio(DBS["One"]) and not W.has_radio(DBS["Zero"]), "has_radio: One yes, Zero no")
for t in NAMES:
    heard(t, PAT, "Pat_p", T[0] - 50)
    uid(t, BOB, "Bob"); uid(t, CAROL, "Carol")
heard("One", BOB, "Bob", T[0] - 30)
told_heard("Zero", "One", BOB, T[0] - 30); told_heard("Two", "One", BOB, T[0] - 30)
heard("Zero", BOB, "Bob", T[0] - 3000)   # Zero's own row says "heard" too (synced): no radio, so still handed over

# --- the route ---
f0 = FED["Zero"]
ok(W.code_route(DBS["Zero"], f0, PAT) == (None, "over Sideband (LXMF)"), "LXMF person: from this bot, over Sideband")
p, how = W.code_route(DBS["Zero"], f0, BOB)
ok(p and p["tag"] == "One" and how == "by radio through One", "MeshCore person on a bot without a radio: the bot that heard them", how)
ok(W.code_route(DBS["One"], FED["One"], BOB) == (None, "by radio"), "on the bot whose radio heard them: its own radio")
ok(W.code_route(DBS["Zero"], f0, CAROL)[1] == "none", "nobody heard Carol and Zero has no radio: no way")

# --- invite Pat (LXMF) on Zero: code to Pat from Zero, works on every bot ---
W.invite(DBS["Zero"], uid("Zero", PAT), "RadioManAlpha")
r = W.deliver_code(DBS["Zero"], EN["Zero"], uid("Zero", PAT), "setup", f0)
ok(r["ok"] and re.fullmatch(r"\d{6}", r["code"] or "") and r["how"] == "over Sideband (LXMF)",
   "deliver_code: ok, the code for the owner, how it went", r)
ok(code_in(code_msgs("Zero", PAT)[-1]) == r["code"], "the code DM to Pat is queued on Zero")
code = r["code"]
tick(61, 10)
for t in ("One", "Two"):
    ok(DBS[t].state.execute("SELECT 1 FROM web_codes w JOIN users u ON u.id = w.user_id WHERE u.addr = ?"
                            " AND w.purpose = 'setup' AND used_at IS NULL", (PAT,)).fetchone() is not None,
       f"{t} holds Pat's setup code (its own hash)")
ok(DBS["Two"].state.execute("SELECT 1 FROM web_accounts w JOIN users u ON u.id = w.user_id WHERE u.addr = ?",
                            (PAT,)).fetchone() is not None, "Pat's invited account reached Two (group web accounts)")
u2, err = W.setup(DBS["Two"], "Pat_p", code, "pat", PW, PW)
ok(u2 is not None, "the code made on Zero sets up Pat's account on Two's pages", err)
tick(61, 10)
ok(not W.check_code(DBS["One"], uid("One", PAT), "setup", code), "used on Two: it no longer works on One")
ok(not W.check_code(DBS["Zero"], uid("Zero", PAT), "setup", code), "... nor on Zero, where it was made")

# --- Bob (MeshCore) invited on Zero: One's radio sends it ---
W.invite(DBS["Zero"], uid("Zero", BOB), "RadioManAlpha")
r = W.deliver_code(DBS["Zero"], EN["Zero"], uid("Zero", BOB), "setup", f0)
ok(r["ok"] and r["how"] == "by radio through One", "Bob: handed to One", r)
ok(code_msgs("Zero", BOB) == [], "nothing queued on Zero for Bob (it has no radio)")
tick(61, 10)
m = code_msgs("One", BOB)
ok(m and code_in(m[-1]) == r["code"] and "/setup" in m[-1], "One queued Bob's code DM, with the setup link", m)
exp = DBS["One"].state.execute("SELECT expires_at - ? FROM messages WHERE log_kind = 'webcode' ORDER BY id DESC LIMIT 1",
                               (int(time.time()),)).fetchone()[0]
ok(0 < exp <= 24 * 3600 + 5, "on One the DM expires with the code", exp)
ok(DBS["One"].state.execute("SELECT d.transport FROM deliveries d JOIN messages g ON g.id = d.message_id"
                            " WHERE g.log_kind = 'webcode' ORDER BY d.id DESC LIMIT 1").fetchone()[0] == "meshcore",
   "... over the radio")

# --- Carol: nobody can reach her ---
W.invite(DBS["Zero"], uid("Zero", CAROL), "RadioManAlpha")
r = W.deliver_code(DBS["Zero"], EN["Zero"], uid("Zero", CAROL), "setup", f0)
ok(not r["ok"] and r["code"] and "give them the code yourself" in r["note"], "Carol: not sent; the owner gets the code to pass on", r)
ok(code_msgs("Zero", CAROL) == [], "nothing queued for Carol")

# --- send_code keeps its old answer shape ---
okk, note = W.send_code(DBS["One"], EN["One"], uid("One", BOB), "reset", FED["One"])
ok(okk is True and isinstance(note, str), "send_code: (ok, note) as before", (okk, note))

# --- late or bad shared codes ---
ok(not W.take_shared_code(DBS["Two"], uid("Two", BOB), "setup", "123456", int(time.time()) - 5), "an expired shared code isn't taken")
ok(not W.take_shared_code(DBS["Two"], uid("Two", BOB), "login", "123456", int(time.time()) + 60), "sign-in codes aren't shared")
ok(not W.take_shared_code(DBS["Two"], uid("Two", BOB), "setup", "12a456", int(time.time()) + 60), "a malformed code isn't taken")
W.take_shared_code(DBS["Two"], uid("Two", CAROL), "setup", "654321", int(time.time()) + 10 ** 7)
ttl = DBS["Two"].state.execute("SELECT MAX(expires_at) - ? FROM web_codes w JOIN users u ON u.id = w.user_id"
                               " WHERE u.addr = ?", (int(time.time()), CAROL)).fetchone()[0]
ok(ttl <= 24 * 3600 + 5, "a shared code never lives longer than a code made here", ttl)
FED["One"].send_dm(FED["One"].peer("Two"), BOB, "Bob", ["Web account: code 111111 (24 h)."], "webcode",
                   expires_at=int(time.time()) - 1)
before = len(code_msgs("Two", BOB))
tick(61, 10)
ok(len(code_msgs("Two", BOB)) == before, "a handed-over code DM that arrives too late is dropped")

# --- the bot-to-bot copies are blanked once through ---
for t in NAMES:
    W.tidy(DBS[t])
left = [(t, b[:60]) for t in NAMES for (b,) in DBS[t].state.execute(
    "SELECT text FROM lxmf_queue WHERE kind = 'fed' AND text GLOB '*[0-9][0-9][0-9][0-9][0-9][0-9]*'"
    " AND (text GLOB '*\"t\":\"WCODE\"*' OR text GLOB '*\"kind\":\"webcode\"*')")]
left += [(t, b[:60]) for t in NAMES for (b,) in DBS[t].state.execute(
    "SELECT body FROM fed_out WHERE (body GLOB '*\"t\":\"WCODE\"*' OR body GLOB '*\"kind\":\"webcode\"*')")]
ok(left == [], "tidy: no code left in the bots' queues or outboxes", left)
logs = "\n".join(LOG)
ok(not any(c and c in logs for c in (code,)), "the code never reaches a log line")

# --- owner notices (tell_owners -> W.notify): never stuck on a bot without a radio ---
def reports(tag, addr):
    return [(t, st) for t, st in DBS[tag].state.execute(
        "SELECT g.text, d.state FROM deliveries d JOIN messages g ON g.id = d.message_id JOIN users u ON u.id = d.recipient_id"
        " WHERE u.addr = ? AND g.log_kind = 'report' ORDER BY d.id", (addr,))]
how = W.notify(DBS["Zero"], f0, EN["Zero"], BOB, "Bob", "Sync audit with One: repaired: people 1")
ok(how == "by radio through One" and reports("Zero", BOB) == [], "a notice on Zero (no radio): handed to One, nothing queued on Zero", how)
tick(61, 10)
got = reports("One", BOB)
ok(got and got[-1][0] == "[Zero] Sync audit with One: repaired: people 1",
   "...One queues it for its radio, marked with the bot it's from", got)
ok(W.notify(DBS["One"], FED["One"], EN["One"], BOB, "Bob", "clock synced") == "by radio"
   and reports("One", BOB)[-1][0] == "clock synced", "on the bot with the radio: its own radio, unmarked")
ok(W.notify(DBS["Zero"], f0, EN["Zero"], CAROL, "Carol", "news") == "none" and reports("Zero", CAROL) == [],
   "nobody can reach them by radio: not queued at all (the LXMF owners still get it)")
long = "x" * 200
W.notify(DBS["Two"], FED["Two"], EN["Two"], BOB, "Bob", long, 150); tick(61, 10)
ok(len(reports("One", BOB)[-1][0]) <= 150 and reports("One", BOB)[-1][0].startswith("[Two] x"), "...a handed-over notice still fits one message", [(t[:20], len(t)) for t, _ in reports("One", BOB)])

print(f"\n{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
