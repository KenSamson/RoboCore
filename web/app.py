"""RoboCore web pages (spec 22.2-22.9). W3: the skeleton - home, sign-in
with a mesh code, account setup from an owner's invite, password reset,
"Me" (account and signed-in browsers), sign out. W4: my profile on Me,
and /profile to edit it (every field, by section, with who may see it).
W5: /statrep (send one: the required two on top, the rest folded below),
/statrep/same, /statrep/history (my reports, every answer, where from).
W6: /board (the short form, anyone); for owners and the statrep tag:
/statreps (the full matrix, filters, CSV, print), /statreps/in (who has
and hasn't reported; owners open and end a STATREP call),
/statreps/enter/<id> (a report taken by voice), /statreps/review; owners
only: /people, /people/<id> (role, tags, web account), /fields.
W7 (owners): /owner (the hub), /seen, /traffic, /channels (channels and
rooms), /system (check_live.sh as tiles, the queue, peers), /settings,
/audit.
X1 (spec 22.12): from outside through a Cloudflare Tunnel. cloudflared on
the Pi connects from loopback, so with [web] tunnel = yes loopback means
"outside" and the visitor's address is CF-Connecting-IP; every page has
an audience (AUDIENCE) and [web] outside / admin_host say which may be
opened from outside.

Runs as its own service (robocore-web: Gunicorn, 1 worker, 4 threads; see
web/gunicorn_conf.py), next to the listener, on the same robocore.db. It
never touches the radio: a code DM is put in the delivery queue and the
listener sends it (within a second or two).

Try it on the PC (scratch data, never the real DB):
    set ROBOCORE_DATA=%TEMP%\\rc-web & python -m flask --app web.app run
"""
from __future__ import annotations

import csv
import hashlib
import io
import hmac
import ipaddress
import os
import secrets
import socket
import sys
import time
from datetime import datetime
from pathlib import Path

from flask.sessions import SecureCookieSessionInterface
from flask import (Flask, Response, abort, flash, g, redirect, render_template, request,
                   session as fsession, url_for)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import profiles  # noqa: E402
import rooms  # noqa: E402
import statrep  # noqa: E402
import webadmin  # noqa: E402
import webstats  # noqa: E402
import webauth  # noqa: E402
import webtalk  # noqa: E402
import news  # noqa: E402
import places  # noqa: E402
from federation import Federation  # noqa: E402
import people  # noqa: E402
from delivery import DeliveryEngine  # noqa: E402
from robodb import RoboDB, mask_codes  # noqa: E402

NEED_VERSION = 28                      # state DB schema the web needs (13 web_actions, 15 reads, 16 join/leave, 17 positions, 18 groups, 20 sync audits, 21 people, 24 statreps, 26 accounts, 28 news)
SESSION_COOKIE, TRUST_COOKIE = "rc_session", "rc_trust"
PENDING_S = 10 * 60                    # password OK, waiting for the code
# next to the data folder: ~/RoboCore/logs on the Pi; a test's own scratch folder in tests
LOG_FILE = Path(os.environ.get("ROBOCORE_DATA") or ROOT / "data").resolve().parent / "logs" / "web.log"


def weblog(text: str) -> None:
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {mask_codes(text)}"
    print(line, flush=True)
    try:
        LOG_FILE.parent.mkdir(exist_ok=True)
        with open(LOG_FILE, "a") as f:
            f.write(line + "\n")
    except OSError:
        pass


def open_db() -> RoboDB:
    """One connection pair per request (threads don't share sqlite connections).
    No migrations here: the listener owns the schema."""
    d = RoboDB(log=weblog)
    d.state = d._connect("robocore.db")
    d.logdb = d._connect("robocore-log.db")
    people.share_from(d, weblog)  # roles, tags, share changed here reach the group (F2)
    return d


class _Sessions(SecureCookieSessionInterface):
    """The form cookie (CSRF, waiting for a code) is Secure from outside too."""
    def get_cookie_secure(self, app):
        return super().get_cookie_secure(app) or getattr(g, "where", "home") == "outside"


