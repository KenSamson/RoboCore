"""The landing page and news (news.py, web/app.py; spec 25, owner 2026-12-11):
posts (order: pinned then newest; expiry; members only), info pages and the
intro; safe text (escaped, https links only); `news` / `news N` over the
mesh (guests don't see members-only posts; one LXMF message); the pages
(landing, /bot, /news, /info, the owners' News page) at home and from the
public address; the audit log; and three bots of a group agreeing (adds,
edits and deletes travel).

Run: python tests/test_news.py   (or python tests/run_tests.py for all)
Fake radio, throwaway ROBOCORE_DATA and ROBOCORE_SECRETS; never touches real data.
"""
import os, re, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("ROBOCORE_DATA", tempfile.mkdtemp(prefix="robocore-test-"))
os.environ["ROBOCORE_SECRETS"] = tempfile.mkdtemp(prefix="robocore-secrets-")
os.environ["ROBOCORE_CLOCK"] = "synced"
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import asyncio, types
import listener as L
import webauth as W
import news as N
import robodb, federation, fedsync, fedaudit, people, groupsettings as GS, groupweb, groupheard
import lxmfq as Q
from delivery import DeliveryEngine

OWNER = "0ef56ae89e98" + "a" * 52; BOB = "b0b0" * 16; GUS = "9" * 64
C = {OWNER: "RadioManAlpha", BOB: "Bob", GUS: "Gus"}
CONTACTS = {k: {"adv_name": n, "public_key": k, "type": 1} for k, n in C.items()}
mc = types.SimpleNamespace(contacts=CONTACTS, get_contact_by_key_prefix=lambda p: next((c for k, c in CONTACTS.items() if k.startswith(p.lower())), None))
out = []
async def fake_send(mc, prefix, text, kind, contact=None): out.append(text); return True
L.send_dm = fake_send
n = 0
async def dm(key, text, lxmf=False):
    global n; n += 1; out.clear()
    await L.handle_message(mc, types.SimpleNamespace(payload={"pubkey_prefix": key[:12], "text": text, "sender_timestamp": n}))
    return list(out)
res = []
def ok(c, m, g=""): print(("PASS " if c else "FAIL ") + m + (f"\n     {ascii(g)}" if g != "" else "")); res.append(bool(c))
db = L.db
def uid(key): return db.state.execute("SELECT id FROM users WHERE pubkey = ?", (key,)).fetchone()[0]


