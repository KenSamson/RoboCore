"""Federation: RoboCore bots talking to each other over LXMF (Phase 4).

Design, decisions and build log: docs/federation-build.md (read that
first). Spec: docs/robocore-spec.md §10, §10.1.

In short:
- Peers are `bots` rows (trust 'peer'); this bot is the `is_self` row.
  Peering is explicit on both sides: `peer add TAG <lxmf address>`.
  Any number of peers; messages go straight to the peer they're for.
- On the wire: an LXMF message titled `robocore/1` (lxmfq.FED_TITLE) whose
  content is JSON {"v":1,"id","ts","from","t",...}. lxmf_bot.py carries the
  bytes through lxmf_queue (kind 'fed'); everything else happens here, in
  the listener process, called from lxmf_loop every second (step()).
- Outbox `fed_out`: queued -> sending -> sent; a failed send goes back to
  queued and is retried every [federation] retry_min, or at once when the
  peer is seen (any message, or its LXMF announce: lxmf_bot sets
  bots.last_seen). Dropped after [federation] ttl_days.
- Heartbeat: PING every [federation] heartbeat_min to each peer, PONG back.
  Up = seen within 3 heartbeats. PING/PONG/HELLO aren't retried.
- Inbound ids are remembered in `fed_seen` (dedupe).

Shared (M2): roles (ROLE on each change, ROLES after a HELLO; last change
wins by users.role_ts; owners never travel) and who each bot heard over
its radio (HEARD, at most every 30 min per person -> fed_heard).

Relays (M3): route(key) says which peer, if any, should deliver to
someone: wherever they were heard most recently (this bot's radio, a
peer's radio per HEARD, or the bot their last relay came from), this bot
on a tie. A `DM` carries the text(s) as they'll be delivered; the peer
queues them in its own engine with messages.origin_bot_id set, and its
held/delivered notes come back as a `DM` of kind 'receipt'.

Groups (owner's ask 2026-12-11; docs/backlog.md B1): each bot belongs to
at most one federation group, [federation] group (a name people see)
and group_id (random, made by the bot that started the group). HELLO
carries both. Same id: fine. A bot with no group joins its peer's group
by itself. Another group: refused at both ends (bots.group_state
'refused'): only HELLOs pass, owners are told. A bot's group can't be
changed while it has peers (`group set` says which to remove first).

Handlers for message types are registered with on(type, fn(bot, msg)).
"""
from __future__ import annotations

import json
import re
import secrets
import socket
import time
import uuid

import lxmfq

VERSION = 1
NO_RETRY = {"PING", "PONG", "HELLO", "SYNC", "CHANGES", "FULL_PLEASE",   # pointless late: fedsync resends,
            "AUDIT", "AUDIT_R", "KEYS", "NEED", "ROWS", "ADVANCE",
            "PEOPLE_ASK", "PEOPLE_SNAP", "PEOPLE_MERGE"}        # and an audit that misses one fails; the next repairs
SEEN_KEEP_S = 14 * 86400
SENT_KEEP_S = 2 * 86400
BATCH = 10                             # most messages handed to lxmf_bot per peer at once
HEARD_EVERY_S = 1800                   # tell peers about the same person at most this often
PLACE_EVERY_S = 300                    # ...but a newer position goes after [places] share_min (5; a move at once)
GROUP_RE = re.compile(r"[A-Za-z0-9_-]{1,20}")
SHARED_ROLES = ("user", "admin", "blocked", "guest")


def default_tag() -> str:
    """'RoboCore-One' -> 'One'."""
    return socket.gethostname().split("-")[-1][:12] or "bot"



_last_ns = [0]
def _next_id() -> str:
    """A message id that sorts in the order messages were made (32 hex: a
    nanosecond counter, then random), so two queued in the same second go
    out in order (a SYNC 'hold' must not overtake the SYNC that ends it)."""
    ns = max(time.time_ns(), _last_ns[0] + 1)
    _last_ns[0] = ns
    return f"{ns:016x}{uuid.uuid4().hex[:16]}"