def create_app() -> Flask:
    app = Flask(__name__)
    app.session_interface = _Sessions()
    probe = RoboDB(log=weblog)
    app.secret_key = hmac.new(webauth.server_secret(probe), b"flask-session", hashlib.sha256).digest()
    app.config.update(SESSION_COOKIE_NAME="rc_form", SESSION_COOKIE_HTTPONLY=True,
                      SESSION_COOKIE_SAMESITE="Lax", PERMANENT_SESSION_LIFETIME=3600,
                      MAX_CONTENT_LENGTH=64 * 1024)
    app.jinja_env.globals.update(bot_name=socket.gethostname(), csrf=csrf_token, ago=ago, when=when,
                                 can_detail=can_detail, admin_link=admin_link, outside_can=outside_can,
                                 news_html=news.html, first_line=news.first_line,
                                 css_v=int((Path(__file__).parent / "static" / "style.css").stat().st_mtime))

    @app.before_request
    def before():
        g.where, g.ip, g.admin = "home", request.remote_addr or "", False
        if not lan_ok(request.remote_addr):
            abort(403)
        g.db = open_db()
        g.where, g.ip = where_from(request.remote_addr, request.headers.get("CF-Connecting-IP"),
                                   g.db.get_bool("web", "tunnel", False))
        if g.where == "outside":
            host = (request.host or "").split(":")[0].lower()
            admin = g.db.get("web", "admin_host", "").strip().lower()
            g.admin = bool(admin) and host == admin
            why = outside_refusal(request.endpoint, g.db.get("web", "outside", "off").strip().lower(), g.admin,
                                  g.db.get_bool("web", "outside_detail", True))
            if why:
                weblog(f"outside refused {request.path} from {g.ip}")
                return render_template("message.html", title="From home only", text=why, s=None), 403
        if request.endpoint == "static":
            return None
        v = g.db.state.execute("PRAGMA user_version").fetchone()[0]
        if v < NEED_VERSION:
            return render_template("message.html", title="Updating",
                                   text="The bot's database is being updated. Try again in a minute."), 503
        g.secure = g.db.get_bool("web", "https", False) or g.where == "outside"
        g.sess = webauth.session(g.db, request.cookies.get(SESSION_COOKIE))
        if request.method == "POST":
            sent = request.form.get("csrf", "")
            if not sent or not hmac.compare_digest(sent, csrf_token()):
                weblog(f"csrf refused {request.path} from {g.ip}")
                abort(400)
        return None

    @app.teardown_request
    def teardown(exc):
        d = g.pop("db", None)
        if d is not None:
            for con in (d.state, d.logdb):
                try:
                    con.close()
                except Exception:
                    pass

    @app.after_request
    def headers(resp):
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["Content-Security-Policy"] = ("default-src 'self'; img-src 'self' data:; "
                                                   "style-src 'self'; form-action 'self'")
        if request.endpoint != "static":
            resp.headers["Cache-Control"] = "no-store"
        if getattr(g, "where", "home") == "outside":
            resp.headers["Strict-Transport-Security"] = "max-age=31536000"
        return resp

    @app.errorhandler(400)
    def bad(e):
        return render_template("message.html", title="Please try again",
                               text="The form had expired. Go back, reload the page and send it again."), 400

    @app.errorhandler(403)
    def forbidden(e):
        if not lan_ok(request.remote_addr):
            return "Home network only.", 403
        if (getattr(g, "where", "home") == "outside" and not getattr(g, "admin", False)
                and not detail_outside(request.endpoint)):
            return render_template("message.html", title="From home only",
                                   text="That page opens only at home or on the owners' address."), 403
        return render_template("message.html", title="Not for you",
                               text="That page is for the bot's owners (or people who see full STATREPs)."), 403

    @app.errorhandler(404)
    def missing(e):
        return render_template("message.html", title="Not here", text="There's no page at that address."), 404

    @app.errorhandler(500)
    def broken(e):
        weblog(f"error on {request.path}: {e}")
        return render_template("message.html", title="Something went wrong",
                               text="The bot couldn't make this page. It's in logs/web.log."), 500

    # ------------------------------------------------------------ pages

    @app.get("/")
    def home():
        """The landing page (spec 25): the group's intro, news, a status strip."""
        members = bool(g.sess)
        cur = news.posts(g.db, members)
        return render_template("landing.html", s=g.sess, b=statrep.board(g.db), intro=news.intro(g.db),
                               posts=cur[:news.LANDING_POSTS], more=len(cur) > news.LANDING_POSTS
                               or bool(news.posts(g.db, members, old=True)), pages=news.pages(g.db, members))

    @app.get("/bot")
    def bot():
        """Bot & status: the page that was the home page before spec 25."""
        return render_template("home.html", s=g.sess, b=statrep.board(g.db), detail=can_detail())

    @app.get("/news")
    def news_list():
        members = bool(g.sess)
        return render_template("news_list.html", s=g.sess, posts=news.posts(g.db, members),
                               old=news.posts(g.db, members, old=True))

    @app.get("/news/<gid>")
    def news_post(gid: str):
        p_ = news.get(g.db, gid)
        if not p_ or p_["kind"] != "post" or not news.visible(p_, bool(g.sess)):
            abort(404)   # a members-only post: the public doesn't learn it exists
        return render_template("news_post.html", s=g.sess, p=p_, now=int(time.time()))

    @app.get("/info/<slug>")
    def info_page(slug: str):
        p_ = news.page(g.db, slug)
        if not news.visible(p_, bool(g.sess)):
            abort(404)
        return render_template("info.html", s=g.sess, p=p_, pages=news.pages(g.db, bool(g.sess)))

    @app.route("/owner/news", methods=["GET", "POST"])
    def owner_news():
        """Owners: news posts, info pages and the landing page's intro (spec 25)."""
        s = need_owner()
        by = f"{s['name']} (web)"
        f = request.form
        if request.method == "POST":
            act = f.get("action", "")
            if act == "post":
                try:
                    exp = news.parse_when(f.get("expires", ""))
                except ValueError as exc:
                    flash(str(exc), "bad")
                    return render_template("owner_news.html", s=s, **_news_owner_ctx(s, form=f))
                gid, err = news.save_post(g.db, f.get("gid") or None, f.get("title", ""), f.get("body", ""),
                                          bool(f.get("pinned")), bool(f.get("members_only")), exp, by)
                if err:
                    flash(err, "bad")
                    return render_template("owner_news.html", s=s, **_news_owner_ctx(s, form=f))
                weblog(f"{s['name']} saved news post {gid}")
                msg = "✓ Saved. It's on every bot of the group within about a minute."
                room = (f.get("room") or "").strip()
                if room and not f.get("gid"):
                    p_ = news.get(g.db, gid)
                    text = f"News: {p_['title']} - {news.first_line(p_['body'], 70)} (send news to read it)"
                    rid, why = webtalk.request(g.db, s["user_id"], "room", room, text)
                    a = webtalk.wait(g.db, rid) if rid else None
                    msg += (f" Sent to {room}." if a and a["state"] in ("done", "queued", "running")
                            else f" Not sent to {room}: {(a or {}).get('result') or why}")
                flash(msg, "good")
                return redirect(url_for("owner_news"))
            if act == "delete":
                ok_ = news.delete(g.db, f.get("gid", ""), by)
                flash("✓ Deleted (on every bot within about a minute)." if ok_ else "Already gone.", "good" if ok_ else "bad")
                return redirect(url_for("owner_news"))
            if act == "page":
                try:
                    sort = int(f.get("sort") or 100)
                except ValueError:
                    sort = 100
                err = news.save_page(g.db, f.get("slug", ""), f.get("title", ""), f.get("body", ""),
                                     bool(f.get("members_only")), sort, by)
                if err:
                    flash(err, "bad")
                    return render_template("owner_news.html", s=s, **_news_owner_ctx(s, pform=f))
                flash("✓ Info page saved.", "good")
                return redirect(url_for("owner_news"))
            if act == "intro":
                if f.get("reset"):
                    news.delete(g.db, "intro", by)
                    flash("✓ The introduction is back to the default.", "good")
                    return redirect(url_for("owner_news"))
                err = news.save_intro(g.db, f.get("title", ""), f.get("body", ""), by)
                flash(err or "✓ Introduction saved.", "bad" if err else "good")
                return redirect(url_for("owner_news"))
            abort(400)
        return render_template("owner_news.html", s=s, **_news_owner_ctx(s))

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.sess:
            return redirect(url_for("me"))
        if request.method == "GET":
            return render_template("login.html")
        f = request.form
        outside = g.where == "outside"
        uname = (f.get("username", "") or "").strip().lower()[:40]
        if outside and outside_fails_blocked(g.ip, uname):
            weblog(f"outside sign-in held back for {g.ip}")
            flash("Too many wrong tries from outside. Wait a while, or sign in at home.", "bad")
            return render_template("login.html", username=f.get("username", "")), 429
        uid, err = webauth.login(g.db, f.get("username", ""), f.get("password", ""), g.ip, count=not outside,
                                 where=g.where)
        if uid is None:
            if outside:
                outside_fail(g.ip, uname)
            flash(err, "bad")
            return render_template("login.html", username=f.get("username", "")), 401
        if not webauth.needs_code(g.db, uid, request.cookies.get(TRUST_COOKIE)):
            return signed_in(uid, trust=False)
        fsession["pending"], fsession["pending_at"] = uid, int(time.time())
        return send_login_code(uid)

    @app.route("/login/code", methods=["GET", "POST"])
    def login_code():
        uid = pending_uid()
        if uid is None:
            flash("Start again: username and password first.", "bad")
            return redirect(url_for("login"))
        if request.method == "GET":
            return render_template("code.html", trust_days=trust_days())
        if request.form.get("action") == "resend":
            return send_login_code(uid)
        if webauth.check_code(g.db, uid, "login", request.form.get("code", "")):
            fsession.pop("pending", None)
            return signed_in(uid, trust=bool(request.form.get("trust")))
        flash("That code isn't right, or it has run out. Five wrong tries and you need a new one.", "bad")
        return render_template("code.html", trust_days=trust_days()), 401

    @app.route("/setup", methods=["GET", "POST"])
    def setup():
        if request.method == "GET":
            return render_template("setup.html", f={})
        f = request.form
        uid, err = webauth.setup(g.db, f.get("name", ""), f.get("code", ""), f.get("username", ""),
                                 f.get("password", ""), f.get("password2", ""))
        if uid is None:
            flash(err, "bad")
            return render_template("setup.html", f=f), 400
        flash("Your web account is ready.", "good")
        return signed_in(uid, trust=False)

    @app.route("/reset", methods=["GET", "POST"])
    def reset():
        if request.method == "GET":
            return render_template("reset.html", f={})
        f = request.form
        uid, err = webauth.reset(g.db, f.get("username", ""), f.get("code", ""),
                                 f.get("password", ""), f.get("password2", ""))
        if uid is None:
            flash(err, "bad")
            return render_template("reset.html", f=f), 400
        flash("Password changed, and every browser signed out. Sign in with the new one.", "good")
        resp = redirect(url_for("login"))
        resp.delete_cookie(SESSION_COOKIE)
        resp.delete_cookie(TRUST_COOKIE)
        return resp

    @app.get("/me")
    def me():
        s = need_sign_in()
        uid = s["user_id"]
        a = webauth.account(g.db, uid)
        sr = next((d for d in statrep.current(g.db) if d["user_id"] == uid), None)
        share = g.db.state.execute("SELECT share FROM users WHERE id = ?", (uid,)).fetchone()[0]
        return render_template("me.html", s=s, a=a, browsers=webauth.browsers(g.db, uid),
                               sections=profiles.by_section(g.db, uid), rooms=rooms.rooms_of(g.db, uid),
                               channels=profiles.channels_of(g.db, uid), sr=sr, share=share,
                               call=call_info(uid))

    @app.route("/profile", methods=["GET", "POST"])
    def profile():
        s = need_sign_in()
        uid = s["user_id"]
        defs = profiles.field_defs(g.db)
        errors: dict[str, str] = {}
        if request.method == "POST":
            form = {}
            for f, d in defs.items():
                if d["type"] == "multi":
                    v = ", ".join(x for x in request.form.getlist("v_" + f) if x)
                else:
                    v = request.form.get("v_" + f, "")
                form[f] = (v, request.form.get("vis_" + f))
            n, errors = profiles.save_form(g.db, uid, form, f"{s['name']} (web)")
            share = "on" if request.form.get("share") else "off"
            profiles.share(g.db, uid, share)
            if request.form.get("locshare") in ("off", "searchteam", "everyone"):  # spec 26.11
                places.set_sharing(g.db, uid, s["name"], request.form["locshare"], f"{s['name']} (web)")
            if not errors:
                flash(f"Saved ({n} change{'s' if n != 1 else ''})." if n else "Nothing changed.", "good")
                return redirect(url_for("me"))
            flash(f"Saved {n} change(s); {len(errors)} field(s) need another look (marked below).", "bad")
        cur = {f.lower(): (v, vis) for f, v, vis in profiles.info(g.db, uid)}
        if request.method == "POST":  # show what they typed, not what's stored
            for f, d in defs.items():
                if f in errors:
                    v = (", ".join(request.form.getlist("v_" + f)) if d["type"] == "multi"
                         else request.form.get("v_" + f, ""))
                    cur[f] = (v, request.form.get("vis_" + f) or cur.get(f, ("", None))[1])
        default = g.db.get("users", "default_visibility", "local")
        groups: dict[str, list[dict]] = {}
        for f, d in defs.items():
            v, vis = cur.get(f, ("", None))
            groups.setdefault(d["grp"], []).append(dict(
                d, value=v, vis=vis or d["default_vis"] or default, error=errors.get(f),
                choice_list=[c.strip() for c in (d["choices"] or "").split(",") if c.strip()],
                picked={x.strip().lower() for x in v.split(",")} if d["type"] == "multi" else set()))
        share = g.db.state.execute("SELECT share FROM users WHERE id = ?", (uid,)).fetchone()[0]
        return render_template("profile.html", s=s, groups=list(groups.items()), share=share,
                               locshare=places.sharing(g.db, uid)), \
            (400 if errors else 200)

    @app.route("/statrep", methods=["GET", "POST"])
    def statrep_form():
        if not g.sess:
            return statrep_anonymous()
        s = g.sess
        uid = s["user_id"]
        qs = statrep.web_questions(g.db)
        errors: dict = {}
        if request.method == "POST":
            rid, errors = statrep.save_web(g.db, uid, request.form)
            if rid:
                flash(f"Saved STATREP #{rid}. Thanks.", "good")
                return redirect(url_for("statrep_history"))
            flash("Not saved yet: " + "; ".join(f"{_label(qs, f)}: {e}" for f, e in errors.items()), "bad")
            values = {k: v for k, v in request.form.items()}
        else:
            values = statrep.last_values(g.db, uid) if request.args.get("start") == "last" else {}
        last = statrep.history(g.db, uid, 1)
        return render_template("statrep.html", s=s, qs=qs, values=values, errors=errors,
                               last=last[0] if last else None, call=call_info(uid)), (400 if errors else 200)

    def statrep_anonymous():
        """Not signed in (spec 22.9b): a name or callsign plus the form. A name
        the bot knows is asked to sign in; others are saved 'not verified'."""
        qs = statrep.web_questions(g.db)
        errors: dict = {}
        values: dict = {}
        if not outside_can("anonymous"):
            return render_template("message.html", title="Please sign in",
                                   text="From outside the home network, STATREPs need an account: "
                                        + ("sign in, or send one from your radio (st g ...)." if outside_can("sign_in")
                                           else "send one from your radio (st g ...), or use this page at home.")), \
                (403 if request.method == "POST" else 200)
        if request.method == "POST":
            values = dict(request.form.items())
            if g.where == "outside" and too_many_outside_today(g.db):
                flash("The bot has had enough reports from outside today. Sign in, or use your radio.", "bad")
                return render_template("statrep.html", s=None, qs=qs, values=values, errors={},
                                       anonymous=True, last=None, call=None), 429
            if too_many_anonymous(g.ip):
                flash("Too many reports from this device in the last hour. Try again later, or sign in.", "bad")
                return render_template("statrep.html", s=None, qs=qs, values=values, errors={},
                                       anonymous=True, last=None, call=None), 429
            rid, errors, known = statrep.save_anonymous(g.db, request.form.get("who", ""), request.form)
            if known:
                weblog(f"anonymous STATREP refused: '{request.form.get('who', '')[:40]}' is a known name")
                return render_template("statrep.html", s=None, qs=qs, values=values, errors={}, anonymous=True,
                                       known=known, last=None, call=None), 409
            if rid:
                _anon_sent.setdefault(g.ip, []).append(time.time())
                if g.where == "outside":
                    _anon_outside.append(time.time())
                weblog(f"anonymous STATREP #{rid} from {g.ip} ({g.where})")
                return render_template("message.html", title="Thanks",
                                       text=f"STATREP #{rid} saved, marked \"web, not verified\" until an owner "
                                            "checks who it's from. It shows on the status board now."), 200
            flash("Not saved yet: " + "; ".join(
                f"{'Your name' if f == 'who' else _label(qs, f)}: {e}" for f, e in errors.items()), "bad")
        return render_template("statrep.html", s=None, qs=qs, values=values, errors=errors, anonymous=True,
                               last=None, call=call_info(None)), (400 if errors else 200)

    @app.post("/statreps/delete")
    def delete_web():
        s = need_owner()
        f = request.form
        if not f.get("sure"):
            flash("Tick the box to confirm: deleting can't be undone.", "bad")
        else:
            flash(statrep.delete_web(g.db, f.get("web_uid", type=int), f.get("rid", type=int),
                                     f"{s['name']} (web)"), "good")
        return redirect(request.referrer if (request.referrer or "").startswith(request.host_url) else url_for("review"))

    @app.post("/statreps/link/<int:web_uid>")
    def link_web(web_uid: int):
        s = need_detail()
        to = request.form.get("to", type=int)
        flash(statrep.link(g.db, web_uid, to or 0, f"{s['name']} (web)"), "good")
        return redirect(url_for("review"))

    @app.post("/statrep/same")
    def statrep_same():
        s = need_sign_in()
        text = statrep.same(g.db, s["user_id"], "web")
        flash(text, "good" if text.startswith("Saved") else "bad")
        return redirect(url_for("statrep_history"))

    @app.get("/statrep/history")
    def statrep_history():
        s = need_sign_in()
        uid = s["user_id"]
        before = request.args.get("before", type=int)
        rows = statrep.history(g.db, uid, 21, before)
        more = len(rows) > 20
        rows = rows[:20]
        qs = statrep.web_questions(g.db)
        for r in rows:
            r["where"] = statrep.where(g.db, r["id"], exact=True).removeprefix("Where: ")
        return render_template("statrep_history.html", s=s, rows=rows, qs=qs, more=more,
                               next_before=rows[-1]["id"] if rows else None, call=call_info(uid))

    # ---------- W6: STATREPs for owners and the statrep tag ----------

    @app.get("/board")
    def board():
        return render_template("board.html", s=g.sess, b=statrep.board(g.db), detail=can_detail())

    @app.get("/statreps")
    def matrix():
        s = need_detail()
        a = request.args
        rows = statrep.matrix(g.db, a.get("area", ""), a.get("tag", ""), bool(a.get("bad")), bool(a.get("call")))
        qs = statrep.questions(g.db, False)
        if a.get("format") == "csv":
            buf = io.StringIO()
            w = csv.writer(buf)
            for r in statrep.csv_rows(g.db, rows):
                w.writerow([("'" + c) if isinstance(c, str) and c[:1] in "=+-@" else c for c in r])
            weblog(f"STATREP csv by {s['name']}: {len(rows)} rows")
            return Response(buf.getvalue(), mimetype="text/csv", headers={
                "Content-Disposition": f"attachment; filename=statreps-{datetime.now():%Y%m%d-%H%M}.csv"})
        for d in rows:
            d["where"] = statrep.where(g.db, d["id"], exact=True).removeprefix("Where: ")
        tags = [t for (t,) in g.db.state.execute("SELECT DISTINCT tag FROM user_tags ORDER BY tag")]
        flt = {k: a.get(k) for k in ("area", "tag", "bad", "call") if a.get(k)}
        return render_template("matrix.html", s=s, rows=rows, qs=qs, f=flt, areas=statrep.areas(g.db), tags=tags,
                               b=statrep.board(g.db), printing=bool(a.get("print")), now=int(time.time()))

    @app.get("/statreps/in")
    def reports_in():
        s = need_detail()
        return render_template("reports_in.html", s=s, r=statrep.reports_in(g.db), owner=s["role"] == "owner")

    @app.post("/statreps/call")
    def call_change():
        s = need_owner()
        action = request.form.get("action", "")
        words = {"open": [], "new": ["new"], "off": ["off"]}.get(action)
        if words is None:
            abort(400)
        if action == "open" and statrep.call_open(g.db):
            words = ["new"]
        text = statrep.call(g.db, words, f"{s['name']} (web)")
        weblog(f"STATREP call {action} by {s['name']}")
        flash(text, "good")
        return redirect(url_for("reports_in"))

    @app.post("/statreps/expect/<int:uid>")
    def expect(uid: int):
        s = need_detail()
        on = request.form.get("on") == "1"
        statrep.set_expected(g.db, uid, on)
        g.db.event("statrep", "sys", text=f"expected {'on' if on else 'off'} for #{uid}", transport="web",
                   info={"by": s["name"]})
        flash("Expected to report again." if on else "Marked not expected to report.", "good")
        back = request.form.get("back", "")
        return redirect(back if back.startswith("/") and not back.startswith("//") else url_for("reports_in"))

    @app.route("/statreps/enter/<int:uid>", methods=["GET", "POST"])
    def enter_for(uid: int):
        s = need_detail()
        who = webauth.person(g.db, uid)
        if who is None:
            abort(404)
        qs = statrep.web_questions(g.db)
        errors: dict = {}
        values: dict = {}
        if request.method == "POST":
            rid, errors = statrep.save_web(g.db, uid, request.form, via="owner", entered_by=s["name"])
            if rid:
                flash(f"Saved STATREP #{rid} for {who['name']}.", "good")
                return redirect(url_for("reports_in"))
            flash("Not saved yet: " + "; ".join(f"{_label(qs, f)}: {e}" for f, e in errors.items()), "bad")
            values = dict(request.form.items())
        last = statrep.history(g.db, uid, 1)
        return render_template("statrep.html", s=s, qs=qs, values=values, errors=errors, for_whom=who,
                               last=last[0] if last else None, call=None), (400 if errors else 200)

    @app.get("/statreps/review")
    def review():
        s = need_detail()
        a = request.args
        rows = statrep.review(g.db, a.get("person", type=int), a.get("colour", ""), a.get("field", ""),
                              a.get("days", 7, type=int))
        for r in rows:
            r["where"] = statrep.where(g.db, r["id"], exact=True).removeprefix("Where: ")
        qs = statrep.web_questions(g.db)
        people = g.db.state.execute("SELECT DISTINCT u.id, u.name FROM statreps r JOIN users u ON u.id = r.user_id"
                                    " ORDER BY u.name COLLATE NOCASE").fetchall()
        for r in rows:
            r["web"] = statrep.is_web(g.db, r["user_id"])
        targets = g.db.state.execute("SELECT id, name FROM users WHERE kind IN ('meshcore', 'lxmf')"
                                     " ORDER BY name COLLATE NOCASE").fetchall()
        return render_template("review.html", s=s, rows=rows, qs=qs, f=a, people=people,
                               unverified=statrep.unverified(g.db), targets=targets)

    # ---------- W6: people and fields (owners) ----------

    @app.get("/people")
    def people():
        s = need_owner()
        rows = webadmin.people(g.db, request.args.get("q", ""), request.args.get("role", ""))
        return render_template("people.html", s=s, rows=rows, f=request.args)

    @app.get("/people/<int:uid>")
    def person(uid: int):
        s = need_owner()
        p = webadmin.person_page(g.db, uid)
        if p is None:
            abort(404)
        hist = statrep.history(g.db, uid, 10)
        for r in hist:
            r["where"] = statrep.where(g.db, r["id"], exact=True).removeprefix("Where: ")
        key = p["key"] if p["kind"] == "meshcore" else places.LXMF + p["key"] if p["key"] else ""
        # spec 26.7 / 26.11: only if they share with the signed-in owner; measured from them
        shared = places.may_find(g.db, s["user_id"], webauth.role(g.db, s["user_id"]), uid)
        me = places.of_user(g.db, s["user_id"])
        stays = places.history(g.db, key, me=me) if key and shared else []
        if stays:
            weblog(f"{s['name']} looked at {p['name']}'s places ({len(stays)})")
        return render_template("person.html", s=s, p=p, hist=hist, qs=statrep.web_questions(g.db),
                               rooms=rooms.rooms_of(g.db, uid), channels=profiles.channels_of(g.db, uid),
                               stays=stays, keep_days=g.db.get_int("places", "keep_days", 90),
                               shared=shared, sharing=places.sharing(g.db, uid), me=me)

    @app.post("/people/<int:uid>/locate")
    def person_locate(uid: int):
        """Owner: ask this person's radio for its position (telemetry)."""
        s = need_owner()
        p = webauth.person(g.db, uid)
        if p is None or not p["pubkey"]:
            abort(404)
        rid, why = webtalk.request(g.db, s["user_id"], "locate", p["pubkey"], "")
        a = webtalk.wait(g.db, rid) if rid else None
        if a is None or a["state"] in ("queued", "running"):
            flash(why or "Queued: the bot will ask shortly.", "bad" if why else "good")
        else:
            flash(a["result"] or "", "good" if a["state"] == "done" else "bad")
        weblog(f"{s['name']} asked {p['name']}'s radio for its position")
        return redirect(url_for("person", uid=uid) + "#places")

    @app.post("/people/<int:uid>/role")
    def person_role(uid: int):
        s = need_owner()
        ok, text = webadmin.set_role(g.db, uid, request.form.get("action", ""), f"{s['name']} (web)",
                                     fed=Federation(g.db, weblog), engine=engine())
        flash(text, "good" if ok else "bad")
        return redirect(url_for("person", uid=uid))

    @app.post("/people/<int:uid>/tag")
    def person_tag(uid: int):
        s = need_owner()
        flash(webadmin.set_tag(g.db, uid, request.form.get("tag", ""), request.form.get("on") == "1",
                               f"{s['name']} (web)"), "good")
        return redirect(url_for("person", uid=uid))

    @app.post("/people/<int:uid>/web")
    def person_web(uid: int):
        s = need_owner()
        p = webauth.person(g.db, uid)
        if p is None:
            abort(404)
        action, by = request.form.get("action"), f"{s['name']} (web)"
        if action == "invite":
            if webauth.role(g.db, uid) == "blocked":
                flash(f"{p['name']} is blocked.", "bad")
            elif webauth.invite(g.db, uid, by) == "active":
                flash(f"{p['name']} already has a web account.", "bad")
            else:
                r = webauth.deliver_code(g.db, engine(), uid, "setup")
                flash(f"Invited {p['name']}. Setup code {r['code']} (24 h, works on every bot of the group): "
                      + (f"sent {r['how']}. {r['note']}" if r["ok"] else r["note"])
                      + " You can also give it to them yourself.", "good" if r["ok"] else "bad")
        elif action == "disable":
            if uid == s["user_id"]:
                flash("That's your own account.", "bad")
            else:
                webauth.disable(g.db, uid, by)
                flash(f"{p['name']}'s web account is off; every browser signed out.", "good")
        elif action == "reset":
            webauth.end_all(g.db, uid)
            r = webauth.deliver_code(g.db, engine(), uid, "reset")
            webauth._event(g.db, "web reset forced", uid, by=by)
            flash(f"{p['name']} is signed out everywhere. Reset code {r['code']} (1 h): "
                  + (f"sent {r['how']}. {r['note']}" if r["ok"] else r["note"])
                  + " You can also give it to them yourself.", "good" if r["ok"] else "bad")
        else:
            abort(400)
        return redirect(url_for("person", uid=uid))

    @app.route("/fields", methods=["GET", "POST"])
    def fields():
        s = need_owner()
        if request.method == "POST":
            f = request.form
            err = webadmin.save_field(g.db, f.get("which", ""), f.get("field", ""), f, f"{s['name']} (web)")
            flash(err or f"Saved {f.get('field')}.", "bad" if err else "good")
            return redirect(url_for("fields") + "#" + f.get("which", "") + "-" + f.get("field", ""))
        prof, sr = webadmin.field_lists(g.db)
        return render_template("fields.html", s=s, prof=prof, sr=sr)

    # ---------- W7: owners ----------

    @app.get("/owner")
    def owner():
        s = need_owner()
        q = webstats.queue(g.db)
        n_people = g.db.state.execute("SELECT count(*) FROM users WHERE kind IN ('meshcore', 'lxmf')").fetchone()[0]
        return render_template("owner.html", s=s, q=q, n_people=n_people)

    @app.get("/seen")
    def seen():
        s = need_owner()
        a = request.args
        data = webstats.seen(g.db, a.get("t", ""), a.get("role", ""), a.get("hours", 0, type=int), bool(a.get("never")),
                             viewer=s["user_id"])
        return render_template("seen.html", s=s, d=data, f=a)

    @app.get("/traffic")
    def traffic():
        s = need_owner()
        days = request.args.get("days", 30, type=int)
        t = webstats.traffic(g.db, days)
        charts = {}
        if not t["empty"]:
            charts = {"msgs": webstats.stacked(t["msgs"]), "relays": webstats.stacked(t["relays"]), "expired": webstats.stacked(t["expired"]),
                      "hours": webstats.bars(t["hours"], 600, 90)}
        return render_template("traffic.html", s=s, t=t, c=charts, days=days)

    @app.get("/channels")
    def channels():
        s = need_owner()
        return render_template("channels.html", s=s, d=webstats.channels_rooms(g.db))

    @app.post("/channels/record")
    def set_recorded():
        s = need_owner()
        f = request.form
        on = f.get("on") == "1"
        if on and not f.get("told"):
            flash("Tick the box first: the people there should know it's being recorded.", "bad")
        else:
            flash(webstats.set_recorded(g.db, f.get("what", ""), f.get("name", ""), on, f"{s['name']} (web)"), "good")
        return redirect(url_for("channels"))

    @app.post("/channels/web_post")
    def set_web_post():
        """Owners: may people post to this channel from the web (spec 22.13.3)?"""
        s = need_owner()
        name = request.form.get("name", "").strip()
        row = g.db.state.execute("SELECT name FROM channels WHERE name = ? COLLATE NOCASE", (name,)).fetchone()
        if not row:
            abort(404)
        name, on = row[0], request.form.get("on") == "1"
        g.db.set(f"channel:{name}", "web_post", "yes" if on else "no", f"{s['name']} (web)")
        weblog(f"{s['name']} turned web posts {'on' if on else 'off'} for channel {name}")
        flash(f"Web posts to {name}: {'on' if on else 'off'}.", "good")
        return redirect(url_for("channels"))

    # ---------- talk from the web (spec 22.13) ----------

    def need_talker() -> dict:
        s = need_sign_in()
        if s["role"] not in ("owner", "user"):
            abort(403)
        return s

    @app.get("/talk")
    def talk():
        s = need_talker()
        return render_template("talk.html", s=s, rooms=webtalk.my_rooms(g.db, s["user_id"], s["role"]),
                               chans=webtalk.channels_for(g.db, s["user_id"], s["role"]),
                               others=webtalk.other_rooms(g.db, s["user_id"]) if s["role"] != "owner" else [])

    @app.post("/talk/room/<name>/<op>")
    def talk_member(name: str, op: str):
        """Join or leave a room from the web: the listener runs it as `join` /
        `leave` over the mesh would (passwords, invite-only, bans, catch-up)."""
        s = need_talker()
        if op not in ("join", "leave"):
            abort(404)
        if rooms.row(g.db, name) is None and not any(
                x["name"].lower() == name.lower() for x in webtalk.my_rooms(g.db, s["user_id"], s["role"])):
            abort(404)
        if op == "leave" and not request.form.get("sure"):
            flash("Tick the box to leave.", "bad")
            return redirect(url_for("talk_room", name=name))
        rid, why = webtalk.request(g.db, s["user_id"], op, name, request.form.get("password", ""))
        a = webtalk.wait(g.db, rid) if rid else None
        if a is None:
            flash(why, "bad")
        elif a["state"] in ("queued", "running"):
            flash("Queued: the bot is busy and will do it shortly.", "good")
        else:
            flash(("✓ " if a["state"] == "done" else "") + (a["result"] or ""), "good" if a["state"] == "done" else "bad")
            if a["state"] == "done":
                weblog(f"{s['name']} {'joined' if op == 'join' else 'left'} room {name} from the web")
        return redirect(url_for("talk_room", name=name) if op == "join" or "@" in name else url_for("talk"))

    @app.route("/talk/channel/<path:name>", methods=["GET", "POST"])
    def talk_channel(name: str):
        """A channel: its newest lines as `last` gives them, and (if an owner
        allowed it) a box to post. Posts go on the air (spec 22.13.3)."""
        s = need_talker()
        c = next((x for x in webtalk.channels_for(g.db, s["user_id"], s["role"])
                  if x["name"].lower() == name.lower()), None)
        if c is None:
            abort(404)
        text = ""
        if request.method == "POST":
            if not c["web_post"]:
                abort(403)
            text = request.form.get("text", "")
            rid, why = webtalk.request(g.db, s["user_id"], "channel", c["name"], text)
            a = webtalk.wait(g.db, rid) if rid else None
            if a is None:
                flash(why, "bad")
            elif a["state"] == "done":
                weblog(f"{s['name']} posted to channel {c['name']} from the web")
                flash("✓ " + (a["result"] or "Sent."), "good")
                return redirect(url_for("talk_channel", name=c["name"]))
            elif a["state"] in ("queued", "running"):
                flash("Queued: the bot is busy and will send it shortly.", "good")
                return redirect(url_for("talk_channel", name=c["name"]))
            else:
                flash(a["result"] or "Not sent.", "bad")
        lines, why = webtalk.read_channel(g.db, s["user_id"], c["name"])
        weblog(f"{s['name']} read channel {c['name']} on the web ({len(lines or [])} lines)")
        room = 130 - len(f"{s['name']} (web): ".encode("utf-8"))
        return render_template("talk_channel.html", s=s, c=c, lines=lines or [], why=why, text=text, room=room,
                               order=talk_order(),
                               per_hour=g.db.get_int("web", "chan_posts_per_hour", 10),
                               gap=g.db.get_int("web", "chan_post_gap_s", 60))

    @app.route("/talk/room/<name>", methods=["GET", "POST"])
    def talk_room(name: str):
        s = need_talker()
        v = webtalk.room_view(g.db, name, s["user_id"], s["role"])
        if v is None:
            abort(404)
        text = ""
        if request.method == "POST":
            text = request.form.get("text", "")
            per_hour = g.db.get_int("web", "room_posts_per_hour", 60)
            if webtalk.posts_this_hour(g.db, s["user_id"], "room") >= per_hour:
                flash(f"That's {per_hour} room posts from the web this hour; try again later.", "bad")
            else:
                rid, why = webtalk.request(g.db, s["user_id"], "room", v["name"], text)
                a = webtalk.wait(g.db, rid) if rid else None
                if a is None:
                    flash(why, "bad")
                elif a["state"] == "done":
                    weblog(f"{s['name']} posted to room {v['name']} from the web")
                    flash("✓ " + (a["result"] or "Posted."), "good")
                    return redirect(url_for("talk_room", name=v["name"]))
                elif a["state"] in ("queued", "running"):
                    flash("Queued: the bot is busy and will post it shortly.", "good")
                    return redirect(url_for("talk_room", name=v["name"]))
                else:
                    flash(a["result"] or "Not posted.", "bad")
            v = webtalk.room_view(g.db, name, s["user_id"], s["role"])
        return render_template("talk_room.html", s=s, v=v, text=text, order=talk_order(),
                               max_parts=g.db.get_int(f"room:{v['name']}", "max_parts", 4))

    @app.get("/channels/<what>/<path:name>")
    def chat_history(what: str, name: str):
        """Recorded traffic of a logged channel or room (owners). Unlogged ones
        show nothing: their text is RAM-only / catch-up only, and private."""
        s = need_owner()
        if what not in ("channel", "room"):
            abort(404)
        a = request.args
        rec = webstats.is_recorded(g.db, what, name)
        rows = webstats.history(g.db, what, name, a.get("q", "").strip(), a.get("before", type=int),
                                a.get("days", 0, type=int))
        weblog(f"{s['name']} read the {what} {name} history ({len(rows)} rows)")
        return render_template("history.html", s=s, what=what, name=name, rows=rows, recorded=rec, f=a)

    @app.get("/system")
    def system():
        s = need_owner()
        return render_template("system.html", s=s, chk=webstats.system(), q=webstats.queue(g.db))

    @app.post("/system/group")
    def system_group():
        """Owner: this bot's federation group (same rules as the mesh `group` command)."""
        s = need_owner()
        fed = Federation(g.db, weblog)
        by = f"{s['name']} (web)"
        text = fed.leave_group(by) if request.form.get("action") == "leave" else \
            fed.set_group(request.form.get("group", ""), by)
        good = text.startswith(("Group ", "Left group"))
        weblog(f"{s['name']} group: {text}")
        flash(text, "good" if good else "bad")
        return redirect(url_for("system") + "#group")

    @app.route("/settings", methods=["GET", "POST"])
    def settings():
        s = need_owner()
        if request.method == "POST":
            f = request.form
            err = webstats.save_setting(g.db, f.get("topic", ""), f.get("field", ""), f.get("value", ""),
                                        f"{s['name']} (web)")
            flash(err or f"Saved [{f.get('topic')}] {f.get('field')}. The bot picks it up within a minute.",
                  "bad" if err else "good")
            return redirect(url_for("settings", q=request.args.get("q", "")) + "#t-" + f.get("topic", ""))
        q = request.args.get("q", "").strip().lower()
        groups = webstats.settings(g.db)
        if q:
            groups = [(t, [r for r in rows if q in f"{t} {r['field']} {r['note']}".lower()]) for t, rows in groups]
            groups = [(t, rows) for t, rows in groups if rows]
        return render_template("settings.html", s=s, groups=groups, q=q)

    @app.get("/audit")
    def audit():
        s = need_owner()
        rows = webstats.audit(g.db, request.args.get("kind", ""), request.args.get("before", type=int))
        return render_template("audit.html", s=s, rows=rows, kinds=webstats.AUDIT_KINDS, f=request.args)

    @app.post("/me/password")
    def me_password():
        s = need_sign_in()
        f = request.form
        err = webauth.change_pw(g.db, s["user_id"], f.get("old", ""), f.get("password", ""),
                                f.get("password2", ""))
        flash(err or "Password changed.", "bad" if err else "good")
        return redirect(url_for("me"))

    @app.post("/me/signout-all")
    def signout_all():
        s = need_sign_in()
        webauth.end_all(g.db, s["user_id"])
        webauth._event(g.db, "web signed out everywhere", s["user_id"])
        resp = redirect(url_for("home"))
        resp.delete_cookie(SESSION_COOKIE)
        resp.delete_cookie(TRUST_COOKIE)
        flash("Signed out on every browser; none is trusted any more.", "good")
        return resp

    @app.post("/logout")
    def logout():
        webauth.end_session(g.db, request.cookies.get(SESSION_COOKIE))
        resp = redirect(url_for("home"))
        resp.delete_cookie(SESSION_COOKIE)
        fsession.clear()
        return resp

    return app


