"""Talk from the web (spec 22.13, T1): posts queued in web_actions and run by
the listener through the mesh code paths (rooms, channels, limits, results).

Run: python tests/test_webtalk.py   (or python tests/run_tests.py for all)
Uses a fake radio and a throwaway ROBOCORE_DATA folder; never touches real data.
"""
import os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("ROBOCORE_DATA", tempfile.mkdtemp(prefix="robocore-test-"))
os.environ["ROBOCORE_SECRETS"] = tempfile.mkdtemp(prefix="robocore-secrets-")
import asyncio, types, io, contextlib, time, re
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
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
    await pages(bob, carol, eve)
    task.cancel()
    print(f"\n{sum(res)}/{len(res)} passed")
async def pages(bob, carol, eve):
    """T2: the Talk pages through Flask's test client, with the listener
    running web requests in the background (as on the Pi)."""
    try:
        import flask  # noqa: F401
    except ImportError:
        print("NOTE flask isn't installed here: page tests skipped (pip install -r requirements.txt)")
        return
    from web.app import app
    app.config["TESTING"] = True
    async def runner():
        while True:
            with contextlib.redirect_stdout(LOGBUF):
                await L.web_actions_step(mc)
            await asyncio.sleep(0.05)
    bg = asyncio.create_task(runner())
    def client(u):
        c = app.test_client(); c.set_cookie("rc_session", webauth.start_session(db, u)[0]); return c
    async def get(c, url): return await asyncio.to_thread(lambda: c.get(url))
    async def post(c, url, data):
        page = (await get(c, url)).get_data(as_text=True)
        m = re.search(r'name="csrf" value="([^"]+)"', page)
        return await asyncio.to_thread(lambda: c.post(url, data={**data, "csrf": m.group(1) if m else ""}, follow_redirects=True))
    owner = db.state.execute("SELECT id FROM users WHERE pubkey = ?", (KEYS["Owner"],)).fetchone()[0]; account(owner)
    cb, cc, ce, co = client(bob), client(carol), client(eve), client(owner)
    anon = app.test_client()
    ok((await get(anon, "/talk")).status_code == 302, "Talk without signing in: sent to sign in")
    db.set_role(KEYS["Eve"], "Eve", "guest", "t")
    ok((await get(ce, "/talk")).status_code == 403, "a guest with a web account: no Talk")
    db.set_role(KEYS["Eve"], "Eve", "user", "t")
    body = (await get(cb, "/talk")).get_data(as_text=True)
    ok("💬 Talk" in body and "/talk/room/lobby" in body, "Talk lists my room, and the nav has Talk", body[-400:])
    body = (await get(ce, "/talk")).get_data(as_text=True)
    ok("aren't in any room" in body and "Other rooms" in body, "someone in no room: offered rooms to join", body[-300:])
    await dm("Owner", "radd back"); await dm("Bob", "join back")
    await web(bob, "room", "back", "a back-room secret"); await dm("Owner", "leave back")
    body = (await get(co, "/talk")).get_data(as_text=True)
    ok("/talk/room/back" in body and "not a member" in body, "owners see every open room, marked if not a member")
    body = (await get(cb, "/talk/room/lobby")).get_data(as_text=True)
    ok("hello from the web" in body and "Bob (web)" in body and "<textarea" in body, "a member sees the posts (as last) and a post box")
    body = (await get(co, "/talk/room/back")).get_data(as_text=True)
    ok("back-room secret" not in body and "<textarea" in body, "an owner who isn't a member: no posts shown, may still post")
    ok((await get(cb, "/talk/room/nosuch")).status_code == 404, "unknown room: 404")
    mark = len(R.sent)
    r = await post(cb, "/talk/room/lobby", {"text": "posted <b>from</b> a browser"})
    body = r.get_data(as_text=True)
    await settle()
    ok("✓ Posted to lobby #" in body, "posting: the result is shown", body[:600])
    ok("get it on your own radio or Sideband" in body, "the post box says the author gets no copy")
    ok("[lobby] Bob (web): posted <b>from</b> a browser" in got("Carol", mark), "members get it over the mesh", R.sent[mark:])
    ok("&lt;b&gt;from&lt;/b&gt;" in body and "<b>from</b> a browser" not in body, "the text is escaped on the page")
    new = (await get(cb, "/talk/room/lobby")).get_data(as_text=True)
    old = (await get(cb, "/talk/room/lobby?order=old")).get_data(as_text=True)
    ok(new.index("&lt;b&gt;from") < new.index("hello from the web") and "newest first" in new and "?order=old" in new,
       "a room: newest first by default, with an Oldest first button")
    ok(new.index("<textarea") < new.index("hello from the web"), "...and the post box above the posts")
    ok(old.index("&lt;b&gt;from") > old.index("hello from the web") and "oldest first" in old and "Newest first" in old,
       "...?order=old flips it, and the button flips it back")
    r = await asyncio.to_thread(lambda: cb.post("/talk/room/lobby", data={"text": "no token"}))
    ok(r.status_code == 400, "a post without its CSRF token is refused")
    await dm("Owner", "member add lobby Eve reader")
    body = (await get(ce, "/talk/room/lobby")).get_data(as_text=True)
    ok("can read lobby but not post" in body and "<textarea" not in body, "a reader: posts, no box")
    cap = webtalk.posts_this_hour(db, carol, "room") + 1
    db.set("web", "room_posts_per_hour", str(cap), "t")
    r = await post(cc, "/talk/room/lobby", {"text": "one too many?"})
    ok("room posts from the web this hour" not in r.get_data(as_text=True), "under the web hourly cap: fine")
    r = await post(cc, "/talk/room/lobby", {"text": "two"})
    ok(f"{cap} room posts from the web this hour" in r.get_data(as_text=True), "over [web] room_posts_per_hour: refused")
    db.set("web", "room_posts_per_hour", "60", "t")
    await dm("Owner", "rset lobby readonly on")
    r = await post(cc, "/talk/room/lobby", {"text": "keep me"})
    b = r.get_data(as_text=True)
    ok("read-only" in b, "a refusal is shown", b[:500])
    await dm("Owner", "rset lobby readonly off")
    r = await post(cc, "/talk/room/lobby", {"text": "keep me"})
    # owners' switch on Channels and rooms
    db.set("channel:#test", "web_post", "no", "t")
    body = (await get(co, "/channels")).get_data(as_text=True)
    ok("allow web posts" in body, "Channels and rooms: an 'allow web posts' switch per channel")
    page = (await get(co, "/channels")).get_data(as_text=True)
    tok = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
    r = await asyncio.to_thread(lambda: co.post("/channels/web_post", data={"csrf": tok, "name": "#TEST", "on": "1"}, follow_redirects=True))
    ok("Web posts to #test: on" in r.get_data(as_text=True) and db.chan("#test", "web_post") == "yes", "an owner turns web posts on")
    aud = db.logdb.execute("SELECT count(*) FROM events WHERE text LIKE '%web_post%'").fetchone()[0]
    ok(aud >= 1, "the change is in the audit log", aud)
    r = await asyncio.to_thread(lambda: cb.post("/channels/web_post", data={"csrf": tok, "name": "#test", "on": "0"}))
    ok(r.status_code in (400, 403) and db.chan("#test", "web_post") == "yes", "a user can't switch it")
    r = await asyncio.to_thread(lambda: co.post("/channels/web_post", data={"csrf": tok, "name": "nochan", "on": "1"}))
    ok(r.status_code == 404, "unknown channel: 404")
    # --- T3: channels on the web ---
    db.set("channel:Public", "logged", "no", "t")
    db.remember("Public", "Zed", "ram only hello")
    db.remember("Public", "Zed", "my code 123456 please")
    body = (await get(cb, "/talk")).get_data(as_text=True)
    ok("/talk/channel/Public" in body and "/talk/channel/%23test" in body and "Geeks" not in body,
       "Talk lists channels; a private one only for its members", re.findall(r'/talk/channel/[^"]+', body))
    body = (await get(cc, "/talk")).get_data(as_text=True)
    ok("/talk/channel/Geeks" in body, "a member of the private channel sees it")
    body = (await get(cb, "/talk/channel/Public")).get_data(as_text=True)
    ok("ram only hello" in body and "Zed" in body, "an unlogged channel reads from the listener's memory, as last does", body[-800:])
    ok("123456" not in body, "codes masked in channel lines on the web")
    ok("newest first" in body and "/talk/channel/Public?order=old" in body
       and "oldest first" in (await get(cb, "/talk/channel/Public?order=old")).get_data(as_text=True),
       "a channel: newest first by default, Oldest first flips it")
    ok(body.index("Posting to Public from the web is off") < body.index("ram only hello"), "...the post box (or why not) above the lines")
    ok(db.state.execute("SELECT count(*) FROM web_actions WHERE kind = 'read'").fetchone()[0] == 0, "the read's answer is deleted once shown")
    ok("ram only hello" not in LOGBUF.getvalue(), "the lines aren't written to the listener's log")
    ok("Posting to Public from the web is off" in body and "<textarea" not in body, "web posts off: no box")
    page = (await get(cb, "/talk/channel/Public")).get_data(as_text=True)
    tok = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
    r = await asyncio.to_thread(lambda: cb.post("/talk/channel/Public", data={"csrf": tok, "text": "sneak"}))
    ok(r.status_code == 403, "posting while off: refused")
    body = (await get(cb, "/talk/channel/%23test")).get_data(as_text=True)
    ok("Bob (web): hello channel" in body and "<textarea" in body and "goes out on the air" in body,
       "a logged channel reads from the log; web posts on: a box with the warning", body[-900:])
    ok('maxlength="119"' in body, "the box's limit leaves room for the name", re.findall(r'maxlength="\d+"', body))
    db.set("web", "chan_post_gap_s", "0", "t"); db.set("channel:#test", "web_gap_s", "0", "t")
    c0 = len(R.chan)
    r = await post(cb, "/talk/channel/%23test", {"text": "from the channel page"})
    ok("✓ Sent to #test" in r.get_data(as_text=True) and R.chan[c0:] == [(1, "Bob (web): from the channel page")],
       "posting from the channel page goes on the air", R.chan[c0:])
    body = (await get(cb, "/talk/channel/Geeks")).status_code
    ok(body == 404, "a private channel I'm not in: 404")
    ok((await get(cb, "/talk/channel/nope")).status_code == 404, "unknown channel: 404")
    db.set("channel:Public", "playback", "no", "t")
    body = (await get(cb, "/talk/channel/Public")).get_data(as_text=True)
    ok("Playback is off for Public" in body and "ram only hello" not in body, "the channel's playback setting applies", body[-500:])
    # --- T4: join and leave rooms from the web ---
    await dm("Owner", "radd club"); await dm("Owner", "rpw club pw-k3y")
    body = (await get(cb, "/talk")).get_data(as_text=True)
    ok("Other rooms" in body and "/talk/room/club" in body, "Talk offers rooms I'm not in")
    body = (await get(cb, "/talk/room/club")).get_data(as_text=True)
    ok("Join club" in body and 'type="password"' in body and "<textarea" not in body, "a room I'm not in: a join form with its password, no post box")
    async def member(c, name, op, data):
        page = (await get(c, f"/talk/room/{name}")).get_data(as_text=True)
        tok = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
        return (await asyncio.to_thread(lambda: c.post(f"/talk/room/{name}/{op}", data={**data, "csrf": tok}, follow_redirects=True))).get_data(as_text=True)
    clubid = db.state.execute("SELECT id FROM rooms WHERE name = 'club'").fetchone()[0]
    import rooms as RM
    body = await member(cb, "club", "join", {"password": "wrong"})
    ok("Wrong password for club" in body and not RM.is_in(db, clubid, bob), "join with a wrong password: refused", body[:400])
    body = await member(cb, "club", "join", {"password": "pw-k3y"})
    ok("✓ You&#39;re in club" in body and RM.is_in(db, clubid, bob) and "<textarea" in body, "join with the password: in, and the post box shows", body[:400])
    ok(db.state.execute("SELECT count(*) FROM web_actions WHERE kind = 'join' AND text != ''").fetchone()[0] == 0,
       "the password is blanked once the listener has run it")
    ok("pw-k3y" not in LOGBUF.getvalue(), "the password never reaches the listener's log")
    body = await member(cb, "club", "leave", {})
    ok("Tick the box" in body and RM.is_in(db, clubid, bob), "leave needs the I'm-sure box")
    body = await member(cb, "club", "leave", {"sure": "1"})
    ok("✓ You left club" in body and not RM.is_in(db, clubid, bob), "leave: out, back on Talk", body[:400])
    await web(owner, "room", "club", "while Bob was away")
    mark = len(R.sent)
    body = await member(cb, "club", "join", {"password": "pw-k3y"})
    await settle()
    ok("1 missed post(s) coming" in body and any("while Bob was away" in t for t in got("Bob", mark)),
       "joining again: caught up on the radio, as over the mesh", (body[:300], got("Bob", mark)))
    await dm("Owner", "rset club invite on")
    body = (await get(ce, "/talk/room/club")).get_data(as_text=True)
    ok("invite-only" in body and "Join club" not in body, "invite-only: no join form")
    page = (await get(ce, "/talk/room/club")).get_data(as_text=True)
    etok = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
    r = await asyncio.to_thread(lambda: ce.post("/talk/room/club/join", data={"csrf": etok, "password": "pw-k3y"}, follow_redirects=True))
    tok = re.search(r'name="csrf" value="([^"]+)"', (await get(cb, "/talk/room/club")).get_data(as_text=True)).group(1)
    b = r.get_data(as_text=True)
    ok("invite-only" in b and not RM.is_in(db, clubid, eve), "a join posted anyway is refused by the listener", re.findall(r'class="flash[^"]*">([^<]*)', b))
    ok((await asyncio.to_thread(lambda: cb.post("/talk/room/club/delete", data={"csrf": tok}))).status_code == 404, "only join and leave")
    ok((await asyncio.to_thread(lambda: cb.post("/talk/room/nosuch/join", data={"csrf": tok}))).status_code == 404, "unknown room: 404")
    bg.cancel()
asyncio.run(main())
