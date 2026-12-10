"""Commands over LXMF: the lxmf_queue table (lxmfq.py) and the listener's
handle_lxmf / lxmf_loop. No Reticulum needed: messages are put in the
queue the way lxmf_bot.py does, answers read back from it.

Run: python tests/test_lxmf.py   (or python tests/run_tests.py for all)
Uses a fake radio and a throwaway ROBOCORE_DATA folder.
"""
import os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("ROBOCORE_DATA", tempfile.mkdtemp(prefix="robocore-test-"))
import asyncio, types, io, contextlib, time
from meshcore import EventType
import listener as L
import lxmfq as Q

OWNER = "58" * 16     # the owner's LXMF address
OWNER2 = "a1" * 16    # a second owner address ([lxmf] owners)
GUEST = "33" * 16
USER = "44" * 16
BAD = "66" * 16
RADIO = {}
slots = {0: "Public", 1: "#test"}


class Radio:
    async def get_channel(s, i):
        if i >= 8: return types.SimpleNamespace(type=EventType.ERROR, payload="x")
        return types.SimpleNamespace(type=EventType.CHANNEL_INFO, payload={"channel_name": slots.get(i, "")})
    async def get_bat(s):
        return types.SimpleNamespace(type=EventType.BATTERY, payload={"level": 4100})
    async def send_device_query(s):
        return types.SimpleNamespace(type=EventType.DEVICE_INFO, payload={"max_contacts": 100})
    def get_contact_by_key_prefix(s, p): return None


R = Radio()
mc = types.SimpleNamespace(commands=R, contacts=RADIO, get_contact_by_key_prefix=R.get_contact_by_key_prefix)
LOGBUF = io.StringIO()
res = []


def ok(c, m, g=""): print(("PASS " if c else "FAIL ") + m + (f"\n     {g!r}" if g != "" else "")); res.append(bool(c))


n = 0


async def ask(peer, text, radio=mc, name=None):
    """One LXMF message through handle_lxmf; returns the answer (None = ignored)."""
    global n; n += 1
    with contextlib.redirect_stdout(LOGBUF):
        return await L.handle_lxmf(radio, {"id": 0, "peer": peer, "text": text, "name": name})


# the PC has no /proc or /sys: fixed readings
L.cpu_temp_c = lambda: 45.0
L.uptime_text = lambda: "1h 2m"
L.load_1m = lambda: "0.10"
L.mem_available_mb = lambda: 200
L.disk_used_pct = lambda: 20
L.throttled = lambda: "0x0"


