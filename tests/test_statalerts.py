"""STATREP alerts to the statreps room (spec 27), through the listener and the real engine.

Yellow and red reports filed on this bot are posted once to the room
`statreps` (by radio, Sideband or the web; greens not; repeats yes);
reports synced from another bot aren't; a MeshCore member gets a coloured
ball, a Sideband member the letter; the room is made if missing; a closed
room: the owners are told.

Run: python tests/test_statalerts.py   (or python tests/run_tests.py for all)
Uses a fake radio and a throwaway ROBOCORE_DATA folder; never touches real data.
"""
import os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("ROBOCORE_DATA", tempfile.mkdtemp(prefix="robocore-test-"))
import asyncio, contextlib, io, re, time, types
from meshcore import EventType
import listener as L
import statrep

KEYS = {"Owner": "0ef56ae89e98" + "a" * 52, "Bob": "b" * 64, "Carol": "c" * 64}
NAME = {k: n for n, k in KEYS.items()}
CONTACTS = {k: {"adv_name": n, "public_key": k, "type": 1} for n, k in KEYS.items()}
SID = "5" * 32                       # a Sideband (LXMF) member
YELLOW, RED, GREEN = statrep.BALL["Y"], statrep.BALL["R"], statrep.BALL["G"]


class Radio:
    def __init__(s): s.sent = []; s.n = 0
    def get_contact_by_key_prefix(s, p):
        return next((c for k, c in CONTACTS.items() if k.startswith(p.lower())), None)
    async def get_channel(s, i):
        if i >= 8: return types.SimpleNamespace(type=EventType.ERROR, payload="x")
        return types.SimpleNamespace(type=EventType.CHANNEL_INFO, payload={"channel_name": {0: "Public"}.get(i, "")})
    async def send_msg(s, dst, text, timestamp=None, attempt=0):
        k = dst if len(dst) == 64 else next(k for k in KEYS.values() if k.startswith(dst))
        s.sent.append((NAME[k], text)); s.n += 1; code = s.n.to_bytes(4, "big")
        asyncio.get_running_loop().call_later(0.05, L.engine.on_ack, code.hex(), 50)
        return types.SimpleNamespace(type=EventType.MSG_SENT, payload={"expected_ack": code, "type": 0})
    async def reset_path(s, k): return types.SimpleNamespace(type=EventType.OK, payload={})


R = Radio()
mc = types.SimpleNamespace(commands=R, contacts=CONTACTS, get_contact_by_key_prefix=R.get_contact_by_key_prefix)
LOGBUF = io.StringIO(); n = 0
res = []
def ok(c, m, g=""): print(("PASS " if c else "FAIL ") + m + (f"\n     {g!r}" if g != "" else "")); res.append(bool(c))
def got(name, since=0): return [t for who, t in R.sent[since:] if who == name]


async def settle(t=20):
    t0 = time.time()
    while time.time() - t0 < t:
        busy = L.db.state.execute("SELECT count(*) FROM deliveries d JOIN users u ON u.id=d.recipient_id"
                                  " WHERE d.state IN ('queued','inflight') AND u.parked = 0"
                                  " AND u.kind = 'meshcore'").fetchone()[0]
        if not busy: return
        await asyncio.sleep(0.05)
    raise AssertionError("queue didn't settle")


async def dm(who, text):
    global n; n += 1; mark = len(R.sent)
    with contextlib.redirect_stdout(LOGBUF):
        await L.handle_message(mc, types.SimpleNamespace(payload={"pubkey_prefix": KEYS[who][:12], "text": text,
                                                                  "sender_timestamp": n}))
        await settle()
    return " // ".join(got(who, mark)), mark


async def alerts():
    """What the listener's loop does every second: post, then let the engine send."""
    mark = len(R.sent)
    with contextlib.redirect_stdout(LOGBUF):
        L.statrep_alerts()
        await settle()
        L.engine.lxmf_step()
    return mark


def sid_out():
    return [t for (t,) in L.db.state.execute("SELECT text FROM lxmf_queue WHERE dir = 'out' AND peer = ?"
                                             " ORDER BY id", (SID,))]


def room():
    return L.db.state.execute("SELECT id, closed_at FROM rooms WHERE name = 'statreps'").fetchone()


