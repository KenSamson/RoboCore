"""Round-robin delivery engine for MeshCore DMs and LXMF (spec section 6).

Every DM the bot sends goes through here:

    engine.enqueue(key, name, text, "reply")   -> queued in robocore.db

`key` is a MeshCore public key (64 hex) or 'lxmf:' + an LXMF address
(users.addr). MeshCore deliveries are sent by `engine.run(mc)` (below);
LXMF deliveries by `engine.lxmf_step()`, called every second by the
listener whether or not the radio is connected (see "LXMF" further down).

MeshCore:

- **One in flight per person, in order.** The next message to Bob goes only
  after the current one is ACKed (or given up). Order within a person's
  queue: priority, then queue order.
- **Round-robin across people.** Each tick (`[delivery] tick_ms`) at most one
  packet goes on air: a due retry first, else the head of the queue of the
  *next* person in the ring (among those whose waiting message has the best
  priority) who has nothing in flight. At most `max_inflight` people wait on
  an ACK at once. A 100-message backlog to one person never holds up a reply
  to someone else.
- **Retry ladder** (as before): send -> `retry_after_s` -> resend on the same
  route -> `flood_after_s` -> path reset + flood -> `park_after_s` -> noack.
  The same timestamp is used on every attempt, so the receiver can drop
  copies; an ACK to any attempt counts.
- **Parking.** After a noack the person is parked (`users.parked`): their
  messages wait until they are heard again (a DM, an advert, a late ACK),
  then resume where they left off. Old command replies are dropped instead
  of sent late (`stale_reply_s`). `[delivery] park = no` drops just the
  failed message instead.
- **Survives restarts.** Queue, attempts, timestamps and ACK codes are in the
  database; a restart carries on with the same ladder.
- **Expiry.** Undelivered messages expire after `ttl_days`.
- **Late messages show when they were written.** A message first sent
  more than `late_after_s` (5 min) after it was queued goes out with its
  queue time as the timestamp (the app shows that) and with the time in
  front of the text: `12/9 2:25p Report: ...`. Playback lines carry
  their own times and are left alone.

LXMF: one message in flight per person, in order, no airtime ticks, no
byte limit (a playback's parts go as one message). The answer is handed to
lxmf_bot.py through lxmf_queue (deliveries.lxmf_row); lxmf_bot sends it
direct only (spec §10.1: nothing left at the propagation node). 'delivered'
counts ('node' too, from older rows); 'failed' parks the person like a
MeshCore noack (next_try_at = when parked), and they resume when they next
message the bot or their app announces (users.last_heard after parking).

Log lines keep their old shape (`OUT reply ... sent direct ack=..`,
`OUT retry`, `IN ack`, `OUT noack`), plus `queue` events for parked /
resumed / expired.
"""
from __future__ import annotations

import asyncio
import contextlib
import math
import time
import uuid

from meshcore import EventType

import lxmfq

# what the log calls it -> (messages.kind, priority; 0 goes first)
KINDS = {
    "reply": ("reply", 0),
    "receipt": ("receipt", 0),
    "welcome": ("system", 1),
    "dm": ("dm", 1),
    "relay": ("dm", 1),
    "room": ("room", 2),
    "playback": ("playback", 2),
    "report": ("system", 3),
    "reboot-notice": ("system", 3),
    "webcode": ("reply", 0),   # a one-time web code (webauth.py): first in line
    "expiry": ("system", 2),   # "your message to X expired" (never itself warned about)
}
NOTICE_KINDS = ("relay", "dm", "room")   # an expired one of these tells its author
MAX_ATTEMPT = 2   # attempt numbers 0 (first), 1 (same route), 2 (flood)
ACTIVE = ("queued", "inflight", "parked")
NO_LATE_PREFIX = {"playback"}   # these carry their own times
LXMF_BATCH = 60                  # playback parts joined into one LXMF message, at most
LXMF = "lxmf:"


def is_lxmf(key: str | None) -> bool:
    return bool(key) and key.startswith(LXMF) and lxmfq.is_addr(key[len(LXMF):])


def valid_key(key: str | None) -> bool:
    return bool(key) and (len(key) == 64 or is_lxmf(key))


def short_time(ts: int) -> str:
    """12/9 2:25p (local time) - compact, for message text."""
    t = time.localtime(ts)
    h = t.tm_hour % 12 or 12
    return f"{t.tm_mon}/{t.tm_mday} {h}:{t.tm_min:02d}{'a' if t.tm_hour < 12 else 'p'}"


def fit(text: str, limit: int) -> str:
    """Cut text to `limit` UTF-8 bytes, ending in '...' if cut."""
    if len(text.encode("utf-8")) <= limit:
        return text
    out = text.encode("utf-8")[:max(0, limit - 3)].decode("utf-8", "ignore")
    return out.rstrip() + "..."


# ---------- airtime (spec 6: the budget; owner's ask 2026-12-10: per person too) ----------

WINDOW_S = 600   # budgets are seconds of transmit time per 10 minutes


def lora_airtime(nbytes: int, sf: int = 7, bw_khz: float = 62.5, cr: int = 5, preamble: int = 8) -> float:
    """Seconds on air for one LoRa packet (Semtech's formula; explicit
    header, CRC on). cr is the 4/x denominator (5 = 4/5)."""
    tsym = (2 ** sf) / (bw_khz * 1000)
    de = 1 if tsym > 0.016 else 0
    n = math.ceil((8 * nbytes - 4 * sf + 28 + 16) / (4 * (sf - 2 * de))) * (max(5, min(8, cr)) - 4 + 4)
    return (preamble + 4.25) * tsym + (8 + max(n, 0)) * tsym


def dm_bytes(text: str) -> int:
    """A MeshCore DM's packet size: header, hashes and MAC, plus the
    encrypted timestamp, flags and text padded to 16 bytes."""
    body = 5 + len((text or "").encode("utf-8"))
    return 8 + 16 * math.ceil(body / 16)