async def main():
    L.db.open(); L.db.set("logging", "tsv", "no", "t")
    con = L.db.state
    ok(con.execute("PRAGMA user_version").fetchone()[0] >= 7, "state DB at v7 (lxmf_queue)")
    L.db.set("lxmf", "owner_address", f"<{OWNER}>", "t")
    L.db.set("bot", "public_cooldown_s", "30", "t")
    L.load_settings(); L.db.sync_radio("RoboCore-One", "/dev/x", {})
    with contextlib.redirect_stdout(LOGBUF):
        await L.load_channels(mc)

    # --- the queue ---
    i1 = Q.put_in(con, OWNER, "ping", "id1", "Ken")
    ok(i1 and Q.put_in(con, OWNER, "ping", "id1", "Ken") is None, "same LXMF message id twice: queued once")
    rows = Q.take_in(con)
    ok(len(rows) == 1 and rows[0]["text"] == "ping" and Q.take_in(con) == [], "take_in claims each message once")
    o = Q.put_out(con, OWNER, "pong", reply_to=i1)
    st = con.execute("SELECT state FROM lxmf_queue WHERE id = ?", (i1,)).fetchone()[0]
    ok(o and st == "done", "an answer marks its message done", st)
    outs = Q.take_out(con)
    ok(len(outs) == 1 and outs[0]["text"] == "pong" and Q.take_out(con) == [], "take_out hands each answer out once")
    Q.mark(con, outs[0]["id"], "delivered")
    old = Q.put_in(con, GUEST, "help", "id-old")
    con.execute("UPDATE lxmf_queue SET created = created - 100 WHERE id = ?", (old,))
    to = Q.time_out(con, 20)
    ok([r["id"] for r in to] == [old] and Q.take_in(con) == [], "untaken after answer_s: timed out, not taken later")
    s = Q.put_out(con, GUEST, "x"); Q.take_out(con)
    con.execute("UPDATE lxmf_queue SET updated = updated - 1000 WHERE id = ?", (s,))
    ok(Q.resend_stuck(con) == 1 and Q.take_out(con)[0]["id"] == s, "answers stuck in 'sending' go out again")
    con.execute("UPDATE lxmf_queue SET created = created - 8 * 86400 WHERE id = ?", (old,))
    ok(Q.prune(con) == 1, "finished rows older than 7 days pruned")
    ok(Q.redact("chanpw #fam secret word") == "chanpw #fam ****" and Q.redact("ping") == "ping",
       "passwords masked before lxmf_bot logs")
    ok(Q.is_addr("<" + OWNER + ">") and not Q.is_addr("abc"), "address check")

    # --- owner ---
    r = await ask(OWNER, "ping", name="Ken")
    ok(r == "pong", "owner: ping", r)
    u = con.execute("SELECT kind, name, role FROM users WHERE lxmf_hash = ?", (OWNER,)).fetchone()
    ok(u == ("lxmf", "Ken", "guest"), "LXMF person recorded (kind lxmf, name from announce)", u)
    ok(L.lxmf_role(OWNER) == "owner", "[lxmf] owner_address is an owner")
    r = await ask(OWNER, "help")
    ok(r.startswith("Commands: ") and "reboot" in r and "last" not in r and "post" not in r,
       "owner: help lists only what works over LXMF", r)
    r = await ask(OWNER, "status")
    ok("radio 4.10V" in r and "up " in r, "owner: status with the radio", r)
    r = await ask(OWNER, "status", radio=None)
    ok(r == "'status' needs the radio, which isn't connected right now.", "radio away: status says so", r)
    r = await ask(OWNER, "temp", radio=None)
    ok(r.startswith("CPU "), "radio away: temp still works", r)
    r = await ask(OWNER, "channels")
    ok("#test" in r, "owner: channels", r)
    r = await ask(OWNER, "last #test 5")
    ok("MeshCore only" in r, "last: MeshCore only for now", r)
    r = await ask(OWNER, ">ham hello")
    ok("MeshCore only" in r, ">room post: MeshCore only for now", r)
    r = await ask(OWNER, "frobnicate")
    ok(r == "Unknown 'frobnicate'. Try: help", "unknown command", r)
    r = await ask(OWNER, "radd ham")
    ok("ham" in r and con.execute("SELECT count(*) FROM rooms WHERE name='ham'").fetchone()[0] == 1,
       "owner: radd makes a room (radio not needed)", r)
    r = await ask(OWNER, "rooms")
    ok("ham" in r, "rooms lists it", r)

    # every command that says it needs no radio really doesn't
    bad = []
    for c in sorted(L.RADIO_FREE):
        r = await ask(OWNER, c, radio=None)
        if r is None or r.startswith("error") or "needs the radio" in r:
            bad.append((c, r))
    ok(not bad, "RADIO_FREE commands all answer with the radio away", bad)
    ok(L.LXMF_COMMANDS <= set(L.COMMANDS) and L.RADIO_FREE <= L.LXMF_COMMANDS, "LXMF command lists are real commands")

    # a second owner address
    L.db.set("lxmf", "owners", OWNER2, "t", )
    ok(L.lxmf_role(OWNER2) == "owner" and L.lxmf_role(OWNER) == "owner", "[lxmf] owners adds owners")

    # --- guests, users, blocked ---
    r = await ask(GUEST, "help", name="Stranger")
    ok(r and r.startswith("Commands: ") and "ping" not in r, "guest: help (public) answered", r)
    r = await ask(GUEST, "help")
    ok(r is None, "guest: again within the cooldown: ignored", r)
    r = await ask(GUEST, "ping")
    ok(r is None, "guest: non-public command ignored (as on MeshCore)", r)
    Q.heard(con, USER, "Una"); con.execute("UPDATE users SET role = 'user' WHERE lxmf_hash = ?", (USER,))
    r = await ask(USER, "ping")
    ok(r == "pong", "user: ping", r)
    r = await ask(USER, "reboot")
    ok(r == "'reboot' is for the owner. Try: help", "user: owner command refused", r)
    Q.heard(con, BAD, "Bad"); con.execute("UPDATE users SET role = 'blocked' WHERE lxmf_hash = ?", (BAD,))
    r = await ask(BAD, "help")
    ok(r is None, "blocked: ignored", r)

    # --- the loop, end to end ---
    L._mc = None
    task = asyncio.create_task(L.lxmf_loop())
    mid = Q.put_in(con, OWNER, "ping", "id-loop")
    with contextlib.redirect_stdout(LOGBUF):
        for _ in range(40):
            await asyncio.sleep(0.1)
            row = con.execute("SELECT text, state FROM lxmf_queue WHERE reply_to = ?", (mid,)).fetchone()
            if row: break
    st = con.execute("SELECT state FROM lxmf_queue WHERE id = ?", (mid,)).fetchone()[0]
    ok(row == ("pong", "new") and st == "done", "loop: message taken, answer queued for lxmf_bot", (row, st))
    gid = Q.put_in(con, GUEST, "ping", "id-loop-guest")
    with contextlib.redirect_stdout(LOGBUF):
        await asyncio.sleep(1.5)
    st = con.execute("SELECT state FROM lxmf_queue WHERE id = ?", (gid,)).fetchone()[0]
    none = con.execute("SELECT count(*) FROM lxmf_queue WHERE reply_to = ?", (gid,)).fetchone()[0]
    ok(st == "done" and none == 0, "loop: ignored message marked done, no answer", (st, none))
    Q.put_in(con, OWNER, "users", "id-multi")
    with contextlib.redirect_stdout(LOGBUF):
        await asyncio.sleep(1.5)
    task.cancel()
    print(f"\n{sum(res)}/{len(res)} passed")


asyncio.run(main())
sys.exit(0 if all(res) else 1)