# ------------------------------------------------------------ helpers

def lan_ok(ip: str | None) -> bool:
    """Home network only (spec 22.3): private, link-local or this machine."""
    if not g_lan_only():
        return True
    try:
        a = ipaddress.ip_address((ip or "").split("%")[0])
    except ValueError:
        return False
    if getattr(a, "ipv4_mapped", None):
        a = a.ipv4_mapped
    return a.is_private or a.is_loopback or a.is_link_local


# Who may open what from outside (spec 22.12.4). Every endpoint is listed
# (a test checks); an unknown one counts as "owner".
AUDIENCE = {
    "public": {"static", "home", "bot", "board", "statrep_form", "news_list", "news_post", "info_page"},
    "members": {"login", "login_code", "setup", "reset", "me", "profile", "statrep_same", "statrep_history",
                "me_password", "signout_all", "logout", "talk", "talk_room", "talk_channel", "talk_member"},
    "detail": {"matrix", "reports_in", "expect", "enter_for", "review", "link_web"},
    "owner": {"call_change", "delete_web", "people", "person", "person_role", "person_tag", "person_web", "person_locate",
              "fields", "owner", "seen", "traffic", "channels", "set_recorded", "set_web_post", "chat_history", "system",
              "system_group", "settings", "audit", "owner_news"},
}


