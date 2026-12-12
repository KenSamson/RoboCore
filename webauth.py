"""Web accounts (spec 22.8, build step W3): invites, one-time codes by mesh
DM, passwords, signed-in browsers and trusted browsers.

Used by the listener (webinvite, web, webcode over the mesh) and by the
web app (web/app.py). Plain Python, no Flask, so it's tested like the rest.

Nothing secret is ever stored or logged in clear:
- passwords: scrypt (N=2^14, r=8, p=1, 16-byte salt), stored with their
  settings so they can be raised later;
- codes: an HMAC with the server secret (secrets/web_secret), so a copy of
  the database alone can't be used to try all million codes;
- cookies (signed-in and trusted browsers): a SHA-256 of a random token;
- the DM that carries a code says "code 123456": robodb.mask_codes() hides
  it in every log, and tidy() blanks the copy in the queue after a day.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import socket
import time
from pathlib import Path

from robodb import mask_codes

CODE_TTL = {"setup": 24 * 3600, "login": 10 * 60, "reset": 3600}
MAX_TRIES = 5                 # wrong codes before a code is void
LOCK_FAILS, LOCK_S = 5, 15 * 60
MIN_PW, MAX_PW = 10, 200
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 14, 8, 1
USERNAME = re.compile(r"^[A-Za-z0-9_.-]{3,30}$")
SCRUBBED = "(web code, removed)"
_DUMMY = None                 # a hash to check unknown usernames against (same time either way)


def _now() -> int:
    return int(time.time())


# ---------------------------------------------------------------- secrets

def secrets_dir(db) -> Path:
    env = os.environ.get("ROBOCORE_SECRETS")
    return Path(env) if env else Path(db.data).parent / "secrets"


def server_secret(db) -> bytes:
    """32 random bytes in secrets/web_secret, made on first use (mode 600)."""
    path = secrets_dir(db) / "web_secret"
    if not path.exists():
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        old = os.umask(0o077)
        try:
            with open(path, "xb") as f:
                f.write(secrets.token_bytes(32))
        except FileExistsError:
            pass
        finally:
            os.umask(old)
    return path.read_bytes()


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _code_hash(db, uid: int, purpose: str, code: str) -> str:
    return hmac.new(server_secret(db), f"{uid}:{purpose}:{code}".encode(), hashlib.sha256).hexdigest()


# ---------------------------------------------------------------- passwords

def hash_pw(pw: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode("utf-8"), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P,
                       maxmem=64 * 1024 * 1024, dklen=32)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${h.hex()}"


def check_pw(pw: str, stored: str | None) -> bool:
    try:
        kind, n, r, p, salt, want = (stored or "").split("$")
        if kind != "scrypt":
            return False
        h = hashlib.scrypt(pw.encode("utf-8"), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p),
                           maxmem=64 * 1024 * 1024, dklen=len(want) // 2)
        return hmac.compare_digest(h.hex(), want)
    except (ValueError, TypeError):
        return False


def pw_problem(pw: str, pw2: str | None = None) -> str | None:
    if pw2 is not None and pw != pw2:
        return "The two passwords aren't the same."
    if len(pw) < MIN_PW:
        return f"The password needs at least {MIN_PW} characters (a few words is fine)."
    if len(pw) > MAX_PW:
        return f"The password can be at most {MAX_PW} characters."
    return None


# ---------------------------------------------------------------- people

def person(db, uid: int) -> dict | None:
    cur = db.state.execute(
        "SELECT id, kind, name, role, pubkey, lxmf_hash, addr, parked, last_heard FROM users WHERE id = ?",
        (uid,))
    r = cur.fetchone()
    return dict(zip([c[0] for c in cur.description], r)) if r else None


def lxmf_owner_set(db) -> set[str]:
    out = set(db.get_list("lxmf", "owners", []))
    out.add(db.get("lxmf", "owner_address") or "")
    return {a.strip().lower().removeprefix("lxmf:").strip("<>") for a in out if a and a.strip()}


def role(db, uid: int) -> str:
    """owner | user | guest | blocked, the way the listener decides it."""
    p = person(db, uid)
    if p is None:
        return "guest"
    owners = {k.lower() for k in db.get_list("bot", "allowed_senders", [])}
    if p["pubkey"] and ("*" in owners or any(p["pubkey"].lower().startswith(k) for k in owners if k)):
        return "owner"
    if p["lxmf_hash"] and p["lxmf_hash"].lower() in lxmf_owner_set(db):
        return "owner"
    if p["role"] == "blocked":
        return "blocked"
    return "user" if p["role"] in ("user", "admin", "owner") else "guest"


def reachable(db, uid: int) -> bool:
    """Will a DM get there soon? Not if they're parked, or (MeshCore) the
    radio hasn't heard them lately (the bot won't spend airtime: near_h)."""
    p = person(db, uid)
    if p is None or not p["addr"] or p["parked"]:
        return False
    if p["kind"] == "lxmf":
        return True
    near = db.get_int("federation", "near_h", 24) * 3600
    return bool(p["last_heard"]) and _now() - int(p["last_heard"]) <= near


def _event(db, text: str, uid: int | None = None, **info) -> None:
    name = None
    if uid is not None:
        p = person(db, uid)
        name = p["name"] if p else None
    db.event("web", "sys", text=text, peer_name=name, transport="web",
             info=dict(info, uid=uid) if uid is not None else (info or None))


# ---------------------------------------------------------------- accounts

def account(db, uid: int) -> dict | None:
    cur = db.state.execute("SELECT * FROM web_accounts WHERE user_id = ?", (uid,))
    r = cur.fetchone()
    return dict(zip([c[0] for c in cur.description], r)) if r else None


def by_username(db, username: str) -> dict | None:
    cur = db.state.execute("SELECT * FROM web_accounts WHERE username = ? COLLATE NOCASE",
                           ((username or "").strip(),))
    r = cur.fetchone()
    return dict(zip([c[0] for c in cur.description], r)) if r else None


def invite(db, uid: int, by: str) -> str:
    """Make (or re-open) someone's web account. 'new' | 'again' | 'active'."""
    a = account(db, uid)
    if a is None:
        db.state.execute("INSERT INTO web_accounts (user_id, invited_by) VALUES (?, ?)", (uid, by))
        _event(db, "web invite", uid, by=by)
        return "new"
    if a["state"] == "disabled":
        db.state.execute("UPDATE web_accounts SET state = ?, fails = 0, locked_until = NULL"
                         " WHERE user_id = ?", ("active" if a["username"] else "invited", uid))
        _event(db, "web account re-opened", uid, by=by)
    return "active" if a["username"] else "again"