async def main():
    db.open(); db.set("logging", "tsv", "no", "t"); db.set("bot", "public_cooldown_s", "0", "t"); L.load_settings()
    db.sync_radio("RoboCore-Test", "/dev/fake", {})
    db.set_role(BOB, "Bob", "user", "t")
    for k in C: db.user_heard(k, C[k], owner=(k == OWNER))
    ok(db.state.execute("PRAGMA user_version").fetchone()[0] >= 28, "state DB v28 has the news table")

    # --- the rules (news.py) ---
    ok(N.mesh_list(db, True) == ["No news right now."], "no posts: says so")
    ok(N.intro(db).get("default") and "RoboCore" in N.intro(db)["body"], "no intro written: the default one")
    g1, e = N.save_post(db, None, "Net Tuesday 7pm", "Weekly net on the repeater.\n\nAll welcome.", False, False, None, "Owner (web)")
    ok(g1 and e is None, "a post is saved", e)
    db.state.execute("UPDATE news SET posted_at = posted_at - 300 WHERE gid = ?", (g1,))
    g2, _ = N.save_post(db, None, "Storm watch", "Heavy rain Friday.", False, False, None, "Owner (web)")
    db.state.execute("UPDATE news SET posted_at = posted_at - 200 WHERE gid = ?", (g2,))
    g3, _ = N.save_post(db, None, "Meeting place", "Behind the hall.", False, True, None, "Owner (web)")
    db.state.execute("UPDATE news SET posted_at = posted_at - 100 WHERE gid = ?", (g3,))
    g4, _ = N.save_post(db, None, "Old field day", "Done.", False, False, int(time.time()) - 60, "Owner (web)")
    titles = [p["title"] for p in N.posts(db, True)]
    ok(titles == ["Meeting place", "Storm watch", "Net Tuesday 7pm"], "newest first; an expired post isn't current", titles)
    ok([p["title"] for p in N.posts(db, False)] == ["Storm watch", "Net Tuesday 7pm"], "the public: no members-only post")
    ok([p["title"] for p in N.posts(db, True, old=True)] == ["Old field day"], "expired: in older news")
    N.save_post(db, g1, "Net Tuesday 7pm", "Weekly net on the repeater.\n\nAll welcome.", True, False, None, "Owner (web)")
    titles = [p["title"] for p in N.posts(db, True)]
    ok(titles[0] == "Net Tuesday 7pm", "pinned goes on top", titles)
    ok(N.get(db, g1)["edited_at"], "a change is stamped edited")
    ok(N.save_post(db, None, "", "x", False, False, None, "t")[1] and N.save_post(db, None, "x" * 81, "x", False, False, None, "t")[1]
       and N.save_post(db, None, "T", "", False, False, None, "t")[1] and N.save_post(db, None, "T", "x" * 3001, False, False, None, "t")[1],
       "no title, too long a title, no text, too long a text: refused")
    ok(N.save_post(db, "nosuch", "T", "x", False, False, None, "t")[1], "changing a post that's gone: says so")
    ok(N.parse_when("") is None and N.parse_when("2030-01-02T03:04") > time.time(), "the form's date and time are read")
    try:
        N.parse_when("next tuesday"); ok(False, "a date it can't read is refused")
    except ValueError:
        ok(True, "a date it can't read is refused")

    h = str(N.html("Hi <script>x</script> & see https://example.org/a?b=1&c=2.\nnext line\n\nPara 2 javascript:alert(1) http://plain.example"))
    ok("<script>" not in h and "&lt;script&gt;" in h and "&amp;" in h, "text is escaped", h)
    ok('<a href="https://example.org/a?b=1&amp;c=2" rel="nofollow noopener">' in h and "c=2</a>." in h,
       "https:// becomes a link (trailing dot left out)", h)
    ok("<a href=\"http://" not in h and "javascript:alert" in h and "<a href=\"javascript" not in h, "only https links", h)
    ok(h.count("<p>") == 2 and "<br>" in h, "paragraphs and line breaks", h)

    ok(N.save_page(db, "Bad Slug!", "T", "x", False, 1, "t"), "an info page address must be simple")
    ok(N.save_page(db, "frequencies", "Frequencies", "146.520 simplex", False, 10, "Owner (web)") is None, "an info page")
    ok(N.save_page(db, "phone-tree", "Phone tree", "call list", True, 20, "Owner (web)") is None, "a members-only info page")
    ok([p["slug"] for p in N.pages(db, False)] == ["frequencies"] and len(N.pages(db, True)) == 2, "the public: no members-only page")
    ok(N.save_page(db, "frequencies", "Frequencies", "146.520 and 446.000", False, 10, "Owner (web)") is None
       and "446" in N.page(db, "frequencies")["body"] and N.page(db, "frequencies")["edited_at"], "the same address changes the page")
    ok(N.save_intro(db, "Welcome to the net", "We run RoboCore here.", "Owner (web)") is None
       and N.intro(db)["title"] == "Welcome to the net" and not N.intro(db).get("default"), "the intro is written")
    audit = [r[0] for r in db.logdb.execute("SELECT text FROM events WHERE kind = 'news' AND direction = 'sys' ORDER BY id")]
    ok(any("news post added: Net Tuesday" in t for t in audit) and any("info page added: frequencies" in t for t in audit)
       and any("introduction changed" in t for t in audit) and any("news post changed" in t for t in audit),
       "every add and change is in the audit", audit)
    ok(db.logdb.execute("SELECT info FROM events WHERE kind = 'news' ORDER BY id DESC LIMIT 1").fetchone()[0].find("Owner (web)") > 0,
       "...with who did it")

    # --- over the mesh ---
    r = await dm(GUS, "news")
    j = "\n".join(r)
    ok(r and "1 Net Tuesday 7pm (pinned)" in j and "Storm watch" in j and "Meeting place" not in j,
       "guest: news lists the public headlines, pinned first", r)
    ok(all(len(m.encode()) <= L.MAX_REPLY for m in r), "every message fits", [len(m.encode()) for m in r])
    r = await dm(BOB, "news"); j = "\n".join(r)
    ok("Meeting place" in j and j.index("Net Tuesday") < j.index("Meeting place"), "a user sees members-only posts too", r)
    r = await dm(GUS, "news 1"); j = "\n".join(r)
    ok("Net Tuesday 7pm (" in j and "Weekly net on the repeater." in j and "All welcome." in j, "news 1: that post's text", r)
    r = await dm(GUS, "news 9"); ok(r and "No news 9" in r[0], "news 9: no such one", r)
    long_gid, _ = N.save_post(db, None, "Long one", ("word " * 150).strip(), False, False, None, "t")
    idx = [p["gid"] for p in N.posts(db, False)].index(long_gid) + 1
    r = await dm(GUS, f"news {idx}")
    ok(len(r) >= 5 and all(len(m.encode()) <= L.MAX_REPLY for m in r), "a long post goes in several messages that fit", [len(m) for m in r])
    N.delete(db, long_gid, "t")
    r = await L.cmd_news(mc, {"text": "news", "_role": "guest", "_lxmf": True})
    ok(len(r) == 1 and r[0].count("\n") >= 2, "over LXMF: one message, one headline per line", r)
    ok("news" in L.LXMF_COMMANDS and "news" in L.RADIO_FREE, "news works over LXMF and without the radio")
    r = await dm(GUS, "help"); ok("news" in " ".join(r), "help lists news for guests", r)

    # --- the pages ---
    try:
        import flask  # noqa: F401
    except ImportError:
        print("NOTE flask isn't installed here: page tests skipped")
        return
    from web.app import app
    import web.app as WAPP
    app.config["TESTING"] = True
    cl = app.test_client()
    page = cl.get("/").get_data(as_text=True)
    ok("Welcome to the net" in page and "We run RoboCore here." in page, "landing: the intro")
    ok("Net Tuesday 7pm" in page and "Storm watch" in page and "Meeting place" not in page and "Old field day" not in page,
       "landing: current public news only")
    ok(page.index("Net Tuesday") < page.index("Storm watch"), "landing: pinned first")
    ok('class="counts"' in page and "Status board" in page and "/bot" in page and "/info/frequencies" in page
       and "/info/phone-tree" not in page, "landing: counts, board, Bot & status, public info pages")
    ok("All news" in page, "landing: a link to all news (older news exists)")
    p = cl.get("/bot").get_data(as_text=True)
    ok("On the mesh" in p and 'class="counts"' in p, "/bot: the old home page")
    ok(cl.get(f"/news/{g3}").status_code == 404, "a members-only post: 404 for the public (doesn't say it exists)")
    ok(cl.get("/news/nosuch").status_code == 404 and cl.get("/info/nosuch").status_code == 404, "unknown post or page: 404")
    p = cl.get(f"/news/{g1}").get_data(as_text=True)
    ok("Weekly net on the repeater." in p and "All welcome." in p and "pinned" in p, "a post page")
    p = cl.get("/news").get_data(as_text=True)
    ok("Older news" in p and "Old field day" in p and "Meeting place" not in p, "/news: current and older news")
    ok("146.520" in cl.get("/info/frequencies").get_data(as_text=True) and cl.get("/info/phone-tree").status_code == 404,
       "info pages: public one shown, members-only one 404")
    ok(cl.get("/owner/news").status_code in (302, 403), "the owners' News page needs an owner")

    db.state.execute("INSERT INTO web_accounts (user_id, username, state) VALUES (?, 'boss', 'active')", (uid(OWNER),))
    db.state.execute("INSERT INTO web_accounts (user_id, username, state) VALUES (?, 'bob', 'active')", (uid(BOB),))
    clb = app.test_client(); clb.set_cookie("rc_session", W.start_session(db, uid(BOB))[0])
    ok("Meeting place" in clb.get("/").get_data(as_text=True) and clb.get(f"/news/{g3}").status_code == 200
       and clb.get("/info/phone-tree").status_code == 200, "signed in: members-only posts and pages")
    ok(clb.get("/owner/news").status_code == 403, "a user can't open the owners' News page")
    clo = app.test_client(); clo.set_cookie("rc_session", W.start_session(db, uid(OWNER))[0])
    p = clo.get("/owner/news").get_data(as_text=True)
    ok("New post" in p and "Net Tuesday 7pm" in p and "Introduction" in p and "/info/frequencies" in p, "owner: the News page")
    ok("News and info" in clo.get("/owner").get_data(as_text=True), "owner page: a News tile")
    def csrf_of(html): m = re.search(r'name="csrf" value="([^"]+)"', html); return m.group(1) if m else ""
    tok = csrf_of(p)
    r = clo.post("/owner/news", data={"csrf": tok, "action": "post", "title": "Web <b>post</b>", "body": "From the page https://x.example/q"})
    ok(r.status_code == 302, "owner posts from the page", r.status_code)
    wp = next(x for x in N.all_posts(db) if x["title"] == "Web <b>post</b>")
    ok(wp["posted_by"] == "RadioManAlpha (web)", "posted by the owner's name (web)", wp["posted_by"])
    lp = cl.get("/").get_data(as_text=True)
    ok("Web &lt;b&gt;post&lt;/b&gt;" in lp and "<b>post</b>" not in lp, "a title is escaped on the landing page")
    r = clo.post("/owner/news", data={"csrf": tok, "action": "post", "title": "", "body": "x"})
    ok(r.status_code == 200 and "A title, please" in r.get_data(as_text=True), "a bad post: says why, keeps the form")
    r = clo.post("/owner/news", data={"csrf": tok, "action": "post", "title": "T", "body": "x", "expires": "soon"})
    import html as _h
    ok("one I can read" in _h.unescape(r.get_data(as_text=True)) and not any(x["title"] == "T" for x in N.all_posts(db)),
       "a bad date: says why, nothing saved")
    p = clo.get(f"/owner/news?edit={wp['gid']}").get_data(as_text=True)
    ok("Change the post" in p and f'value="{wp["gid"]}"' in p, "Change opens the post in the form")
    clo.post("/owner/news", data={"csrf": tok, "action": "post", "gid": wp["gid"], "title": "Web post", "body": "changed", "members_only": "1"})
    ok(N.get(db, wp["gid"])["members_only"] == 1 and N.get(db, wp["gid"])["body"] == "changed", "owner changes a post")
    clo.post("/owner/news", data={"csrf": tok, "action": "delete", "gid": wp["gid"]})
    ok(N.get(db, wp["gid"]) is None, "owner deletes a post")
    ok(clo.post("/owner/news", data={"action": "delete", "gid": g2}).status_code in (400, 403) and N.get(db, g2),
       "no CSRF token: refused")
    clo.post("/owner/news", data={"csrf": tok, "action": "page", "slug": "nets", "title": "Nets", "body": "Tue 7pm", "sort": "5"})
    ok(N.page(db, "nets") and N.pages(db, True)[0]["slug"] == "nets", "owner adds an info page (order 5 first)")
    clo.post("/owner/news", data={"csrf": tok, "action": "intro", "title": "", "body": "New words."})
    lp = cl.get("/").get_data(as_text=True)
    ok(N.intro(db)["body"] == "New words." and "New words." in lp and f"📻 {WAPP.socket.gethostname()}" in lp,
       "owner changes the intro (no heading: the bot's name)")
    clo.post("/owner/news", data={"csrf": tok, "action": "intro", "reset": "1", "body": ""})
    ok(N.intro(db).get("default"), "back to the default intro")
    import webstats
    au = webstats.audit(db, "news")
    ok(au and all(r_["kind"] == "news" for r_ in au) and any("deleted" in r_["text"] for r_ in au)
       and "news" in clo.get("/audit?kind=news").get_data(as_text=True), "the Audit page lists news changes, deletes too")

    # from outside (public address)
    OUT_H = {"CF-Connecting-IP": "203.0.113.7"}
    PUB, ADM = "https://one.example.test", "https://one-admin.example.test"
    db.set("web", "tunnel", "yes", "t"); db.set("web", "public_host", "one.example.test", "t")
    db.set("web", "admin_host", "one-admin.example.test", "t")
    db.set("web", "outside", "public", "t")
    o = app.test_client()
    def og(path, base=PUB, c=None): return (c or o).get(path, headers=OUT_H, base_url=base)
    ok(og("/").status_code == 200 and "Net Tuesday" in og("/").get_data(as_text=True), "outside: the landing page")
    ok(og("/bot").status_code == 200 and og(f"/news/{g1}").status_code == 200 and og("/news").status_code == 200
       and og("/info/frequencies").status_code == 200, "outside: /bot, news and info pages")
    ok(og(f"/news/{g3}").status_code == 404, "outside: members-only post still hidden")
    ok(og("/owner/news").status_code in (302, 403), "outside: the owners' News page isn't on the public address")
    db.set("web", "tunnel", "no", "t"); db.set("web", "outside", "off", "t")
    eps = {r_.endpoint for r_ in app.url_map.iter_rules()}
    ok(eps <= set().union(*WAPP.AUDIENCE.values()), "every page has an audience")