def audience(endpoint: str | None) -> str:
    return next((a for a, eps in AUDIENCE.items() if endpoint in eps), "owner")


def outside_can(what: str) -> bool:
    """For links and forms: may this visitor sign in / send a signed-out
    STATREP from where they are? Always yes at home."""
    if getattr(g, "where", "home") != "outside":
        return True
    if what == "sign_in":
        return g.admin or g.db.get("web", "outside", "off").strip().lower() == "members"
    if what == "anonymous":
        return g.db.get_bool("web", "outside_anonymous", False)
    return False


def detail_outside(endpoint: str | None) -> bool:
    """May this full-STATREP page open on the public address ([web]
    outside_detail, on by default, with outside = members)?"""
    return (audience(endpoint) == "detail" and g.db.get("web", "outside", "off").strip().lower() == "members"
            and g.db.get_bool("web", "outside_detail", True))


def admin_link(endpoint: str) -> str | None:
    """A link to a detail/owner page: as usual at home or on the owners'
    address; from the public address, the same page on the owners'
    address (behind Cloudflare Access), or None if there isn't one."""
    if getattr(g, "where", "home") != "outside" or g.admin or detail_outside(endpoint):
        return url_for(endpoint)
    host = g.db.get("web", "admin_host", "").strip()
    return f"https://{host}{url_for(endpoint)}" if host else None