def disable(db, uid: int, by: str) -> bool:
    n = db.state.execute("UPDATE web_accounts SET state = 'disabled' WHERE user_id = ?", (uid,)).rowcount
    end_all(db, uid)
    if n:
        _event(db, "web account disabled", uid, by=by)
    return bool(n)


# ---------------------------------------------------------------- codes

def new_code(db, uid: int, purpose: str) -> str:
    """A fresh 6-digit code; older unused ones for the same purpose stop working."""
    now = _now()
    code = f"{secrets.randbelow(10 ** 6):06d}"
    db.state.execute("UPDATE web_codes SET expires_at = ? WHERE user_id = ? AND purpose = ?"
                     " AND used_at IS NULL AND expires_at > ?", (now, uid, purpose, now))
    db.state.execute("INSERT INTO web_codes (user_id, purpose, code_hash, created_at, expires_at)"
                     " VALUES (?, ?, ?, ?, ?)",
                     (uid, purpose, _code_hash(db, uid, purpose, code), now, now + CODE_TTL[purpose]))
    return code


def check_code(db, uid: int, purpose: str, code: str) -> bool:
    """True once for the right, unexpired code. Five wrong tries void it."""
    code = re.sub(r"\D", "", code or "")
    now = _now()
    row = db.state.execute("SELECT id, code_hash, tries FROM web_codes WHERE user_id = ? AND purpose = ?"
                           " AND used_at IS NULL AND expires_at > ? ORDER BY id DESC LIMIT 1",
                           (uid, purpose, now)).fetchone()
    if row is None:
        return False
    cid, want, tries = row
    if len(code) == 6 and hmac.compare_digest(_code_hash(db, uid, purpose, code), want):
        db.state.execute("UPDATE web_codes SET used_at = ? WHERE id = ?", (now, cid))
        scrub(db, uid)
        if purpose in SHARED:
            try:
                fed = _fed(db)
                p = person(db, uid)
                for peer in fed.peers():
                    if p and p["addr"] and fed.same_group(peer):
                        fed.send(peer["id"], "WCODE_USED", addr=p["addr"], purpose=purpose, at=now)
            except Exception as exc:
                _event(db, f"{purpose} code use not shared: {exc}", uid)
        return True
    tries += 1
    db.state.execute("UPDATE web_codes SET tries = ?, expires_at = CASE WHEN ? >= ? THEN ? ELSE expires_at END"
                     " WHERE id = ?", (tries, tries, MAX_TRIES, now, cid))
    _event(db, f"wrong {purpose} code", uid, tries=tries)
    return False