async def main():
    L.db.open(); L.db.set("logging", "tsv", "no", "t"); L.db.set("statrep", "remind_h", "0", "t")
    for f, v in [("tick_ms", "50"), ("retry_after_s", "1"), ("flood_after_s", "1"), ("park_after_s", "1")]:
        L.db.set("delivery", f, v, "t")
    L.db.set("bot", "welcome_on_allow", "no", "t")
    L.db.sync_radio("RoboCore-One", "/dev/x", {})
    L._self_info["name"] = "RoboCore-One"
    await L.load_channels(mc)
    for nm in ("Bob", "Carol"):
        L.db.set_role(KEYS[nm], nm, "user", "t")
    L.db.user_heard(KEYS["Owner"], "RadioManAlpha", owner=True)
    for nm in ("Bob", "Carol"):
        L.db.user_heard(KEYS[nm], nm)
    task = asyncio.create_task(L.engine.run(mc))
    await asyncio.sleep(0.1)

    # --- the room is always there ---
    with contextlib.redirect_stdout(LOGBUF):
        L.load_settings()
    r = room()
    ok(r is not None and r[1] is None, "the statreps room is made when it's missing (load_settings)", r)
    ok(L.db.state.execute("SELECT count(*) FROM room_members WHERE room_id = ?", (r[0],)).fetchone()[0] == 0,
       "...made empty (owners add who should hear the alerts)")
    with contextlib.redirect_stdout(LOGBUF):
        L.load_settings()
    ok(L.db.state.execute("SELECT count(*) FROM rooms WHERE name = 'statreps'").fetchone()[0] == 1,
       "...and not made twice")

    # --- members: Carol by radio, Sid by Sideband ---
    with contextlib.redirect_stdout(LOGBUF):
        await L.handle_lxmf(None, {"id": 0, "peer": SID, "text": "ping", "name": "Sid_p"})
    L.db.set_role("lxmf:" + SID, "Sid_p", "user", "t")
    r1, _ = await dm("Owner", "member add statreps Carol")
    r2, _ = await dm("Owner", "member add statreps Sid_p")
    ok("added" in r1 and "added" in r2, "the owner adds a radio member and a Sideband member", r1 + " / " + r2)

    # --- the first look: reports from before alerts aren't posted ---
    await dm("Bob", "st y old one, before alerts")
    m = await alerts()
    ok(got("Carol", m) == [] and L.db.get(*statrep.ALERT_MARK) not in (None, ""),
       "the first look only notes where things are: an older report isn't posted", got("Carol", m))

    # --- yellow by radio ---
    await dm("Bob", "st y power out")
    rid = L.db.state.execute("SELECT MAX(id) FROM statreps").fetchone()[0]
    m = await alerts()
    c = got("Carol", m)
    ok(len(c) == 1 and re.fullmatch(r"\[statreps\] RoboCore-One: STATREP " + YELLOW + rf" Bob: power out \(#{rid}\)", c[0]),
       "a yellow by radio: posted once; a MeshCore member gets the yellow ball", ascii(c))
    lx = sid_out()
    ok(len(lx) == 1 and f"STATREP Y Bob: power out (#{rid})" in lx[0] and not any(b in lx[0] for b in statrep.BALL.values()),
       "...a Sideband member gets the same post with the letter Y", ascii(lx))
    ok(got("Bob", m) == [], "...the reporter (not a member) gets nothing", got("Bob", m))
    m = await alerts()
    ok(got("Carol", m) == [], "...and it isn't posted again on the next look", got("Carol", m))

    # --- green: not posted ---
    await dm("Bob", "ok")
    m = await alerts()
    ok(got("Carol", m) == [], "a green (back to OK) is not posted", got("Carol", m))

    # --- red, and a repeat ---
    await dm("Bob", "st r tree on house")
    m = await alerts()
    c = got("Carol", m)
    ok(len(c) == 1 and ("STATREP " + RED + " Bob: tree on house") in c[0], "a red: the red ball", ascii(c))
    await dm("Bob", "statrep same")
    m = await alerts()
    c = got("Carol", m)
    ok(len(c) == 1 and ("STATREP " + RED + " Bob: tree on house") in c[0], "the same red again (statrep same): posted again",
       ascii(c))

    # --- from Sideband and from the web ---
    with contextlib.redirect_stdout(LOGBUF):
        await L.handle_lxmf(None, {"id": 0, "peer": SID, "text": "st y water low", "name": "Sid_p"})
    m = await alerts()
    c = got("Carol", m)
    ok(len(c) == 1 and ("STATREP " + YELLOW + " Sid_p: water low") in c[0], "a yellow sent from Sideband is posted", ascii(c))
    bob = L.db.state.execute("SELECT id FROM users WHERE pubkey = ?", (KEYS["Bob"],)).fetchone()[0]
    statrep.save(L.db, bob, {"overall": "R", "status_text": "from the web form"}, "web")
    m = await alerts()
    c = got("Carol", m)
    ok(len(c) == 1 and ("STATREP " + RED + " Bob: from the web form") in c[0], "a red filed on the web is posted", ascii(c))

    # --- a report synced from another bot: that bot posts it, not this one ---
    L.db.state.execute("INSERT INTO statreps (user_id, overall, status_text, via, created_at, gid)"
                       " VALUES (?, 'R', 'filed on Two', 'mesh', unixepoch(), 'feedbeef00112233:41')", (bob,))
    m = await alerts()
    ok(got("Carol", m) == [], "a red synced from another bot isn't posted here (only the bot that got it posts)",
       got("Carol", m))

    # --- the ball only for statreps alerts ---
    ok(statrep.radio_text("[geeks] Bob: STATREP Y not an alert") == "[geeks] Bob: STATREP Y not an alert"
       and statrep.radio_text("[statreps] RoboCore-One: STATREP G x (#1)").count(GREEN) == 1,
       "the ball goes only into statreps-room alerts")

    # --- closed room: the owners are told ---
    await dm("Owner", "rdel statreps")
    await dm("Bob", "st y while closed")
    m = await alerts()
    o = got("Owner", m)
    ok(any("STATREP alert not posted: room statreps is closed" in t and "while closed" in t for t in o)
       and got("Carol", m) == [], "the room closed: nothing posted, the owners are told", ascii(o))
    with contextlib.redirect_stdout(LOGBUF):
        L.load_settings()
    ok(room()[1] is not None, "...and a closed room isn't reopened by itself (the owners' choice)")

    # --- missing room: made again; meanwhile owners told ---
    L.db.state.execute("UPDATE rooms SET name = 'statreps_gone' WHERE name = 'statreps'")  # as if never made
    await dm("Bob", "st r while missing")
    m = await alerts()
    o = got("Owner", m)
    ok(any("room statreps doesn't exist" in t for t in o), "the room missing: the owners are told", ascii(o))
    with contextlib.redirect_stdout(LOGBUF):
        L.load_settings()
    ok(room() is not None and room()[1] is None, "...and the next settings load makes it again")

    task.cancel()
    print(f"\n{sum(res)}/{len(res)} passed")


asyncio.run(main())