class Federation:
    def __init__(self, db, log=print):
        self.db = db
        self.log = log
        self.handlers: dict = {}
        self.up: dict[int, bool] = {}       # bot id -> last known up/down (for change logs)
        self.last_ping: dict[int, float] = {}
        self.last_house = 0.0
        self.started = time.time()
        self.hello_sent = False
        self.heard_sent: dict[str, float] = {}
        self.place_sent: dict[str, list] = {}   # key -> the place last told the others
        self.on("HELLO", self._hello)
        self.on("ROLE", self._role)
        self.on("ROLES", self._roles)
        self.on("HEARD", self._heard)
        self.on("DM", self._dm)
        self.on("WCODE", self._wcode)
        self.on("WCODE_USED", self._wcode_used)
        self.engine = None  # the listener's DeliveryEngine (set by the listener)
        self.hello_hooks: list = []  # fn(bot) when a peer says hello (fedrooms offers its rooms)
        self.step_hooks: list = []   # fn() every step (fedsync)
        self.house_hooks: list = []  # fn(now) hourly housekeeping (fedsync trims its log)
        self.on("PING", self._ping)
        self.on("PONG", lambda bot, m: None)
        self.notify = None  # fn(text): tell this bot's owners (set by the listener)

    # ---------- settings and peers ----------

    @property
    def sql(self):
        return self.db.state

    def tag(self) -> str:
        return (self.db.get("federation", "tag") or "").strip() or default_tag()

    def setting(self, field: str, default: int, lo: int, hi: int) -> int:
        return max(lo, min(hi, self.db.get_int("federation", field, default)))

    def self_id(self) -> int | None:
        """This bot's `bots` row (made on first use, tag kept current)."""
        if self.sql is None:
            return None
        tag = self.tag()
        row = self.sql.execute("SELECT id, tag FROM bots WHERE is_self = 1").fetchone()
        if row is None:
            cur = self.sql.execute("INSERT INTO bots (tag, name, is_self, trust) VALUES (?, ?, 1, 'self')",
                                   (tag, socket.gethostname()))
            return cur.lastrowid
        if row[1] != tag:
            self.sql.execute("UPDATE bots SET tag = ? WHERE id = ?", (tag, row[0]))
        return row[0]

    def peers(self, all_trust: bool = False) -> list[dict]:
        if self.sql is None:
            return []
        q = ("SELECT id, tag, lxmf_hash, name, trust, version, last_seen, fed_group, fed_group_id, group_state"
             " FROM bots WHERE is_self = 0" + ("" if all_trust else " AND trust = 'peer'") + " ORDER BY tag")
        cols = ("id", "tag", "lxmf_hash", "name", "trust", "version", "last_seen", "fed_group", "fed_group_id",
                "group_state")
        return [dict(zip(cols, r)) for r in self.sql.execute(q)]

    def peer(self, tag_or_hash: str) -> dict | None:
        t = (tag_or_hash or "").strip().lower()
        for p in self.peers(all_trust=True):
            if p["tag"].lower() == t or (p["lxmf_hash"] or "") == lxmfq.addr(t):
                return p
        return None

    def is_up(self, p: dict, now: float | None = None) -> bool:
        hb = self.setting("heartbeat_min", 10, 1, 1440) * 60
        return bool(p.get("last_seen")) and (now or time.time()) - p["last_seen"] <= 3 * hb

    def add_peer(self, tag: str, address: str, by: str) -> str:
        a = lxmfq.addr(address)
        if not lxmfq.is_addr(a):
            return "peer add TAG <LXMF address, 32 hex>"
        if not tag or len(tag) > 12 or not tag.replace("-", "").replace("_", "").isalnum():
            return "Tag: up to 12 letters/digits, e.g. Two"
        if tag.lower() == self.tag().lower():
            return f"{tag} is this bot's own tag."
        self.self_id()
        old = self.peer(a) or self.peer(tag)
        if old:
            self.sql.execute("UPDATE bots SET tag = ?, lxmf_hash = ?, trust = 'peer' WHERE id = ?",
                             (tag, a, old["id"]))
            bid = old["id"]
        else:
            bid = self.sql.execute("INSERT INTO bots (tag, lxmf_hash, trust) VALUES (?, ?, 'peer')",
                                   (tag, a)).lastrowid
        self.db.event("fed", "sys", peer_name=tag, peer_key=a[:12], text=f"peer add {tag}",
                      transport="lxmf", info={"by": by})
        self.log(f"   federation: peer {tag} <{a}> added by {by}")
        self.say_hello(bid)
        return (f"Peer {tag} added. Hello sent; it must add this bot too "
                f"(peer add {self.tag()} <this bot's LXMF address>).")

    def del_peer(self, tag: str, by: str) -> str:
        p = self.peer(tag)
        if not p:
            return f"No peer {tag}. peers lists them."
        self.sql.execute("UPDATE bots SET trust = 'blocked' WHERE id = ?", (p["id"],))
        n = self.sql.execute("UPDATE fed_out SET state = 'expired' WHERE bot_id = ? AND state IN"
                             " ('queued', 'sending')", (p["id"],)).rowcount
        self.db.event("fed", "sys", peer_name=p["tag"], text=f"peer del {p['tag']}", transport="lxmf",
                      info={"by": by, "dropped": n})
        self.log(f"   federation: peer {p['tag']} removed by {by} ({n} queued dropped)")
        return f"Peer {p['tag']} removed ({n} queued message(s) dropped). Its messages are ignored now."

    def listing(self) -> list[str]:
        ps = self.peers()
        if not ps:
            return [f"This bot is {self.tag()}. No peers yet: peer add TAG <LXMF address>"]
        now = time.time()
        out = []
        for p in ps:
            q = self.sql.execute("SELECT count(*) FROM fed_out WHERE bot_id = ? AND state IN"
                                 " ('queued', 'sending')", (p["id"],)).fetchone()[0]
            seen = (f"seen {_ago(now - p['last_seen'])} ago" if p["last_seen"] else "never seen")
            refused = p["group_state"] == "refused"
            out.append(f"{p['tag']}: " + (f"REFUSED (group {p['fed_group']})" if refused else
                                          ('up' if self.is_up(p, now) else 'DOWN')) + f", {seen}"
                       + (f", {q} queued" if q else ""))
        g = self.group()[0]
        return [f"This bot is {self.tag()}" + (f" (group {g})" if g else "") + ". Peers: " + "; ".join(out)]

    # ---------- groups (backlog B1) ----------

    def group(self) -> tuple[str, str]:
        """(name, id) of this bot's federation group; ('', '') = none yet."""
        return ((self.db.get("federation", "group") or "").strip(),
                (self.db.get("federation", "group_id") or "").strip())

    def say_hello(self, bot_id: int, reply: bool = False) -> None:
        g, gid = self.group()
        body = dict(name=socket.gethostname(), version=VERSION, group=g, group_id=gid)
        if reply:
            body["reply"] = 1
        self.send(bot_id, "HELLO", **body)

    def _tell(self, text: str) -> None:
        if self.notify:
            try:
                self.notify(text)
            except Exception as exc:
                self.log(f"federation: owner note failed: {exc}")

    def group_text(self) -> str:
        g, gid = self.group()
        if not g:
            return ("This bot is in no federation group yet. group set NAME starts one; "
                    "or it joins its peer's group by itself.")
        ps = self.peers()
        st = ", ".join(f"{p['tag']} " + {"ok": "ok", "none": "joining", "refused": f"REFUSED ({p['fed_group']})"}
                       .get(p["group_state"], "not heard yet") for p in ps)
        return f"Group {g} (id {gid[:8]}). " + (f"Peers: {st}." if ps else "No peers yet.")

    def set_group(self, name: str, by: str) -> str:
        """Owner: start a group (or join none). Refused while there are peers,
        unless this bot has no group yet (then its peers join it)."""
        name = (name or "").strip()
        if not GROUP_RE.fullmatch(name):
            return "A group name is 1-20 letters, digits, - or _ (e.g. RoboCore-Fed0)."
        g, gid = self.group()
        ps = self.peers()
        if g and name.lower() == g.lower():
            return f"Already in group {g}."
        if g and ps:
            return (f"This bot is in group {g} with peers {', '.join(p['tag'] for p in ps)}. "
                    f"peer del them first, then group set {name}.")
        theirs = next((p for p in ps if p["fed_group_id"]), None)
        if theirs:
            return f"{theirs['tag']} is in group {theirs['fed_group']}; this bot joins it by itself."
        self.db.set("federation", "group", name, by)
        self.db.set("federation", "group_id", secrets.token_hex(16), by)
        self.db.set("federation", "last_full_sync", str(int(time.time())), by)  # the founder holds the group's data
        self.db.event("fed", "sys", text=f"group set {name}", transport="lxmf", info={"by": by})
        self.log(f"   federation: group {name} started by {by}")
        for p in ps:
            self.say_hello(p["id"])
        return f"Group {name} started." + (f" Peers {', '.join(p['tag'] for p in ps)} join it." if ps else "")

    def leave_group(self, by: str) -> str:
        g, _ = self.group()
        if not g:
            return "Not in a group."
        ps = self.peers()
        if ps:
            return f"This bot has peers ({', '.join(p['tag'] for p in ps)}): peer del them first."
        self.db.set("federation", "group", "", by)
        self.db.set("federation", "group_id", "", by)
        self.db.event("fed", "sys", text=f"group leave {g}", transport="lxmf", info={"by": by})
        return f"Left group {g}."

    def _group_check(self, bot: dict, msg: dict) -> bool:
        """A peer's HELLO: compare groups; join theirs if this bot has none.
        False = another group (refused)."""
        sg = str(msg.get("group") or "")[:20]
        sid = str(msg.get("group_id") or "")[:32]
        g, gid = self.group()
        if not sid:
            state = "none"
        elif sid == gid:
            state = "ok"
        elif not gid and GROUP_RE.fullmatch(sg):
            self.db.set("federation", "group", sg, f"peer {bot['tag']}")
            self.db.set("federation", "group_id", sid, f"peer {bot['tag']}")
            self.db.event("fed", "sys", peer_name=bot["tag"], text=f"joined group {sg}", transport="lxmf")
            self.log(f"   federation: joined group {sg} (from {bot['tag']})")
            self._tell(f"This bot joined federation group {sg} (peered with {bot['tag']}).")
            for p in self.peers():  # incl. the one it joined through, so it marks us 'ok' too
                self.say_hello(p["id"])
            state = "ok"
        else:
            state = "refused"
        prev = self.sql.execute("SELECT group_state FROM bots WHERE id = ?", (bot["id"],)).fetchone()[0]
        self.sql.execute("UPDATE bots SET fed_group = ?, fed_group_id = ?, group_state = ? WHERE id = ?",
                         (sg or None, sid or None, state, bot["id"]))
        if state == "refused" and prev != "refused":
            why = f"Peer {bot['tag']} is in group {sg}; this bot is in group {g}"
            self.log(f"   federation: {why}: refused")
            self.db.event("fed", "sys", peer_name=bot["tag"], text=f"refused: group {sg}", transport="lxmf")
            self._tell(f"{why}. Nothing is shared with it. peer del {bot['tag']}, or move one bot to the other group.")
        elif prev == "refused" and state != "refused":
            self.log(f"   federation: peer {bot['tag']} now in group {sg or '(none)'}: accepted")
        return state != "refused"

    # ---------- sending ----------

    def send(self, bot_id: int, type_: str, **body) -> str | None:
        """Queue one message to a peer; returns its id."""
        if self.sql is None:
            return None
        if type_ != "HELLO" and self.sql.execute("SELECT 1 FROM bots WHERE id = ? AND group_state = 'refused'",
                                                 (bot_id,)).fetchone():
            return None  # another federation group: only HELLOs go
        mid = _next_id()
        msg = {"v": VERSION, "id": mid, "ts": int(time.time()), "from": self.tag(), "t": type_, **body}
        self.sql.execute("INSERT INTO fed_out (id, bot_id, type, body) VALUES (?, ?, ?, ?)",
                         (mid, bot_id, type_, json.dumps(msg, separators=(",", ":"))))
        return mid

    def broadcast(self, type_: str, **body) -> int:
        """Queue one message to every peer."""
        ps = self.peers()
        for p in ps:
            self.send(p["id"], type_, **body)
        return len(ps)

    # ---------- the loop ----------

    def step(self) -> None:
        """Called every second by the listener's lxmf_loop."""
        if self.sql is None:
            return
        try:
            self._inbound()
            self._results()
            now = time.time()
            ps = self.peers()
            if ps and not self.hello_sent:
                self.hello_sent = True
                for p in ps:
                    self.say_hello(p["id"])
            for p in ps:
                self._heartbeat(p, now)
            for fn in self.step_hooks:
                fn()
            for p in ps:
                self._send_due(p, now)
            if now - self.last_house >= 3600:
                self.last_house = now
                self._housekeeping(now)
                for fn in self.house_hooks:
                    fn(now)
        except Exception as exc:
            self.log(f"federation error: {exc}")

    def _inbound(self) -> None:
        for row in lxmfq.take_in(self.sql, kind="fed"):
            try:
                self._handle(row)
            except Exception as exc:
                self.log(f"federation: bad message {row['id']}: {exc}")
            lxmfq.mark(self.sql, row["id"], "done")

    def _handle(self, row: dict) -> None:
        try:
            msg = json.loads(row["text"])
        except ValueError:
            self.log(f"   federation: not JSON from <{row['peer']}>, ignored")
            return
        bot = self.peer(row["peer"])
        if bot is None or bot["trust"] != "peer":
            self.log(f"   federation: {msg.get('t')} from {msg.get('from', '?')} <{row['peer']}>, "
                     f"not a peer: ignored (peer add {msg.get('from', 'TAG')} {row['peer']})")
            self.db.event("fed", "in", peer_name=msg.get("from"), peer_key=row["peer"][:12],
                          text=f"ignored {msg.get('t')}: not a peer", transport="lxmf")
            return
        now = int(time.time())
        self.sql.execute("UPDATE bots SET last_seen = ? WHERE id = ?", (now, bot["id"]))
        mid = str(msg.get("id") or "")
        if not mid or self.sql.execute("INSERT INTO fed_seen (id, bot_id) VALUES (?, ?)"
                                       " ON CONFLICT(id) DO NOTHING", (mid, bot["id"])).rowcount == 0:
            return  # seen before
        t = msg.get("t")
        if t != "HELLO" and bot.get("group_state") == "refused":
            if t not in ("PING", "PONG"):
                self.log(f"   federation: {t} from {bot['tag']} ignored (group {bot.get('fed_group')})")
            return
        if t not in ("PING", "PONG"):
            self.log(f"   federation: {t} from {bot['tag']}")
        fn = self.handlers.get(t)
        if fn is None:
            self.log(f"   federation: unknown type {t!r} from {bot['tag']}, ignored")
            return
        fn(bot, msg)

    def on(self, type_: str, fn) -> None:
        self.handlers[type_] = fn

    def _results(self) -> None:
        """What lxmf_bot did with what we gave it."""
        rows = self.sql.execute(
            "SELECT f.id, f.type, f.bot_id, q.state FROM fed_out f JOIN lxmf_queue q ON q.id = f.lxmf_row"
            " WHERE f.state = 'sending' AND q.state IN ('delivered', 'node', 'failed')").fetchall()
        now = int(time.time())
        retry = self.setting("retry_min", 5, 1, 1440) * 60
        for fid, type_, bid, st in rows:
            if st != "failed":
                self.sql.execute("UPDATE fed_out SET state = 'sent', sent_at = ? WHERE id = ?", (now, fid))
            elif type_ in NO_RETRY:
                self.sql.execute("UPDATE fed_out SET state = 'expired' WHERE id = ?", (fid,))
            else:
                self.sql.execute("UPDATE fed_out SET state = 'queued', lxmf_row = NULL, next_try_at = ?"
                                 " WHERE id = ?", (now + retry, fid))

    def _send_due(self, p: dict, now: float) -> None:
        if self.sql.execute("SELECT 1 FROM fed_out WHERE bot_id = ? AND state = 'sending' LIMIT 1",
                            (p["id"],)).fetchone():
            return  # one batch at a time per peer
        retry = self.setting("retry_min", 5, 1, 1440) * 60
        # due: never tried, retry time reached, or the peer was seen after the last try
        rows = self.sql.execute(
            "SELECT id, body FROM fed_out WHERE bot_id = ? AND state = 'queued'"
            " AND (next_try_at IS NULL OR next_try_at <= ? OR ? > next_try_at - ?)"
            " ORDER BY created_at, id LIMIT ?",   # ids sort in the order they were made
            (p["id"], int(now), p["last_seen"] or 0, retry, BATCH)).fetchall()
        for fid, body in rows:
            q = lxmfq.put_out(self.sql, p["lxmf_hash"], body, kind="fed")
            if q:
                self.sql.execute("UPDATE fed_out SET state = 'sending', lxmf_row = ?, attempts = attempts + 1"
                                 " WHERE id = ?", (q, fid))

    def _heartbeat(self, p: dict, now: float) -> None:
        hb = self.setting("heartbeat_min", 10, 1, 1440) * 60
        if now - self.last_ping.get(p["id"], 0) >= hb and now - self.started >= 30:
            self.last_ping[p["id"]] = now
            self.send(p["id"], "PING")
        up = self.is_up(p, now)
        was = self.up.get(p["id"])
        if was is not None and was != up:
            self.log(f"   federation: peer {p['tag']} is {'UP' if up else 'DOWN'}")
            self.db.event("fed", "sys", peer_name=p["tag"], text=f"peer {p['tag']} {'up' if up else 'down'}",
                          transport="lxmf")
        self.up[p["id"]] = up

    def _housekeeping(self, now: float) -> None:
        ttl = self.setting("ttl_days", 7, 1, 60) * 86400
        n = self.sql.execute("UPDATE fed_out SET state = 'expired' WHERE state = 'queued' AND created_at < ?",
                             (int(now - ttl),)).rowcount
        if n:
            self.log(f"   federation: {n} message(s) to peers expired (peer away {ttl // 86400} days)")
        self.sql.execute("DELETE FROM fed_out WHERE state IN ('sent', 'expired') AND created_at < ?",
                         (int(now - SENT_KEEP_S),))
        self.sql.execute("DELETE FROM fed_seen WHERE at < ?", (int(now - SEEN_KEEP_S),))

    # ---------- built-in handlers ----------

    def _hello(self, bot: dict, msg: dict) -> None:
        self.sql.execute("UPDATE bots SET name = ?, version = ? WHERE id = ?",
                         (str(msg.get("name") or "")[:40], str(msg.get("version") or ""), bot["id"]))
        if msg.get("from") and msg["from"] != bot["tag"]:
            self.log(f"   federation: peer {bot['tag']} calls itself {msg['from']}")
        same = self._group_check(bot, msg)
        if not msg.get("reply"):
            self.say_hello(bot["id"], reply=True)
        if not same:
            return  # another group: nothing else
        self.send_roles(bot["id"])  # a (re)started peer gets everyone's role
        for fn in self.hello_hooks:
            fn(bot)

    def _ping(self, bot: dict, msg: dict) -> None:
        self.send(bot["id"], "PONG", ref=msg.get("id"))


    # ---------- roles (M2) ----------

    def same_group(self, p: dict) -> bool:
        """A peer in this bot's federation group: people travel by the change log (F2)."""
        gid = self.group()[1]
        return bool(gid) and p.get("group_state") == "ok" and p.get("fed_group_id") == gid

    def role_changed(self, key: str, name: str, role: str, at: int) -> None:
        """A role was changed here; tell the peers outside this bot's group
        (those in it get it from the change log, people.py)."""
        if role in SHARED_ROLES and _key_ok(key):
            for p in self.peers():
                if not self.same_group(p):
                    self.send(p["id"], "ROLE", key=key, name=name, role=role, at=int(at))

    def send_roles(self, bot_id: int) -> None:
        p = next((x for x in self.peers() if x["id"] == bot_id), None)
        if p and self.same_group(p):
            return
        rows = self.sql.execute(
            "SELECT addr, name, role, COALESCE(role_ts, 0) FROM users WHERE addr IS NOT NULL"
            " AND role IN ('user', 'admin', 'blocked')").fetchall()
        if rows:
            self.send(bot_id, "ROLES", roles=[list(r) for r in rows])

    def _apply_role(self, bot: dict, key: str, name: str, role: str, at: int) -> bool:
        if role not in SHARED_ROLES or not _key_ok(key):
            return False
        row = self.sql.execute("SELECT role, role_ts FROM users WHERE addr = ?", (key,)).fetchone()
        if row and row[0] == "owner":
            return False  # owners are per bot
        if row and row[0] == role:
            return False
        if row is None or (row[0] == "guest" and row[1] is None):
            ok = role != "guest"  # new to us, or never set here: take theirs
        else:
            ok = int(at or 0) > (row[1] or 0)  # last change wins
        if ok:
            self.db.set_role(key, name or key[:12], role, by=f"peer:{bot['tag']}", at=int(at or 0) or None)
            self.log(f"   federation: {name}: {row[0] if row else 'new'} -> {role} (from {bot['tag']})")
        return ok

    def _role(self, bot: dict, msg: dict) -> None:
        if self.same_group(bot):
            return
        self._apply_role(bot, str(msg.get("key") or ""), str(msg.get("name") or ""),
                         str(msg.get("role") or ""), int(msg.get("at") or 0))

    def _roles(self, bot: dict, msg: dict) -> None:
        if self.same_group(bot):
            return
        n = sum(self._apply_role(bot, str(k), str(nm), str(r), int(at or 0))
                for k, nm, r, at in (msg.get("roles") or []) if k)
        self.log(f"   federation: roles from {bot['tag']}: {len(msg.get('roles') or [])} listed, {n} changed here")

    # ---------- heard (M2) ----------

    def heard(self, key: str, name: str, how: str = "meshcore") -> None:
        """This bot heard someone: over its radio (DM or advert), or an LXMF
        person messaged it (how 'rns-net'; peers learn their name, so they
        can be named in @relays and rooms there too)."""
        if self.sql is None or not _key_ok(key or ""):
            return
        now = time.time()
        place = self._own_place(key)
        # a newer position goes at once (owner 2026-12-12: "location info
        # federated as it gets updated"); otherwise at most every 30 min
        if now - self.heard_sent.get(key, 0) < HEARD_EVERY_S and not self._place_news(key, place):
            return
        gh = getattr(self, "group_heard", None)
        in_group = gh is not None and gh.active()
        ps = [p for p in self.peers() if not (in_group and self.same_group(p))]  # the group's go by the layer (F8)
        if not ps and not in_group:
            return
        self.heard_sent[key] = now
        if place:
            self.place_sent[key] = place
        if in_group:
            share = str(self.db.get("federation", "share_places", "yes")).strip().lower() in ("yes", "on", "1", "true")
            gh.note(key, name, how, int(now), place if share else None)
        for p in ps:
            extra = {"place": place} if place and self.share_places(p) else {}
            self.send(p["id"], "HEARD", key=key, name=name, how=how, at=int(now), **extra)

    # ---------- places shared with peers (owner's ask 2026-12-10) ----------

    def share_places(self, bot: dict) -> bool:
        """Positions go to (and are taken from) this peer: [peer:TAG]
        share_places, else [federation] share_places (yes)."""
        v = self.db.get(f"peer:{bot['tag'].lower()}", "share_places")
        if v in (None, ""):
            v = self.db.get("federation", "share_places", "yes")
        return str(v).strip().lower() in ("yes", "on", "1", "true")

    def set_share_places(self, tag: str, on: bool, by: str) -> str:
        p = self.peer(tag)
        if p is None:
            return f"No peer '{tag[:20]}'. peers lists them."
        self.db.set(f"peer:{p['tag'].lower()}", "share_places", "yes" if on else "no", f"peer places ({by})")
        self.db.event("config", "sys", peer_name=p["tag"], text=f"share places with {p['tag']}: {'on' if on else 'off'}")
        return (f"Places shared with {p['tag']}: " + ("on. Positions go both ways with HEARD." if on else
                "off. None sent, none taken from them (theirs already here stay until tidied)."))

    def _place_news(self, key: str, place: list | None) -> bool:
        """Is this place worth telling the others now? A first one, a move of
        more than [places] same_m, or a newer fix of the same place (at most
        every PLACE_EVERY_S, so adverts every minute don't flood the group)."""
        if not place:
            return False
        last = self.place_sent.get(key)
        if last is None:
            return True
        try:
            import places
            if places.km_between(last[0], last[1], place[0], place[1]) * 1000 > self.db.get_int("places", "same_m", 100):
                return True
        except Exception:
            return True
        every = max(0, self.db.get_int("places", "share_min", PLACE_EVERY_S // 60)) * 60
        return int(place[4]) - int(last[4]) >= every

    def _own_place(self, key: str) -> list | None:
        """The newest position this bot got itself (not one a peer passed on)."""
        try:
            import places
            row = self.sql.execute(
                "SELECT lat, lon, alt, source, last_at FROM positions WHERE pubkey = ?"
                " AND source NOT LIKE 'via %' AND source != 'self' ORDER BY last_at DESC LIMIT 1", (key,)).fetchone()
            if not row or not places.has_loc(row[0], row[1]):
                return None
            return [round(row[0], 6), round(row[1], 6), row[2], row[3], int(row[4])]
        except Exception:
            return None  # no positions table yet

    def _heard(self, bot: dict, msg: dict) -> None:
        key, name, how = str(msg.get("key") or ""), str(msg.get("name") or ""), msg.get("how") or "meshcore"
        if not _key_ok(key) or how not in ("meshcore", "rns-radio", "rns-net"):
            return
        # known person or a new one (a guest here; last_heard stays ours only).
        # Their name follows the peer's while this bot hasn't heard them itself.
        uid = self.user_id(key, name)
        if uid is None:
            return
        if name:
            self.sql.execute("UPDATE users SET name = ? WHERE id = ? AND last_heard IS NULL AND name != ?",
                             (name[:40], uid, name[:40]))
        self.sql.execute("INSERT INTO fed_heard (user_id, bot_id, how, at) VALUES (?, ?, ?, ?)"
                         " ON CONFLICT(user_id, bot_id, how) DO UPDATE SET at = MAX(at, excluded.at)",
                         (uid, bot["id"], how, int(msg.get("at") or time.time())))
        place = msg.get("place")
        if isinstance(place, list) and len(place) >= 5 and self.share_places(bot):
            try:
                import places
                places.record(self.db, key, float(place[0]), float(place[1]), f"via {bot['tag']}",
                              place[2] if isinstance(place[2], (int, float)) else None, at=int(place[4]))
            except Exception as exc:
                self.log(f"   federation: place from {bot['tag']}: {exc}")
        if how == "meshcore":
            self.hand_over(uid, key, bot)

    HANDOVER_KINDS = ("relay", "receipt", "room")

    def hand_over(self, uid: int, key: str, bot: dict) -> int:
        """Someone parked here was just heard by a peer's radio, and that
        peer is now where they're reached (route): send it their waiting
        relays, receipts and room posts, oldest first, and cancel them here.
        Each keeps its original time ("12/9 2:25p ...")."""
        if self.engine is None or key.startswith("lxmf:"):
            return 0
        if not self.sql.execute("SELECT parked FROM users WHERE id = ?", (uid,)).fetchone()[0]:
            return 0  # not parked: this radio still has a go
        peer = self.route(key)
        if peer is None or peer["id"] != bot["id"]:
            return 0
        q = ",".join("?" * len(self.HANDOVER_KINDS))
        rows = self.sql.execute(
            "SELECT d.id, m.text, COALESCE(m.log_kind, m.kind), m.created_at, a.addr, a.name, a.receipts, u.name"
            " FROM deliveries d JOIN messages m ON m.id = d.message_id JOIN users u ON u.id = d.recipient_id"
            " LEFT JOIN users a ON a.id = m.author_id"
            f" WHERE d.recipient_id = ? AND d.transport = 'meshcore' AND d.state IN ('queued', 'parked')"
            f" AND COALESCE(m.log_kind, m.kind) IN ({q}) ORDER BY d.priority, d.id",
            (uid, *self.HANDOVER_KINDS)).fetchall()
        if not rows:
            return 0
        from delivery import short_time
        late = self.db.get_int("delivery", "late_after_s", 300)
        now = time.time()
        for did, text, kind, created, akey, aname, rec, uname in rows:
            if late > 0 and now - created > late:
                text = short_time(created) + " " + text
            self.send_dm(bot, key, uname, [text], kind,
                         author_key=akey if kind == "relay" else None,
                         author_name=aname if kind == "relay" else None,
                         receipts=bool(rec) if kind == "relay" else False)
            self.sql.execute("UPDATE deliveries SET state = 'cancelled', last_error = ? WHERE id = ?",
                             (f"handed to {bot['tag']}"[:200], did))
        self.log(f"   federation: {len(rows)} waiting message(s) for {rows[0][7]} handed to {bot['tag']}"
                 f" (heard there)")
        self.db.event("queue", "sys", peer_name=rows[0][7], peer_key=key[:12],
                      text=f"{len(rows)} waiting handed to {bot['tag']}", info={"via": bot["tag"]})
        return len(rows)

    def heard_by(self, user_id: int) -> list[tuple[str, str, int]]:
        """[(peer tag, how, at)] newest first: who else heard this person."""
        return self.sql.execute(
            "SELECT b.tag, h.how, h.at FROM fed_heard h JOIN bots b ON b.id = h.bot_id"
            " WHERE h.user_id = ? AND b.trust = 'peer' ORDER BY h.at DESC", (user_id,)).fetchall()


    # ---------- relays (M3) ----------

    def user_id(self, key: str, name: str | None = None) -> int | None:
        """users.id for a key, made (a guest) if new."""
        if not _key_ok(key):
            return None
        if key.startswith("lxmf:"):
            self.sql.execute("INSERT INTO users (kind, lxmf_hash, name, role) VALUES ('lxmf', ?, ?, 'guest')"
                             " ON CONFLICT(lxmf_hash) DO NOTHING", (key[5:], name or key[5:17]))
        else:
            self.sql.execute("INSERT INTO users (kind, pubkey, name, role) VALUES ('meshcore', ?, ?, 'guest')"
                             " ON CONFLICT(pubkey) DO NOTHING", (key, name or key[:12]))
        row = self.sql.execute("SELECT id FROM users WHERE addr = ?", (key,)).fetchone()
        return row[0] if row else None

    def where(self, key: str) -> tuple[dict | None, int, str]:
        """(peer or None = here, when heard, how we know) for a MeshCore key."""
        if self.sql is None or len(key or "") != 64:
            return None, 0, "here"
        row = self.sql.execute("SELECT id, last_heard FROM users WHERE pubkey = ?", (key,)).fetchone()
        if row is None:
            return None, 0, "here"
        uid, here = row[0], row[1] or 0
        adv = self.sql.execute("SELECT MAX(last_advert) FROM contacts_seen WHERE pubkey = ?",
                               (key,)).fetchone()[0] or 0
        here = max(here, adv)
        best, best_at, how = None, here, "here"
        for tag, h, at in self.heard_by(uid):
            if h in ("meshcore", "rns-radio") and at > best_at:
                best, best_at, how = self.peer(tag), at, f"heard by {tag}"
            break  # newest first
        o = self.sql.execute(
            "SELECT b.tag, m.created_at FROM messages m JOIN bots b ON b.id = m.origin_bot_id"
            " WHERE m.author_id = ? AND b.trust = 'peer' ORDER BY m.created_at DESC LIMIT 1", (uid,)).fetchone()
        if o and o[1] > best_at:
            best, best_at, how = self.peer(o[0]), o[1], f"wrote via {o[0]}"
        return best, best_at, how

    def route(self, key: str) -> dict | None:
        """The peer that should deliver to this person, or None (this bot)."""
        if not key or key.startswith("lxmf:") or not self.peers():
            return None  # LXMF people: over the internet, from here
        return self.where(key)[0]

    def send_dm(self, peer: dict, to_key: str, to_name: str, texts: list[str], kind: str,
                author_key: str | None = None, author_name: str | None = None,
                receipts: bool = False, expires_at: int | None = None) -> str | None:
        self.log(f"   federation: {kind} for {to_name} -> {peer['tag']} ({len(texts)} part(s))")
        extra = {"expires_at": int(expires_at)} if expires_at else {}
        return self.send(peer["id"], "DM", to_key=to_key, to_name=to_name, texts=texts, kind=kind,
                         author_key=author_key, author_name=author_name, receipts=int(bool(receipts)), **extra)

    def _dm(self, bot: dict, msg: dict) -> None:
        to_key, texts = str(msg.get("to_key") or ""), [str(t) for t in (msg.get("texts") or []) if t]
        kind = msg.get("kind") if msg.get("kind") in self.HANDOVER_KINDS + ("playback", "webcode", "report") else "relay"
        if kind == "webcode" and int(msg.get("expires_at") or 0) <= time.time():
            self.log(f"   federation: web code from {bot['tag']} for {msg.get('to_name')} came too late, dropped")
            return
        if not _key_ok(to_key) or not texts or self.engine is None:
            self.log(f"   federation: DM from {bot['tag']} not deliverable here (to {to_key[:12]!r})")
            return
        author = None
        if msg.get("author_key") and _key_ok(str(msg["author_key"])):
            author = self.user_id(str(msg["author_key"]), str(msg.get("author_name") or ""))
            if author and msg.get("receipts") is not None:  # their own setting, from their bot
                self.sql.execute("UPDATE users SET receipts = ? WHERE id = ?", (int(bool(msg["receipts"])), author))
        n = self.engine.enqueue_many(to_key, str(msg.get("to_name") or to_key[:12]), texts, kind,
                                     author_id=author if kind == "relay" else None, origin_bot_id=bot["id"])
        if kind == "webcode":  # a code DM that can't go out in time isn't sent late
            self.sql.execute("UPDATE messages SET expires_at = ? WHERE log_kind = 'webcode' AND text = ?",
                             (int(msg["expires_at"]), texts[0]))
        self.log(f"   federation: {kind} from {bot['tag']} for {msg.get('to_name')}: {n} queued here")
        self.db.event("relay" if kind == "relay" else "fed", "in", peer_name=msg.get("to_name"),
                      peer_key=to_key[:12], text=None, transport="lxmf",
                      info={"via": bot["tag"], "kind": kind, "parts": len(texts),
                            "from": msg.get("author_name")})


    # ---------- web codes that work on every bot of the group ----------

    def _wcode(self, bot: dict, msg: dict) -> None:
        if not self.same_group(bot):
            return
        import webauth
        addr = str(msg.get("addr") or "")
        uid = self.user_id(addr, str(msg.get("name") or "")) if _key_ok(addr) else None
        ok = uid is not None and webauth.take_shared_code(self.db, uid, str(msg.get("purpose") or ""),
                                                          str(msg.get("code") or ""),
                                                          int(msg.get("expires_at") or 0))
        self.log(f"   federation: {msg.get('purpose')} code for {msg.get('name')} from {bot['tag']}: "
                 + ("works here too" if ok else "not taken (expired or bad)"))

    def _wcode_used(self, bot: dict, msg: dict) -> None:
        if not self.same_group(bot):
            return
        import webauth
        addr = str(msg.get("addr") or "")
        row = self.sql.execute("SELECT id FROM users WHERE addr = ?", (addr,)).fetchone() if _key_ok(addr) else None
        if row:
            n = webauth.code_used_elsewhere(self.db, row[0], str(msg.get("purpose") or ""),
                                            int(msg.get("at") or time.time()))
            if n:
                self.log(f"   federation: {msg.get('purpose')} code used on {bot['tag']}: stopped here")


def _key_ok(key: str) -> bool:
    return len(key or "") == 64 or (key.startswith("lxmf:") and len(key) == 37)


def _ago(s: float) -> str:
    s = int(s)
    if s < 120:
        return f"{s}s"
    if s < 7200:
        return f"{s // 60}m"
    if s < 172800:
        return f"{s // 3600}h"
    return f"{s // 86400}d"