def code_text(db, purpose: str, code: str, name: str = "") -> str:
    url = base_url(db)
    return {
        "setup": f"Web account: code {code} (24 h). Open {url}/setup",
        "login": f"Web sign-in code {code} (10 min). Didn't sign in? Ignore this.",
        "reset": f"Web password reset: code {code} (1 h). Open {url}/reset",
        "oneoff": f"Sign-in code {code} for {name} (10 min). Give it to them by voice.",
    }[purpose]


def base_url(db) -> str:
    url = (db.get("web", "url") or "").strip().rstrip("/")
    if url:
        return url
    return f"http://{socket.gethostname()}.local:{db.get_int('web', 'port', 8080)}"


SHARED = ("setup", "reset")   # codes that work on every bot of the federation group


def _fed(db):
    """A Federation on this DB, for queueing messages to the peer bots (the
    listener sends them). The web process makes one per call."""
    from federation import Federation
    return Federation(db, lambda *a, **k: None)


def has_radio(db) -> bool:
    """This bot has had a MeshCore radio (Two and Zero: not yet)."""
    try:
        return bool(db.state.execute("SELECT count(*) FROM radios").fetchone()[0])
    except Exception:
        return False


def code_route(db, fed, addr: str) -> tuple[dict | None, str]:
    """(peer bot that should send it, or None = this bot; how, in words).
    LXMF people: from here over Reticulum. MeshCore people: this radio, or
    the bot that heard them last; a bot without a radio always hands over.
    ('', 'none') as how when nobody can reach them."""
    if addr.startswith("lxmf:"):
        return None, "over Sideband (LXMF)"
    peer = fed.route(addr)
    if peer is None and not has_radio(db):
        uid = db.state.execute("SELECT id FROM users WHERE addr = ?", (addr,)).fetchone()
        for tag, how, _at in (fed.heard_by(uid[0]) if uid else []):
            if how in ("meshcore", "rns-radio"):
                peer = fed.peer(tag)
                break
        if peer is None:
            return None, "none"
    return peer, (f"by radio through {peer['tag']}" if peer else "by radio")


def notify(db, fed, engine, key: str, name: str, text: str, max_len: int = 150) -> str:
    """A bot's note (group news, clock, ...) to one owner, the way that
    reaches them: this radio, or the bot that heard them (marked "[Two] ..."
    so they know which bot it's about), or nowhere ("none") rather than
    queued here for a radio this bot doesn't have. Returns how, in words."""
    peer, how = code_route(db, fed, key)
    if peer is not None:
        me = fed.tag()
        fed.send_dm(peer, key, name, [f"[{me}] " + text[:max_len - len(me) - 3]], "report")
    elif how != "none":
        engine.enqueue(key, name, text[:max_len], "report")
    return how