class DeliveryEngine:
    def __init__(self, db, log, msglog):
        self.db = db
        self.log = log
        self.msglog = msglog          # msglog(direction, kind, peer, key, text, info)
        self.mc = None
        self.codes: dict[str, int] = {}                      # ack code -> delivery id
        self.early: dict[str, tuple[float, object]] = {}     # ACK seen before MSG_SENT
        self.last_rid = 0              # ring position (last recipient served)
        self.last_send = 0.0           # monotonic time of the last packet
        self.last_house = 0.0          # last expiry/cleanup run
        self.wake: asyncio.Event | None = None
        self.on_room_done = None       # callback(message_id) when a room post has settled
        self.on_relay = None           # callback(delivery row, 'held'|'acked') for relays
        self.ensure_contact = None     # async (pubkey) -> bool: put them on the radio if missing
        self.last_lxmf_house = 0.0
        self.radio_text = lambda t: t    # how a text looks by radio (the listener sets statrep.radio_text)
        self.last_lxmf_wake = 0.0
        self.spent: list[tuple[float, float, int | None]] = []   # (time, seconds, recipient id)
        self.over = False              # the radio is over its budget (logged when it changes)
        self.load_settings()

    # ---------- settings ----------

    def load_settings(self) -> None:
        g = self.db.get_int
        self.tick = max(200, g("delivery", "tick_ms", 1500)) / 1000
        self.max_inflight = max(1, g("delivery", "max_inflight", 3))
        self.waits = [g("delivery", "retry_after_s", 30),
                      g("delivery", "flood_after_s", 30),
                      g("delivery", "park_after_s", 30)]
        self.ttl_s = g("delivery", "ttl_days", 7) * 86400
        self.park = self.db.get_bool("delivery", "park", True)
        self.stale_reply_s = g("delivery", "stale_reply_s", 900)
        self.keep_done_s = g("delivery", "keep_done_h", 48) * 3600
        self.late_after_s = g("delivery", "late_after_s", 300)
        self.max_bytes = g("messages", "max_reply", 150)
        # spec 10.1: the radio is only used for people it heard lately
        self.near_s = max(0, g("federation", "near_h", 24)) * 3600
        self.budget_s = max(0, g("delivery", "airtime_s_per_10min", 60))
        self.person_s = max(0, g("delivery", "airtime_person_s_per_10min", 20))
        self.radio = (7, 62.5, 5)
        try:
            row = self.sql.execute("SELECT sf, bw_khz, cr FROM radios WHERE id = ?", (self.db.radio_id,)).fetchone() \
                if self.sql is not None and self.db.radio_id else None
            if row and all(row):
                self.radio = (int(row[0]), float(row[1]), int(row[2]))
        except Exception:
            pass

    # ---------- airtime ----------

    def spend(self, text: str = "", uid: int | None = None, seconds: float | None = None) -> float:
        """Count one packet this radio sent (a DM to uid, or a channel post)."""
        sec = seconds if seconds is not None else lora_airtime(dm_bytes(text), *self.radio)
        self.spent.append((time.time(), sec, uid))
        return sec

    def _window(self) -> list:
        cut = time.time() - WINDOW_S
        self.spent = [x for x in self.spent if x[0] >= cut]
        return self.spent

    def airtime_used(self, uid: int | None = None) -> float:
        """Seconds sent in the last 10 minutes: the radio's, or to one person."""
        return sum(s for _, s, u in self._window() if uid is None or u == uid)

    def person_limit(self, uid: int) -> int:
        """A person's budget: [user:<key>] airtime_s if the owner set one, else
        [delivery] airtime_person_s_per_10min. 0 = no limit."""
        row = self.sql.execute("SELECT pubkey FROM users WHERE id = ?", (uid,)).fetchone()
        if row and row[0]:
            own = self.db.get(f"user:{row[0][:12].lower()}", "airtime_s")
            if own not in (None, ""):
                try:
                    return max(0, int(own))
                except ValueError:
                    pass
        return self.person_s

    def airtime_by_person(self) -> dict[int, float]:
        out: dict = {}
        for _, s, u in self._window():
            if u is not None:
                out[u] = out.get(u, 0) + s
        return out

    def settings_text(self) -> str:
        return (f"tick={self.tick:g}s inflight={self.max_inflight} "
                f"acks={'/'.join(str(w) for w in self.waits)}s "
                f"park={'yes' if self.park else 'no'}")

    @property
    def sql(self):
        return self.db.state

    @contextlib.contextmanager
    def tx(self):
        """A transaction (the connection is in autocommit mode)."""
        self.sql.execute("BEGIN")
        try:
            yield
        except BaseException:
            self.sql.execute("ROLLBACK")
            raise
        self.sql.execute("COMMIT")

    # ---------- queueing ----------

    def enqueue(self, pubkey: str, name: str, text: str, kind: str,
                priority: int | None = None, request_id: int | None = None,
                author_id: int | None = None) -> bool:
        """Queue one DM. False if it can't be queued (no DB, no full key):
        the caller then sends it directly."""
        return self.enqueue_many(pubkey, name, [text], kind, priority, request_id,
                                 author_id) == 1

    def user_id(self, pubkey: str, name: str) -> int | None:
        """users.id for a MeshCore key or 'lxmf:<address>' (adds a guest row if new)."""
        if is_lxmf(pubkey):
            h = pubkey[len(LXMF):]
            self.sql.execute(
                "INSERT INTO users (kind, lxmf_hash, name, role) VALUES ('lxmf', ?, ?, 'guest')"
                " ON CONFLICT(lxmf_hash) DO NOTHING", (h, name or h[:12]))
            return self.sql.execute("SELECT id FROM users WHERE lxmf_hash = ?", (h,)).fetchone()[0]
        self.sql.execute(
            "INSERT INTO users (kind, pubkey, name, role) VALUES ('meshcore', ?, ?, 'guest')"
            " ON CONFLICT(pubkey) DO NOTHING", (pubkey, name or pubkey[:12]))
        return self.sql.execute("SELECT id FROM users WHERE pubkey = ?",
                                (pubkey,)).fetchone()[0]

    def enqueue_many(self, pubkey: str, name: str, texts: list[str], kind: str,
                     priority: int | None = None, request_id: int | None = None,
                     author_id: int | None = None, origin_bot_id: int | None = None) -> int:
        """Queue several DMs to one person, in order, in one transaction.
        Returns how many were queued (0 = none: no DB or no full key)."""
        if self.sql is None or not valid_key(pubkey) or not texts:
            return 0
        lx = is_lxmf(pubkey)
        mkind, prio = KINDS.get(kind, ("dm", 1))
        if priority is not None:
            prio = priority
        now = int(time.time())
        try:
            with self.tx():
                uid = self.user_id(pubkey, name)
                for text in texts:
                    mid = uuid.uuid4().hex
                    self.sql.execute(
                        "INSERT INTO messages (id, kind, log_kind, author_id, author_label, text,"
                        " priority, request_id, created_at, expires_at, origin_bot_id)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (mid, mkind, kind, author_id, "bot" if author_id is None else None,
                         text, prio, request_id, now, now + self.ttl_s, origin_bot_id))
                    self.sql.execute(
                        "INSERT INTO deliveries (message_id, recipient_id, transport, radio_id,"
                        " priority, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                        (mid, uid, "lxmf" if lx else "meshcore",
                         None if lx else self.db.radio_id, prio, now))
        except Exception as exc:
            self.db._fail("queue", exc)
            return 0
        if self.wake is not None:
            self.wake.set()
        return len(texts)

    def enqueue_room(self, room_id: int, seq: int, text: str, author_id: int | None,
                     author_label: str, recipients: list[int], ttl_s: int | None = None) -> int:
        """Queue one room post to members (user ids), one delivery each.
        Reuses the post's message row if it's still there (catch-up)."""
        if self.sql is None or not recipients:
            return 0
        now = int(time.time())
        mkind, prio = KINDS["room"]
        try:
            with self.tx():
                row = self.sql.execute("SELECT id FROM messages WHERE room_id = ? AND room_seq = ?",
                                       (room_id, seq)).fetchone()
                if row:
                    mid = row[0]
                else:
                    mid = uuid.uuid4().hex
                    self.sql.execute(
                        "INSERT INTO messages (id, kind, log_kind, author_id, author_label, room_id,"
                        " room_seq, text, priority, created_at, expires_at)"
                        " VALUES (?, ?, 'room', ?, ?, ?, ?, ?, ?, ?, ?)",
                        (mid, mkind, author_id, author_label, room_id, seq, text, prio, now,
                         now + (ttl_s or self.ttl_s)))
                for uid in recipients:  # each by their own transport
                    self.sql.execute(
                        "INSERT INTO deliveries (message_id, recipient_id, transport, radio_id,"
                        " priority, created_at)"
                        " SELECT ?, id, CASE kind WHEN 'lxmf' THEN 'lxmf' ELSE 'meshcore' END,"
                        " CASE kind WHEN 'lxmf' THEN NULL ELSE ? END, ?, ? FROM users WHERE id = ?",
                        (mid, self.db.radio_id, prio, now, uid))
        except Exception as exc:
            self.db._fail("queue room", exc)
            return 0
        if self.wake is not None:
            self.wake.set()
        return len(recipients)

    def _room_progress(self, d: dict) -> None:
        """After a room delivery settles: once none of the post's deliveries
        is still queued or in flight, hand it to on_room_done (once)."""
        if not d.get("room_id") or self.on_room_done is None:
            return
        try:
            pending = self.sql.execute(
                "SELECT 1 FROM deliveries WHERE message_id = ? AND state IN ('queued', 'inflight')"
                " LIMIT 1", (d["message_id"],)).fetchone()
            if pending:
                return
            n = self.sql.execute("UPDATE messages SET reported_at = unixepoch()"
                                 " WHERE id = ? AND reported_at IS NULL",
                                 (d["message_id"],)).rowcount
            if n:
                self.on_room_done(d["message_id"])
        except Exception as exc:
            self.db._fail("room progress", exc)

    def _relay_event(self, d: dict, event: str) -> None:
        if d.get("kind") == "relay" and self.on_relay is not None:
            try:
                self.on_relay(d, event)
            except Exception as exc:
                self.db._fail("relay notice", exc)

    def cancel(self, pubkey: str, kind: str) -> int:
        """Cancel someone's waiting messages of one kind (e.g. playback);
        one already in flight finishes. Returns how many were cancelled."""
        if self.sql is None:
            return 0
        with self.tx():
            n = self.sql.execute(
                "UPDATE deliveries SET state = 'cancelled', last_error = 'stopped'"
                " WHERE state IN ('queued', 'parked') AND recipient_id ="
                "  (SELECT id FROM users WHERE addr = ?)"
                " AND message_id IN (SELECT id FROM messages WHERE log_kind = ?)",
                (pubkey, kind)).rowcount
            self.sql.execute(
                "UPDATE playback_requests SET state = 'stopped', finished_at = unixepoch()"
                " WHERE state IN ('queued', 'sending') AND user_id ="
                "  (SELECT id FROM users WHERE addr = ?)", (pubkey,))
        return n

    # ---------- the loop ----------

    async def run(self, mc) -> None:
        """Send until cancelled (one call per radio connection)."""
        self.mc = mc
        self.wake = asyncio.Event()
        self.restore()
        while True:
            try:
                await asyncio.wait_for(self.wake.wait(), timeout=self.tick)
            except asyncio.TimeoutError:
                pass
            self.wake.clear()
            try:
                await self.step()
            except Exception as exc:
                self.log(f"delivery error: {exc}")

    def restore(self) -> None:
        """After a (re)start: re-arm ACK codes of messages still in flight."""
        self.codes.clear()
        if self.sql is None:
            return
        try:
            rows = self.sql.execute(
                "SELECT id, ack_codes FROM deliveries WHERE state = 'inflight'").fetchall()
            for did, codes in rows:
                for c in (codes or "").split():
                    self.codes[c] = did
            n = self.sql.execute("SELECT count(*) FROM deliveries WHERE state IN "
                                 "('queued', 'inflight', 'parked')").fetchone()[0]
            if n:
                self.log(f"delivery: {n} message(s) waiting from before, {len(rows)} in flight")
        except Exception as exc:
            self.db._fail("queue restore", exc)

    async def step(self) -> None:
        if self.sql is None or self.mc is None:
            return
        now = time.time()
        if now - self.last_house >= 60:
            self.last_house = now
            self.housekeeping()
        wait = self.tick - (time.monotonic() - self.last_send)
        if wait > 0:  # one packet per tick
            asyncio.get_running_loop().call_later(wait, self.wake.set)
            return
        due = self.sql.execute(
            "SELECT id FROM deliveries WHERE state = 'inflight' AND transport = 'meshcore'"
            " AND next_try_at <= ? ORDER BY next_try_at LIMIT 1", (now,)).fetchone()
        if due:
            await self.timed_out(due[0])
            return
        did = self.pick()
        if did is not None:
            await self.send(did)

    def pick(self) -> int | None:
        """Head of the queue of the next person in the ring."""
        inflight = self.sql.execute(
            "SELECT count(*) FROM deliveries WHERE state = 'inflight' AND transport = 'meshcore'"
        ).fetchone()[0]
        if inflight >= self.max_inflight:
            return None
        ready = self.sql.execute(
            # CROSS JOIN: start from the (few) queued deliveries, not all users
            "SELECT d.recipient_id, MIN(d.priority) FROM deliveries d"
            " CROSS JOIN users u ON u.id = d.recipient_id"
            " WHERE d.state = 'queued' AND d.transport = 'meshcore' AND u.parked = 0"
            "  AND NOT EXISTS (SELECT 1 FROM deliveries x WHERE x.recipient_id = d.recipient_id"
            "                  AND x.state = 'inflight')"
            " GROUP BY d.recipient_id ORDER BY d.recipient_id").fetchall()
        if not ready:
            return None
        # airtime budget: replies, receipts and web codes (priority 0) always
        # go; everything else waits while the radio, or that person, is over
        used = self.airtime_used()
        over = bool(self.budget_s) and used >= self.budget_s
        if over != self.over:
            self.over = over
            self.log(f"airtime: {used:.0f}s of {self.budget_s}s in 10 min: "
                     + ("over budget, only replies go until it drops" if over else "back under budget"))
            self.db.event("queue", "sys", text=f"airtime {'over' if over else 'under'} budget ({used:.0f}s)")
        if over:
            ready = [(r, p) for r, p in ready if p == 0]
        else:
            per = self.airtime_by_person()
            keep = []
            for r, p in ready:
                lim = self.person_limit(r) if p and r in per else 0
                if not p or not lim or per[r] < lim:
                    keep.append((r, p))
            ready = keep
        if not ready:
            return None
        best = min(p for _, p in ready)
        ring = [rid for rid, p in ready if p == best]
        rid = next((r for r in ring if r > self.last_rid), ring[0])
        self.last_rid = rid
        row = self.sql.execute(
            "SELECT id FROM deliveries WHERE recipient_id = ? AND state = 'queued'"
            " AND transport = 'meshcore' ORDER BY priority, id LIMIT 1", (rid,)).fetchone()
        return row[0] if row else None

    def _row(self, did: int) -> dict | None:
        cur = self.sql.execute(
            "SELECT d.id, d.state, d.attempts, d.route, d.sent_ts, d.sent_at, d.ack_codes,"
            " d.recipient_id, d.created_at, d.prefix, d.transport, d.lxmf_row, m.text,"
            " m.id AS message_id, m.room_id, m.room_seq, m.author_id, m.request_id,"
            " COALESCE(m.log_kind, m.kind) AS kind,"
            " u.addr AS pubkey, u.name"
            " FROM deliveries d JOIN messages m ON m.id = d.message_id"
            " JOIN users u ON u.id = d.recipient_id WHERE d.id = ?", (did,))
        r = cur.fetchone()
        return dict(zip([c[0] for c in cur.description], r)) if r else None

    # ---------- sending ----------

    def last_heard_here(self, uid: int, pubkey: str) -> int:
        """When this bot's radio last heard someone: a DM (users.last_heard),
        an advert (contacts_seen) or an ACK (deliveries.delivered_at)."""
        row = self.sql.execute(
            "SELECT MAX(COALESCE((SELECT last_heard FROM users WHERE id = ?), 0),"
            " COALESCE((SELECT MAX(last_advert) FROM contacts_seen WHERE pubkey = ?), 0),"
            " COALESCE((SELECT MAX(delivered_at) FROM deliveries WHERE recipient_id = ?"
            "  AND transport = 'meshcore'), 0))", (uid, pubkey, uid)).fetchone()
        return int(row[0] or 0)

    def _settled(self, d: dict, state: str, **extra) -> None:
        """Log how a delivery ended (spec 22.9a): kept forever in the log DB,
        while the deliveries row is tidied after keep_done_h."""
        try:
            room = None
            if d.get("room_id"):
                r = self.sql.execute("SELECT name FROM rooms WHERE id = ?", (d["room_id"],)).fetchone()
                room = r[0] if r else None
            info = {"state": state, "kind": d.get("kind"), "attempts": d.get("attempts"),
                    "route": d.get("route"), "msg": d.get("message_id")}
            if d.get("created_at"):
                info["wait_s"] = int(time.time() - d["created_at"])
            info.update({k: v for k, v in extra.items() if v is not None})
            self.db.event("delivery", "sys", peer_name=d.get("name"), peer_key=(d.get("pubkey") or "")[:17],
                          room=room, transport=d.get("transport") or "meshcore",
                          info={k: v for k, v in info.items() if v is not None})
        except Exception as exc:
            self.db._fail("delivery event", exc)

    def _park(self, did: int, d: dict, why: str) -> None:
        """Stop sending to this person; everything waits until they're heard."""
        prefix = (d["pubkey"] or "")[:12]
        self._update(did, state="parked", attempts=0, next_try_at=None, last_error=why)
        self._settled(d, "parked", why=why)
        self.sql.execute("UPDATE users SET parked = 1 WHERE id = ?", (d["recipient_id"],))
        waiting = self.sql.execute(
            "SELECT count(*) FROM deliveries WHERE recipient_id = ? AND state IN "
            "('queued', 'parked')", (d["recipient_id"],)).fetchone()[0]
        self.log(f"   {d['name']} parked ({why}): {waiting} message(s) wait until heard again")
        self.db.event("queue", "sys", peer_name=d["name"], peer_key=prefix,
                      text=f"parked {d['name']}: {waiting} waiting ({why})",
                      info={"delivery": did})
        self._relay_event(d, "held")

    async def send(self, did: int) -> None:
        """Send attempt number `attempts` of a delivery (0 = first)."""
        d = self._row(did)
        if d is None:
            return
        mc = self.mc
        n = d["attempts"]
        prefix = d["pubkey"][:12]
        contact = mc.get_contact_by_key_prefix(prefix)
        if contact is None and self.ensure_contact is not None:
            try:  # dropped from the radio to make room: put them back
                if await self.ensure_contact(d["pubkey"]):
                    contact = mc.get_contact_by_key_prefix(prefix)
            except Exception as exc:
                self.log(f"-> {d['name']}: couldn't put back on the radio: {exc}")
        name = contact["adv_name"] if contact else d["name"]
        if n == 0 and self.park and self.near_s:
            heard = max(self.last_heard_here(d["recipient_id"], d["pubkey"] or ""),
                        int((contact or {}).get("last_advert") or 0))  # the radio's own record
            if time.time() - heard > self.near_s:  # not near this radio: no airtime
                self._park(did, d, "not heard here in "
                           + (f"{self.near_s // 3600}h" if heard else "ever"))
                self._room_progress(d)
                if self.wake is not None:
                    self.wake.set()
                return
        now = time.time()
        late = (self.late_after_s > 0 and d["kind"] not in NO_LATE_PREFIX
                and now - d["created_at"] > self.late_after_s)
        # On air: an earlier attempt's timestamp; else, if late, the queue
        # time (the app shows it); else now.
        ts = d["sent_ts"] or (d["created_at"] if late else int(now))
        if n == 0:  # a first send (or a resume): decide the prefix
            d["prefix"] = short_time(d["created_at"]) + " " if late else ""
        text = fit((d["prefix"] or "") + self.radio_text(d["text"]), self.max_bytes)
        d["text"] = text
        waited = now - d["sent_at"] if d["sent_at"] else 0
        note, err, r = "", None, None
        if n == MAX_ATTEMPT:
            # Last try: forget the stored route so the radio floods it.
            try:
                rr = await mc.commands.reset_path(d["pubkey"])
                note = "path reset; " if rr.type != EventType.ERROR else \
                    f"path reset FAILED {rr.payload}; "
            except Exception as exc:
                note = f"path reset not possible ({exc}); "
        try:
            r = await mc.commands.send_msg(d["pubkey"], text, timestamp=ts, attempt=n)
        except Exception as exc:
            err = str(exc)
        self.last_send = time.monotonic()
        self.spend(text, d["recipient_id"])
        if r is not None and r.type == EventType.ERROR:
            err = str(r.payload)
        wait = self.waits[min(n, MAX_ATTEMPT)]
        if err is not None:
            # counts as an attempt; the ladder carries on (a late ACK to an
            # earlier attempt still counts)
            self._update(did, state="inflight", attempts=n + 1, sent_ts=ts,
                         sent_at=d["sent_at"] or int(now), next_try_at=math.ceil(now + wait),
                         last_error=err[:200], prefix=d["prefix"])
            self.log(f"-> {name}: send {n + 1} failed: {note}{err}")
            if n == 0:
                self.msglog("OUT", d["kind"], name, prefix, d["text"], f"FAILED {err}")
            else:
                self.msglog("OUT", "retry", name, prefix, d["text"][:60],
                            f"{note}FAILED {err} (attempt {n + 1})")
            return
        p = r.payload or {}
        raw = p.get("expected_ack")
        code = raw.hex() if raw else None
        route = "flood" if p.get("type") == 1 else "direct"
        if not code:  # nothing to wait for
            self._update(did, state="acked", attempts=n + 1, route=route, sent_ts=ts,
                         sent_at=d["sent_at"] or int(now), last_error="no ack code",
                         prefix=d["prefix"])
            self.log(f"-> {name}: {d['text']!r} ({route}, no ack code)")
            self.msglog("OUT", d["kind"] if n == 0 else "retry", name, prefix,
                        d["text"], f"{note}sent {route}")
            return
        codes = ((d["ack_codes"] or "") + " " + code).strip()
        self._update(did, state="inflight", attempts=n + 1, route=route, sent_ts=ts,
                     sent_at=d["sent_at"] or int(now), next_try_at=math.ceil(now + wait),
                     ack_code=code, ack_codes=codes, last_error=None, prefix=d["prefix"])
        self.codes[code] = did
        if n == 0:
            self.log(f"-> {name}: {d['text']!r}")
            self.msglog("OUT", d["kind"], name, prefix, d["text"], f"sent {route} ack={code}")
        else:
            self.log(f"   no ack from {name} after {waited:.0f}s: resent {d['kind']} "
                     f"({note}{route})")
            self.msglog("OUT", "retry", name, prefix, d["text"][:60],
                        f"{note}sent {route} ack={code} (attempt {n + 1}, no ack after "
                        f"{waited:.0f}s)")
        if code in self.early:  # the ACK beat MSG_SENT here
            _, trip = self.early.pop(code)
            self.delivered(did, trip)

    async def timed_out(self, did: int) -> None:
        d = self._row(did)
        if d is None or d["state"] != "inflight":
            return
        if d["attempts"] <= MAX_ATTEMPT:
            await self.send(did)  # attempts = the next attempt number
            return
        # gave up
        waited = time.time() - (d["sent_at"] or time.time())
        prefix = d["pubkey"][:12]
        retries = d["attempts"] - 1
        self.log(f"   NO ack from {d['name']} for {d['kind']} after {retries} retries "
                 f"({waited:.0f}s since first send)")
        self.msglog("OUT", "noack", d["name"], prefix, d["text"][:60],
                    f"no ack for {d['kind']} after {retries} retries, {waited:.0f}s "
                    f"({d['route']}) ack={(d['ack_codes'] or '').replace(' ', ',')}")
        for c in (d["ack_codes"] or "").split():
            self.codes.pop(c, None)
        if self.park:
            # keep the timestamp and codes: a late ACK still counts
            self._park(did, d, "no ack")
        else:
            self._update(did, state="failed", last_error="no ack")
            self._settled(d, "failed", why="no ack")
        self._room_progress(d)
        self.wake.set()

    def _update(self, did: int, **cols) -> None:
        sets = ", ".join(f"{k} = ?" for k in cols)
        with self.tx():
            self.sql.execute(f"UPDATE deliveries SET {sets} WHERE id = ?",
                             (*cols.values(), did))

    # ---------- ACKs and hearing people ----------

    def on_ack(self, code: str, trip) -> None:
        did = self.codes.get(code)
        if did is None:
            if self.sql is not None:  # late ACK for a parked message?
                row = self.sql.execute(
                    "SELECT id FROM deliveries WHERE state = 'parked' AND ack_codes LIKE ?",
                    (f"%{code}%",)).fetchone()
                if row:
                    self.delivered(row[0], trip, late=True)
                    return
            now = time.monotonic()
            for k in [k for k, (t, _) in self.early.items() if now - t > 60]:
                del self.early[k]
            self.early[code] = (now, trip)
            return
        self.delivered(did, trip)

    def delivered(self, did: int, trip, late: bool = False) -> None:
        d = self._row(did)
        if d is None or d["state"] not in ("inflight", "parked"):
            return
        for c in (d["ack_codes"] or "").split():
            self.codes.pop(c, None)
        now = time.time()
        rtt_ms = int(trip) if trip is not None else \
            int((now - (d["sent_at"] or now)) * 1000)
        rtt = f"{trip}ms" if trip is not None else f"~{rtt_ms}ms"
        self._update(did, state="acked", delivered_at=int(now), rtt_ms=rtt_ms,
                     last_error=None)
        self._settled(d, "acked", rtt_ms=rtt_ms, late=True if late else None)
        if d.get("room_id"):  # the member's place in the room moves on
            self.sql.execute(
                "UPDATE room_members SET last_delivered_seq = MAX(last_delivered_seq, ?)"
                " WHERE room_id = ? AND user_id = ?", (d["room_seq"], d["room_id"], d["recipient_id"]))
            self._room_progress(d)
        self._relay_event(d, "acked")
        retries = max(0, d["attempts"] - 1)
        after = (f" after retry {retries}{' (flood)' if retries == MAX_ATTEMPT else ''}"
                 if retries and not late else "")
        if late:
            after = " (late, after giving up)"
        self.log(f"   ack from {d['name']} for {d['kind']}{after} ({rtt})")
        self.msglog("IN", "ack", d["name"], d["pubkey"][:12], d["text"][:60],
                    f"delivered {d['kind']}{after} rtt={rtt} ({d['route']})")
        if late:
            self.heard(d["pubkey"])
        if self.wake is not None:
            self.wake.set()  # the next message to this person can go

    def heard(self, pubkey: str) -> None:
        """Someone was heard (DM, advert, late ACK): resume their messages."""
        if self.sql is None or not pubkey:
            return
        try:
            row = self.sql.execute(
                "SELECT id, name FROM users WHERE addr >= ? AND addr < ? AND parked = 1",
                (pubkey.lower(), pubkey.lower() + "g")).fetchone()
            if not row:
                return
            uid, name = row
            self.resume(uid, name)
        except Exception as exc:
            self.db._fail("queue resume", exc)

    def resume(self, uid: int, name: str, by: str = "heard") -> int:
        cutoff = int(time.time()) - self.stale_reply_s
        with self.tx():
            stale = self.sql.execute(
                "UPDATE deliveries SET state = 'expired', last_error = 'stale reply'"
                " WHERE recipient_id = ? AND state = 'parked' AND created_at < ?"
                "  AND message_id IN (SELECT id FROM messages WHERE kind = 'reply')",
                (uid, cutoff)).rowcount
            back = self.sql.execute(
                "UPDATE deliveries SET state = 'queued', next_try_at = NULL"
                " WHERE recipient_id = ? AND state = 'parked'", (uid,)).rowcount
            self.sql.execute("UPDATE users SET parked = 0 WHERE id = ?", (uid,))
        waiting = self.sql.execute(
            "SELECT count(*) FROM deliveries WHERE recipient_id = ? AND state = 'queued'",
            (uid,)).fetchone()[0]
        self.log(f"   {name} {by}: resumed, {waiting} message(s) to send"
                 + (f", {stale} old repl{'y' if stale == 1 else 'ies'} dropped" if stale else ""))
        self.db.event("queue", "sys", peer_name=name,
                      text=f"resumed {name} ({by}): {waiting} to send, {stale} stale dropped",
                      info={"back": back, "stale": stale})
        if self.wake is not None:
            self.wake.set()
        return waiting

    # ---------- housekeeping and status ----------

    def _expiring(self, now: int) -> list[tuple]:
        """Deliveries about to expire: (transport, recipient name, author id,
        log kind, from another bot)."""
        return self.sql.execute(
            "SELECT d.transport, COALESCE(u.name, b.name, b.tag, '?'), m.author_id,"
            " COALESCE(m.log_kind, m.kind), m.origin_bot_id IS NOT NULL"
            " FROM deliveries d JOIN messages m ON m.id = d.message_id"
            " LEFT JOIN users u ON u.id = d.recipient_id LEFT JOIN bots b ON b.id = d.recipient_bot_id"
            " WHERE d.state IN ('queued', 'inflight', 'parked')"
            " AND m.expires_at IS NOT NULL AND m.expires_at < ?", (now,)).fetchall()

    def expiry_notices(self, rows: list[tuple]) -> int:
        """Count expired messages per recipient (log stats, for the Traffic
        page) and tell each author whose relay/DM/room post expired. An
        expired notice is never itself warned about. Returns notices queued."""
        per: dict = {}
        authors: dict = {}
        for transport, name, author, kind, from_bot in rows:
            per[(transport, name)] = per.get((transport, name), 0) + 1
            if author and kind in NOTICE_KINDS and not from_bot:
                authors.setdefault(author, {}).setdefault(name, 0)
                authors[author][name] += 1
        for (transport, name), k in per.items():
            self.db.count("expired", "out", transport, name, k)
        if str(self.db.get("delivery", "expiry_notice", "yes")).strip().lower() not in ("yes", "on", "1", "true"):
            return 0
        sent = 0
        for author, who in authors.items():
            row = self.sql.execute("SELECT pubkey, lxmf_hash, name FROM users WHERE id = ?", (author,)).fetchone()
            if not row or not (row[0] or row[1]):
                continue
            key = row[0] or LXMF + row[1]
            total = sum(who.values())
            names = ", ".join(f"{n}" + (f" ({c})" if c > 1 else "") for n, c in sorted(who.items()))
            days = max(1, round(self.ttl_s / 86400))
            text = fit(f"{total} message{'s' if total > 1 else ''} not delivered in {days} days, deleted: to {names}",
                       150)
            if self.enqueue(key, row[2], text, "expiry"):
                sent += 1
        return sent

    def housekeeping(self) -> None:
        now = int(time.time())
        rows: list = []
        try:
            with self.tx():
                rows = self._expiring(now)
                gone = self.sql.execute(
                    "UPDATE deliveries SET state = 'expired', last_error = 'ttl'"
                    " WHERE state IN ('queued', 'inflight', 'parked') AND message_id IN"
                    " (SELECT id FROM messages WHERE expires_at IS NOT NULL AND expires_at < ?)",
                    (now,)).rowcount
                self.sql.execute(
                    "DELETE FROM deliveries WHERE state IN ('acked', 'failed', 'expired',"
                    " 'cancelled') AND created_at < ?", (now - self.keep_done_s,))
                # playback requests with nothing left to send are done
                self.sql.execute(
                    "UPDATE playback_requests SET state = 'done', finished_at = ?"
                    " WHERE state IN ('queued', 'sending') AND NOT EXISTS"
                    " (SELECT 1 FROM messages m JOIN deliveries d ON d.message_id = m.id"
                    "  WHERE m.request_id = playback_requests.id"
                    "  AND d.state IN ('queued', 'inflight', 'parked'))", (now,))
                self.sql.execute(
                    "DELETE FROM messages WHERE created_at < ? AND NOT EXISTS"
                    " (SELECT 1 FROM deliveries d WHERE d.message_id = messages.id)",
                    (now - self.keep_done_s,))
            if gone:
                notes = self.expiry_notices(rows)
                self.log(f"delivery: {gone} message(s) expired undelivered" + (f", {notes} sender(s) told" if notes else ""))
                self.db.event("queue", "sys", text=f"{gone} expired undelivered (ttl)")
                self.db.event("delivery", "sys", transport="", info={"state": "expired", "n": gone})
        except Exception as exc:
            self.db._fail("queue housekeeping", exc)

    def summary(self) -> list[tuple[str, int, int, int, int]]:
        """(name, queued, inflight, parked-messages, person parked) per person."""
        if self.sql is None:
            return []
        return self.sql.execute(
            "SELECT u.name, SUM(d.state = 'queued'), SUM(d.state = 'inflight'),"
            " SUM(d.state = 'parked'), MAX(u.parked)"
            " FROM deliveries d JOIN users u ON u.id = d.recipient_id"
            " WHERE d.state IN ('queued', 'inflight', 'parked')"
            " GROUP BY u.id ORDER BY u.name COLLATE NOCASE").fetchall()

    def parked_people(self) -> list[tuple[int, str, str]]:
        if self.sql is None:
            return []
        return self.sql.execute(
            "SELECT id, name, addr FROM users WHERE parked = 1 ORDER BY name").fetchall()

    # ---------- LXMF ----------

    def lxmf_step(self) -> None:
        """Results from lxmf_bot first, then the next message to each LXMF
        person with nothing in flight. Called every second by the listener,
        radio or not; also does the housekeeping while the radio is away."""
        if self.sql is None:
            return
        now = time.time()
        if self.mc is None and now - self.last_lxmf_house >= 60:
            self.last_lxmf_house = now
            self.housekeeping()
        if now - self.last_lxmf_wake >= 5:
            self.last_lxmf_wake = now
            self.lxmf_wake()
        try:
            done = self.sql.execute(
                "SELECT d.id, q.state FROM deliveries d JOIN lxmf_queue q ON q.id = d.lxmf_row"
                " WHERE d.transport = 'lxmf' AND d.state = 'inflight'"
                " AND q.state IN ('delivered', 'node', 'failed') ORDER BY d.id").fetchall()
        except Exception as exc:
            self.db._fail("lxmf results", exc)
            return
        for did, st in done:
            if st == "failed":
                self._lxmf_failed(did)
            else:  # route stays NULL (direct/flood are MeshCore's); lxmf_queue says which
                self.delivered(did, None)
        ready = self.sql.execute(
            "SELECT d.recipient_id, MIN(d.priority) FROM deliveries d"
            " CROSS JOIN users u ON u.id = d.recipient_id"
            " WHERE d.state = 'queued' AND d.transport = 'lxmf' AND u.parked = 0"
            "  AND NOT EXISTS (SELECT 1 FROM deliveries x WHERE x.recipient_id = d.recipient_id"
            "                  AND x.state = 'inflight' AND x.transport = 'lxmf')"
            " GROUP BY d.recipient_id ORDER BY d.recipient_id LIMIT 20").fetchall()
        for rid, _ in ready:
            try:
                self._lxmf_send(rid)
            except Exception as exc:
                self.log(f"lxmf delivery error: {exc}")

    def _lxmf_send(self, rid: int) -> None:
        row = self.sql.execute(
            "SELECT id FROM deliveries WHERE recipient_id = ? AND state = 'queued'"
            " AND transport = 'lxmf' ORDER BY priority, id LIMIT 1", (rid,)).fetchone()
        if not row:
            return
        d = self._row(row[0])
        if d is None or not is_lxmf(d["pubkey"]):
            self._update(row[0], state="failed", last_error="no LXMF address")
            return
        dids = [d["id"]]
        texts = [d["text"]]
        if d["request_id"]:  # a playback: its waiting parts go as one message
            more = self.sql.execute(
                "SELECT d.id, m.text FROM deliveries d JOIN messages m ON m.id = d.message_id"
                " WHERE d.recipient_id = ? AND d.state = 'queued' AND d.transport = 'lxmf'"
                " AND m.request_id = ? AND d.id != ? ORDER BY d.priority, d.id LIMIT ?",
                (rid, d["request_id"], d["id"], LXMF_BATCH - 1)).fetchall()
            dids += [i for i, _ in more]
            texts += [t for _, t in more]
        now = time.time()
        late = (self.late_after_s > 0 and d["kind"] not in NO_LATE_PREFIX
                and now - d["created_at"] > self.late_after_s)
        prefix = short_time(d["created_at"]) + " " if late else ""
        text = prefix + "\n".join(texts)
        with self.tx():
            qid = lxmfq.put_out(self.sql, d["pubkey"][len(LXMF):], text)
            if qid is None:
                raise RuntimeError("couldn't queue for lxmf_bot")
            for i in dids:
                self.sql.execute(
                    "UPDATE deliveries SET state = 'inflight', attempts = attempts + 1, route = NULL,"
                    " sent_at = COALESCE(sent_at, ?), sent_ts = ?, lxmf_row = ?, prefix = ?,"
                    " next_try_at = NULL, last_error = NULL WHERE id = ?",
                    (int(now), int(now), qid, prefix, i))
        key = d["pubkey"][len(LXMF):len(LXMF) + 12]
        parts = f" ({len(dids)} parts)" if len(dids) > 1 else ""
        self.log(f"-> {d['name']} (lxmf){parts}: {text[:100]!r}")
        self.msglog("OUT", d["kind"], d["name"], "lxmf:" + key, text, f"lxmf queued row={qid}{parts}")

    def lxmf_wake(self) -> None:
        """Parked LXMF people heard since they were parked (lxmf_bot sets
        last_heard on their announces): resume them."""
        try:
            rows = self.sql.execute(
                "SELECT u.id, u.name FROM users u WHERE u.kind = 'lxmf' AND u.parked = 1"
                " AND u.last_heard > COALESCE((SELECT MAX(d.next_try_at) FROM deliveries d"
                "  WHERE d.recipient_id = u.id AND d.state = 'parked'), 0)").fetchall()
        except Exception as exc:
            self.db._fail("lxmf wake", exc)
            return
        for uid, name in rows:
            self.resume(uid, name, by="announce")

    def _lxmf_failed(self, did: int) -> None:
        d = self._row(did)
        if d is None or d["state"] != "inflight":
            return
        key = (d["pubkey"] or "")[:17]
        self.log(f"   NOT delivered to {d['name']} over LXMF (direct failed)")
        self.msglog("OUT", "noack", d["name"], key, d["text"][:60], f"lxmf failed ({d['kind']})")
        self._settled(d, "parked" if self.park else "failed", why="lxmf failed")
        if self.park:
            self._update(did, state="parked", attempts=0, lxmf_row=None, last_error="lxmf failed",
                         next_try_at=int(time.time()))  # when parked: heard after this resumes
            self.sql.execute("UPDATE users SET parked = 1 WHERE id = ?", (d["recipient_id"],))
            waiting = self.sql.execute(
                "SELECT count(*) FROM deliveries WHERE recipient_id = ? AND state IN "
                "('queued', 'parked')", (d["recipient_id"],)).fetchone()[0]
            self.log(f"   {d['name']} parked: {waiting} message(s) wait until heard again")
            self.db.event("queue", "sys", peer_name=d["name"], peer_key=key,
                          text=f"parked {d['name']}: {waiting} waiting", transport="lxmf",
                          info={"delivery": did})
            self._relay_event(d, "held")
        else:
            self._update(did, state="failed", last_error="lxmf failed")
        self._room_progress(d)
