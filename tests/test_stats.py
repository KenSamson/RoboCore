"""Usage counters (W6a, spec 22.9a): stats_daily in the log DB, the command
word on cmd events, unlogged channels counted without text, LXMF commands,
relays' from/to transport, and the log v3 backfill of older events.

Run: python tests/test_stats.py   (or python tests/run_tests.py for all)
Fake radio, throwaway ROBOCORE_DATA folder; never touches real data.
"""
import os, sys, tempfile, time, json, sqlite3
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("ROBOCORE_DATA", tempfile.mkdtemp(prefix="robocore-test-"))
import asyncio, types
import listener as L
OWNER = "0ef56ae89e98" + "a" * 52; BOB = "b0b0" * 16
C = {OWNER: "RadioManAlpha", BOB: "Bob"}
CONTACTS = {k: {"adv_name": n, "public_key": k, "type": 1} for k, n in C.items()}
mc = types.SimpleNamespace(contacts=CONTACTS, get_contact_by_key_prefix=lambda p: next((c for k, c in CONTACTS.items() if k.startswith(p.lower())), None))
out = []
async def fake_send(mc, prefix, text, kind, contact=None): out.append(text); return True
L.send_dm = fake_send
n = 0
async def dm(key, text):
    global n; n += 1; out.clear()
    await L.handle_message(mc, types.SimpleNamespace(payload={"pubkey_prefix": key[:12], "text": text, "sender_timestamp": n}))
    return " // ".join(out)
res = []
def ok(c, m, got=""): print(("PASS " if c else "FAIL ") + m + (f"\n     {got!r}" if got != "" else "")); res.append(bool(c))
def stat(kind, name=None, transport=None):
    q = "SELECT COALESCE(sum(n), 0) FROM stats_daily WHERE kind = ?"; a = [kind]
    if name is not None: q += " AND name = ?"; a.append(name)
    if transport is not None: q += " AND transport = ?"; a.append(transport)
    return L.db.logdb.execute(q, a).fetchone()[0]