def share_code(db, fed, uid: int, purpose: str, code: str) -> int:
    """Send a setup or reset code to the other bots of the group, so it works
    on any bot's pages. Over the bots' encrypted link; each stores only its
    own hash, and the copies in the queues are blanked (tidy)."""
    if purpose not in SHARED:
        return 0
    p = person(db, uid)
    if p is None or not p["addr"]:
        return 0
    exp = db.state.execute("SELECT MAX(expires_at) FROM web_codes WHERE user_id = ? AND purpose = ?",
                           (uid, purpose)).fetchone()[0] or (_now() + CODE_TTL[purpose])
    n = 0
    for peer in fed.peers():
        if fed.same_group(peer):
            fed.send(peer["id"], "WCODE", addr=p["addr"], name=p["name"], purpose=purpose, code=code,
                     expires_at=int(exp))
            n += 1
    return n


def take_shared_code(db, uid: int, purpose: str, code: str, expires_at: int) -> bool:
    """A setup/reset code made on another bot of the group: it works here too."""
    now = _now()
    if purpose not in SHARED or not re.fullmatch(r"\d{6}", code or "") or int(expires_at) <= now:
        return False
    expires_at = min(int(expires_at), now + CODE_TTL[purpose])
    db.state.execute("UPDATE web_codes SET expires_at = ? WHERE user_id = ? AND purpose = ?"
                     " AND used_at IS NULL AND expires_at > ?", (now, uid, purpose, now))
    db.state.execute("INSERT INTO web_codes (user_id, purpose, code_hash, created_at, expires_at)"
                     " VALUES (?, ?, ?, ?, ?)", (uid, purpose, _code_hash(db, uid, purpose, code), now, expires_at))
    _event(db, f"{purpose} code from another bot", uid)
    return True


def code_used_elsewhere(db, uid: int, purpose: str, at: int) -> int:
    """Another bot of the group took this person's code: it stops working here."""
    n = db.state.execute("UPDATE web_codes SET expires_at = ? WHERE user_id = ? AND purpose = ?"
                         " AND used_at IS NULL AND created_at <= ? AND expires_at > ?",
                         (_now(), uid, purpose, int(at) + 60, _now())).rowcount
    scrub(db, uid)
    return n


def deliver_code(db, engine, uid: int, purpose: str, fed=None) -> dict:
    """Make a code, give it to the group's bots (setup/reset), and send it to
    the person by the way that reaches them. Returns {ok, note, code, how};
    code is for an owner who invited them (to pass on by hand if need be)."""
    p = person(db, uid)
    if p is None:
        return {"ok": False, "note": "Nobody by that name.", "code": None, "how": ""}
    fed = fed or _fed(db)
    code = new_code(db, uid, purpose)
    try:
        share_code(db, fed, uid, purpose, code)
    except Exception as exc:  # the other bots just won't know it
        _event(db, f"{purpose} code not shared: {exc}", uid)
    if not p["addr"]:
        return {"ok": False, "code": code, "how": "",
                "note": "The bot has no way to DM them (no full key yet: they should DM the bot or advert)."}
    peer, how = code_route(db, fed, p["addr"])
    if how == "none":
        return {"ok": False, "code": code, "how": "",
                "note": "This bot has no radio and no other bot has heard theirs: give them the code yourself."}
    text = code_text(db, purpose, code)
    exp = _now() + CODE_TTL[purpose]
    if peer is not None:
        fed.send_dm(peer, p["addr"], p["name"], [text], "webcode", expires_at=exp)
        _event(db, f"{purpose} code sent via {peer['tag']}", uid)
        return {"ok": True, "note": "", "code": code, "how": how}
    if not engine.enqueue(p["addr"], p["name"], text, "webcode"):
        return {"ok": False, "code": code, "how": "", "note": "Couldn't queue the DM (database problem, see the logs)."}
    # a code DM that can't go out in time isn't sent late
    db.state.execute("UPDATE messages SET expires_at = ? WHERE log_kind = 'webcode' AND text = ?", (exp, text))
    _event(db, f"{purpose} code sent", uid)
    note = "" if reachable(db, uid) else ("It may not arrive soon: the bot hasn't heard their radio lately "
                                          "(or they're away); it goes when they're heard.")
    return {"ok": True, "note": note, "code": code, "how": how}