def where_from(remote: str | None, cf_ip: str | None, tunnel: bool) -> tuple[str, str]:
    """("home" | "outside", the visitor's address). Only cloudflared on this
    Pi connects from loopback, so CF-Connecting-IP is believed only then;
    from the LAN it's ignored. With the tunnel on, loopback is always
    outside (fails closed if the header is missing)."""
    ip = remote or ""
    try:
        loop = ipaddress.ip_address(ip.split("%")[0]).is_loopback
    except ValueError:
        loop = False
    if not (tunnel and loop):
        return "home", ip
    try:
        return "outside", str(ipaddress.ip_address((cf_ip or "").strip()))
    except ValueError:
        return "outside", ip


def outside_refusal(endpoint: str | None, mode: str, admin: bool, detail: bool = False) -> str | None:
    """Why this page can't be opened from outside, or None if it can.
    detail ([web] outside_detail, with outside = members): the full-STATREP
    pages open on the public address too; the page itself still lets in
    only signed-in owners and the statrep tag (need_detail)."""
    if mode not in ("public", "members"):
        return "This bot's pages open only on its home network."
    if endpoint is None:          # unknown address: let it 404
        return None
    a = audience(endpoint)
    if admin or a == "public" or (a in ("members", "detail") and mode == "members" and (a == "members" or detail)):
        return None
    if a == "members":
        return "Signing in opens only at home for now."
    return "That page opens only at home or on the owners' address."


