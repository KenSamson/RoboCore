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
    L.db.open(); L.db.set("logging", "tsv", "no", "t"); L.db.set("statrep", "remind_h", "0", "t")  # reminders: test_statrep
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
    Q.mark(con, s, "delivered")
    s2 = Q.put_out(con, GUEST, "y"); Q.take_out(con)
    ok(Q.resend_stuck(con) == 0 and Q.resend_stuck(con, 0) == 1 and Q.take_out(con)[0]["id"] == s2,
       "at lxmf_bot start (0 s): one just taken by the stopped bot goes out again at once")
    src = (Path(__file__).resolve().parents[1] / "lxmf_bot.py").read_text(encoding="utf-8")
    ok("resend_stuck(db.state, 0 if last_stuck < 0 else 600)" in src and "now - last_stuck >= 600" in src,
       "lxmf_bot: stuck ones at start and every 10 min (not hourly: federation waits on them)")
    Q.mark(con, s2, "delivered")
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
    ok(r.startswith("Commands: ") and "reboot" in r and "last" in r and "where" in r
       and "verify" not in r, "owner: help lists only what works over LXMF (where too, since 2026-12-10)", r)
    r = await ask(OWNER, "status")
    ok("radio 4.10V" in r and "up " in r, "owner: status with the radio", r)
    r = await ask(OWNER, "status", radio=None)
    ok(r == "'status' needs the radio, which isn't connected right now.", "radio away: status says so", r)
    r = await ask(OWNER, "temp", radio=None)
    ok(r.startswith("CPU "), "radio away: temp still works", r)
    r = await ask(OWNER, "channels")
    ok("#test" in r, "owner: channels", r)
    r = await ask(OWNER, "where")
    ok("No position from your Sideband yet" in r, "where over LXMF: their Sideband position (none yet)", r)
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
    await engine_tests(con)
    await group_owner_tests(con)
    print(f"\n{sum(res)}/{len(res)} passed")


async def group_owner_tests(con):
    """F2: group owners are owners on every bot, but not of its hardware (PI_ONLY)."""
    GO = "77" * 16
    Q.heard(con, GO, "Gina")
    r = await ask(OWNER, "group owner add Gina", radio=None)
    ok("no federation group" in r, "group owner without a group: refused", r)
    L.fed.set_group("TestFed", "t")
    r = await ask(GO, "group owner add Gina", radio=None)
    ok(r is None or "Only" in r or "not" in r.lower(), "a guest can't name a group owner", r)
    r = await ask(OWNER, "group owners", radio=None)
    ok("No group owners yet" in r, "group owners: none yet", r)
    r = await ask(OWNER, "group owner add Gina", radio=None)
    ok("now a group owner" in r, "the Pi owner names the first group owner", r)
    ok(L.lxmf_role(GO) == "owner", "a group owner is an owner here")
    can = L.commands_for("owner", L.LXMF_PREFIX + GO)
    ok("allow" in can and "statreps" in can and "reboot" not in can and "peer" not in can and "contacts" not in can,
       "...with every command but this bot's hardware (reboot, peer, contacts, ...)")
    r = await ask(GO, "reboot", radio=None)
    ok("this bot's own owners" in r, "a group owner can't reboot this bot", r)
    r = await ask(GO, "group leave", radio=None)
    ok("Only this bot's own owners" in r, "...nor take it out of the group", r)
    r = await ask(OWNER, "group owner add Stranger", radio=None)
    ok("Only a group owner" in r, "once there is one, only a group owner names more", r)
    r = await ask(GO, "group", radio=None)
    ok("Group owners: Gina" in r, "group shows the group owners", r)
    r = await ask(GO, "group merge", radio=None)
    ok("No peers" in r, "group merge with no peers in the group", r)
    L.fed.leave_group("t")


def outbox(con, peer=None):
    """lxmf_queue 'out' rows lxmf_bot hasn't taken yet: [(id, peer, text)]."""
    q = "SELECT id, peer, text FROM lxmf_queue WHERE dir = 'out' AND state = 'new'"
    return con.execute(q + (" AND peer = ?" if peer else "") + " ORDER BY id",
                       (peer,) if peer else ()).fetchall()


def bot_sends(con, state="delivered", peer=None):
    """Play lxmf_bot: take the waiting answers and report `state` for them."""
    rows = Q.take_out(con)
    for r in rows:
        if peer is None or r["peer"] == peer:
            Q.mark(con, r["id"], state)
        else:
            Q.mark(con, r["id"], "delivered")
    return rows


def dstates(con, peer):
    return [s for (s,) in con.execute(
        "SELECT d.state FROM deliveries d JOIN users u ON u.id = d.recipient_id"
        " WHERE u.lxmf_hash = ? ORDER BY d.id", (peer,))]


