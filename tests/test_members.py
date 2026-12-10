"""Channel membership: join, leave, verify, passwords, members, bans; passwords never logged.

Run: python tests/test_members.py   (or python tests/run_tests.py for all)
Uses a fake radio and a throwaway ROBOCORE_DATA folder; never touches real data.
"""
import os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("ROBOCORE_DATA", tempfile.mkdtemp(prefix="robocore-test-"))
import asyncio, os, sys, types, re, io, contextlib
from meshcore import EventType
import listener as L
OWNER = "0ef56ae89e98" + "a"*52; BOB = "b0b0"*16; BOB2 = "b5b5"*16; EVE = "e"*64
C = {OWNER: "RadioManAlpha", BOB: "Bob", BOB2: "Bob Smith", EVE: "Eve"}
CONTACTS = {k: {"adv_name": n, "public_key": k, "type": 1} for k, n in C.items()}
slots = {0: "Public", 1: "#test", 2: "Geeks"}
class Cmds:
    async def get_channel(s, i):
        if i >= 8: return types.SimpleNamespace(type=EventType.ERROR, payload="x")
        return types.SimpleNamespace(type=EventType.CHANNEL_INFO, payload={"channel_name": slots.get(i, "")})
    async def set_channel(s, i, name, key=None):
        if name: slots[i] = name
        else: slots.pop(i, None)
        return types.SimpleNamespace(type=EventType.OK, payload={})
mc = types.SimpleNamespace(commands=Cmds(), contacts=CONTACTS, get_contact_by_key_prefix=lambda p: next((c for k, c in CONTACTS.items() if k.startswith(p.lower())), None))
out = []
async def fake_send(mc, prefix, text, kind, contact=None): out.append(f"[to {prefix[:4]}] {text}"); return True
L.send_dm = fake_send
n = 0
LOGBUF = io.StringIO()
async def dm(key, text):
    global n; n += 1; out.clear()
    with contextlib.redirect_stdout(LOGBUF):
        await L.handle_message(mc, types.SimpleNamespace(payload={"pubkey_prefix": key[:12], "text": text, "sender_timestamp": n}))
    return " // ".join(o.split("] ",1)[1] for o in out)