_fails_ip: dict[str, list[float]] = {}     # wrong passwords from outside, by visitor address
_fails_user: dict[str, list[float]] = {}   # ... and by username (doesn't lock the account at home)
OUTSIDE_USER_FAILS, OUTSIDE_USER_S = 5, 15 * 60
_anon_outside: list[float] = []            # signed-out STATREPs from outside (today's cap)


def _recent(d: dict, key: str, window: float) -> list[float]:
    now = time.time()
    d[key] = [t for t in d.get(key, []) if now - t < window]
    if not d[key]:
        d.pop(key)
        return []
    return d[key]


def outside_fails_blocked(ip: str, username: str) -> bool:
    per_ip = g.db.get_int("web", "outside_fails_per_hour", 10)
    return (len(_recent(_fails_ip, ip, 3600)) >= per_ip
            or (bool(username) and len(_recent(_fails_user, username, OUTSIDE_USER_S)) >= OUTSIDE_USER_FAILS))


def outside_fail(ip: str, username: str) -> None:
    _fails_ip.setdefault(ip, []).append(time.time())
    if username:
        _fails_user.setdefault(username, []).append(time.time())


def too_many_outside_today(db) -> bool:
    start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    _anon_outside[:] = [t for t in _anon_outside if t >= start]
    return len(_anon_outside) >= db.get_int("web", "outside_anonymous_per_day", 30)