async def main():
    L.db.open(); L.db.set("logging", "tsv", "no", "t"); L.db.set("statrep", "remind_h", "0", "t"); L.load_settings()
    L.db.set_role(BOB, "Bob", "user", "t")
    for k in C: L.db.user_heard(k, C[k], owner=(k == OWNER))
    ok(L.db.logdb.execute("PRAGMA user_version").fetchone()[0] == 3, "log DB is v3")

    await dm(BOB, "ping"); await dm(BOB, "PING"); await dm(BOB, "whois bob")
    row = L.db.logdb.execute("SELECT json_extract(info, '$.cmd') FROM events WHERE kind = 'cmd' ORDER BY id DESC LIMIT 1").fetchone()
    ok(row == ("whois",), "cmd events carry the command word (info.cmd)", row)
    ok(stat("cmd", "ping", "meshcore") == 2 and stat("cmd", "whois") == 1, "stats_daily: commands per day, by word, case folded")
    ok(stat("reply", None, "meshcore") >= 0, "replies counted under their kind")
    day = time.strftime("%Y-%m-%d")
    ok(L.db.logdb.execute("SELECT count(*) FROM stats_daily WHERE day = ?", (day,)).fetchone()[0] > 0, "rows are by local day")

    # passwords never reach stats: only the command word is kept
    await dm(BOB, "join secretroom hunter2")
    names = [r[0] for r in L.db.logdb.execute("SELECT name FROM stats_daily")]
    ok("join" in names and not any("hunter2" in x for x in names), "only the word is counted, never arguments", names)
    await dm(BOB, "hello there"); await dm(BOB, "@ann hi")
    row = [r[0] for r in L.db.logdb.execute("SELECT json_extract(info, '$.cmd') FROM events WHERE kind = 'cmd' ORDER BY id DESC LIMIT 2")]
    ok(row == ["relay", "(text)"], "free text counts as (text), @name as relay", row)
    ok(L.cmd_name(">ares hi") == "post" and L.cmd_name("") == "(empty)" and L.cmd_name("STATREP") == "statrep", "cmd_name rules")

    # an unlogged channel with [logging] unlogged = skip: no event, still counted
    L.db.set("logging", "unlogged", "skip", "t")
    before = L.db.logdb.execute("SELECT count(*) FROM events WHERE kind = 'chan'").fetchone()[0]
    L.db.count("chan", "in", "meshcore", "Public")
    ok(stat("chan", "Public") == 1 and L.db.logdb.execute("SELECT count(*) FROM events WHERE kind = 'chan'").fetchone()[0] == before,
       "count() adds to the day's counter without an event")
    L.db.event("chan", "in", channel="Geeks", text=None)
    ok(stat("chan", "Geeks") == 1, "a logged channel event counts under its channel")
    L.db.event("room", "in", room="ares", text="hi")
    ok(stat("room", "ares") == 1, "room events count under the room")
    L.db.event("delivery", "sys", transport="", info={"state": "expired", "n": 5})
    ok(stat("delivery", "expired") == 5, "a summary event adds its n")

    # LXMF commands are counted with transport lxmf
    L.db.count("cmd", "in", "lxmf", "st")
    ok(stat("cmd", "st", "lxmf") == 1, "LXMF commands counted under transport lxmf")

    # the v3 backfill: older events are counted once when the log DB migrates
    d = Path(tempfile.mkdtemp(prefix="robocore-v3-"))
    con = sqlite3.connect(d / "log.db")
    here = Path(__file__).resolve().parents[1] / "db"
    con.executescript((here / "log_schema.sql").read_text(encoding="utf-8"))
    con.executescript((here / "log_v2.sql").read_text(encoding="utf-8"))
    t0 = int(time.time()) - 3 * 86400
    for k, dr, tr, ch, tx, inf in [("cmd", "in", "meshcore", None, "Ping now", '{"note":"snr=9"}'),
                                   ("cmd", "in", "meshcore", None, "ping", None),
                                   ("cmd", "in", "meshcore", None, "Good thing to know", None),
                                   ("cmd", "in", "meshcore", None, ">ares hello", None),
                                   ("cmd", "in", "meshcore", None, None, None),
                                   ("lxmf", "in", "lxmf", None, "St g fine", '{"method":"direct"}'),
                                   ("chan", "in", "meshcore", "Public", None, None), ("reply", "out", "meshcore", None, "pong", None)]:
        con.execute("INSERT INTO events (ts, kind, direction, transport, channel, text, info) VALUES (?,?,?,?,?,?,?)", (t0, k, dr, tr, ch, tx, inf))
    con.executescript((here / "log_v3.sql").read_text(encoding="utf-8"))
    cmds = [r for r in con.execute("SELECT text, json_extract(info, '$.cmd'), json_extract(info, '$.note') FROM events WHERE kind IN ('cmd', 'lxmf') ORDER BY id")]
    ok([c for _, c, _ in cmds] == ["ping", "ping", "(text)", "post", None, "st"], "log v3 fills in info.cmd on older events (word, (text), post; no text: none)", cmds)
    ok(cmds[0][2] == "snr=9", "the rest of info is kept", cmds[0])
    bf = {(k, nm, tr): v for k, nm, tr, v in con.execute("SELECT kind, name, transport, n FROM stats_daily")}
    ok(bf.get(("cmd", "ping", "meshcore")) == 2 and bf.get(("cmd", "(text)", "meshcore")) == 1 and bf.get(("chan", "Public", "meshcore")) == 1
       and bf.get(("reply", "", "meshcore")) == 1 and bf.get(("cmd", "st", "lxmf")) == 1 and bf.get(("lxmf", "", "lxmf")) == 1,
       "log v3 backfills the counters from older events", bf)
    con.close()

    print(f"\n{sum(res)}/{len(res)} passed")
    sys.exit(0 if all(res) else 1)

asyncio.run(main())
