"""Talk from the web (spec 22.13, T1): posts queued in web_actions and run by
the listener through the mesh code paths (rooms, channels, limits, results).

Run: python tests/test_webtalk.py   (or python tests/run_tests.py for all)
Uses a fake radio and a throwaway ROBOCORE_DATA folder; never touches real data.
"""
import os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("ROBOCORE_DATA", tempfile.mkdtemp(prefix="robocore-test-"))
import asyncio, types, io, contextlib, time
from meshcore import EventType
import listener as L
import webauth, webtalk
KEYS = {"Owner": "0ef56ae89e98" + "a"*52, "Bob": "b"*64, "Carol": "c"*64, "Eve": "e"*64}
NAME = {k: n for n, k in KEYS.items()}
CONTACTS = {k: {"adv_name": n, "public_key": k, "type": 1} for n, k in KEYS.items()}
slots = {0: "Public", 1: "#test", 2: "Geeks"}
class Radio:
    def __init__(s): s.sent=[]; s.chan=[]; s.n=0; s.chan_fail=False
    def get_contact_by_key_prefix(s, p):
        return next((c for k, c in CONTACTS.items() if k.startswith(p.lower())), None)
    async def get_channel(s, i):
        if i >= 8: return types.SimpleNamespace(type=EventType.ERROR, payload="x")
        return types.SimpleNamespace(type=EventType.CHANNEL_INFO, payload={"channel_name": slots.get(i, "")})
    async def send_msg(s, dst, text, timestamp=None, attempt=0):
        k = dst if len(dst) == 64 else next(k for k in KEYS.values() if k.startswith(dst))
        s.sent.append((NAME[k], text)); s.n += 1; code = s.n.to_bytes(4, "big")
        asyncio.get_running_loop().call_later(0.05, L.engine.on_ack, code.hex(), 50)
        return types.SimpleNamespace(type=EventType.MSG_SENT, payload={"expected_ack": code, "type": 0})
    async def send_chan_msg(s, idx, text):
        if s.chan_fail: return types.SimpleNamespace(type=EventType.ERROR, payload="busy")
        s.chan.append((idx, text)); return types.SimpleNamespace(type=EventType.OK, payload={})
    async def reset_path(s, k): return types.SimpleNamespace(type=EventType.OK, payload={})
R = Radio()
mc = types.SimpleNamespace(commands=R, contacts=CONTACTS, get_contact_by_key_prefix=R.get_contact_by_key_prefix)
LOGBUF = io.StringIO(); n = 0
db = L.db
def got(name, since=0): return [t for who, t in R.sent[since:] if who == name]
def uid(name): return db.state.execute("SELECT id FROM users WHERE name = ?", (name,)).fetchone()[0]
async def settle(t=20):
    t0 = time.time()
    while time.time() - t0 < t:
        busy = db.state.execute("SELECT count(*) FROM deliveries WHERE state IN ('queued','inflight')").fetchone()[0]
        if not busy: return
        await asyncio.sleep(0.05)
    raise AssertionError("queue didn't settle")
async def dm(who, text):
    global n; n += 1; mark = len(R.sent)
    with contextlib.redirect_stdout(LOGBUF):
        await L.handle_message(mc, types.SimpleNamespace(payload={"pubkey_prefix": KEYS[who][:12], "text": text, "sender_timestamp": n}))
        await settle()
    return " // ".join(got(who, mark)), mark
async def web(who_id, kind, target, text, radio=True):
    """What the web does (request) and what the listener does (one step)."""
    mark = len(R.sent)
    rid, why = webtalk.request(db, who_id, kind, target, text)
    if rid is None: return None, why, mark
    with contextlib.redirect_stdout(LOGBUF):
        await L.web_actions_step(mc if radio else None)
        await settle()
    a = webtalk.get(db, rid)
    return a["state"], a["result"], mark
def account(u):
    webauth.invite(db, u, "t")
    db.state.execute("UPDATE web_accounts SET username = 'u' || user_id, state = 'active' WHERE user_id = ?", (u,))