def send_code(db, engine, uid: int, purpose: str, fed=None) -> tuple[bool, str]:
    """Make a code and send it to the person (their radio, Sideband, or the
    bot that heard them last). (queued, a note for whoever asked)."""
    r = deliver_code(db, engine, uid, purpose, fed)
    return r["ok"], r["note"]


def scrub(db, uid: int | None = None, older_than_s: int | None = None) -> int:
    """Blank queued copies of code DMs: one person's (after a code is used)
    or everyone's older than older_than_s (tidy). Returns rows changed."""
    q = ("SELECT m.id, m.text, d.lxmf_row FROM messages m JOIN deliveries d ON d.message_id = m.id"
         " WHERE m.text GLOB '*[Cc]ode [0-9][0-9][0-9][0-9][0-9][0-9]*'")
    args: list = []
    if uid is not None:
        q += " AND d.recipient_id = ?"
        args.append(uid)
    if older_than_s is not None:
        q += " AND m.created_at < ?"
        args.append(_now() - older_than_s)
    n = 0
    for mid, text, lrow in db.state.execute(q, args).fetchall():
        if mask_codes(text) == text:
            continue
        db.state.execute("UPDATE messages SET text = ? WHERE id = ?", (SCRUBBED, mid))
        if lrow:
            db.state.execute("UPDATE lxmf_queue SET text = ? WHERE id = ? AND dir = 'out'", (SCRUBBED, lrow))
        n += 1
    return n


# ---------------------------------------------------------------- set up, sign in, reset

def setup(db, name: str, code: str, username: str, pw: str, pw2: str) -> tuple[int | None, str]:
    """The setup page: mesh name + setup code, then a username and password."""
    import profiles  # the same name lookup as the mesh commands
    username = (username or "").strip()
    if not USERNAME.match(username):
        return None, "Username: 3 to 30 letters, digits, dots, dashes or underscores."
    problem = pw_problem(pw, pw2)
    if problem:
        return None, problem
    uid, found, invited = None, [], False
    for cand, cname, _ in profiles.find_users(db, (name or "").strip())[:6]:
        found.append(cname)
        a = account(db, cand)
        invited = invited or bool(a and a["state"] == "invited")
        if a and a["state"] == "invited" and check_code(db, cand, "setup", code):
            uid = cand
            break
    if uid is None:
        _event(db, "web setup failed", None, name=(name or "")[:40],
               why="code" if invited else "no invite" if found else "unknown name")
        if not found:
            return None, ("The bot doesn't know that mesh name. Type it as your radio or Sideband shows it "
                          "(the start of it is enough).")
        if not invited:
            return None, (f"There's no invitation for {found[0]} yet. An owner sends webinvite {found[0]} "
                          "over the mesh; the setup code then comes to you by DM.")
        return None, "That code isn't right, or it has run out. DM the bot web for a new one."
    other = by_username(db, username)
    if other and other["user_id"] != uid:
        new_code(db, uid, "setup")  # used up; they ask for another with `web`
        return None, "That username is taken. DM the bot web for a new code and pick another."
    db.state.execute("UPDATE web_accounts SET username = ?, pw_hash = ?, pw_set_at = ?, state = 'active',"
                     " fails = 0, locked_until = NULL WHERE user_id = ?", (username, hash_pw(pw), _now(), uid))
    _event(db, "web account set up", uid, username=username)
    return uid, ""