def trust_days() -> int:
    if g.where == "outside":
        return min(g.db.get_int("web", "outside_trust_days", 7), g.db.get_int("web", "trust_days", 30))
    return g.db.get_int("web", "trust_days", 30)


_lan = {"at": 0.0, "on": True}


def g_lan_only() -> bool:
    """[web] lan_only, read at most once a minute."""
    if time.monotonic() - _lan["at"] > 60:
        d = RoboDB(log=weblog)
        try:
            d.state = d._connect("robocore.db")
            _lan["on"] = d.get_bool("web", "lan_only", True)
        except Exception:
            _lan["on"] = True
        finally:
            if d.state is not None:
                d.state.close()
        _lan["at"] = time.monotonic()
    return _lan["on"]


def csrf_token() -> str:
    s = getattr(g, "sess", None)
    if s:
        return s["csrf"]
    if "csrf" not in fsession:
        fsession["csrf"] = secrets.token_urlsafe(24)
    return fsession["csrf"]


def ago(ts) -> str:
    if not ts:
        return "never"
    d = int(time.time()) - int(ts)
    for unit, n in (("d", 86400), ("h", 3600), ("min", 60)):
        if d >= n:
            return f"{d // n} {unit} ago"
    return "just now"


def when(ts) -> str:
    """'Thu Dec 10 13:42' in the Pi's time."""
    if not ts:
        return ""
    d = datetime.fromtimestamp(int(ts))
    return f"{d:%a %b} {d.day} {d:%H:%M}"