res = []
def ok(c, m, g=""): print(("PASS " if c else "FAIL ") + m + (f"\n     {g!r}" if g != "" else "")); res.append(bool(c))
async def main():
    db.open(); db.set("logging", "tsv", "no", "t"); db.set("statrep", "remind_h", "0", "t")
    for f, v in [("tick_ms", "50"), ("retry_after_s", "1"), ("flood_after_s", "1"), ("park_after_s", "60")]:
        db.set("delivery", f, v, "t")
    db.set("bot", "user_commands", "ping, help, join, leave, last, post, rooms", "t")
    db.set("bot", "welcome_on_allow", "no", "t")
    L.load_settings(); L.engine.load_settings(); db.sync_radio("RoboCore-One", "/dev/x", {})
    await L.load_channels(mc)
    for nm in ("Bob", "Carol"): db.set_role(KEYS[nm], nm, "user", "t")
    task = asyncio.create_task(L.engine.run(mc))
    await asyncio.sleep(0.1)
    await dm("Owner", "radd lobby")
    await dm("Bob", "join lobby"); await dm("Carol", "join lobby")
    await dm("Eve", "ping")  # a guest the bot knows
    bob, carol, eve = uid("Bob"), uid("Carol"), uid("Eve")
    # sideband person: a user with an LXMF address only
    db.state.execute("INSERT INTO users (kind, lxmf_hash, name, role) VALUES ('lxmf', ?, 'Sid', 'user')", ("5"*32,))
    sid = uid("Sid")
    for u in (bob, carol, eve, sid): account(u)

    # --- the request itself ---
    r = webtalk.request(db, bob, "room", "lobby", "  \x07  ")
    ok(r == (None, "Nothing to post."), "blank text (after control chars) refused at the web", r)
    r = webtalk.request(db, bob, "room", "lobby", "x" * 1001)
    ok(r[0] is None and "Too long" in r[1], "over 1000 characters refused at the web", r)
    ok(webtalk.clean("a\tb\x00c\n d") == "a b c d", "control characters and runs of spaces squeezed", webtalk.clean("a\tb\x00c\n d"))

    # --- rooms ---
    st, rep, m = await web(bob, "room", "lobby", "hello from the web")
    ok(st == "done" and rep == "Posted to lobby #1.", "room post: done, with its number", (st, rep))
    ok(got("Carol", m) == got("Owner", m) == ["[lobby] Bob (web): hello from the web"], "members get it marked (web)", R.sent[m:])
    ok(got("Bob", m) == [], "the author isn't sent their own post", got("Bob", m))
    row = db.state.execute("SELECT author_id, author_label FROM room_posts ORDER BY seq DESC LIMIT 1").fetchone()
    ok(row == (bob, "Bob (web)"), "stored as Bob's post, labelled (web)", row)
    r, m = await dm("Carol", "last lobby 1"); ok(any("Bob (web): hello from the web" in t for t in got("Carol", m)), "it plays back with last like any post", got("Carol", m))
    st, rep, _ = await web(eve, "room", "lobby", "hi")
    ok(st == "refused" and "for users" in rep, "a guest can't post from the web", (st, rep))
    await dm("Owner", "allow Eve")
    st, rep, _ = await web(eve, "room", "lobby", "hi")
    ok(st == "refused" and "not in lobby" in rep, "a user who isn't a member: the mesh's own refusal", (st, rep))
    st, rep, _ = await web(bob, "room", "nosuch", "hi")
    ok(st == "refused" and "No room nosuch" in rep, "unknown room", (st, rep))
    st, rep, m = await web(bob, "room", "lobby", " ".join(f"w{i:03d}" for i in range(40)))
    parts = got("Carol", m)
    ok(st == "done" and len(parts) == 2 and parts[0].startswith("[lobby] Bob (web): ") and parts[1].endswith("(2/2)"),
       "long web post: numbered parts like the mesh", (st, parts))
    await dm("Owner", "ban Bob lobby 1d test")
    st, rep, _ = await web(bob, "room", "lobby", "banned?")
    ok(st == "refused" and ("banned" in rep or "not in lobby" in rep), "a ban applies to web posts", (st, rep))
    await dm("Owner", "unban Bob lobby"); await dm("Bob", "join lobby")
    await dm("Owner", "rset lobby readonly on")
    st, rep, _ = await web(carol, "room", "lobby", "ro?")
    ok(st == "refused" and "read-only" in rep, "read-only room applies", (st, rep))
    await dm("Owner", "rset lobby readonly off")
    db.state.execute("UPDATE web_accounts SET state = 'disabled' WHERE user_id = ?", (carol,))
    st, rep, _ = await web(carol, "room", "lobby", "gone")
    ok(st == "refused" and "No web account" in rep, "a disabled web account can't post", (st, rep))
    db.state.execute("UPDATE web_accounts SET state = 'active' WHERE user_id = ?", (carol,))
    db.set_role(KEYS["Carol"], "Carol", "blocked", "t")
    st, rep, _ = await web(carol, "room", "lobby", "blocked")
    ok(st == "refused", "a blocked person can't post", (st, rep))
    db.set_role(KEYS["Carol"], "Carol", "user", "t")

    # --- channels ---
    st, rep, _ = await web(bob, "channel", "#test", "hello channel")
    ok(st == "refused" and "off" in rep, "channels: off until an owner turns web_post on", (st, rep))
    db.set("channel:#test", "web_post", "yes", "t")
    st, rep, _ = await web(bob, "channel", "#nope", "x")
    ok(st == "refused" and "isn't in a channel" in rep, "a channel the bot isn't in", (st, rep))
    c0 = len(R.chan)
    st, rep, _ = await web(bob, "channel", "#TEST", "hello channel")
    ok(st == "done" and R.chan[c0:] == [(1, "Bob (web): hello channel")], "sent on air as 'Bob (web): text' in the right slot (any case)", (st, rep, R.chan[c0:]))
    ev = L.db.logdb.execute("SELECT direction, channel, peer_name FROM events WHERE channel = '#test' ORDER BY id DESC LIMIT 1").fetchone()
    ok(ev and ev[0] in ("out", "OUT") and ev[2] == "Bob", "logged as an out channel event by Bob", ev)
    st, rep, _ = await web(carol, "channel", "#test", "right after")
    ok(st == "refused" and "#test had a web post just now" in rep, "per-channel gap between web posts", (st, rep))
    db.set("channel:#test", "web_gap_s", "0", "t")
    st, rep, _ = await web(bob, "channel", "#test", "again")
    ok(st == "refused" and "between channel posts" in rep, "per-person gap (60 s)", (st, rep))
    db.set("web", "chan_post_gap_s", "0", "t"); db.set("web", "chan_posts_per_hour", "2", "t")
    st, rep, _ = await web(bob, "channel", "#test", "second")
    ok(st == "done", "after the gap: sent", (st, rep))
    st, rep, _ = await web(bob, "channel", "#test", "third")
    ok(st == "refused" and "2 channel posts this hour" in rep, "per-person hourly cap", (st, rep))
    st, rep, _ = await web(carol, "channel", "#test", "z" * 120)
    ok(st == "refused" and "Too long for a channel" in rep and "at most 117" in rep, "over 130 bytes with the name: refused with the count", (st, rep))
    c0 = len(R.chan)
    st, rep, _ = await web(sid, "channel", "#test", "from sideband")
    ok(st == "done" and R.chan[c0:] == [(1, "Sid (web): from sideband")], "a Sideband person may post to a channel", (st, R.chan[c0:]))
    db.set("channel:Geeks", "web_post", "yes", "t")
    st, rep, _ = await web(carol, "channel", "Geeks", "private?")
    ok(st == "refused" and "private" in rep, "private channel: members only", (st, rep))
    gid = db.state.execute("SELECT id FROM channels WHERE name = 'Geeks'").fetchone()[0]
    db.state.execute("INSERT INTO channel_members (channel_id, user_id, via) VALUES (?, ?, 'owner')", (gid, carol))
    st, rep, _ = await web(carol, "channel", "Geeks", "member now")
    ok(st == "done", "private channel: a member may", (st, rep))
    db.set("web", "chan_posts_per_hour", "10", "t")
    st, rep, _ = await web(eve, "channel", "#test", "no radio", radio=False)
    ok(st == "failed" and "radio isn't connected" in rep, "no radio: failed, try later", (st, rep))
    R.chan_fail = True
    st, rep, _ = await web(eve, "channel", "#test", "busy radio")
    ok(st == "failed" and "couldn't send" in rep, "the radio refuses: failed", (st, rep))
    R.chan_fail = False
    st, rep, _ = await web(eve, "channel", "#test", "code 123456 here")
    ok(st == "done" and "123456" not in LOGBUF.getvalue(), "a one-time code in a web post never reaches the log", st)

    # --- queue housekeeping ---
    rid, _ = webtalk.request(db, bob, "room", "lobby", "left running")
    webtalk.take(db)
    ok(webtalk.get(db, rid)["state"] == "running", "taken = running")
    ok(webtalk.recover(db) == 1 and webtalk.get(db, rid)["state"] == "queued", "a restart puts running back to queued")
    await web(bob, "room", "lobby", "flush")
    ok(webtalk.get(db, rid)["state"] == "done", "and it runs on the next step")
    db.state.execute("UPDATE web_actions SET created_at = created_at - 90000 WHERE id = ?", (rid,))
    ok(webtalk.tidy(db) == 1 and webtalk.get(db, rid) is None, "rows older than a day are deleted")
    w = webtalk.wait(db, 999999, timeout=0.1); ok(w is None, "wait on an unknown id: None")
    task.cancel()
    print(f"\n{sum(res)}/{len(res)} passed")
asyncio.run(main())
