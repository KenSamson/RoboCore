"""STATREP (statrep.py, spec 22.5a-22.6): st / ok, the step-by-step
conversation, same / by number, the views (statreps, statrep NAME,
missing), tags, and an owner's STATREP call with its reminders.

Run: python tests/test_statrep.py   (or python tests/run_tests.py for all)
Fake radio, throwaway ROBOCORE_DATA folder; never touches real data.
"""
import os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("ROBOCORE_DATA", tempfile.mkdtemp(prefix="robocore-test-"))
import asyncio, re, types
import listener as L
import statrep
OWNER = "0ef56ae89e98" + "a" * 52; BOB = "b0b0" * 16; GUS = "9" * 64; ANN = "a1a1" * 16
C = {OWNER: "RadioManAlpha", BOB: "Bob", GUS: "Gus", ANN: "Ann"}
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
def uid(key): return L.db.state.execute("SELECT id FROM users WHERE pubkey = ?", (key,)).fetchone()[0]
def last(key): return L.db.state.execute("SELECT * FROM statreps WHERE user_id = ? ORDER BY id DESC LIMIT 1", (uid(key),)).fetchone()
def col(key, c): return L.db.state.execute(f"SELECT {c} FROM statreps WHERE user_id = ? ORDER BY id DESC LIMIT 1", (uid(key),)).fetchone()[0]