async def engine_tests(con):
    E = L.engine
    L._mc = None; E.mc = None
    E.on_relay = L.on_relay; E.on_room_done = L.on_room_done  # main() sets these
    for r in Q.take_out(con):  # clear earlier answers
        Q.mark(con, r["id"], "delivered")
    # --- playback over LXMF: one message, then acked ---
    for i in range(12):
        L.db.event("chan", "in", channel="#test", peer_name="Bob", text=f"line {i}", ts=int(time.time()) - 600 + i)
    r = await ask(OWNER, "last #test 12", radio=None)
    ok("#test" in r and "12" in r and r.endswith("as one message"), "last over LXMF, radio away: queued", r)
    with contextlib.redirect_stdout(LOGBUF):
        E.lxmf_step()
    out = outbox(con, OWNER)
    ok(len(out) == 1 and "line 0" in out[0][2] and "line 11" in out[0][2],
       "playback parts go to lxmf_bot as ONE message", [o[2][:80] for o in out])
    ok(set(dstates(con, OWNER)) == {"inflight"}, "its deliveries are in flight", dstates(con, OWNER))
    bot_sends(con)
    with contextlib.redirect_stdout(LOGBUF):
        E.lxmf_step()
    ok(set(dstates(con, OWNER)) == {"acked"}, "lxmf_bot says delivered: all acked", dstates(con, OWNER))
    ok(not E.sql.execute("SELECT count(*) FROM deliveries WHERE transport='lxmf' AND radio_id IS NOT NULL").fetchone()[0],
       "LXMF deliveries have no radio")
    ok(E.pick() is None, "the MeshCore loop never picks LXMF deliveries")

    # --- allow an LXMF person by name; welcome over LXMF ---
    Q.heard(con, GUEST, "Stranger")
    r = await ask(OWNER, "allow Stranger", radio=None)
    ok(r.startswith("Stranger (33333333) allowed"), "allow an LXMF person by name (radio away)", r)
    ok(L.lxmf_role(GUEST) == "user", "they are a user now")
    await asyncio.sleep(5.3)  # welcome_later
    with contextlib.redirect_stdout(LOGBUF):
        E.lxmf_step()
    w = outbox(con, GUEST)
    ok(len(w) == 1 and w[0][2].startswith("Hi Stranger"), "welcome goes over LXMF", w)
    bot_sends(con)
    with contextlib.redirect_stdout(LOGBUF):
        E.lxmf_step()
    r = await ask(GUEST, "ping", radio=None)
    ok(r == "pong", "the allowed LXMF person can use commands", r)
    r = await ask(OWNER, "perms Stranger ping, help, relay, re, post, rooms, join, leave, last, use", radio=None)
    ok("Stranger can use" in r and "relay" in r, "perms on an LXMF person", r)
    ok(L.commands_for("user", L.LXMF_PREFIX + GUEST)[:3], "their own list is used")

    # --- relay between LXMF people; held when they can't be reached ---
    r = await ask(OWNER, "@Stranger hello there", radio=None)
    ok(r == "", "@name to an LXMF person: queued, no reply", r)
    with contextlib.redirect_stdout(LOGBUF):
        E.lxmf_step()
    o = outbox(con, GUEST)
    ok(len(o) == 1 and o[0][2] == "[Ken] hello there", "relay goes to them over LXMF", o)
    bot_sends(con, "failed", peer=GUEST)
    with contextlib.redirect_stdout(LOGBUF):
        E.lxmf_step()
    ok(dstates(con, GUEST)[-1] == "parked" and
       con.execute("SELECT parked FROM users WHERE lxmf_hash = ?", (GUEST,)).fetchone()[0] == 1,
       "lxmf_bot says failed: parked", dstates(con, GUEST))
    with contextlib.redirect_stdout(LOGBUF):
        E.lxmf_step()
    o = outbox(con, OWNER)
    ok(len(o) == 1 and "is away" in o[0][2], "the sender hears they're away (over LXMF)", o)
    bot_sends(con)
    r = await ask(GUEST, "re thanks!", radio=None)  # they're back: resumes, then answers
    ok(r == "", "re from the LXMF person", r)
    with contextlib.redirect_stdout(LOGBUF):
        E.lxmf_step()
    o = outbox(con, GUEST)
    ok(len(o) == 1 and o[0][2].endswith("hello there"), "heard again: the held relay goes (with its time)", o)
    o2 = outbox(con, OWNER)
    ok(len(o2) == 1 and o2[0][2] == "[Stranger] thanks!", "their re reaches the owner over LXMF", o2)
    bot_sends(con)
    with contextlib.redirect_stdout(LOGBUF):
        E.lxmf_step(); E.lxmf_step()
    o = outbox(con, OWNER)
    ok(len(o) == 1 and o[0][2].startswith("Delivered to Stranger") and "(was held)" in o[0][2],
       "and hears when the held one got through", o)
    bot_sends(con)
    # --- an announce from a parked person resumes them (no propagation node) ---
    r = await ask(OWNER, "@Stranger second one", radio=None)
    with contextlib.redirect_stdout(LOGBUF):
        E.lxmf_step()
    bot_sends(con, "failed", peer=GUEST)
    with contextlib.redirect_stdout(LOGBUF):
        E.lxmf_step(); E.last_lxmf_wake = 0; E.lxmf_step()
    bot_sends(con)  # the "away" note to the owner
    ok(dstates(con, GUEST)[-1] == "parked" and not outbox(con, GUEST),
       "failed again: parked, and nothing resent while not heard", dstates(con, GUEST))
    parked_at = con.execute("SELECT MAX(next_try_at) FROM deliveries d JOIN users u ON u.id = d.recipient_id"
                            " WHERE u.lxmf_hash = ? AND d.state = 'parked'", (GUEST,)).fetchone()[0]
    con.execute("UPDATE users SET last_heard = ? WHERE lxmf_hash = ?", (parked_at + 1, GUEST))  # lxmf_bot: announce
    with contextlib.redirect_stdout(LOGBUF):
        E.last_lxmf_wake = 0; E.lxmf_step()
    o = outbox(con, GUEST)
    ok(len(o) == 1 and o[0][2].endswith("second one"), "their app announced: resumed and sent", o)
    bot_sends(con)
    with contextlib.redirect_stdout(LOGBUF):
        E.lxmf_step(); E.lxmf_step()
    bot_sends(con)
    with contextlib.redirect_stdout(LOGBUF):
        E.lxmf_step()

    # --- long relays: split for MeshCore people, whole for LXMF people ---
    MESH = "ab" * 32
    L.db.user_heard(MESH, "Meshy")
    long = " ".join(f"word{i}" for i in range(60))  # ~400 bytes, typed in Sideband
    r = await ask(OWNER, "@Meshy " + long, radio=None)
    ok(r == "", "long relay from Sideband to a MeshCore person: accepted", r)
    parts = [t for (t,) in con.execute(
        "SELECT m.text FROM messages m JOIN deliveries d ON d.message_id = m.id"
        " JOIN users u ON u.id = d.recipient_id WHERE u.pubkey = ? ORDER BY d.id", (MESH,))]
    ok(len(parts) == 4 and parts[0].startswith("[Ken] word0") and parts[-1].endswith("(4/4)")
       and all(len(p.encode()) <= 138 for p in parts) and " ".join(p.split("] ", 1)[1].rsplit(" (", 1)[0] for p in parts) == long,
       "split into numbered parts that fit a MeshCore DM, nothing lost", [p[-12:] for p in parts])
    r = await ask(OWNER, "@Stranger " + long, radio=None)
    with contextlib.redirect_stdout(LOGBUF):
        E.lxmf_step()
    o = outbox(con, GUEST)
    ok(len(o) == 1 and o[0][2] == "[Ken] " + long, "to an LXMF person: one whole message", [x[2][:30] for x in o])
    bot_sends(con)
    with contextlib.redirect_stdout(LOGBUF):
        E.lxmf_step()

    # --- rooms over LXMF ---
    r = await ask(OWNER, "radd lx", radio=None)
    ok("lx" in r, "owner makes a room over LXMF", r)
    r = await ask(GUEST, "join lx", radio=None)
    ok("lx" in r.lower(), "the LXMF person joins it", r)
    r = await ask(OWNER, ">lx hi all", radio=None)
    with contextlib.redirect_stdout(LOGBUF):
        E.lxmf_step()
    o = outbox(con, GUEST)
    ok(len(o) == 1 and "hi all" in o[0][2], "room post reaches the LXMF member", o)
    bot_sends(con, "node")
    with contextlib.redirect_stdout(LOGBUF):
        E.lxmf_step()
    route = con.execute("SELECT q.state, d.state FROM deliveries d JOIN lxmf_queue q ON q.id = d.lxmf_row"
                        " ORDER BY d.id DESC LIMIT 1").fetchone()
    ok(route == ("node", "acked"), "left at the propagation node counts as delivered", route)
    r = await ask(GUEST, "use lx", radio=None)
    r = await ask(GUEST, "plain words to the room", radio=None)
    with contextlib.redirect_stdout(LOGBUF):
        E.lxmf_step()
    o = outbox(con, OWNER)
    ok(len(o) == 1 and "plain words to the room" in o[0][2], "use ROOM: plain text posts there over LXMF", o)
    bot_sends(con)
    r = await ask(OWNER, "stop", radio=None)
    ok(r == "No playback to stop.", "stop over LXMF", r)
    r = await ask(OWNER, "users", radio=None)
    ok("Stranger" in r, "users lists the LXMF person", r)


asyncio.run(main())
sys.exit(0 if all(res) else 1)
