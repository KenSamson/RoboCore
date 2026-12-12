"""Web accounts and the web skeleton (webauth.py, web/app.py; spec 22.8, W3):
webinvite / web / web reset / webcode over the mesh, setup, sign-in with a
mesh code, trusted browsers, lockout, reset, sessions, codes kept out of
the logs, and the pages themselves (Flask's test client, no server).

Run: python tests/test_web.py   (or python tests/run_tests.py for all)
Fake radio, throwaway ROBOCORE_DATA and ROBOCORE_SECRETS; never touches real data.
"""
import os, re, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("ROBOCORE_DATA", tempfile.mkdtemp(prefix="robocore-test-"))
os.environ["ROBOCORE_SECRETS"] = tempfile.mkdtemp(prefix="robocore-secrets-")
import asyncio, types
import listener as L
import webauth as W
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
db = L.db
def uid(key): return db.state.execute("SELECT id FROM users WHERE pubkey = ?", (key,)).fetchone()[0]
def code_dms(key):
    return [r[0] for r in db.state.execute(
        "SELECT m.text FROM messages m JOIN deliveries d ON d.message_id = m.id"
        " WHERE d.recipient_id = ? AND m.log_kind = 'webcode' ORDER BY m.created_at, d.id", (uid(key),))]
def last_code(key):
    m = re.search(r"code (\d{6})", (code_dms(key) or [""])[-1])
    return m.group(1) if m else None
PW = "correct horse battery"