def login(db, username: str, pw: str, ip: str = "", count: bool = True,
          where: str = "home") -> tuple[int | None, str]:
    """Check a username and password. (user id, '') or (None, why).
    count=False (from outside, spec 22.12.4): a wrong password doesn't add
    to the account's lock, so strangers can't lock an owner out at home;
    the web app limits outside tries itself."""
    global _DUMMY
    a = by_username(db, username)
    if a is None or a["state"] != "active":
        if _DUMMY is None:
            _DUMMY = hash_pw(secrets.token_hex(8))
        check_pw(pw, _DUMMY)  # same time as a real check
        _event(db, "web sign-in failed", None, username=(username or "")[:30], ip=ip,
               why="disabled" if a else "unknown", where=where)
        return None, "Username or password not right."
    uid, now = a["user_id"], _now()
    if a["locked_until"] and a["locked_until"] > now:
        _event(db, "web sign-in while locked", uid, ip=ip, where=where)
        return None, f"Too many wrong passwords: try again in {(a['locked_until'] - now) // 60 + 1} min."
    if role(db, uid) == "blocked":
        return None, "This account can't sign in."
    if not check_pw(pw, a["pw_hash"]):
        if not count:
            _event(db, "web sign-in failed", uid, ip=ip, where=where)
            return None, "Username or password not right."
        fails = a["fails"] + 1
        locked = now + LOCK_S if fails >= LOCK_FAILS else None
        db.state.execute("UPDATE web_accounts SET fails = ?, locked_until = ? WHERE user_id = ?",
                         (0 if locked else fails, locked, uid))
        _event(db, "web sign-in failed", uid, ip=ip, fails=fails, locked=bool(locked))
        return None, ("Too many wrong passwords: locked for 15 min." if locked
                      else "Username or password not right.")
    db.state.execute("UPDATE web_accounts SET fails = 0, locked_until = NULL WHERE user_id = ?", (uid,))
    return uid, ""


def reset(db, username: str, code: str, pw: str, pw2: str) -> tuple[int | None, str]:
    problem = pw_problem(pw, pw2)
    if problem:
        return None, problem
    a = by_username(db, username)
    if a is None or a["state"] != "active" or not check_code(db, a["user_id"], "reset", code):
        _event(db, "web reset failed", a["user_id"] if a else None)
        return None, "Username or code not right (or the code has run out: DM the bot: web reset)."
    uid = a["user_id"]
    db.state.execute("UPDATE web_accounts SET pw_hash = ?, pw_set_at = ?, fails = 0, locked_until = NULL"
                     " WHERE user_id = ?", (hash_pw(pw), _now(), uid))
    end_all(db, uid)
    _event(db, "web password reset", uid)
    return uid, ""


def change_pw(db, uid: int, old: str, pw: str, pw2: str) -> str | None:
    a = account(db, uid)
    if a is None or not check_pw(old, a["pw_hash"]):
        return "The current password isn't right."
    problem = pw_problem(pw, pw2)
    if problem:
        return problem
    db.state.execute("UPDATE web_accounts SET pw_hash = ?, pw_set_at = ? WHERE user_id = ?",
                     (hash_pw(pw), _now(), uid))
    _event(db, "web password changed", uid)
    return None


# ---------------------------------------------------------------- browsers

def needs_code(db, uid: int, trust_token: str | None) -> bool:
    """False if this browser is trusted for this person (and the owner rule allows it)."""
    if not trust_token:
        return True
    if role(db, uid) == "owner" and db.get_bool("web", "admin_always_code", False):
        return True
    row = db.state.execute("SELECT 1 FROM web_trusted WHERE token_hash = ? AND user_id = ? AND until > ?",
                           (token_hash(trust_token), uid, _now())).fetchone()
    return row is None


def trust(db, uid: int, agent: str = "", days: int | None = None) -> tuple[str, int] | None:
    """Trust this browser: (cookie token, seconds), or None if trust_days is 0.
    days: shorter from outside ([web] outside_trust_days, never longer)."""
    full = db.get_int("web", "trust_days", 30)
    days = full if days is None else min(days, full)
    if days <= 0:
        return None
    token = secrets.token_urlsafe(32)
    db.state.execute("INSERT INTO web_trusted (token_hash, user_id, until, agent) VALUES (?, ?, ?, ?)",
                     (token_hash(token), uid, _now() + days * 86400, (agent or "")[:200]))
    return token, days * 86400


