"""The landing page and news (spec 25, owner 2026-12-11).

What the owners write for everyone, in the `news` table (state v28):
news posts (pinned, expiring, members only), info pages (/info/<slug>)
and the landing page's introduction. Group-wide: every bot of the
federation group has the same (GroupNews, through the group layer of
groupsettings.py; last change wins; deletes travel).

Used by the web pages (landing, /news, /info, the owners' News page) and
by the `news` / `news N` commands over MeshCore and Sideband. Text is
plain: paragraphs, and https:// addresses as links; never HTML.
"""
from __future__ import annotations

import re
import secrets
import time
from datetime import datetime

import groupsettings as G

TITLE_MAX = 80
BODY_MAX = 3000
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,29}$")
LANDING_POSTS = 5

DEFAULT_INTRO = {
    "title": "Welcome",
    "body": ("This is a RoboCore bot: it answers MeshCore radios and Sideband (LXMF), keeps rooms, "
             "passes messages between people, and collects STATREPs (status reports) for the group.\n\n"
             "To get on: send help to the bot from your MeshCore radio or from Sideband. "
             "A STATREP is one message: st g all fine (G, Y or R and a few words).\n\n"
             "Web accounts: an owner sends you an invite; the code comes to your radio or Sideband."),
}

COLS = ("kind", "slug", "title", "body", "pinned", "members_only", "expires_at", "sort",
        "posted_by", "posted_at", "edited_at")


def _now() -> int:
    return int(time.time())


def _row(cur, row) -> dict | None:
    return dict(zip([c[0] for c in cur.description], row)) if row else None


def _rows(cur) -> list[dict]:
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _log(db, text: str, by: str) -> None:
    db.event("news", "sys", text=text, transport="web", info={"by": by})


# ---------------------------------------------------------------- reading

def posts(db, members: bool, old: bool = False, now: int | None = None) -> list[dict]:
    """Current posts (not expired), pinned first then newest; old=True: the
    expired ones, newest first. members=False hides members-only posts."""
    now = now or _now()
    q = ("SELECT gid, " + ", ".join(COLS) + " FROM news WHERE kind = 'post'"
         + ("" if members else " AND members_only = 0")
         + (" AND expires_at IS NOT NULL AND expires_at <= ? ORDER BY posted_at DESC"
            if old else " AND (expires_at IS NULL OR expires_at > ?) ORDER BY pinned DESC, posted_at DESC"))
    return _rows(db.state.execute(q, (now,)))


def all_posts(db) -> list[dict]:
    """Every post, for the owners' page: newest first."""
    return _rows(db.state.execute("SELECT gid, " + ", ".join(COLS) + " FROM news WHERE kind = 'post'"
                                  " ORDER BY posted_at DESC"))


def get(db, gid: str) -> dict | None:
    cur = db.state.execute("SELECT gid, " + ", ".join(COLS) + " FROM news WHERE gid = ?", (gid,))
    return _row(cur, cur.fetchone())


def visible(item: dict | None, members: bool) -> bool:
    return bool(item) and (members or not item["members_only"])


def pages(db, members: bool) -> list[dict]:
    return _rows(db.state.execute("SELECT gid, " + ", ".join(COLS) + " FROM news WHERE kind = 'page'"
                                  + ("" if members else " AND members_only = 0")
                                  + " ORDER BY sort, title COLLATE NOCASE"))


def page(db, slug: str) -> dict | None:
    return get(db, "page:" + (slug or "").lower())


def intro(db) -> dict:
    """The landing page's introduction (the default until an owner writes one)."""
    return get(db, "intro") or dict(DEFAULT_INTRO, gid="intro", kind="intro", default=True)


# ---------------------------------------------------------------- text