res = []
def ok(c, m, got=""): print(("PASS " if c else "FAIL ") + m + (f"\n     {got!r}" if got != "" else "")); res.append(bool(c))
async def main():
    L.db.open(); L.db.set("logging", "tsv", "no", "t"); L.db.set("statrep", "remind_h", "0", "t")  # reminders: test_statrep; L.load_settings()
    L.db.sync_radio("RoboCore-One", "/dev/x", {})
    await L.load_channels(mc)
    for k in (BOB, BOB2): L.db.set_role(k, C[k], "user", "t")
    L.db.set("bot", "user_commands", "ping, info, help, me, whois, join, leave, verify, last", "t"); L.load_settings()
    for k in (EVE,): L.db.user_heard(k, C[k])
    r = await dm(BOB, "join #test"); ok("member of #test" in r, "open channel: join", r)
    r = await dm(BOB, "join test"); ok("already a member" in r, "join again (no #)", r)
    r = await dm(BOB, "join Geeks"); ok("verify Geeks" in r, "private, no password: points to verify", r)
    r = await dm(OWNER, "chanpw Geeks hunter2"); ok("password set" in r, "owner sets password", r)
    row = L.db.state.execute("SELECT pw_hash, pw_salt FROM channels WHERE name='Geeks'").fetchone()
    ok(row[0] and "hunter2" not in row[0] and len(row[1]) == 32, "stored as salted hash")
    r = await dm(BOB, "join Geeks"); ok("needs its password" in r, "password channel without pw", r)
    for _ in range(5): r = await dm(BOB, "join Geeks wrong")
    ok("Wrong password" in r, "wrong password", r)
    r = await dm(BOB, "join Geeks hunter2"); ok("Too many wrong" in r, "locked after 5 wrong (even the right one)", r)
    r = await dm(BOB2, "join geeks hunter2"); ok("member of Geeks" in r, "right password", r)
    # verify
    r = await dm(EVE, "verify Geeks"); ok(r == "", "guest can't (not in public_commands)", r)
    L.db.set_role(EVE, "Eve", "user", "t")
    r = await dm(EVE, "verify Geeks"); code = re.search(r"!verify (\d{4})", r); ok(code, "verify gives a code", r)
    out.clear(); await L.on_channel_verify(mc, "Geeks", "!verify 0000"); ok(not out, "wrong code: nothing")
    out.clear(); await L.on_channel_verify(mc, "#test", f"!verify {code.group(1)}"); ok(not out, "code posted in the wrong channel: nothing")
    out.clear(); await L.on_channel_verify(mc, "Geeks", f"!verify {code.group(1)}"); ok(out and "member of Geeks" in out[0] and out[0].startswith("[to eeee]"), "code in Geeks: member + DM to Eve", out)
    out.clear(); await L.on_channel_verify(mc, "Geeks", f"!verify {code.group(1)}"); ok(not out, "code is single-use")
    r = await dm(OWNER, "members Geeks"); ok("Geeks (2)" in r and "Bob Smith (password)" in r and "Eve (verified)" in r, "members list", r)
    r = await dm(OWNER, "member add Geeks Bob"); ok("Bob is a member of Geeks" in r, "owner adds", r)
    r = await dm(BOB, "last Geeks"); ok("Geeks:" in r and "private" not in r, "member may replay private channel", r)
    # bans
    r = await dm(OWNER, "ban Bob Smith Geeks 7d spamming"); ok("banned from Geeks until" in r and "spamming" in r and "removed from 1" in r, "ban with duration + reason", r)
    r = await dm(BOB2, "join Geeks hunter2"); ok("banned from Geeks" in r, "banned: join refused", r)
    r = await dm(BOB2, "last #test"); ok("banned" not in r, "channel ban doesn't touch other channels", r)
    r = await dm(OWNER, "ban Bob all"); ok("banned from everything" in r and "removed from 2" in r, "ban all", r)
    r = await dm(BOB, "join #test"); ok("banned from anything" in r, "ban all: join refused", r)
    r = await dm(BOB, "last #test"); ok("banned" in r, "ban all: playback refused", r)
    r = await dm(OWNER, "bans"); ok("Bob (everything)" in r and "Bob Smith Geeks til" in r, "bans list", r)
    r = await dm(OWNER, "unban Bob"); ok("1 ban(s) lifted" in r, "unban (all)", r)
    r = await dm(BOB, "join #test"); ok("member of #test" in r, "after unban: join works", r)
    r = await dm(OWNER, "unban Bob Smith Geeks"); ok("lifted" in r, "unban one channel", r)
    r = await dm(BOB, "leave #test"); ok("You left #test" in r, "leave", r)
    r = await dm(BOB, "leave #test"); ok("not a member" in r, "leave again", r)
    r = await dm(BOB, "chanpw Geeks x1234"); ok("is for the owner" in r, "chanpw is owner-only", r)
    # owner radio management
    r = await dm(OWNER, "join #newtag"); ok("member of #newtag" in r and "#newtag" in slots.values(), "owner join #new: on the radio + member", r)
    r = await dm(BOB, "join #other"); ok("No channel" in r and "#other" not in slots.values(), "user join #unknown: not added to radio", r)
    r = await dm(OWNER, "delchan #newtag"); ok("Left #newtag" in r and "#newtag" not in slots.values(), "delchan removes from radio", r)
    r = await dm(OWNER, "addchan #newtag"); ok("Joined #newtag" in r, "addchan", r)
    r = await dm(EVE, "me"); ok(r == "" or "member of Geeks" in r, "me (if allowed) shows memberships", r)
    r = await dm(OWNER, "user Eve"); ok("member of Geeks" in r, "user NAME shows memberships", r)
    # nothing leaked
    logtext = LOGBUF.getvalue() + "\n".join(str(x) for x in L.db.logdb.execute("SELECT text, info FROM events"))
    ok("hunter2" not in logtext and "join Geeks ****" in logtext and "chanpw Geeks ****" in logtext, "passwords masked in listener.log and the log DB")
    print(f"\n{sum(res)}/{len(res)} passed")
asyncio.run(main())