# --- three bots of a group ---
base = Path(os.environ["ROBOCORE_DATA"]) / "group"
LOG = []
NAMES = ["One", "Two", "Zero"]
ADDR = {nm: c * 32 for nm, c in zip(NAMES, "abc")}
DBS, FED = {}, {}
T = [float(int(time.time()) // 60 * 60 + 3600)]
def mk(tag):
    d = robodb.RoboDB(base / tag, log=lambda *a: None); d.open()
    d.set("federation", "tag", tag, "t")
    lg = lambda t, tag=tag: LOG.append(f"{tag}: {t}")
    f = federation.Federation(d, log=lg)
    s = fedsync.FedSync(f, log=lg); s.now = lambda: T[0]
    a = fedaudit.FedAudit(f, s, log=lg); a.now = lambda: T[0]
    p = people.People(d, f, s, a, log=lg); p.now = lambda: T[0]
    g = GS.GroupSettings(d, f, s, a, log=lg); g.now = lambda: T[0]
    p.settings = g
    f.engine = DeliveryEngine(d, lg, lambda *a, **k: None)
    groupweb.GroupWeb(d, f, g, log=lg)
    groupheard.GroupHeard(d, f, s, g, log=lg)
    N.GroupNews(d, f, g, log=lg)
    DBS[tag], FED[tag] = d, f
wn = 0
def wire():
    global wn
    for me in list(DBS):
        for row in Q.take_out(DBS[me].state):
            to = next((t for t, a in ADDR.items() if a == row["peer"]), None)
            if to is None:
                Q.mark(DBS[me].state, row["id"], "node"); continue
            wn += 1
            Q.put_in(DBS[to].state, ADDR[me], row["text"], f"w{wn}", kind="fed")
            Q.mark(DBS[me].state, row["id"], "delivered")
def pump(rounds=12):
    for _ in range(rounds):
        for t in DBS:
            FED[t].step()
        wire()
def tick(s=61, rounds=6):
    T[0] += s; pump(rounds)
def everywhere(gid):
    return [N.get(DBS[t], gid) for t in NAMES]
def same(gid):
    v = everywhere(gid)
    return all(x is not None for x in v) and all({k: x[k] for k in N.COLS} == {k: v[0][k] for k in N.COLS} for x in v)


def group():
    for t in NAMES:
        mk(t)
    for a in NAMES:
        for b in NAMES:
            if a != b:
                FED[a].add_peer(b, ADDR[b], "owner")
    pump()
    FED["One"].set_group("Fed0", "owner")
    for _ in range(8):
        tick()
    ok(all(FED[t].same_group(FED[t].peer(o)) for t in NAMES for o in NAMES if o != t), "group: three bots in one group")
    gid, _ = N.save_post(DBS["Two"], None, "From Two", "hello", True, True, int(T[0]) + 86400, "Owner (web)")
    for _ in range(3):
        tick()
    ok(same(gid), "a post written on Two is on One and Zero, every field the same", everywhere(gid))
    N.save_page(DBS["Zero"], "frequencies", "Frequencies", "146.520", False, 10, "o")
    N.save_intro(DBS["One"], "Hi", "The group's intro", "o")
    for _ in range(3):
        tick()
    ok(same("page:frequencies") and same("intro"), "an info page (Zero) and the intro (One) reach every bot")
    T[0] += 5
    N.save_post(DBS["One"], gid, "From Two, changed", "hello again", False, False, None, "o")
    for _ in range(3):
        tick()
    ok(same(gid) and N.get(DBS["Zero"], gid)["title"] == "From Two, changed" and N.get(DBS["Two"], gid)["pinned"] == 0,
       "a change on One travels (last change wins)")
    N.delete(DBS["Zero"], gid, "o")
    for _ in range(3):
        tick()
    ok(all(x is None for x in everywhere(gid)), "a delete on Zero removes it everywhere", everywhere(gid))
    ok(GS.area_of("news:x") == "news" and GS.is_group_key("news:abc"), "news is its own audit area")


asyncio.run(main())
group()
print(f"\n{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