def start_session(db, uid: int, ip: str = "", agent: str = "") -> tuple[str, str]:
    """A signed-in browser: (cookie token, CSRF token)."""
    token, csrf, now = secrets.token_urlsafe(32), secrets.token_urlsafe(24), _now()
    db.state.execute("INSERT INTO web_sessions (token_hash, user_id, created_at, last_seen, expires_at,"
                     " csrf, ip, agent) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (token_hash(token), uid, now, now, now + 30 * 86400, csrf, ip, (agent or "")[:200]))
    db.state.execute("UPDATE web_accounts SET last_login = ? WHERE user_id = ?", (now, uid))
    _event(db, "web sign-in", uid, ip=ip)
    return token, csrf


def session(db, token: str | None) -> dict | None:
    """The signed-in browser for this cookie, or None (unknown, idle too long, account off)."""
    if not token:
        return None
    now = _now()
    th = token_hash(token)
    cur = db.state.execute(
        "SELECT s.user_id, s.csrf, s.last_seen, s.expires_at, a.state, a.username"
        " FROM web_sessions s JOIN web_accounts a ON a.user_id = s.user_id WHERE s.token_hash = ?", (th,))
    r = cur.fetchone()
    if r is None:
        return None
    s = dict(zip([c[0] for c in cur.description], r))
    idle = db.get_int("web", "idle_h", 12) * 3600
    if s["state"] != "active" or s["expires_at"] <= now or now - s["last_seen"] > idle \
            or role(db, s["user_id"]) == "blocked":
        db.state.execute("DELETE FROM web_sessions WHERE token_hash = ?", (th,))
        return None
    if now - s["last_seen"] >= 60:
        db.state.execute("UPDATE web_sessions SET last_seen = ? WHERE token_hash = ?", (now, th))
    s["role"] = role(db, s["user_id"])
    p = person(db, s["user_id"])
    s["name"] = p["name"] if p else "?"
    s["kind"] = p["kind"] if p else "?"
    return s


def end_session(db, token: str | None) -> None:
    if token:
        db.state.execute("DELETE FROM web_sessions WHERE token_hash = ?", (token_hash(token),))


def end_all(db, uid: int) -> None:
    """Sign out everywhere and forget trusted browsers (password reset, disable)."""
    db.state.execute("DELETE FROM web_sessions WHERE user_id = ?", (uid,))
    db.state.execute("DELETE FROM web_trusted WHERE user_id = ?", (uid,))


def browsers(db, uid: int) -> list[dict]:
    cur = db.state.execute("SELECT created_at, last_seen, ip, agent FROM web_sessions WHERE user_id = ?"
                           " ORDER BY last_seen DESC", (uid,))
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def tidy(db) -> None:
    """Housekeeping (the listener, every few minutes): old codes, sessions,
    trusted browsers, and queued copies of code DMs older than a day."""
    now = _now()
    db.state.execute("DELETE FROM web_codes WHERE expires_at < ?", (now - 7 * 86400,))
    db.state.execute("DELETE FROM web_sessions WHERE expires_at < ?", (now,))
    db.state.execute("DELETE FROM web_trusted WHERE until < ?", (now,))
    scrub(db, older_than_s=CODE_TTL["setup"])
    scrub_fed(db)


FED_CODE_GLOBS = ('*"t":"WCODE"*', '*"kind":"webcode"*')


def scrub_fed(db) -> int:
    """Blank the bot-to-bot copies of codes (shared codes, codes handed to the
    bot that heard someone) once they've gone through: the queue row and the
    outbox body. Still-pending ones are left to go."""
    n = 0
    for g in FED_CODE_GLOBS:
        n += db.state.execute("UPDATE lxmf_queue SET text = ? WHERE kind = 'fed' AND text GLOB ?"
                              " AND state NOT IN ('new', 'taken', 'sending')", (SCRUBBED, g)).rowcount
        n += db.state.execute("UPDATE fed_out SET body = ? WHERE body GLOB ? AND state IN ('sent', 'expired')",
                              (SCRUBBED, g)).rowcount
    return n