async def main():
    db.open(); db.set("logging", "tsv", "no", "t"); db.set("bot", "public_cooldown_s", "30", "t"); L.load_settings()
    db.sync_radio("RoboCore-Test", "/dev/fake", {})   # a bot with a radio (as on the Pi at start-up)
    db.set_role(BOB, "Bob", "user", "t"); db.set_role(ANN, "Ann", "user", "t")
    for k in C: db.user_heard(k, C[k], owner=(k == OWNER))
    ok(db.state.execute("PRAGMA user_version").fetchone()[0] >= 12, "state DB v12 has the web tables")

    # --- passwords and roles ---
    h = W.hash_pw(PW)
    ok(h.startswith("scrypt$16384$8$1$") and PW not in h, "passwords: scrypt with its settings, never in clear")
    ok(W.check_pw(PW, h) and not W.check_pw(PW + "x", h) and not W.check_pw(PW, "junk"), "check_pw right / wrong / junk")
    ok(W.pw_problem("short") and W.pw_problem(PW, PW + "!") and W.pw_problem(PW, PW) is None, "password rules: 10+ chars, both the same")
    ok(W.role(db, uid(OWNER)) == "owner" and W.role(db, uid(BOB)) == "user" and W.role(db, uid(GUS)) == "guest",
       "role(): owner from allowed_senders, user, guest")

    # --- invite over the mesh ---
    r = await dm(GUS, "web"); ok("No web account" in r and "webinvite" in r, "a guest may send web: no account yet", r)
    r = await dm(BOB, "webinvite Gus"); ok("for the owner" in r, "webinvite is for owners", r)
    r = await dm(OWNER, "webinvite Bob")
    ok(re.match(r"Invited Bob: code \d{6} \(24 h\) sent by radio", r),
       "owner: webinvite Bob; the owner sees the code (to pass on) and how it went", r)
    a = W.account(db, uid(BOB))
    ok(a and a["state"] == "invited" and a["username"] is None and a["invited_by"] == "RadioManAlpha", "account row: invited")
    first = last_code(BOB)
    ok(first and "/setup" in code_dms(BOB)[-1], "a setup code DM is queued for Bob, with the setup page", code_dms(BOB))
    exp = db.state.execute("SELECT m.expires_at - m.created_at FROM messages m WHERE m.log_kind = 'webcode'"
                           " ORDER BY created_at DESC LIMIT 1").fetchone()[0]
    ok(exp <= 24 * 3600 + 2, "the code DM expires with the code (not sent days late)", exp)
    ok(db.state.execute("SELECT priority FROM deliveries ORDER BY id DESC LIMIT 1").fetchone()[0] == 0,
       "code DMs go first in Bob's queue")
    r = await dm(OWNER, "webinvite nobodyhere"); ok("don't know" in r, "webinvite an unknown name", r)
    r = await dm(BOB, "web"); ok(r == "", "invited Bob sends web: a fresh code by DM, no other reply", r)
    second = last_code(BOB)
    ok(second and len(code_dms(BOB)) == 2, "web: a second setup code queued")

    # --- setup ---
    if first != second:
        u, e = W.setup(db, "Bob", first, "bob", PW, PW); ok(u is None, "the older setup code no longer works", e)
    u, e = W.setup(db, "Bob", second, "b", PW, PW); ok(u is None and "Username" in e, "setup: username too short", e)
    u, e = W.setup(db, "Bob", second, "bob", "short", "short"); ok(u is None and "10 characters" in e, "setup: password too short", e)
    u, e = W.setup(db, "Ann", second, "bob", PW, PW); ok(u is None and "no invitation for Ann" in e and "webinvite Ann" in e, "setup: a name with no invitation says so", e)
    u, e = W.setup(db, "Zelda", second, "bob", PW, PW); ok(u is None and "doesn't know that mesh name" in e, "setup: an unknown mesh name", e)
    u, e = W.setup(db, "Bob", "000000" if second != "000000" else "111111", "bob", PW, PW); ok(u is None and "code isn't right" in e, "setup: wrong code", e)
    u, e = W.setup(db, "Bob", second, "bob", PW, PW)
    a = W.account(db, uid(BOB))
    ok(u == uid(BOB) and a["state"] == "active" and a["username"] == "bob" and W.check_pw(PW, a["pw_hash"]),
       "setup: Bob's account is active with his username and password", e)
    ok(all(t == W.SCRUBBED for t in code_dms(BOB)), "after use, the queued code DMs are blanked", code_dms(BOB))
    u, e = W.setup(db, "Bob", second, "bob2", PW, PW); ok(u is None, "a used setup code can't be used again")
    r = await dm(BOB, "web"); ok("Web account bob" in r and "web reset" in r, "web when active: username and where", r)

    # --- sign in ---
    u, e = W.login(db, "bob", PW); ok(u == uid(BOB) and e == "", "login: right username and password")
    u, e = W.login(db, "BOB", PW); ok(u == uid(BOB), "login: username in any case")
    u, e = W.login(db, "nobody", PW); ok(u is None and "not right" in e, "login: unknown username, same answer", e)
    for i in range(4):
        u, e = W.login(db, "bob", "wrong password!")
    ok(u is None and W.account(db, uid(BOB))["fails"] == 4, "four wrong passwords counted")
    u, e = W.login(db, "bob", "wrong password!"); ok("locked for 15 min" in e, "the fifth: locked for 15 minutes", e)
    u, e = W.login(db, "bob", PW); ok(u is None and "try again in" in e, "while locked even the right password waits", e)
    db.state.execute("UPDATE web_accounts SET locked_until = NULL WHERE user_id = ?", (uid(BOB),))
    ok(W.needs_code(db, uid(BOB), None), "a new browser needs the mesh code")
    eng = L.engine
    okq, note = W.send_code(db, eng, uid(BOB), "login"); c1 = last_code(BOB)
    ok(okq and c1 and "sign-in code" in code_dms(BOB)[-1], "a login code is queued for Bob", note)
    for i in range(5):
        W.check_code(db, uid(BOB), "login", "999999" if c1 != "999999" else "888888")
    ok(not W.check_code(db, uid(BOB), "login", c1), "five wrong codes: the code is void")
    W.send_code(db, eng, uid(BOB), "login"); c2 = last_code(BOB)
    ok(W.check_code(db, uid(BOB), "login", c2[:3] + " " + c2[3:]), "the new code works (a space in it is fine)")
    ok(not W.check_code(db, uid(BOB), "login", c2), "a code works once")
    db.state.execute("UPDATE users SET last_heard = ? WHERE id = ?", (int(time.time()) - 3 * 86400, uid(BOB)))
    okq, note = W.send_code(db, eng, uid(BOB), "login")
    ok(okq and "may not arrive soon" in note, "radio not heard lately: the page says the code may not arrive", note)
    db.state.execute("UPDATE users SET last_heard = ? WHERE id = ?", (int(time.time()), uid(BOB)))

    # --- trusted browsers, sessions ---
    tok, secs = W.trust(db, uid(BOB), "test browser")
    ok(secs == 30 * 86400 and not W.needs_code(db, uid(BOB), tok), "trusted browser: no code for 30 days")
    ok(W.needs_code(db, uid(ANN), tok), "trust is per person")
    s_tok, csrf = W.start_session(db, uid(BOB), "192.168.1.5", "test browser")
    s = W.session(db, s_tok)
    ok(s and s["user_id"] == uid(BOB) and s["csrf"] == csrf and s["role"] == "user" and s["name"] == "Bob", "a session finds Bob")
    ok(db.state.execute("SELECT count(*) FROM web_sessions WHERE token_hash = ?", (s_tok,)).fetchone()[0] == 0,
       "only a hash of the session token is stored")
    db.state.execute("UPDATE web_sessions SET last_seen = last_seen - 13 * 3600")
    ok(W.session(db, s_tok) is None, "12 h without a page: signed out")
    s_tok, _ = W.start_session(db, uid(BOB))
    db.set_role(BOB, "Bob", "blocked", "t")
    ok(W.session(db, s_tok) is None and W.login(db, "bob", PW)[0] is None, "a blocked person is signed out and can't sign in")
    db.set_role(BOB, "Bob", "user", "t")

    # --- reset ---
    s_tok, _ = W.start_session(db, uid(BOB))
    r = await dm(BOB, "web reset"); rc = last_code(BOB)
    ok(r == "" and rc and "/reset" in code_dms(BOB)[-1], "web reset: a reset code by DM", r)
    u, e = W.reset(db, "bob", rc, "short", "short"); ok(u is None and "10 characters" in e, "reset: password rules", e)
    NEW = "a brand new passphrase"
    u, e = W.reset(db, "bob", rc, NEW, NEW)
    ok(u == uid(BOB) and W.login(db, "bob", NEW)[0] == uid(BOB) and W.login(db, "bob", PW)[0] is None,
       "reset: the new password works, the old one doesn't", e)
    ok(W.session(db, s_tok) is None and W.needs_code(db, uid(BOB), tok), "reset signs out every browser and forgets trusted ones")

    # --- owner tools ---
    r = await dm(OWNER, "webcode Bob"); m = re.search(r"code (\d{6})", r)
    ok(r.startswith("Sign-in code") and m and "by voice" in r, "webcode Bob: the owner gets a one-off code", r)
    ok(W.check_code(db, uid(BOB), "login", m.group(1)), "the one-off code signs Bob in")
    r = await dm(OWNER, "webcode Ann"); ok("no web account" in r, "webcode for someone without an account", r)
    W.invite(db, uid(OWNER), "t")
    db.state.execute("UPDATE web_accounts SET username = 'owner', pw_hash = ?, state = 'active' WHERE user_id = ?",
                     (W.hash_pw(PW), uid(OWNER)))
    otok, _ = W.trust(db, uid(OWNER))
    ok(not W.needs_code(db, uid(OWNER), otok), "an owner's trusted browser skips the code by default")
    db.set("web", "admin_always_code", "yes", "t")
    ok(W.needs_code(db, uid(OWNER), otok), "admin_always_code yes: owners always need the code")
    db.set("web", "admin_always_code", "no", "t")
    W.disable(db, uid(BOB), "t")
    ok(W.login(db, "bob", NEW)[0] is None, "a disabled account can't sign in")
    r = await dm(BOB, "web"); ok("turned off" in r, "web when disabled", r)
    ok(W.invite(db, uid(BOB), "t") == "active" and W.login(db, "bob", NEW)[0] == uid(BOB), "webinvite again re-opens it")

    # --- codes never in the logs ---
    L.msglog("OUT", "webcode", "Bob", "b0b0", "Web sign-in code 123456 (10 min).")
    L.msglog("OUT", "reply", "Owner", "0ef5", "Sign-in code 654321 for Bob (10 min).")
    texts = [t for (t,) in db.logdb.execute("SELECT text FROM events WHERE text LIKE '%code%'")]
    ok(texts and not any(re.search(r"code \d{6}", t, re.I) for t in texts), "the log DB never keeps a code", texts[-3:])
    ok(L.mask_codes("Web account: code 482913 (24 h)") == "Web account: code ###### (24 h)", "mask_codes hides the digits")

    # --- tidy ---
    W.send_code(db, eng, uid(BOB), "login")
    db.state.execute("UPDATE messages SET created_at = created_at - 2 * 86400 WHERE log_kind = 'webcode'")
    db.state.execute("UPDATE web_codes SET expires_at = expires_at - 8 * 86400")
    W.tidy(db)
    ok(all(t == W.SCRUBBED for t in code_dms(BOB)), "tidy: code DMs older than a day are blanked")
    ok(db.state.execute("SELECT count(*) FROM web_codes").fetchone()[0] == 0, "tidy: codes a week past expiry are deleted")

    # --- help, LXMF ---
    L._public_reply_at.clear()
    r = await dm(GUS, "help"); ok("web" in r.split("e.g.")[0], "help lists web for guests", r)
    ok({"web", "webinvite", "webcode"} <= L.LXMF_COMMANDS and {"web", "webinvite", "webcode"} <= L.RADIO_FREE,
       "web commands work over LXMF and without the radio")

    # --- the pages ---
    try:
        import flask  # noqa: F401
    except ImportError:
        print("NOTE flask isn't installed here: page tests skipped (pip install -r requirements.txt)")
        return
    from web.app import app
    app.config["TESTING"] = True
    cl = app.test_client()
    def csrf_of(html): m = re.search(r'name="csrf" value="([^"]+)"', html); return m.group(1) if m else ""
    r = cl.get("/"); body = r.get_data(as_text=True)
    ok(r.status_code == 200 and "Sign in" in body and "X-Frame-Options" in r.headers and "no-store" in r.headers.get("Cache-Control", ""),
       "home page, with the safety headers", r.status_code)
    ok(cl.get("/", environ_base={"REMOTE_ADDR": "8.8.8.8"}).status_code == 403, "outside the home network: refused")
    ok(cl.get("/", environ_base={"REMOTE_ADDR": "10.1.2.3"}).status_code == 200, "10.x is the home network too")
    ok(cl.get("/static/style.css").status_code == 200, "the stylesheet is served")
    ok(cl.get("/me").status_code == 302, "Me without signing in: sent to sign in")
    r = cl.post("/login", data={"username": "bob", "password": NEW}); ok(r.status_code == 400, "a form without its CSRF token is refused")
    tok_ = csrf_of(cl.get("/login").get_data(as_text=True))
    r = cl.post("/login", data={"username": "bob", "password": "nope nope nope", "csrf": tok_})
    ok(r.status_code == 401 and "not right" in r.get_data(as_text=True), "wrong password on the page")
    before = len(code_dms(BOB))
    r = cl.post("/login", data={"username": "bob", "password": NEW, "csrf": tok_})
    ok(r.status_code == 302 and r.headers["Location"].endswith("/login/code") and len(code_dms(BOB)) == before + 1,
       "right password: a code goes to Bob's radio, then the code page")
    page = cl.get("/login/code").get_data(as_text=True)
    ok("on its way" in page and "Trust this browser for 30 days" in page, "code page: the note and the trust box")
    r = cl.post("/login/code", data={"code": "000000" if last_code(BOB) != "000000" else "111111", "csrf": csrf_of(page)})
    ok(r.status_code == 401, "a wrong code on the page")
    r = cl.post("/login/code", data={"code": last_code(BOB), "trust": "1", "csrf": csrf_of(page)})
    cookies = r.headers.getlist("Set-Cookie")
    ok(r.status_code == 302 and r.headers["Location"].endswith("/me")
       and any(c.startswith("rc_session=") and "HttpOnly" in c and "SameSite=Strict" in c for c in cookies)
       and any(c.startswith("rc_trust=") for c in cookies), "right code: signed in, browser trusted (HttpOnly, SameSite=Strict)")
    page = cl.get("/me").get_data(as_text=True)
    ok("bob" in page and "Bob" in page and "Signed-in browsers" in page, "Me: username, name, browsers")
    r = cl.post("/logout", data={"csrf": csrf_of(page)}); ok(r.status_code == 302 and cl.get("/me").status_code == 302, "sign out")
    before = len(code_dms(BOB))
    tok_ = csrf_of(cl.get("/login").get_data(as_text=True))
    r = cl.post("/login", data={"username": "bob", "password": NEW, "csrf": tok_})
    ok(r.status_code == 302 and r.headers["Location"].endswith("/me") and len(code_dms(BOB)) == before,
       "a trusted browser: password only, no code sent")
    page = cl.get("/me").get_data(as_text=True)
    r = cl.post("/me/password", data={"old": NEW, "password": PW, "password2": PW, "csrf": csrf_of(page)})
    ok(r.status_code == 302 and W.login(db, "bob", PW)[0] == uid(BOB), "change password on Me")
    r = cl.post("/me/signout-all", data={"csrf": csrf_of(page)})
    ok(cl.get("/me").status_code == 302 and db.state.execute("SELECT count(*) FROM web_trusted WHERE user_id = ?",
                                                            (uid(BOB),)).fetchone()[0] == 0, "sign out everywhere")
    # setup through the page
    await dm(OWNER, "webinvite Ann")
    cl2 = app.test_client()
    page = cl2.get("/setup").get_data(as_text=True)
    r = cl2.post("/setup", data={"name": "Ann", "code": last_code(ANN), "username": "ann", "password": PW,
                                 "password2": PW, "csrf": csrf_of(page)})
    ok(r.status_code == 302 and W.account(db, uid(ANN))["username"] == "ann" and cl2.get("/me").status_code == 200,
       "setup page: Ann's account made and she's signed in")
    page = cl2.get("/reset").get_data(as_text=True)
    r = cl2.post("/reset", data={"username": "ann", "code": "123456", "password": PW, "password2": PW, "csrf": csrf_of(page)})
    ok(r.status_code == 400 and "not right" in r.get_data(as_text=True), "reset page: a wrong code")
    # --- W4: my profile ---
    import profiles as P
    n_, err = P.save_form(db, uid(ANN), {"call": ("ka0xyz", None), "grid": ("EM2", "local"), "loc": ("Lawrence  KS", "shared"),
                                        "phone": ("785-555-0100", None), "bands": ("2m, hf,70CM", None)}, "t")
    vals = {f: (v, vis) for f, v, vis in P.info(db, uid(ANN))}
    ok(n_ == 4 and "grid" in err and vals["call"] == ("KA0XYZ", "local") and vals["loc"] == ("Lawrence KS", "shared")
       and vals["bands"][0] == "2m, HF, 70cm",
       "save_form: good fields saved, cleaned (callsign upper, spaces, choices), a bad grid reported", (n_, err, vals))
    ok(vals["phone"] == ("785-555-0100", "private"), "a web-only field (phone) is fine on the web, private by default")
    r = await dm(ANN, "set phone 785"); ok("web only" in r, "...but still refused over the mesh", r)
    logged = [t for (t,) in db.logdb.execute("SELECT text FROM events WHERE kind = 'profile' AND text LIKE 'phone%'")]
    ok(logged and "785" not in logged[-1] and "private" in logged[-1], "a private value isn't written to the log", logged)
    n_, err = P.save_form(db, uid(ANN), {"call": ("KA0XYZ", "private"), "loc": ("", "local")}, "t")
    vals = {f: (v, vis) for f, v, vis in P.info(db, uid(ANN))}
    ok(n_ == 2 and vals["call"][1] == "private" and "loc" not in vals, "save_form: change who sees a field; empty clears it")
    ok(P.save_form(db, uid(ANN), {"call": ("KA0XYZ", "private")}, "t")[0] == 0, "nothing changed: nothing saved or logged")
    secs = dict(P.by_section(db, uid(ANN)))
    ok("Identity" in secs and "Contact" in secs and secs["Contact"][0]["web_only"], "by_section: grouped, web-only marked")
    ok("Contact" not in dict(P.by_section(db, uid(ANN), viewer_full=False)), "by_section for others hides private fields")
    ok(app.test_client().get("/profile").status_code == 302, "the profile page needs signing in")
    page = cl2.get("/profile").get_data(as_text=True)
    ok("Callsign" in page and "web only" in page and 'name="vis_phone"' in page and 'value="KA0XYZ"' in page
       and 'type="checkbox" name="v_bands" value="2m" checked' in page, "profile page: every field by section, current values, who sees it")
    form = {"csrf": csrf_of(page), "v_call": "KA0XYZ", "vis_call": "local", "v_county": "Douglas", "vis_county": "local",
            "v_bands": ["2m", "MeshCore"], "vis_bands": "shared", "v_license": "General", "vis_license": "local",
            "v_phone": "785-555-0100", "vis_phone": "private", "share": "1"}
    r = cl2.post("/profile", data=form)
    vals = {f: (v, vis) for f, v, vis in P.info(db, uid(ANN))}
    ok(r.status_code == 302 and vals["county"] == ("Douglas", "local") and vals["bands"] == ("2m, MeshCore", "shared")
       and vals["license"][0] == "General" and vals["call"][1] == "local", "profile form saves values, choices, checkboxes, who sees", vals)
    ok("grid" not in vals and db.state.execute("SELECT share FROM users WHERE id = ?", (uid(ANN),)).fetchone()[0] == 1,
       "fields left empty stay empty; the share box turns sharing on")
    import places as PL
    ok(PL.sharing(db, uid(ANN)) == "off" and 'name="locshare"' in page and '<option value="off" selected' in page,
       "location sharing: off by default, a choice on the profile page (spec 26.11)")
    r = cl2.post("/profile", data=dict(form, locshare="searchteam"))
    ok(r.status_code == 302 and PL.sharing(db, uid(ANN)) == "searchteam", "...saved from the profile form")
    r = cl2.post("/profile", data=dict(form, locshare="nonsense"))
    ok(PL.sharing(db, uid(ANN)) == "searchteam", "...a made-up value changes nothing")
    r = cl2.post("/profile", data=dict(form, locshare="off"))
    ok(PL.sharing(db, uid(ANN)) == "off", "...and off again")
    form.update({"v_grid": "XX99", "vis_grid": "private", "v_county": "Shawnee"})
    form.pop("share")
    r = cl2.post("/profile", data=form); page = r.get_data(as_text=True)
    vals = {f: (v, vis) for f, v, vis in P.info(db, uid(ANN))}
    ok(r.status_code == 400 and "grid square is 4 or 6" in page and 'value="XX99"' in page and vals["county"][0] == "Shawnee",
       "a bad field: shown again with what was typed and the reason; the others saved")
    page = cl2.get("/me").get_data(as_text=True)
    ok("Douglas" not in page and "Shawnee" in page and "🔒 private" in page and "No current STATREP" in page,
       "Me: my profile by section with who sees each, and my STATREP line")
    await dm(ANN, "st y water out")
    page = cl2.get("/me").get_data(as_text=True)
    ok('class="ball y"' in page and "water out" in page, "Me shows my current STATREP with its ball")

    # --- W5: STATREP on the web ---
    import statrep as SR
    v, e = SR.from_form(db, {"power": "Y"}); ok("overall" in e and "status_text" in e, "STATREP form: the two required ones", e)
    v, e = SR.from_form(db, {"overall": "y", "status_text": "x", "can_help": "maybe", "power": "Q"})
    ok(set(e) == {"can_help", "power"} and v["overall"] == "Y", "STATREP form: bad choices reported, case doesn't matter", e)
    ok(app.test_client().get("/statrep/history").status_code == 302, "my STATREP history needs signing in")
    P.save_form(db, uid(ANN), {"loc": ("Lawrence KS", None), "latlon": ("39.0, -95.2", None)}, "t")
    page = cl2.get("/statrep").get_data(as_text=True)
    ok('name="overall" value="G"' in page and "More detail" in page and "⚡" in page and "Same as last time" in page,
       "STATREP page: big G/Y/R, the optional ones folded, same-as-last")
    await dm(ANN, "statrep")  # a mesh conversation in progress
    r = cl2.post("/statrep", data={"csrf": csrf_of(page), "overall": "R", "status_text": "", "power": "Y"})
    body = r.get_data(as_text=True)
    ok(r.status_code == 400 and "Not saved" in body and 'value="R" checked' in body, "missing words: not saved, the answers kept")
    n0 = db.state.execute("SELECT count(*) FROM statreps WHERE user_id = ?", (uid(ANN),)).fetchone()[0]
    r = cl2.post("/statrep", data={"csrf": csrf_of(page), "overall": "Y", "status_text": "tree on the garage",
                                   "power": "Y", "water": "", "shelter": "Y", "can_help": "local", "needs": "a chainsaw"})
    row = db.state.execute("SELECT via, overall, status_text, power, water, shelter, can_help, needs, loc, latlon"
                           " FROM statreps WHERE user_id = ? ORDER BY id DESC LIMIT 1", (uid(ANN),)).fetchone()
    ok(r.status_code == 302 and r.headers["Location"].endswith("/statrep/history")
       and row == ("web", "Y", "tree on the garage", "Y", None, "Y", "local", "a chainsaw", "Lawrence KS", "39.0, -95.2"),
       "a web STATREP is saved: via web, answers, blanks unanswered, where from the profile", row)
    ok(SR.session(db, uid(ANN)) is None, "it replaces a mesh STATREP conversation in progress")
    ev = db.logdb.execute("SELECT transport FROM events WHERE kind = 'statrep' ORDER BY id DESC LIMIT 1").fetchone()[0]
    ok(ev == "web", "the log says it came from the web", ev)
    page = cl2.get("/statrep/history").get_data(as_text=True)
    ok("tree on the garage" in page and "💻 web" in page and "a chainsaw" in page and "39.0, -95.2" in page
       and "water out" in page and "📻 MeshCore" in page, "history: every report, how it came, answers, where (exact, on the web)")
    page = cl2.get("/statrep?start=last").get_data(as_text=True)
    ok('name="power" value="Y" checked' in page and 'value="tree on the garage"' in page, "start from the last one: the form is filled in")
    r = cl2.post("/statrep/same", data={"csrf": csrf_of(page)})
    n1 = db.state.execute("SELECT count(*) FROM statreps WHERE user_id = ?", (uid(ANN),)).fetchone()[0]
    ok(r.status_code == 302 and n1 == n0 + 2 and SR.last_values(db, uid(ANN))["needs"] == "a chainsaw", "same as last time: a new report, same answers")
    db.set("statrep", "call_at", str(int(time.time()) + 1), "t")
    time.sleep(1.1)
    page = cl2.get("/me").get_data(as_text=True)
    ok("A STATREP call is open" in page and "Please send yours" in page, "an open STATREP call shows on Me")
    cl2.post("/statrep", data={"csrf": csrf_of(page), "overall": "G", "status_text": "all fine now"})
    page = cl2.get("/statrep/history").get_data(as_text=True)
    ok("You've reported since then" in page, "...and thanks once you've reported")
    db.set("statrep", "call_at", "0", "t")
    page = cl2.get("/me").get_data(as_text=True)
    ok('class="ball g"' in page and "all fine now" in page and "My STATREPs" in page, "Me: the newest STATREP and the links")

    def statrep_tags(u): return SR.tags_of(db, u)
    # --- W6: STATREP pages for owners and the statrep tag; people; fields ---
    page = app.test_client().get("/board").get_data(as_text=True)
    ok("Status board" in page and "all fine now" in page and "Ann" in page and "Full matrix" not in page,
       "the board: anyone (no sign-in) sees the short form, no details link")
    page = app.test_client().get("/").get_data(as_text=True)
    ok('class="counts"' in page and "no report" in page, "home shows the counts")
    for path in ("/statreps", "/statreps/in", "/statreps/review", f"/statreps/enter/{uid(BOB)}"):
        ok(cl2.get(path).status_code == 403, f"{path}: not for Ann (no statrep tag)")
    ok(cl2.get("/people").status_code == 403 and cl2.get("/fields").status_code == 403, "people and fields: owners only")
    db.state.execute("UPDATE web_accounts SET username = 'boss', state = 'active' WHERE user_id = ?", (uid(OWNER),))
    clo = app.test_client()
    clo.set_cookie("rc_session", W.start_session(db, uid(OWNER))[0])
    page = clo.get("/statreps").get_data(as_text=True)
    ok("🧮 STATREPs" in page and "all fine now" in page and "39.0, -95.2" in page and "🛠️ Owner" in page,
       "owner: the full matrix with the exact spot (web only), and the Owner link")
    await dm(BOB, "st r roof gone")
    SR.save(db, uid(BOB), {"overall": "R", "status_text": "roof gone", "shelter": "R", "power": "Y"}, "mesh")
    page = clo.get("/statreps?bad=1").get_data(as_text=True)
    ok("roof gone" in page and "all fine now" not in page, "matrix filter: red and yellow only")
    P.save_form(db, uid(BOB), {"county": ("Jefferson", None)}, "t")
    page = clo.get("/statreps?area=Jefferson").get_data(as_text=True)
    ok("roof gone" in page and "all fine now" not in page, "matrix filter: by area")
    r = clo.get("/statreps?format=csv")
    body = r.get_data(as_text=True)
    ok(r.mimetype == "text/csv" and "attachment" in r.headers["Content-Disposition"] and body.startswith("name,overall")
       and "roof gone" in body, "CSV export", body[:80])
    ok("printing" in clo.get("/statreps?print=1&bad=1").get_data(as_text=True), "a printable version")
    page = clo.get("/statreps/in").get_data(as_text=True)
    ok("Reports in" in page and "Open a STATREP call" in page and "Enter for them" in page and "Bob" in page,
       "reports in: who has and hasn't, call button, enter for them")
    r = clo.post("/statreps/call", data={"csrf": csrf_of(page), "action": "open"})
    ok(r.status_code == 302 and SR.call_open(db), "owner opens a STATREP call from the web")
    page = clo.get("/statreps/in").get_data(as_text=True)
    def done_of(html): m = re.search(r"<b>(\d+) of (\d+)</b>", html); return (int(m.group(1)), int(m.group(2))) if m else None
    d0 = done_of(page)
    ok("STATREP call open" in page and d0 is not None, "the call shows, with how many reported since", d0)
    r = clo.post(f"/statreps/enter/{uid(GUS)}", data={"csrf": csrf_of(page), "overall": "Y", "status_text": "by voice: water out",
                                                      "water": "R"})
    row = db.state.execute("SELECT via, entered_by, water FROM statreps WHERE user_id = ? ORDER BY id DESC", (uid(GUS),)).fetchone()
    ok(r.status_code == 302 and row == ("owner", "RadioManAlpha", "R"), "enter a STATREP for someone: via owner, entered by", row)
    page = clo.get("/statreps/in").get_data(as_text=True)
    ok(done_of(page) == (d0[0] + 1, d0[1] + 1), "...and they count as reported (Gus is expected now he's reported)", done_of(page))
    clo.post(f"/statreps/expect/{uid(BOB)}", data={"csrf": csrf_of(page), "on": "0", "back": "//evil.example"})
    ok(uid(BOB) not in SR.expected(db), "not expected: left out of the count")
    ok("expect again" in clo.get("/statreps/in").get_data(as_text=True), "...listed below, with a way back")
    clo.post(f"/statreps/expect/{uid(BOB)}", data={"csrf": csrf_of(page), "on": "1"})
    clo.post("/statreps/call", data={"csrf": csrf_of(page), "action": "off"})
    ok(not SR.call_open(db), "owner ends the call")
    page = clo.get("/statreps/review?colour=R").get_data(as_text=True)
    ok("roof gone" in page and "all fine now" not in page and "📻 MeshCore" in page, "review: filter by colour")
    page = clo.get(f"/statreps/review?person={uid(GUS)}&days=1").get_data(as_text=True)
    ok("entered by RadioManAlpha" in page and "roof gone" not in page, "review: one person, how it was entered")
    page = clo.get("/statreps/review?field=shelter").get_data(as_text=True)
    ok("roof gone" in page and "water out" not in page, "review: a category that isn't green")
    # the statrep tag
    page = clo.get(f"/people/{uid(ANN)}").get_data(as_text=True)
    ok("Ann" in page and "785-555-0100" in page and "🔒 private" in page and "Add tag" in page,
       "person page: every profile field (private too), tags")
    clo.post(f"/people/{uid(ANN)}/tag", data={"csrf": csrf_of(page), "tag": "statrep", "on": "1"})
    ok(cl2.get("/statreps").status_code == 200 and cl2.get("/people").status_code == 403,
       "tag statrep: Ann sees the matrix, still not People")
    ok("🧮 STATREPs" in cl2.get("/me").get_data(as_text=True), "...and gets the link")
    r = clo.post(f"/people/{uid(ANN)}/tag", data={"csrf": csrf_of(page), "tag": "bad tag!", "on": "1"})
    ok("letters, digits" in clo.get(f"/people/{uid(ANN)}").get_data(as_text=True)
       and "bad tag!" not in statrep_tags(uid(ANN)), "a bad tag name is refused")
    clo.post(f"/people/{uid(ANN)}/tag", data={"csrf": csrf_of(page), "tag": "statrep", "on": "0"})
    ok(cl2.get("/statreps").status_code == 403, "untag: back to the short form")
    # people and roles
    page = clo.get("/people").get_data(as_text=True)
    ok("Ann" in page and "Gus" in page and "role-owner" in page, "people: everyone, with roles")
    ok("Gus" in clo.get("/people?role=guest").get_data(as_text=True)
       and "Ann" not in clo.get("/people?q=gus").get_data(as_text=True), "people: search and role filter")
    import webadmin as WA
    db.state.execute("INSERT OR IGNORE INTO bots (tag, name, lxmf_hash, trust) VALUES ('PEER', 'Peer', ?, 'peer')", ("e" * 32,))
    n_fed = db.state.execute("SELECT count(*) FROM fed_out WHERE type = 'ROLE'").fetchone()[0]
    nw = len(db.state.execute("SELECT id FROM messages WHERE log_kind = 'welcome'").fetchall())
    r = clo.post(f"/people/{uid(GUS)}/role", data={"csrf": csrf_of(page), "action": "allow"})
    ok(W.role(db, uid(GUS)) == "user", "allow from the web")
    ok(db.state.execute("SELECT count(*) FROM fed_out WHERE type = 'ROLE'").fetchone()[0] == n_fed + 1,
       "...told to the peer bots, like allow over the mesh")
    ok(len(db.state.execute("SELECT id FROM messages WHERE log_kind = 'welcome'").fetchall()) == nw + 1, "...and a welcome DM queued")
    W.invite(db, uid(GUS), "t"); db.state.execute("UPDATE web_accounts SET username='gus', pw_hash=?, state='active' WHERE user_id=?",
                                                  (W.hash_pw(PW), uid(GUS)))
    clg = app.test_client(); clg.set_cookie("rc_session", W.start_session(db, uid(GUS))[0])
    ok(clg.get("/me").status_code == 200, "Gus signed in")
    clo.post(f"/people/{uid(GUS)}/role", data={"csrf": csrf_of(page), "action": "block"})
    ok(W.role(db, uid(GUS)) == "blocked" and clg.get("/me").status_code == 302, "block: and signed out of the web")
    clo.post(f"/people/{uid(GUS)}/role", data={"csrf": csrf_of(page), "action": "deny"})
    ok(W.role(db, uid(GUS)) == "guest", "back to guest")
    os.environ["ROBOCORE_CLOCK"] = "synced"
    db.set("federation", "group", "WebFed", "t"); db.set("federation", "group_id", "9" * 32, "t")
    gaddr = db.state.execute("SELECT addr FROM users WHERE id = ?", (uid(GUS),)).fetchone()[0]
    clo.post(f"/people/{uid(GUS)}/role", data={"csrf": csrf_of(page), "action": "allow"})
    ch = db.state.execute("SELECT kind, body FROM changes WHERE key = ? ORDER BY seq DESC LIMIT 1", (gaddr,)).fetchone()
    ok(ch == ("person.set", '{"f":"role","v":"user"}'), "in a federation group: a role set on the web goes in the change log (F2)", ch)
    clo.post(f"/people/{uid(GUS)}/role", data={"csrf": csrf_of(page), "action": "deny"})
    db.set("federation", "group", "", "t"); db.set("federation", "group_id", "", "t")
    ok(WA.set_role(db, uid(OWNER), "block", "t")[0] is False and W.role(db, uid(OWNER)) == "owner", "owners can't be changed")
    n0 = len(code_dms(GUS))
    clo.post(f"/people/{uid(GUS)}/web", data={"csrf": csrf_of(page), "action": "reset"})
    ok(len(code_dms(GUS)) == n0 + 1, "force a reset: a reset code DM")
    clo.post(f"/people/{uid(GUS)}/web", data={"csrf": csrf_of(page), "action": "disable"})
    ok(W.account(db, uid(GUS))["state"] == "disabled", "turn off a web account")
    clo.post(f"/people/{uid(OWNER)}/web", data={"csrf": csrf_of(page), "action": "disable"})
    ok(W.account(db, uid(OWNER))["state"] == "active", "...but not your own")
    # fields
    page = clo.get("/fields").get_data(as_text=True)
    ok("STATREP questions" in page and "Profile fields" in page and 'value="Grid power?"' in page, "fields page")
    clo.post("/fields", data={"csrf": csrf_of(page), "which": "statrep", "field": "power", "label": "Electric",
                              "ask": "Electric power?", "sort": "45", "active": "1"})
    q = next(q for q in SR.questions(db) if q["field"] == "power")
    ok(q["label"] == "Electric" and q["ask"] == "Electric power?", "reword a STATREP question (the mesh asks the new words)")
    clo.post("/fields", data={"csrf": csrf_of(page), "which": "statrep", "field": "fuel", "label": "Fuel",
                              "ask": "Fuel?", "sort": "110"})
    ok("fuel" not in {q["field"] for q in SR.questions(db)} and "fuel" not in {q["field"] for q in SR.web_questions(db)},
       "retire a question: not asked any more")
    ok(WA.save_field(db, "statrep", "overall", {"label": "Overall", "ask": "How?", "sort": "10"}, "t") is not None,
       "a required question can't be retired")
    ok(WA.save_field(db, "statrep", "note", {"label": "Note", "ask": "x" * 120, "sort": "150", "active": "1"}, "t") is not None,
       "a question longer than 110 bytes is refused")
    clo.post("/fields", data={"csrf": csrf_of(page), "which": "profile", "field": "tactical", "label": "Tactical",
                              "help": "", "sort": "50"})
    import profiles as P2
    ok("tactical" not in P2.field_defs(db), "retire a profile field")
    clo.post("/fields", data={"csrf": csrf_of(page), "which": "statrep", "field": "fuel", "label": "Fuel",
                              "ask": "Fuel (vehicle, generator)?", "sort": "110", "active": "1"})
    clo.post("/fields", data={"csrf": csrf_of(page), "which": "profile", "field": "tactical", "label": "Tactical call",
                              "help": "e.g. Shelter 2", "sort": "50", "active": "1"})
    ev = db.logdb.execute("SELECT count(*) FROM events WHERE kind = 'fields'").fetchone()[0]
    ok(ev >= 4, "field changes are logged", ev)

    # --- W7: owner pages ---
    import webstats as WS
    for path in ("/owner", "/seen", "/traffic", "/channels", "/system", "/settings", "/audit"):
        ok(cl2.get(path).status_code == 403 and clo.get(path).status_code == 200, f"{path}: owners only, and it renders")
    page = clo.get("/owner").get_data(as_text=True)
    ok(all(x in page for x in ("People", "Seen", "Traffic and usage", "Channels and rooms", "System", "Settings", "Audit")),
       "the owner hub links every owner page")
    if db.state.execute("SELECT count(*) FROM radios").fetchone()[0] == 0:
        db.state.execute("INSERT INTO radios (name, port) VALUES ('TestRadio', '/dev/null')")
    rid_ = db.state.execute("SELECT id FROM radios LIMIT 1").fetchone()[0]
    db.state.execute("INSERT OR REPLACE INTO contacts_seen (radio_id, pubkey, name, type, last_advert, path_len)"
                     " VALUES (?, ?, 'Hank', 1, unixepoch(), 2), (?, ?, 'Hilltop RPT', 2, unixepoch(), 1)",
                     (rid_, "d" * 64, rid_, "e" * 64))
    sd = WS.seen(db)
    names = {p["name"] for p in sd["people"]}
    ok({"Ann", "Bob", "Hank"} <= names and [o["name"] for o in sd["others"]] == ["Hilltop RPT"],
       "seen: people (DMed and advert only); repeaters apart", names)
    ok([p["name"] for p in WS.seen(db, never_dmed=True)["people"]] == ["Hank"], "seen: never DMed")
    ok("Hank" not in {p["name"] for p in WS.seen(db, transport="lxmf")["people"]}, "seen: by transport")
    page = clo.get("/seen?never=1").get_data(as_text=True)
    ok("Hank" in page and "never DMed" in page and "Hilltop RPT" in page and "repeater" in page, "seen page")
    t = WS.traffic(db, 7)
    ok(not t["empty"] and sum(t["msgs"]["MeshCore in"]) > 0 and t["commands"] and len(t["hours"]) == 24,
       "traffic: messages per day, commands, hours", t["totals"])
    db.event("relay", "out", peer_name="Bob", transport="meshcore", info={"from_t": "lxmf", "to_t": "meshcore"})
    t = WS.traffic(db, 7)
    ok(t["relays"]["Sideband → radio"][-1] >= 1 and ("Bob", 1) in t["relay_people"], "traffic: Sideband to radio relays")
    g2 = WS.stacked({"a": [1, 3], "b": [1, 0]})
    ok(g2["top"] == 3 and len(g2["cols"][0]["segs"]) == 2 and len(g2["cols"][1]["segs"]) == 1, "chart: stacked bars")
    page = clo.get("/traffic").get_data(as_text=True)
    ok("<svg" in page and "Commands used" in page and "Busiest hours" in page and "<script" not in page,
       "traffic page: SVG charts, no JavaScript")
    import rooms as RM
    RM.create(db, "net", uid(OWNER), "RadioManAlpha", [])
    page = clo.get("/channels").get_data(as_text=True)
    ok("net" in page and "Rooms" in page and "Channels" in page, "channels and rooms page")
    chk = WS.parse_check("== RoboCore-One  2026-12-10 13:00:00  code abc\n== Services\n  ok      robocore-listener running\n"
                         "  PROBLEM rnsd is failed  -> sudo systemctl restart rnsd\n== Pi\n  WARN    throttled=0x5  -> check the power supply\n"
                         "\n1 problem(s), 1 warning(s)\n")
    ok(chk["head"].startswith("RoboCore-One") and [s_["title"] for s_ in chk["sections"]] == ["Services", "Pi"]
       and chk["sections"][0]["tiles"][1] == {"state": "problem", "text": "rnsd is failed", "fix": "sudo systemctl restart rnsd"}
       and chk["total"].startswith("1 problem"), "system: check_live.sh output as tiles", chk)
    ok("Delivery queue" in clo.get("/system").get_data(as_text=True), "system page: queue and peers")
    db.state.execute("INSERT OR REPLACE INTO sync_audits (bot_id, area, state, fixed, detail) SELECT id, '', 'repaired', 3,"
                     " 'notes 3' FROM bots WHERE tag = 'PEER'")
    sp = clo.get("/system").get_data(as_text=True)
    ok("Last audit" in sp and "repaired 3" in sp and "notes 3" in sp, "system page: the last audit with each peer")
    # federation group on System (backlog B1): shown, set, logged
    sp = clo.get("/system").get_data(as_text=True)
    ok("no federation group yet" in sp and "Start group" in sp, "system: no group yet, a form to start one")
    r = clo.post("/system/group", data={"group": "bad name!", "csrf": csrf_of(sp)}, follow_redirects=True)
    ok("1-20 letters" in r.get_data(as_text=True) and not db.get("federation", "group"), "system: bad group name refused")
    r = clo.post("/system/group", data={"group": "Fed0", "csrf": csrf_of(sp)}, follow_redirects=True)
    sp = r.get_data(as_text=True)
    ok("Group Fed0 started." in sp and "in group <b>Fed0</b>" in sp and len(db.get("federation", "group_id") or "") == 32,
       "system: group started from the web (name + random id)")
    ok(db.state.execute("SELECT updated_by FROM config WHERE topic = 'federation' AND field = 'group'").fetchone()[0].endswith("(web)"),
       "...logged with who did it")
    sp = clo.get("/system").get_data(as_text=True)
    ok("remove the peers first" in sp and "Leave group" not in sp, "system: with peers, no change/leave form, says why")
    r = clo.post("/system/group", data={"action": "leave", "csrf": csrf_of(sp)}, follow_redirects=True)
    ok("peer del them first" in r.get_data(as_text=True) and db.get("federation", "group") == "Fed0",
       "system: leave refused while there are peers (same rule as the mesh command)")
    db.set("federation", "group", "", "t"); db.set("federation", "group_id", "", "t")
    _r = cl.post("/system/group", data={"group": "X", "csrf": csrf_of(cl.get("/me").get_data(as_text=True))})
    ok(_r.status_code in (302, 400, 403, 404) and not db.get("federation", "group"), "system group: owners only", _r.status_code)
    page = clo.get("/settings").get_data(as_text=True)
    ok("[statrep]" in page and "allowed_senders" in page and "🔒" in page, "settings: by topic, owners locked")
    r = clo.post("/settings", data={"csrf": csrf_of(page), "topic": "statrep", "field": "current_days", "value": "5"})
    ok(r.status_code == 302 and db.get_int("statrep", "current_days", 7) == 5, "change a setting")
    clo.post("/settings", data={"csrf": csrf_of(page), "topic": "bot", "field": "allowed_senders", "value": "*"})
    ok(db.get("bot", "allowed_senders") != "*", "...but not the owners")
    ok(WS.save_setting(db, "nope", "nothing", "x", "t") is not None, "...nor a setting that doesn't exist")
    db.set("statrep", "current_days", "7", "t")
    page = clo.get("/audit").get_data(as_text=True)
    ok("current_days" in page and "RadioManAlpha (web)" in page and "fields" in page, "audit: settings and fields changes, by whom")
    ok(all(r_["kind"] == "role" for r_ in WS.audit(db, "role")) and WS.audit(db, "role"), "audit: filter by kind")
    ok(not re.search(r"code:? \d{6}", page), "no codes in the audit page")

    # --- STATREP without signing in (spec 22.9b) ---
    import web.app as WAPP
    WAPP._anon_sent.clear()
    cla = app.test_client()
    page = cla.get("/statrep").get_data(as_text=True)
    ok('name="who"' in page and "not verified" in page and 'name="overall"' in page, "the STATREP form without signing in asks for a name")
    ok("Send a STATREP" in cla.get("/").get_data(as_text=True), "...and home offers it")
    n0 = db.state.execute("SELECT count(*) FROM statreps").fetchone()[0]
    for who in ("Ann", "ann", "KA0XYZ", "bob", "RadioManAlpha"):
        r = cla.post("/statrep", data={"csrf": csrf_of(page), "who": who, "overall": "R", "status_text": "help"})
        body = r.get_data(as_text=True)
        ok(r.status_code == 409 and "Please sign in" in body and 'value="R" checked' in body
           and (who.lower() == "ann" or ">Ann<" not in body),
           f"a name the bot knows ({who}: name, callsign or web username) is asked to sign in")
    ok(db.state.execute("SELECT count(*) FROM statreps").fetchone()[0] == n0, "...and nothing was saved")
    r = cla.post("/statrep", data={"csrf": csrf_of(page), "who": "", "overall": "G", "status_text": "ok"})
    ok(r.status_code == 400 and "Your name" in r.get_data(as_text=True), "no name: not saved")
    r = cla.post("/statrep", data={"csrf": csrf_of(page), "who": "Pat  Neighbor", "overall": "Y", "status_text": "tree down",
                                   "roads": "R"})
    row = db.state.execute("SELECT s.via, s.overall, s.roads, u.kind, u.remote_id, u.role, u.name FROM statreps s"
                           " JOIN users u ON u.id = s.user_id ORDER BY s.id DESC LIMIT 1").fetchone()
    ok(r.status_code == 200 and "not verified" in r.get_data(as_text=True)
       and row[:4] == ("web", "Y", "R", "remote") and row[4].startswith("web:") and row[5:] == ("guest", "Pat Neighbor"),
       "a new name: saved, web, not verified, on a web-only person", row)
    pat = db.state.execute("SELECT id FROM users WHERE name = 'Pat Neighbor'").fetchone()[0]
    cla.post("/statrep", data={"csrf": csrf_of(page), "who": "pat neighbor", "overall": "G", "status_text": "cleared"})
    ok(db.state.execute("SELECT count(*) FROM statreps WHERE user_id = ?", (pat,)).fetchone()[0] == 2,
       "the same name again: the same web-only person")
    ok("Pat Neighbor (web, not verified)" in app.test_client().get("/board").get_data(as_text=True),
       "the board shows it, marked not verified")
    ok(pat not in SR.expected(db), "web-only names aren't counted on Reports in")
    import profiles as P3
    ok(all(h[0] != pat for h in P3.find_users(db, "Pat")), "...nor found by mesh commands (whois, allow, webinvite)")
    for i in range(6):
        r = cla.post("/statrep", data={"csrf": csrf_of(page), "who": f"Spam {i}", "overall": "G", "status_text": "x"})
    ok(r.status_code == 429 and "Too many" in r.get_data(as_text=True), "at most 6 an hour from one device")
    WAPP._anon_sent.clear()
    page = clo.get("/statreps/review?days=1").get_data(as_text=True)
    ok("Web, not verified" in page and '"Pat Neighbor"' in page, "review lists web names to link")
    page_m = clo.get("/statreps").get_data(as_text=True)
    ok(f"/statreps/review?person={pat}" in page_m, "matrix: a web name links to its reports, not a person page")
    ok(SR.link(db, uid(BOB), uid(ANN), "t").startswith("That isn't"), "only web names can be linked")
    r = clo.post(f"/statreps/link/{pat}", data={"csrf": csrf_of(page), "to": uid(GUS)})
    n_gus = db.state.execute("SELECT count(*) FROM statreps WHERE user_id = ? AND via = 'web'", (uid(GUS),)).fetchone()[0]
    ok(r.status_code == 302 and n_gus >= 2 and not db.state.execute("SELECT 1 FROM users WHERE id = ?", (pat,)).fetchone(),
       "link: the reports move to the person, the web name goes")
    ok(db.logdb.execute("SELECT count(*) FROM events WHERE kind = 'statrep' AND text LIKE 'linked%'").fetchone()[0] == 1,
       "...logged")
    ok(cl2.post(f"/statreps/link/{pat}", data={"csrf": csrf_of(cl2.get('/me').get_data(as_text=True)), "to": 1}).status_code == 403,
       "linking is for owners and the statrep tag")

    # --- recorded channel and room traffic (owners); unlogged ones never shown ---
    if not db.state.execute("SELECT 1 FROM channels WHERE name = '#open'").fetchone():
        db.state.execute("INSERT INTO channels (radio_id, name, kind) VALUES (?, '#open', 'hashtag'), (?, '#quiet', 'hashtag')",
                         (rid_, rid_))
    db.set("channel:#quiet", "logged", "no", "t")
    db.event("chan", "in", channel="#open", peer_name="Hank", text="road open on 24")
    db.event("chan", "in", channel="#quiet", peer_name="Hank", text=None)
    db.remember("#quiet", "Hank", "secret meeting at 5")
    RM.create(db, "hush", uid(OWNER), "RadioManAlpha", [])
    db.set("room:hush", "logged", "no", "t")
    RM.join(db, uid(ANN), "user", "hush", None); RM.join(db, uid(ANN), "user", "net", None)
    RM.post(db, uid(ANN), "Ann", "user", "hush", "private plans", 150)
    RM.post(db, uid(ANN), "Ann", "user", "net", "net check-in", 150)
    page = clo.get("/channels").get_data(as_text=True)
    ok("private plans" not in page and "secret meeting" not in page and "🔒 not recorded" in page and "📜" in page,
       "channels and rooms: no unrecorded text anywhere, links to what's recorded")
    page = clo.get("/channels/channel/#open".replace("#", "%23")).get_data(as_text=True)
    ok("road open on 24" in page and "Hank" in page, "a recorded channel's history")
    page = clo.get("/channels/channel/%23quiet").get_data(as_text=True)
    ok("Not recorded" in page and "secret meeting" not in page, "an unrecorded channel: nothing shown (not even RAM)")
    page = clo.get("/channels/room/net").get_data(as_text=True)
    ok("net check-in" in page, "a recorded room's posts")
    page = clo.get("/channels/room/hush").get_data(as_text=True)
    ok("Not recorded" in page and "private plans" not in page, "an unrecorded room: its catch-up posts aren't shown")
    ok(cl2.get("/channels/room/net").status_code == 403, "history is for owners")
    ok("road open" in clo.get("/channels/channel/%23open?q=road").get_data(as_text=True)
       and "road open" not in clo.get("/channels/channel/%23open?q=zebra").get_data(as_text=True), "history search")
    # owners turn recording on and off
    page = clo.get("/channels").get_data(as_text=True)
    clo.post("/channels/record", data={"csrf": csrf_of(page), "what": "room", "name": "hush", "on": "1"})
    ok(not WS.is_recorded(db, "room", "hush"), "recording needs the 'they've been told' box")
    clo.post("/channels/record", data={"csrf": csrf_of(page), "what": "room", "name": "hush", "on": "1", "told": "1"})
    ok(WS.is_recorded(db, "room", "hush"), "record a room from now on")
    ok("private plans" not in clo.get("/channels/room/hush").get_data(as_text=True), "...earlier unrecorded posts stay unrecorded")
    RM.post(db, uid(ANN), "Ann", "user", "hush", "now on the record", 150)
    ok("now on the record" in clo.get("/channels/room/hush").get_data(as_text=True), "...new posts are recorded")
    clo.post("/channels/record", data={"csrf": csrf_of(page), "what": "channel", "name": "#open", "on": "0"})
    ok(not WS.is_recorded(db, "channel", "#open") and not db.chan_logged("#open"), "stop recording a channel")
    ok("road open" not in clo.get("/channels/channel/%23open").get_data(as_text=True), "...and its history is hidden")
    ok(WS.set_recorded(db, "room", "nosuch", True, "t").startswith("No room"), "unknown room")
    ok(db.logdb.execute("SELECT count(*) FROM events WHERE kind = 'config' AND text LIKE '[room:hush] logged%'").fetchone()[0] >= 2,
       "recording changes are in the audit log")
    # owners delete web spam
    WAPP._anon_sent.clear()
    page = cla.get("/statrep").get_data(as_text=True)
    cla.post("/statrep", data={"csrf": csrf_of(page), "who": "Spammy", "overall": "R", "status_text": "buy stuff"})
    cla.post("/statrep", data={"csrf": csrf_of(page), "who": "Spammy", "overall": "R", "status_text": "buy more"})
    cla.post("/statrep", data={"csrf": csrf_of(page), "who": "Real Neighbor", "overall": "Y", "status_text": "gas leak"})
    spam = db.state.execute("SELECT id FROM users WHERE name = 'Spammy'").fetchone()[0]
    page = clo.get("/statreps/review?days=1").get_data(as_text=True)
    ok("🗑️ Delete" in page, "review: owners get delete buttons for web reports")
    ok('name="rid"' not in clo.get(f"/statreps/review?person={uid(BOB)}").get_data(as_text=True), "...not for real people's reports")
    clo.post("/statreps/delete", data={"csrf": csrf_of(page), "web_uid": spam})
    ok(db.state.execute("SELECT count(*) FROM statreps WHERE user_id = ?", (spam,)).fetchone()[0] == 2, "delete needs the confirm box")
    clo.post("/statreps/delete", data={"csrf": csrf_of(page), "web_uid": spam, "sure": "1"})
    ok(not db.state.execute("SELECT 1 FROM users WHERE id = ?", (spam,)).fetchone()
       and not db.state.execute("SELECT 1 FROM statreps WHERE user_id = ?", (spam,)).fetchone(), "delete a web name and its reports")
    real = db.state.execute("SELECT id FROM users WHERE name = 'Real Neighbor'").fetchone()[0]
    rr = db.state.execute("SELECT id FROM statreps WHERE user_id = ?", (real,)).fetchone()[0]
    clo.post("/statreps/delete", data={"csrf": csrf_of(page), "rid": rr, "sure": "1"})
    ok(not db.state.execute("SELECT 1 FROM statreps WHERE id = ?", (rr,)).fetchone()
       and not db.state.execute("SELECT 1 FROM users WHERE id = ?", (real,)).fetchone(), "delete one report (the last: the name goes too)")
    bob_r = db.state.execute("SELECT id FROM statreps WHERE user_id = ? LIMIT 1", (uid(BOB),)).fetchone()[0]
    ok(SR.delete_web(db, rid=bob_r, by="t").startswith("Only web") and SR.delete_web(db, web_uid=uid(BOB), by="t").startswith("Only web")
       and db.state.execute("SELECT 1 FROM statreps WHERE id = ?", (bob_r,)).fetchone(), "real people's reports can't be deleted this way")
    db.state.execute("INSERT INTO user_tags (user_id, tag) VALUES (?, 'statrep')", (uid(ANN),))
    ok(cl2.post("/statreps/delete", data={"csrf": csrf_of(cl2.get('/me').get_data(as_text=True)), "web_uid": 1, "sure": "1"}).status_code == 403,
       "deleting is for owners only (not the statrep tag)")
    db.state.execute("DELETE FROM user_tags WHERE user_id = ?", (uid(ANN),))
    ok(db.logdb.execute("SELECT count(*) FROM events WHERE kind = 'statrep' AND text LIKE 'deleted web%'").fetchone()[0] == 2,
       "deletions are logged")

    # --- from outside through a Cloudflare Tunnel (spec 22.12, X1) ---
    wf = WAPP.where_from
    ok(wf("192.168.1.9", "203.0.113.7", True) == ("home", "192.168.1.9"), "a LAN visitor's CF-Connecting-IP is ignored")
    ok(wf("127.0.0.1", "203.0.113.7", False) == ("home", "127.0.0.1"), "tunnel off: loopback is home (as before)")
    ok(wf("127.0.0.1", "203.0.113.7", True) == ("outside", "203.0.113.7"), "tunnel on: loopback is outside, visitor from the header")
    ok(wf("127.0.0.1", None, True) == ("outside", "127.0.0.1") and wf("::1", "junk", True)[0] == "outside",
       "tunnel on, no or bad header: still outside (fails closed)")
    eps = {r.endpoint for r in app.url_map.iter_rules()}
    listed = set().union(*WAPP.AUDIENCE.values())
    ok(eps <= listed, "every page has an audience", sorted(eps - listed))
    OUT_H = {"CF-Connecting-IP": "203.0.113.7"}
    PUB, ADM = "https://one.example.test", "https://one-admin.example.test"
    out = app.test_client()
    def og(path, base=PUB, c=None): return (c or out).get(path, headers=OUT_H, base_url=base)
    def op(path, data, base=PUB, c=None): return (c or out).post(path, data=data, headers=OUT_H, base_url=base)
    ok(clo.get("/owner", headers=OUT_H).status_code == 200, "tunnel off: a header from loopback changes nothing")
    db.set("web", "tunnel", "yes", "t")
    r = og("/")
    ok(r.status_code == 403 and "From home only" in r.get_data(as_text=True), "tunnel on, [web] outside off: nothing from outside")
    ok(clo.get("/owner", environ_base={"REMOTE_ADDR": "192.168.1.9"}, headers=OUT_H).status_code == 200,
       "...home is unchanged (even with a forged header)")
    db.set("web", "outside", "public", "t")
    r = og("/")
    ok(r.status_code == 200 and "max-age" in r.headers.get("Strict-Transport-Security", ""), "outside public: home page, with HSTS")
    ok(og("/board").status_code == 200 and og("/static/style.css").status_code == 200, "...the board and the stylesheet")
    ok(og("/login").status_code == 403 and og("/statreps").status_code == 403 and og("/owner", c=clo).status_code == 403,
       "...not sign-in, STATREPs or owner pages")
    ok("Strict-Transport-Security" not in clo.get("/owner", environ_base={"REMOTE_ADDR": "192.168.1.9"}).headers, "no HSTS at home")
    page = og("/").get_data(as_text=True)
    ok("Sign in" not in page and "📝 Send a STATREP" not in page and "/statrep\"" not in page and "board only" in page,
       "outside public: no Sign in / Send a STATREP links, a note instead",
       [l.strip()[:90] for l in page.splitlines() if "Sign in" in l or "Send a STATREP" in l or "board only" in l])
    r = og("/statrep")
    ok(r.status_code == 200 and "need an account" in r.get_data(as_text=True) and 'name="who"' not in r.get_data(as_text=True),
       "...the STATREP page says it needs an account before anyone fills it in")
    db.set("web", "outside_anonymous", "yes", "t"); page = og("/statrep").get_data(as_text=True)
    db.set("web", "outside_anonymous", "no", "t")
    r = op("/statrep", {"csrf": csrf_of(page), "who": "Stranger Dan", "overall": "Y", "status_text": "tree down"})
    ok(r.status_code == 403 and "need an account" in r.get_data(as_text=True)
       and not db.state.execute("SELECT 1 FROM users WHERE name = 'Stranger Dan'").fetchone(),
       "signed-out STATREPs from outside are off unless [web] outside_anonymous")
    db.set("web", "outside_anonymous", "yes", "t"); db.set("web", "outside_anonymous_per_day", "1", "t")
    WAPP._anon_sent.clear(); WAPP._anon_outside.clear()
    r = op("/statrep", {"csrf": csrf_of(page), "who": "Stranger Dan", "overall": "Y", "status_text": "tree down"})
    ok(r.status_code == 200 and db.state.execute("SELECT 1 FROM users WHERE name = 'Stranger Dan'").fetchone(),
       "...with it on: saved, web not verified")
    ok("203.0.113.7 (outside)" in WAPP.LOG_FILE.read_text(), "...logged with the visitor's real address")
    ok("203.0.113.7" in WAPP._anon_sent and "127.0.0.1" not in WAPP._anon_sent, "...the hourly limit counts the visitor, not 127.0.0.1")
    r = out.post("/statrep", data={"csrf": csrf_of(page), "who": "Other Eve", "overall": "G", "status_text": "fine"},
                 headers={"CF-Connecting-IP": "198.51.100.4"}, base_url=PUB)
    ok(r.status_code == 429, "...and the daily cap from outside holds across addresses")
    db.set("web", "outside_anonymous", "no", "t")
    # members: sign in from outside
    db.set("web", "outside", "members", "t")
    ok(og("/login").status_code == 200 and og("/statreps").status_code in (302, 303) and og("/owner").status_code == 403,
       "outside members: sign-in yes; the matrix asks to sign in first ([web] outside_detail on by default); owner pages no")
    db.set("web", "outside_detail", "no", "t")
    ok(og("/statreps").status_code == 403 and "From home only" in og("/statreps").get_data(as_text=True),
       "...with outside_detail off, the matrix is home-only again")
    db.state.execute("DELETE FROM config WHERE topic = 'web' AND field = 'outside_detail'")
    WAPP._fails_ip.clear(); WAPP._fails_user.clear()
    db.state.execute("UPDATE web_accounts SET fails = 0, locked_until = NULL WHERE user_id = ?", (uid(BOB),))
    tok_ = csrf_of(og("/login").get_data(as_text=True))
    codes = [op("/login", {"username": "bob", "password": "wrong wrong wrong", "csrf": tok_}).status_code for _ in range(6)]
    a_ = W.account(db, uid(BOB))
    ok(codes[:5] == [401] * 5 and codes[5] == 429 and a_["fails"] == 0 and not a_["locked_until"],
       "outside: 5 wrong passwords hold that name back outside, but don't lock the account at home", codes)
    WAPP._fails_user.clear()
    ok(W.login(db, "bob", PW)[0] == uid(BOB), "...Bob can still sign in at home")
    db.set("web", "outside_fails_per_hour", "5", "t")
    ok(op("/login", {"username": "nobody", "password": "x" * 12, "csrf": tok_}).status_code == 429,
       "...and too many wrong tries from one address hold it back")
    WAPP._fails_ip.clear()
    db.state.execute("DELETE FROM web_codes WHERE user_id = ? AND purpose = 'login'", (uid(BOB),))  # code rate limit
    r = op("/login", {"username": "bob", "password": PW, "csrf": tok_})
    ok(r.status_code == 302 and r.headers["Location"].endswith("/login/code"), "outside: right password, then a code by DM")
    page = og("/login/code").get_data(as_text=True)
    ok("for 7 days" in page, "...trusting this browser lasts 7 days from outside", re.findall(r"for \d+ days", page))
    r = op("/login/code", {"code": last_code(BOB), "trust": "1", "csrf": csrf_of(page)})
    ck = r.headers.getlist("Set-Cookie")
    ok(r.status_code == 302 and all("Secure" in c for c in ck if c.startswith(("rc_session=", "rc_trust=", "rc_form=")))
       and any(c.startswith("rc_trust=") and "Max-Age=604800" in c for c in ck), "...cookies are Secure; trust for 7 days", ck)
    ok(og("/me").status_code == 200, "...Bob's Me page from outside")
    r = og("/statreps")
    ok(r.status_code == 403 and "Not for you" in r.get_data(as_text=True) and "🧮 STATREPs" not in og("/me").get_data(as_text=True),
       "outside_detail: Bob signed in but not tagged: no matrix, no link")
    import statrep as SR
    SR.tag(db, uid(BOB), "Bob", "statrep", "t", True)
    ok(all(og(p_).status_code == 200 for p_ in ("/statreps", "/statreps/in", "/statreps/review")),
       "...tagged statrep: the matrix, who's in and review open on the public address")
    ok('href="/statreps"' in og("/me").get_data(as_text=True), "...and his STATREPs link stays on the public address")
    ok(og("/owner").status_code == 403 and og("/people").status_code == 403 and og("/settings").status_code == 403,
       "...owner pages still not (a tag isn't an owner)")
    db.set("web", "outside_detail", "no", "t")
    ok(og("/statreps").status_code == 403 and "🧮 STATREPs" not in og("/me").get_data(as_text=True),
       "...outside_detail off: tagged or not, home (or the owners' address) only")
    db.state.execute("DELETE FROM config WHERE topic = 'web' AND field = 'outside_detail'")
    SR.tag(db, uid(BOB), "Bob", "statrep", "t", False)
    ok(og("/statreps").status_code == 403, "...untagged again: no matrix")
    ok(db.state.execute("SELECT 1 FROM web_sessions WHERE user_id = ? AND ip = '203.0.113.7 (outside)'",
                        (uid(BOB),)).fetchone(), "...his session shows where he signed in from")
    ok(db.logdb.execute("SELECT count(*) FROM events WHERE kind = 'web' AND info LIKE ?", ('%"where":"outside"%',)).fetchone()[0] >= 5,
       "sign-in failures from outside are logged as outside")
    # owners' pages: only on the admin hostname
    oc = app.test_client()
    tok_o = W.start_session(db, uid(OWNER))[0]
    for dom in ("one.example.test", "one-admin.example.test"):
        oc.set_cookie("rc_session", tok_o, domain=dom)
    page = og("/me", c=oc).get_data(as_text=True)
    ok(og("/owner", c=oc).status_code == 403 and "🛠️ Owner" not in page, "public address: no owner pages, no Owner link (no admin host)")
    db.set("web", "admin_host", "one-admin.example.test", "t")
    ok(f'href="{ADM}/owner"' in og("/me", c=oc).get_data(as_text=True), "...with an admin host, the Owner link goes there")
    ok(og("/owner", ADM, oc).status_code == 200 and og("/statreps", ADM, oc).status_code == 200
       and og("/settings", ADM, oc).status_code == 200, "admin address: owner and STATREP pages open")
    out.set_cookie("rc_session", out.get_cookie("rc_session", domain="one.example.test").value, domain="one-admin.example.test")
    ok(og("/owner", ADM, out).status_code == 403 and og("/statreps", ADM, out).status_code == 403,
       "...still only for owners and the statrep tag (Bob isn't)")
    ok("set_config.py" in (WS.save_setting(db, "web", "tunnel", "no", "t") or "")
       and "set_config.py" in (WS.save_setting(db, "web", "outside", "off", "t") or ""),
       "Settings page can't open or close the tunnel")
    for f_ in ("tunnel", "outside", "admin_host", "outside_fails_per_hour", "outside_anonymous_per_day"):
        db.state.execute("DELETE FROM config WHERE topic = 'web' AND field = ?", (f_,))
    ok(og("/owner", ADM, oc).status_code == 200 and WAPP.where_from("127.0.0.1", "1.2.3.4", False)[0] == "home",
       "tunnel off again: back to home-only behaviour")

    texts = [t for (t,) in db.logdb.execute("SELECT text FROM events WHERE kind = 'web'")]
    ok(texts and not any(PW in (t or "") or NEW in (t or "") for t in texts), "web events never hold a password", texts[-4:])

asyncio.run(main())
print(f"{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
