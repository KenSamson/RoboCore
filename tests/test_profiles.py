"""Profile commands: me, fields, set, clear, vis, share, whois, forget, user, setinfo.

Run: python tests/test_profiles.py   (or python tests/run_tests.py for all)
Uses a fake radio and a throwaway ROBOCORE_DATA folder; never touches real data.
"""
import os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("ROBOCORE_DATA", tempfile.mkdtemp(prefix="robocore-test-"))
import asyncio, os, sys, types
import listener as L
OWNER = "0ef56ae89e98" + "a"*52; BOB = "b0b0"*16; BOB2 = "b5b5"*16; EVE = "e"*64
C = {OWNER: "RadioManAlpha", BOB: "Bob", BOB2: "Bob Smith", EVE: "Eve"}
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
def ok(c, m, got): print(("PASS " if c else "FAIL ") + m + f"\n     {got!r}"); res.append(bool(c))
async def main():
    L.db.open(); L.db.set("logging", "tsv", "no", "t"); L.db.set("statrep", "remind_h", "0", "t")  # reminders: test_statrep; L.load_settings()
    for k in (BOB, BOB2): L.db.set_role(k, C[k], "user", "t")
    L.db.set("bot", "user_commands", "ping, info, help, me, fields, set, clear, vis, share, whois, forget", "t"); L.load_settings()
    r = await dm(BOB, "me"); ok("no profile info" in r and "user" in r, "me, empty", r)
    r = await dm(BOB, "fields"); ok("Identity: name call" in r and "phone*" in r and "set FIELD VALUE" in r, "fields: names by section, * = web only", r)
    r = await dm(BOB, "fields bands"); ok("bands: Bands and modes" in r and "MeshCore" in r and "pick several" in r, "fields FIELD: what it takes", r)
    r = await dm(BOB, "set phone 785-555-1212"); ok("web only" in r, "a web-only field is refused over the mesh", r)
    r = await dm(BOB, "set grid em28pv"); ok("Saved grid: EM28pv" in r, "grid checked and tidied", r)
    r = await dm(BOB, "set grid Lawrence"); ok("4 or 6 characters" in r, "a bad grid refused", r)
    r = await dm(BOB, "set bands 2m, 70cm, meshcore"); ok("Saved bands: 2m, 70cm, MeshCore" in r, "multi: picks checked, names tidied", r)
    r = await dm(BOB, "set bands 2m, 23cm"); ok("pick any of" in r, "multi: unknown pick refused", r)
    r = await dm(BOB, "set license extra"); ok("Saved license: Extra" in r, "choice", r)
    r = await dm(BOB, "set household two"); ok("is a number" in r, "number checked", r)
    r = await dm(BOB, "set last Smith"); ok("Saved last: Smith" in r and "only you and the owner" in r, "last name is private by default", r)
    r = await dm(BOB, "set w3w ///filled.count.soap"); ok("Saved w3w" in r and "only you" in r, "what3words: private by default", r)
    r = await dm(BOB, "set latlon 39.0, -95.2"); ok("Saved latlon: 39.0, -95.2" in r, "lat/long as text", r)
    for f in ("grid", "bands", "license", "last", "w3w", "latlon"): await dm(BOB, f"clear {f}")
    r = await dm(BOB, "set call ka0xyz"); ok("Saved call: KA0XYZ" in r and "anyone here" in r, "set call", r)
    r = await dm(BOB, "set loc   Lawrence   KS "); ok("Saved loc: Lawrence KS" in r, "set loc (spaces tidied)", r)
    r = await dm(BOB, "set note " + "x"*70); ok("Too long (70)" in r, "too long refused", r)
    r = await dm(BOB, "set shoe 10"); ok("No field 'shoe'" in r, "unknown field", r)
    r = await dm(BOB, "set call"); ok("set FIELD VALUE" in r, "set without value", r)
    r = await dm(BOB, "vis loc private"); ok("loc is now private" in r, "vis private", r)
    r = await dm(BOB, "vis loc secret"); ok("private|local|shared" in r, "vis bad level", r)
    r = await dm(BOB, "me"); ok("call KA0XYZ" in r and "loc Lawrence KS (private)" in r, "me shows fields + visibility", r)
    r = await dm(BOB2, "whois bob"); ok("Bob (b0b0b0b0): call KA0XYZ" in r and "Lawrence" not in r, "whois: exact name wins, private hidden", r)
    r = await dm(BOB2, "whois bo"); ok("More than one" in r, "whois ambiguous", r)
    r = await dm(BOB2, "whois b0b0b0"); ok("KA0XYZ" in r, "whois by key prefix", r)
    r = await dm(OWNER, "whois Bob"); ok("Lawrence KS (private)" in r, "owner sees private", r)
    r = await dm(BOB, "whois bob"); ok("Lawrence" in r, "you see your own private", r)
    r = await dm(BOB2, "whois nobody"); ok("don't know" in r, "unknown person", r)
    r = await dm(OWNER, "user Bob"); ok("role user" in r and "Lawrence KS (private)" in r and "b0b0b0b0b0b0" in r, "owner: user NAME", r)
    r = await dm(OWNER, "setinfo Bob Smith call W1AW"); ok(r.startswith("Bob Smith: Saved call: W1AW"), "owner: setinfo with a two-word name", r)
    r = await dm(OWNER, "setinfo Bob Smith call -"); ok("Cleared call" in r, "owner: setinfo - clears", r)
    r = await dm(BOB, "share on"); ok("share on" in r and "No peer bots" in r, "share on", r)
    r = await dm(BOB, "clear call"); ok("Cleared call" in r, "clear one", r)
    r = await dm(BOB, "forget me"); ok("Send: forget me yes" in r and "1 field" in r, "forget me asks first", r)
    r = await dm(BOB, "forget me yes"); ok("deleted" in r and "role stays" in r, "forget me yes", r)
    r = await dm(BOB, "me"); ok("no profile info" in r and "share off" in r and "user" in r, "after forget: empty, share off, role kept", r)
    r = await dm(BOB, "user Bob"); ok("is for the owner" in r, "user NAME is owner-only", r)
    r = await dm(EVE, "me"); ok(r == "", "guest: ignored (not in public_commands)", r)
    ev = L.db.logdb.execute("SELECT count(*) FROM events WHERE kind='profile'").fetchone()[0]
    ok(ev >= 6, f"profile changes logged ({ev})", ev)
    print(f"\n{sum(res)}/{len(res)} passed")
asyncio.run(main())