async def main():
    L.db.open(); L.db.set("logging", "tsv", "no", "t"); L.db.set("bot", "public_cooldown_s", "30", "t"); L.load_settings()
    L.db.set_role(BOB, "Bob", "user", "t"); L.db.set_role(ANN, "Ann", "user", "t")
    for k in C: L.db.user_heard(k, C[k], owner=(k == OWNER))

    # --- st / ok ---
    r = await dm(GUS, "st y power out, on generator")
    ok("Saved STATREP #" in r and col(GUS, "overall") == "Y" and col(GUS, "status_text") == "power out, on generator"
       and col(GUS, "via") == "mesh", "a guest: st y text saves the required two", r)
    r = await dm(GUS, "st"); ok("You: Y" in r and "power out" in r, "st alone: my current status", r)
    r = await dm(BOB, "ok"); ok(col(BOB, "overall") == "G" and col(BOB, "status_text") == "OK", "ok = st g (text OK)", r)
    r = await dm(BOB, "st blue sky"); ok("st g|y|r" in r, "st with a bad colour: usage", r)
    r = await dm(BOB, "st g " + "x" * 70); ok("Too long" in r, "st text over 60 bytes refused", r)
    L.db.state.execute("UPDATE user_info SET value = value WHERE 0")
    await dm(BOB, "set loc Lawrence KS"); await dm(BOB, "st g at home")
    ok(col(BOB, "loc") == "Lawrence KS", "the report keeps the profile loc of the time")

    # --- the conversation ---
    r = await dm(ANN, "statrep"); ok(r.startswith("STATREP 1/2 (required). Overall") and "G=all OK" in r and "stop cancels" in r, "statrep: first required question", r)
    r = await dm(ANN, "-"); ok("That one is needed" in r, "can't skip a required one", r)
    r = await dm(ANN, "purple"); ok("Answer G, Y or R" in r, "a bad answer: asked again", r)
    r = await dm(ANN, "y"); ok(r.startswith("STATREP 2/2 (required). In a few words?"), "second required question", r)
    r = await dm(ANN, "no water, roads ok")
    ok("Saved STATREP #" in r and "More detail next" in r and "3/15" in r and col(ANN, "status_text") == "no water, roads ok",
       "after the required two: saved, then the optional ones offered", r)
    r = await dm(ANN, "g"); ok("4/15. Grid power?" in r and col(ANN, "people") == "G", "optional answer stored", r)
    r = await dm(ANN, "-"); ok("5/15. Water?" in r and col(ANN, "power") is None, "- skips an optional one", r)
    r = await dm(ANN, "back"); ok("4/15. Grid power?" in r, "back goes back one", r)
    r = await dm(ANN, "r"); r = await dm(ANN, "red")
    ok(col(ANN, "power") == "R" and col(ANN, "water") == "R", "answers by word too (red)")
    r = await dm(ANN, "help"); ok("STATREP" not in r or "Unknown" not in r, "a real command during it still works", r)
    r = await dm(ANN, "stop")
    ok("Done: STATREP" in r and "5 of 15 answered" in r and not L.statrep.session(L.db, uid(ANN)), "stop finishes; counts answered", r)
    r = await dm(ANN, "statrep"); r = await dm(ANN, "stop"); ok("cancelled (nothing saved)" in r, "stop during the required two cancels", r)
    # a guest's answers are not held up by the public cooldown
    r = await dm(GUS, "statrep"); r = await dm(GUS, "g"); r2 = await dm(GUS, "all good now")
    ok("2/2" in r and "Saved" in r2, "a guest's answers come right after each other (no cooldown)", (r, r2))
    r = await dm(GUS, "needs"); ok(col(GUS, "people") is None and "Answer G, Y or R" in r, "answers checked for a guest too", r)
    L.db.state.execute("UPDATE statrep_sessions SET last_at = last_at - 3600")
    r = await dm(GUS, "g"); ok(not L.statrep.session(L.db, uid(GUS)), "30 min without an answer: the conversation ends", r)
    # a current room doesn't swallow answers
    L.rooms.create(L.db, "lobby", uid(ANN), "user", [])
    L.db.state.execute("UPDATE users SET current_room_id = (SELECT id FROM rooms WHERE name = 'lobby') WHERE id = ?", (uid(ANN),))
    await dm(ANN, "statrep"); await dm(ANN, "g"); r = await dm(ANN, "fine thanks")
    ok("Saved" in r and not L.db.state.execute("SELECT 1 FROM room_posts WHERE text LIKE '%fine thanks%'").fetchone(),
       "with a current room: answers aren't posted to it", r)
    await dm(ANN, "stop")
    L.db.state.execute("UPDATE users SET current_room_id = NULL WHERE id = ?", (uid(ANN),))

    # --- shortcuts ---
    r = await dm(BOB, "statrep same"); ok("same as #" in r and col(BOB, "status_text") == "at home", "statrep same", r)
    r = await dm(BOB, "statrep 1y 4r 5g")
    ok("Saved" in r and (col(BOB, "overall"), col(BOB, "power"), col(BOB, "water")) == ("Y", "R", "G"), "statrep 1y 4r 5g", r)
    r = await dm(BOB, "statrep 2y"); ok("isn't a G/Y/R question" in r, "by number: text questions refused", r)
    r = await dm(BOB, "statrep 4r"); ok("Number 1 (overall) is needed" in r, "by number: overall needed", r)

    # --- views ---
    r = await dm(GUS, "statreps")
    ok("R0 Y1 G2" in r and re.search("\U0001F7E1" + r" \d+[smhd]  Bob", r) and "Ann" not in r,
       "statreps: counts, then the reds and yellows (a yellow ball over MeshCore)", ascii(r))
    await dm(BOB, "ok")
    r = await dm(GUS, "statreps"); ok("  Bob" not in r and "G3" in r, "statreps: greens only counted", r)
    r = await dm(GUS, "statreps all"); ok(re.search("\U0001F7E2" + r" \d+[smhd]  Bob", r) and "Gus (guest)" in r,
                                         "statreps all: greens listed (green ball), guests marked", ascii(r))
    ok(" | " not in r and "\n\U0001F7E2 " in r and "\nG " not in r and all(len(m.encode()) <= L.MAX_REPLY for m in out),
       "statreps over MeshCore: one person per line, a ball for the letter, several per message, <= max_reply bytes",
       ascii(r))
    for i in range(12):  # many people: more messages, none too long, every one listed
        k = f"{i:02d}" * 32; CONTACTS[k] = {"adv_name": f"Person{i}", "public_key": k, "type": 1}
        L.db.user_heard(k, f"Person{i}"); await dm(k, f"st g fine here number {i}")
    r = await dm(OWNER, "statreps all")
    ok(len(out) > 1 and all(len(m.encode()) <= L.MAX_REPLY for m in out) and all(f"Person{i} " in r for i in range(12)),
       "a long board: split over several messages, nobody lost", [len(m.encode()) for m in out])
    ok(all(re.match("[\U0001F534\U0001F7E1\U0001F7E2]" + r" (\d+[smhdw]|never)  \S", l)
           for m in out for l in m.split("\n") if not l.startswith("STATREPs")),
       "...each line one person: ball, age, then the name", ascii(out))
    L.lxmf_owners = lambda: set()
    lx = await L.handle_lxmf(None, {"id": 0, "peer": "c" * 32, "text": "statreps all", "name": "Sid_p"})
    rows = lx.split("\n")
    body = rows[1:]
    letter = {v: k for k, v in statrep.BALL.items()}
    mesh = [letter.get(l[0], l[0]) + l[1:] for m in out for l in m.split("\n")]
    ok(rows[0].startswith("STATREPs") and len(body) >= 15 and "\t" not in lx and "\U0001F7E2" not in lx
       and sorted(body) == sorted(l for l in mesh if not l.startswith("STATREPs")),
       "statreps over LXMF: one message, the same lines as by radio, letters for balls", rows[:4])
    long = "st y " + "x" * 58; await dm(BOB, long)
    lx = await L.handle_lxmf(None, {"id": 0, "peer": "c" * 32, "text": "statreps", "name": "Sid_p"})
    ok("x" * 58 in lx and re.search(r"Y \d+[smhd]  Bob", lx), "...yellow as Y, and nobody's words are cut", ascii(lx[:200]))
    await dm(BOB, "st r need help")
    r = await dm(GUS, "statreps")
    lx = await L.handle_lxmf(None, {"id": 0, "peer": "c" * 32, "text": "statreps", "name": "Sid_p"})
    ok(re.search("\U0001F534" + r" \d+[smhd]  Bob: need help", r) and re.search(r"\nR \d+[smhd]  Bob: need help", lx)
       and not any(b in lx for b in statrep.BALL.values()),
       "a red: a red ball over MeshCore, R over LXMF (no balls there)", ascii(r + " / " + lx))
    await dm(BOB, "ok")
    for i in range(12):
        L.db.state.execute("DELETE FROM statreps WHERE user_id = (SELECT id FROM users WHERE pubkey = ?)", (f"{i:02d}" * 32,))
        L.db.state.execute("UPDATE users SET role = 'blocked' WHERE pubkey = ?", (f"{i:02d}" * 32,))
    r = await dm(GUS, "statrep ann"); ok("Ann: G" in r and "Water" not in r, "statrep NAME for a guest: short form only", r)
    r = await dm(OWNER, "statrep ann"); ok("Ann: G" in r and "Power R" in r and "Water R" in r, "for an owner: the details too", r)
    r = await dm(OWNER, "statrep bob"); ok("Power R" in r and "OK" in r, "details: a category from an older report shows under the newest", r)
    r = await dm(OWNER, "statrep bob"); ok("Where: Lawrence KS" in r, "details: where it was sent from (for owners)", r)
    r = await dm(GUS, "statrep bob"); ok("Where" not in r and "Lawrence" not in r, "a guest never sees where", r)
    await dm(BOB, "set latlon 39.0, -95.2"); await dm(BOB, "st g home"); r = await dm(OWNER, "statrep bob")
    ok("Where: Lawrence KS" in r and "39.0" not in r, "over the mesh: never the exact lat/long", r)
    ok("39.0, -95.2" in " ".join(L.statrep.detail(L.db, uid(BOB), 1, True, exact=True)), "exact=True (the web, for owners) shows it")
    r = await dm(BOB, "me"); ok("You: G" in r and "statrep me" in r, "me shows my current STATREP", r)
    r = await dm(BOB, "statrep me"); ok("Where: Lawrence KS" in r, "statrep me: my own details and where", r)
    r = await dm(BOB, "set grid em28"); ok("only you and the owner" in r, "grid square is private by default (v11)", r)
    r = await dm(BOB, "statrep me 3"); ok(r.count("#") >= 4, "statrep me 3: the last three", r)
    L.db.state.execute("UPDATE statreps SET created_at = created_at - 8 * 86400 WHERE user_id = ?", (uid(GUS),))
    r = await dm(OWNER, "statreps"); ok("Gus" not in r and "none" in r, "older than 7 days: drops out of the summary", r)

    # --- tags ---
    r = await dm(BOB, "statreps missing"); ok("for owners and the statrep tag" in r, "missing: not for plain users", r)
    r = await dm(BOB, "tag bob statrep"); ok("for the owner" in r, "tag: owner only", r)
    r = await dm(OWNER, "tag bob statrep"); ok("tagged statrep (sees full STATREPs)" in r, "owner tags Bob statrep", r)
    r = await dm(BOB, "statrep ann"); ok("Power R" in r, "a tagged user sees the details", r)
    r = await dm(BOB, "statreps missing"); ok("Gus" in r and "RadioManAlpha" in r, "missing: who hasn't (Gus too old, owner never)", r)
    r = await dm(OWNER, "tags"); ok("statrep: Bob" in r, "tags lists them", r)
    lx = await L.handle_lxmf(None, {"id": 0, "peer": "c" * 32, "text": "statreps missing", "name": "Sid_p"})
    ok("for owners" in lx, "missing over LXMF: still for owners and the tag only", lx)
    r = await dm(OWNER, "tag bob bad!"); ok("A tag is" in r, "a bad tag name refused", r)
    r = await dm(OWNER, "untag bob statrep"); ok("removed" in r, "untag", r)

    # --- a STATREP call and its reminders ---
    r = await dm(BOB, "ping"); ok(" // " not in r, "no call open: no reminders", r)
    r = await dm(BOB, "statrep call"); ok("for owners" in r, "statrep call: owners only", r)
    L.db.state.execute("UPDATE statreps SET created_at = created_at - 60")  # reports before the call
    r = await dm(OWNER, "statrep call"); ok("STATREP call open for 24h" in r, "owner opens a call", r)
    r = await dm(OWNER, "ping"); ok("please send yours" in r, "the owner is reminded too", r)
    r = await dm(OWNER, "ping"); ok("please send yours" not in r, "only once per call", r)
    r = await dm(GUS, "st"); ok("please send yours" not in r, "no reminder after a STATREP command", r)
    L.db.set("bot", "public_commands", "info, help, ping", "t"); L.load_settings()
    L._public_reply_at.clear()
    r = await dm(GUS, "ping"); ok("please send yours" in r, "a guest is reminded", r)
    await dm(ANN, "ok fine")
    r = await dm(ANN, "ping"); ok("please send yours" not in r, "reported since the call: no reminder", r)
    r = await dm(OWNER, "statrep call"); ok("open since" in r and "reported" in r, "statrep call: how it's going", r)
    r = await dm(OWNER, "statreps missing"); ok(r.startswith("Not since the call:") and "Bob" in r and "Ann" not in r, "missing during a call: since the call", r)
    L.db.set("statrep", "call_at", str(int(time.time()) - 25 * 3600), "t")
    r = await dm(BOB, "ping"); ok("please send yours" not in r, "after 24 h the call lapses: nobody is reminded", r)
    L.db.state.execute("UPDATE statreps SET created_at = created_at - 60")
    r = await dm(OWNER, "statrep call new"); r = await dm(BOB, "ping"); ok("please send yours" in r, "a new call reminds again", r)
    r = await dm(OWNER, "statrep call off"); ok("ended" in r, "statrep call off", r)
    L.db.state.execute("UPDATE statrep_expect SET last_reminded_at = NULL")
    r = await dm(ANN, "ping"); ok("please send yours" not in r, "after call off: no reminders", r)

    # --- the owner is never labelled a guest, even where the stored role says so
    # (on air 2026-12-11: Two and Zero have no radio, never heard the owner, stored "guest") ---
    import statrep as S
    ouid = L.db.state.execute("SELECT id FROM users WHERE pubkey = ?", (OWNER,)).fetchone()[0]
    L.db.state.execute("UPDATE users SET role = 'guest' WHERE id = ?", (ouid,))
    lab = S._label(L.db, ouid); ok("(guest)" not in lab, "owner (allowed_senders) not labelled guest though stored role is guest", lab)
    guid = L.db.state.execute("SELECT id FROM users WHERE pubkey = ?", (GUS,)).fetchone()[0]
    lab = S._label(L.db, guid); ok(lab.endswith("(guest)"), "a real guest still is", lab)
    L.db.state.execute("UPDATE users SET group_owner = 1 WHERE id = ?", (guid,))
    lab = S._label(L.db, guid); ok("(guest)" not in lab, "a group owner isn't labelled guest", lab)
    L.db.state.execute("UPDATE users SET group_owner = 0 WHERE id = ?", (guid,))
    L.db.state.execute("UPDATE users SET role = 'owner' WHERE id = ?", (ouid,))

    # --- guests off ---
    L.db.set("statrep", "guests", "no", "t"); L._public_reply_at.clear()
    r = await dm(GUS, "st g hello"); ok(r == "", "[statrep] guests no: a guest's st is ignored", r)
    print(f"\n{sum(res)}/{len(res)} passed")
    sys.exit(0 if all(res) else 1)

asyncio.run(main())