def need_sign_in() -> dict:
    if not g.sess:
        abort(redirect(url_for("login")))
    return g.sess


def pending_uid() -> int | None:
    uid, at = fsession.get("pending"), fsession.get("pending_at", 0)
    if uid is None or time.time() - at > PENDING_S:
        return None
    return int(uid)


def can_detail() -> bool:
    """Owners and the statrep tag see full STATREPs (spec 22.5b)."""
    return bool(g.sess) and statrep.may_see_details(g.db, g.sess["user_id"], g.sess["role"])


def talk_order() -> str:
    """Talk pages: 'new' (newest first, the default) or 'old' (?order=old)."""
    return "old" if request.args.get("order") == "old" else "new"


def _news_owner_ctx(s: dict, form=None, pform=None) -> dict:
    """What the owners' News page shows: every post, the pages, the intro,
    the form (to edit a post: ?edit=<gid>; a page: ?page=<slug>)."""
    a = request.args
    edit = news.get(g.db, a.get("edit", "")) if a.get("edit") else None
    if form is None and edit and edit["kind"] == "post":
        form = {"gid": edit["gid"], "title": edit["title"], "body": edit["body"], "pinned": edit["pinned"],
                "members_only": edit["members_only"],
                "expires": datetime.fromtimestamp(edit["expires_at"]).strftime("%Y-%m-%dT%H:%M") if edit["expires_at"] else ""}
    pg = news.page(g.db, a.get("page", "")) if a.get("page") else None
    if pform is None and pg:
        pform = {"slug": pg["slug"], "title": pg["title"], "body": pg["body"], "members_only": pg["members_only"],
                 "sort": pg["sort"]}
    rooms_ = [r["name"] for r in webtalk.my_rooms(g.db, s["user_id"], s["role"])
              if r.get("here", True) and not r.get("read_only")]
    return {"all": news.all_posts(g.db), "pages": news.pages(g.db, True), "intro": news.intro(g.db),
            "form": form or {}, "pform": pform or {}, "rooms": rooms_, "now": int(time.time())}


def need_detail() -> dict:
    s = need_sign_in()
    if not can_detail():
        abort(403)
    return s


def need_owner() -> dict:
    s = need_sign_in()
    if s["role"] != "owner":
        abort(403)
    return s


def engine() -> DeliveryEngine:
    """Queue DMs for the listener to send (it owns the radio)."""
    return DeliveryEngine(g.db, weblog, lambda *a, **k: None)


def _label(qs: list[dict], field: str) -> str:
    return next((q["label"] for q in qs if q["field"] == field), field)


_anon_sent: dict[str, list[float]] = {}   # STATREPs without signing in, by IP (one worker)
ANON_PER_HOUR = 6


def too_many_anonymous(ip: str) -> bool:
    now = time.time()
    for k in list(_anon_sent):
        _anon_sent[k] = [t for t in _anon_sent[k] if now - t < 3600]
        if not _anon_sent[k]:
            del _anon_sent[k]
    return len(_anon_sent.get(ip, [])) >= ANON_PER_HOUR


def call_info(uid: int | None) -> dict | None:
    """An open STATREP call: when it opened and whether this person has reported since."""
    at = statrep.call_open(g.db)
    if not at:
        return None
    if uid is None:
        return {"at": at, "done": False}
    done = g.db.state.execute("SELECT 1 FROM statreps WHERE user_id = ? AND created_at >= ?", (uid, at)).fetchone()
    return {"at": at, "done": bool(done)}


def send_login_code(uid: int):
    recent = g.db.state.execute("SELECT count(*), max(created_at) FROM web_codes WHERE user_id = ?"
                                " AND purpose = 'login' AND created_at > ?",
                                (uid, int(time.time()) - 3600)).fetchone()
    if recent[0] and time.time() - recent[1] < 60:
        flash("A code went out less than a minute ago; give it a moment.", "bad")
    elif recent[0] >= 6:
        flash("Too many codes this hour. Ask an owner for a one-off code (webcode).", "bad")
    else:
        ok, note = webauth.send_code(g.db, engine(), uid, "login")
        flash(("A code is on its way to your radio or Sideband. " + note).strip() if ok else note,
              "good" if ok and not note else "bad")
    return redirect(url_for("login_code"))


def signed_in(uid: int, trust: bool):
    token, _ = webauth.start_session(g.db, uid, g.ip + (" (outside)" if g.where == "outside" else ""),
                                     request.user_agent.string)
    resp = redirect(url_for("me"))
    resp.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="Strict", secure=g.secure,
                    max_age=30 * 86400)
    if trust:
        t = webauth.trust(g.db, uid, request.user_agent.string,
                          days=g.db.get_int("web", "outside_trust_days", 7) if g.where == "outside" else None)
        if t:
            resp.set_cookie(TRUST_COOKIE, t[0], httponly=True, samesite="Strict", secure=g.secure, max_age=t[1])
    fsession.pop("csrf", None)
    return resp


app = create_app()