def paragraphs(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", (text or "").replace("\r", "")) if p.strip()]


_URL = re.compile(r"https://[^\s<>\"']+")


def html(text: str):
    """Plain text -> safe HTML: paragraphs, line breaks, https:// links. All escaped."""
    from markupsafe import Markup, escape
    out = []
    for p in paragraphs(text):
        parts, last = [], 0
        for m in _URL.finditer(p):
            url = m.group(0).rstrip(".,;:!?)")
            parts.append(escape(p[last:m.start()]))
            parts.append(Markup('<a href="{0}" rel="nofollow noopener">{0}</a>').format(url))
            last = m.start() + len(url)
        parts.append(escape(p[last:]))
        out.append(Markup("<p>") + Markup("<br>").join(Markup("").join(parts).split("\n")) + Markup("</p>"))
    return Markup("").join(out)


def first_line(text: str, n: int = 140) -> str:
    t = " ".join((text or "").split())
    return t if len(t) <= n else t[:n - 3].rstrip() + "..."


# ---------------------------------------------------------------- writing (owners)

def _clean(title: str, body: str, need_title: bool = True) -> tuple[str, str, str | None]:
    title = " ".join((title or "").split())
    body = (body or "").replace("\r", "").strip()
    if need_title and not title:
        return title, body, "A title, please."
    if len(title) > TITLE_MAX:
        return title, body, f"The title is at most {TITLE_MAX} characters."
    if len(body) > BODY_MAX:
        return title, body, f"The text is at most {BODY_MAX} characters."
    return title, body, None


def parse_when(s: str) -> int | None:
    """'2026-12-12T18:00' (the form's local time) -> unix time; '' -> None."""
    s = (s or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return int(datetime.strptime(s, fmt).timestamp())
        except ValueError:
            continue
    raise ValueError("That date isn't one I can read (year-month-day and a time).")


def save_post(db, gid: str | None, title: str, body: str, pinned: bool, members_only: bool,
              expires_at: int | None, by: str) -> tuple[str | None, str | None]:
    """Add (gid None) or change a post. (gid, None) or (None, the problem)."""
    title, body, err = _clean(title, body)
    if err:
        return None, err
    if not body:
        return None, "Some text, please."
    if gid:
        old = get(db, gid)
        if old is None or old["kind"] != "post":
            return None, "That post is gone (deleted on another bot?)."
        db.state.execute("UPDATE news SET title = ?, body = ?, pinned = ?, members_only = ?, expires_at = ?,"
                         " edited_at = ? WHERE gid = ?",
                         (title, body, int(bool(pinned)), int(bool(members_only)), expires_at, _now(), gid))
        _log(db, f"news post changed: {title}", by)
        return gid, None
    gid = secrets.token_hex(8)
    db.state.execute("INSERT INTO news (gid, kind, title, body, pinned, members_only, expires_at, posted_by,"
                     " posted_at) VALUES (?, 'post', ?, ?, ?, ?, ?, ?, ?)",
                     (gid, title, body, int(bool(pinned)), int(bool(members_only)), expires_at, by, _now()))
    _log(db, f"news post added: {title}" + (" (members only)" if members_only else ""), by)
    return gid, None


def save_page(db, slug: str, title: str, body: str, members_only: bool, sort: int, by: str) -> str | None:
    slug = (slug or "").strip().lower()
    if not SLUG_RE.match(slug):
        return "The address is 1-30 small letters, digits or - (e.g. frequencies)."
    title, body, err = _clean(title, body)
    if err:
        return err
    gid = "page:" + slug
    existed = get(db, gid) is not None
    db.state.execute("INSERT INTO news (gid, kind, slug, title, body, members_only, sort, posted_by, posted_at)"
                     " VALUES (?, 'page', ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(gid) DO UPDATE SET"
                     " title = excluded.title, body = excluded.body, members_only = excluded.members_only,"
                     " sort = excluded.sort, edited_at = excluded.posted_at",
                     (gid, slug, title, body, int(bool(members_only)), int(sort), by, _now()))
    _log(db, f"info page {'changed' if existed else 'added'}: {slug}", by)
    return None


def save_intro(db, title: str, body: str, by: str) -> str | None:
    title, body, err = _clean(title, body, need_title=False)
    if err:
        return err
    if not body:
        return "Some text, please (or keep the default by leaving it as it is)."
    db.state.execute("INSERT INTO news (gid, kind, title, body, posted_by, posted_at) VALUES ('intro', 'intro', ?, ?, ?, ?)"
                     " ON CONFLICT(gid) DO UPDATE SET title = excluded.title, body = excluded.body,"
                     " edited_at = excluded.posted_at", (title, body, by, _now()))
    _log(db, "landing page introduction changed", by)
    return None


def delete(db, gid: str, by: str) -> bool:
    old = get(db, gid)
    if old is None:
        return False
    db.state.execute("DELETE FROM news WHERE gid = ?", (gid,))
    what = {"post": "news post", "page": "info page", "intro": "introduction (back to the default)"}[old["kind"]]
    _log(db, f"{what} deleted: {old['slug'] or old['title']}", by)
    return True


# ---------------------------------------------------------------- over the mesh

def mesh_list(db, members: bool) -> list[str]:
    """`news`: the headlines, numbered, pinned first, one per line."""
    cur = posts(db, members)
    if not cur:
        return ["No news right now."]
    return [f"News ({len(cur)}): news N for one"] + [
        f"{i} {p['title']}" + (" (pinned)" if p["pinned"] else "") for i, p in enumerate(cur, 1)]


def mesh_one(db, n: int, members: bool) -> list[str] | None:
    """`news N`: that post's title and date, then its text (None: no such number)."""
    cur = posts(db, members)
    if n < 1 or n > len(cur):
        return None
    p = cur[n - 1]
    return [f"{p['title']} ({datetime.fromtimestamp(p['posted_at']):%m-%d})"] + paragraphs(p["body"])


def chunks(lines: list[str], max_bytes: int) -> list[str]:
    """Lines into messages of at most max_bytes (a long line split at spaces)."""
    def nb(t: str) -> int:
        return len(t.encode("utf-8"))
    pieces: list[str] = []
    for line in lines:
        while nb(line) > max_bytes:
            cut = line.encode("utf-8")[:max_bytes].decode("utf-8", "ignore")
            sp = cut.rfind(" ")
            cut = cut[:sp] if sp > max_bytes // 2 else cut
            pieces.append(cut.rstrip())
            line = line[len(cut):].lstrip()
        if line:
            pieces.append(line)
    out, cur = [], ""
    for p in pieces:
        if cur and nb(cur) + 1 + nb(p) <= max_bytes:
            cur += "\n" + p
        else:
            if cur:
                out.append(cur)
            cur = p
    return out + ([cur] if cur else [])


# ---------------------------------------------------------------- group-wide

class GroupNews:
    """The news table through the group layer (kind news:<gid>)."""
    def __init__(self, db, fed, gs, log=print):
        self.db, self.fed, self.log = db, fed, log
        gs.register("news", G.Kind("news", self._value, self._write, self._proposed, noun="news item",
                                   show=lambda v: f"{v.get('kind')} {v.get('slug') or v.get('title')}"))

    @property
    def sql(self):
        return self.db.state

    def _value(self, gid: str):
        cur = self.sql.execute("SELECT " + ", ".join(COLS) + " FROM news WHERE gid = ?", (gid,))
        row = cur.fetchone()
        return dict(zip(COLS, row)) if row else None

    def _write(self, gid: str, v) -> bool:
        if v is None:
            self.sql.execute("DELETE FROM news WHERE gid = ?", (gid,))
            return True
        kind = v.get("kind")
        if kind not in ("post", "page", "intro"):
            return False
        vals = [v.get(c) for c in COLS]
        self.sql.execute("INSERT INTO news (gid, " + ", ".join(COLS) + ") VALUES (?" + ", ?" * len(COLS) + ")"
                         " ON CONFLICT(gid) DO UPDATE SET " + ", ".join(f"{c} = excluded.{c}" for c in COLS),
                         (gid, *vals))
        return True

    def _proposed(self):
        return self.sql.execute("SELECT gid, COALESCE(edited_at, posted_at) FROM news").fetchall()
