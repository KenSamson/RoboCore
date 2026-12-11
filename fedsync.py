"""The replication core: one change log for everything group-wide
(backlog B3 step F1; spec section 23.2).

Each bot numbers its own group-wide changes 1, 2, 3, ... under its own
random origin id ([federation] origin_id). A change is (origin, seq, at,
kind, key, body); `kind` says what it is (later steps add profile.set,
statrep.add, room.post, ...), `key` what it's about. F1 carries them;
what a kind *does* is an applier registered by later steps.

How it flows (only between peers in the same federation group):
- record(kind, key, body): this bot made a change. Refused (None) while
  the clock isn't synced (F0): "last change wins" needs good clocks.
- Every bot keeps, per origin, `high`: all of 1..high are held. SYNC
  {vec: {origin: high}} tells a peer what we hold; it goes after a
  HELLO, after each batch we take in, when a peer comes back, and every
  heartbeat.
- A peer that holds more than our vec says sends the gap: CHANGES
  {changes: [...]} in batches of about BATCH_BYTES, for *any* origin,
  oldest first, within [federation] sync_bytes_per_min per peer. So a
  bot that was off catches up from whoever is up, and a change from One
  reaches Three through Two when One-Three is cut.
- One batch in flight per peer; the next goes when its SYNC answer
  arrives (or after [federation] retry_min).
- Taking a change in is once only ((origin, seq) is the key); a known
  kind's applier runs, an unknown kind is kept (and passed on) all the
  same. `high` moves only over seqs held without a gap.
- The log is trimmed after [federation] log_keep_days (30). A peer
  missing changes older than that can't be caught up from the log: it's
  logged as "too far behind" (step F1a brings it up with a full sync).
"""
from __future__ import annotations

import json
import secrets
import sqlite3
import time

import clock

BATCH_BYTES = 6000          # one CHANGES message, roughly
KINDS_LOGGED = 3            # how many kinds to name in a log line


class FedSync:
    def __init__(self, fed, log=print):
        self.fed = fed
        self.db = fed.db
        self.log = log
        self.appliers: dict = {}            # kind -> fn(change dict) on taking in a change
        self.peer_vec: dict[int, dict] = {}  # bot id -> its last known vec
        self.pending: dict[int, float] = {}  # bot id -> when the batch in flight went
        self.held: set[int] = set()   # peers waiting for their first full sync (SYNC hold): no changes sent
        self.holding = lambda: False  # this bot waits for its first full sync (fedaudit sets it)
        self.spent: dict[int, list] = {}     # bot id -> [(time, bytes)] in the last minute
        self.last_sync: dict[int, float] = {}
        self.behind_told: dict = {}          # (bot id, origin) -> when we asked it to full-sync
        self.now = time.time                 # tests move time
        fed.on("SYNC", self._sync_in)
        fed.on("CHANGES", self._changes_in)
        fed.hello_hooks.append(self._hello)
        fed.step_hooks.append(self.step)
        fed.house_hooks.append(self.trim)

    @property
    def sql(self):
        return self.db.state

    # ---------- this bot ----------

    def origin(self) -> str:
        """This bot's own origin id (random, made once, kept in config)."""
        o = (self.db.get("federation", "origin_id") or "").strip()
        if not o:
            o = secrets.token_hex(8)
            self.db.set("federation", "origin_id", o, "fedsync")
        return o

    def vec(self) -> dict[str, int]:
        return {o: h for o, h in self.sql.execute("SELECT origin, high FROM sync_marks WHERE high > 0")}

    def on_apply(self, kind: str, fn) -> None:
        """Later steps: what taking in a change of this kind does here.
        Changes of this kind already held but never applied (they came
        before this bot knew the kind) are applied now, oldest first."""
        self.appliers[kind] = fn
        if self.sql is None:
            return
        rows = self.sql.execute("SELECT origin, seq, at, key, body FROM changes WHERE kind = ? AND applied = 0"
                                " ORDER BY at, origin, seq", (kind,)).fetchall()
        for o, seq, at, key, body in rows:
            try:
                fn({"origin": o, "seq": seq, "at": at, "kind": kind, "key": key, "body": json.loads(body)})
                self.sql.execute("UPDATE changes SET applied = 1 WHERE origin = ? AND seq = ?", (o, seq))
            except Exception as exc:
                self.log(f"   sync: {kind} {key} #{seq} not applied: {exc}")
        if rows:
            self.log(f"   sync: {len(rows)} earlier {kind} change(s) applied")

    def record(self, kind: str, key: str, body: dict) -> int | None:
        """A group-wide change made on this bot: logged with the next seq and
        sent to the peers. None = not recorded (clock not synced, no DB)."""
        if self.sql is None:
            return None
        if not clock.clock_ok():
            self.log(f"   sync: {kind} {key} not shared: clock not synced")
            return None
        o = self.origin()
        for _ in range(5):  # the web process records too: a clash on seq, take the next
            row = self.sql.execute("SELECT max(COALESCE((SELECT high FROM sync_marks WHERE origin = ?1), 0),"
                                   " COALESCE((SELECT max(seq) FROM changes WHERE origin = ?1), 0))", (o,)).fetchone()
            seq = row[0] + 1
            try:
                self.sql.execute("INSERT INTO changes (origin, seq, at, kind, key, body, applied)"
                                 " VALUES (?, ?, ?, ?, ?, ?, 1)",
                                 (o, seq, int(self.now()), kind, key, json.dumps(body, separators=(",", ":"))))
                break
            except sqlite3.IntegrityError:
                continue
        else:
            return None
        self.sql.execute("INSERT INTO sync_marks (origin, high) VALUES (?, ?) ON CONFLICT(origin) DO UPDATE"
                         " SET high = excluded.high, updated_at = unixepoch()", (o, seq))
        for p in self._peers():
            self._send_gap(p)
        return seq

    # ---------- peers ----------

    def _peers(self) -> list[dict]:
        """Peers we replicate with: same group (both have one, ids match)."""
        gid = self.fed.group()[1]
        if not gid:
            return []
        return [p for p in self.fed.peers() if p["group_state"] == "ok" and p["fed_group_id"] == gid]

    def _ok_peer(self, bot: dict) -> bool:
        return any(p["id"] == bot["id"] for p in self._peers())

    def send_sync(self, bot_id: int) -> None:
        self.last_sync[bot_id] = self.now()
        hold = bool(self.holding())
        self.fed.send(bot_id, "SYNC", origin=self.origin(), vec=self.vec(), **({"hold": 1} if hold else {}))

    def _hello(self, bot: dict) -> None:
        if self._ok_peer(bot):
            self.pending.pop(bot["id"], None)
            self.peer_vec.pop(bot["id"], None)   # it may have restarted or been rebuilt: wait for its SYNC
            self.send_sync(bot["id"])

    def step(self) -> None:
        """From fed.step() every second."""
        hb = self.fed.setting("heartbeat_min", 10, 1, 1440) * 60
        retry = self.fed.setting("retry_min", 5, 1, 1440) * 60
        now = self.now()
        for p in self._peers():
            if now - self.last_sync.get(p["id"], 0) >= hb:
                self.send_sync(p["id"])
            if p["id"] in self.pending and now - self.pending[p["id"]] >= retry:
                self.pending.pop(p["id"], None)  # its answer never came: try again
            self._send_gap(p)

    def _budget_left(self, bot_id: int) -> int:
        per_min = self.fed.setting("sync_bytes_per_min", 20000, 1000, 10_000_000)
        now = self.now()
        recent = [(t, n) for t, n in self.spent.get(bot_id, []) if now - t < 60]
        self.spent[bot_id] = recent
        return per_min - sum(n for _, n in recent)

    def _send_gap(self, p: dict) -> None:
        """Send the peer the oldest changes it lacks (one batch, if none is in
        flight and the budget allows)."""
        bid = p["id"]
        if bid in self.pending or bid not in self.peer_vec or bid in self.held:
            return  # waiting for an answer, we don't know what it holds yet, or it waits for a full sync
        left = self._budget_left(bid)
        if left <= 0:
            return
        theirs = self.peer_vec[bid]
        own = (self.sql.execute("SELECT origin_id FROM bots WHERE id = ?", (bid,)).fetchone() or [None])[0]
        batch, size = [], 0
        for o, high in self.vec().items():
            have = theirs.get(o, 0)
            if high <= have or o == own:
                continue  # it has them, or they're its own changes (never send a bot its own back)
            low = self.sql.execute("SELECT min(seq) FROM changes WHERE origin = ?", (o,)).fetchone()[0]
            if low is None or low > have + 1:
                self._too_far_behind(p, o, have, low)
                continue
            for row in self.sql.execute("SELECT origin, seq, at, kind, key, body FROM changes WHERE origin = ?"
                                        " AND seq > ? AND seq <= ? ORDER BY seq", (o, have, high)):
                n = len(row[5]) + len(row[4]) + 40
                if batch and (size + n > min(BATCH_BYTES, left)):
                    break
                batch.append([row[0], row[1], row[2], row[3], row[4], json.loads(row[5])])
                size += n
            if size >= min(BATCH_BYTES, left):
                break
        if not batch:
            return
        self.fed.send(bid, "CHANGES", changes=batch)
        self.pending[bid] = self.now()
        self.spent.setdefault(bid, []).append((self.now(), size))

    def _too_far_behind(self, p: dict, origin: str, have: int, low) -> None:
        k = (p["id"], origin)
        if self.now() - self.behind_told.get(k, 0) < 3600:
            return
        self.behind_told[k] = self.now()
        who = self._tag_of(origin)
        self.log(f"   sync: {p['tag']} is missing {who}'s changes from #{have + 1}, older than this bot's log"
                 f" (from #{low or '-'}): asking it to do a full sync")
        self.fed.send(p["id"], "FULL_PLEASE", origin=origin, have=have)
        self.db.event("fed", "sys", peer_name=p["tag"], text=f"sync: too far behind on {who}", transport="lxmf",
                      info={"origin": origin, "have": have, "low": low})

    def _tag_of(self, origin: str) -> str:
        if origin == self.origin():
            return self.fed.tag()
        row = self.sql.execute("SELECT tag FROM bots WHERE origin_id = ?", (origin,)).fetchone()
        return row[0] if row else origin[:8]

    # ---------- coming in ----------

    def _sync_in(self, bot: dict, msg: dict) -> None:
        if not self._ok_peer(bot):
            return
        o = str(msg.get("origin") or "")[:32]
        if o:
            self.sql.execute("UPDATE bots SET origin_id = ? WHERE id = ?", (o, bot["id"]))
        vec = msg.get("vec") or {}
        self.peer_vec[bot["id"]] = {str(k)[:32]: int(v) for k, v in vec.items() if str(v).isdigit()}
        if msg.get("hold"):
            self.held.add(bot["id"])   # a new bot: its full sync brings everything first
        else:
            self.held.discard(bot["id"])
        mine = self.origin()
        held = self.peer_vec[bot["id"]].get(mine, 0)
        if held > (self.vec().get(mine, 0)):
            # a peer holds more of this bot's own changes than it does: restored from an
            # older backup. Carry on numbering after them (their data comes back by audit).
            self.log(f"   sync: {bot['tag']} holds this bot's changes up to #{held}, more than here"
                     f" (restored from a backup?): numbering carries on from #{held + 1}")
            self.raise_marks({mine: held})
        self.pending.pop(bot["id"], None)
        p = next(x for x in self._peers() if x["id"] == bot["id"])
        self._send_gap(p)

    def _changes_in(self, bot: dict, msg: dict) -> None:
        if not self._ok_peer(bot):
            return
        mine = self.origin()
        new, kinds = 0, {}
        touched = set()
        for c in msg.get("changes") or []:
            try:
                o, seq, at, kind, key, body = str(c[0])[:32], int(c[1]), int(c[2]), str(c[3])[:40], str(c[4]), c[5]
            except (TypeError, ValueError, IndexError):
                continue
            if o == mine or seq < 1:
                continue
            cur = self.sql.execute("INSERT INTO changes (origin, seq, at, kind, key, body) VALUES (?, ?, ?, ?, ?, ?)"
                                   " ON CONFLICT(origin, seq) DO NOTHING",
                                   (o, seq, at, kind, key, json.dumps(body, separators=(",", ":"))))
            if cur.rowcount == 0:
                continue  # had it already
            new += 1
            kinds[kind] = kinds.get(kind, 0) + 1
            touched.add(o)
            fn = self.appliers.get(kind)
            if fn:
                try:
                    fn({"origin": o, "seq": seq, "at": at, "kind": kind, "key": key, "body": body})
                    self.sql.execute("UPDATE changes SET applied = 1 WHERE origin = ? AND seq = ?", (o, seq))
                except Exception as exc:
                    self.log(f"   sync: {kind} {key} from {self._tag_of(o)} #{seq} not applied: {exc}")
        for o in touched:
            self._advance(o)
        if new:
            names = ", ".join(f"{k} {n}" for k, n in list(kinds.items())[:KINDS_LOGGED])
            self.log(f"   sync: {new} change(s) from {bot['tag']} ({names})")
        self.send_sync(bot["id"])  # the answer: what we hold now (lets it send the next batch)
        for p in self._peers():  # pass them on to peers that lack them
            if p["id"] != bot["id"]:
                self._send_gap(p)

    def raise_marks(self, marks: dict) -> int:
        """Raise `high` per origin (never lower it): after a full sync, or when a
        peer holds more of this bot's own changes. Returns how many rose."""
        n = 0
        for o, h in marks.items():
            try:
                o, h = str(o)[:32], int(h)
            except (TypeError, ValueError):
                continue
            cur = (self.sql.execute("SELECT high FROM sync_marks WHERE origin = ?", (o,)).fetchone() or [0])[0]
            if h > cur:
                self.sql.execute("INSERT INTO sync_marks (origin, high) VALUES (?, ?) ON CONFLICT(origin) DO UPDATE"
                                 " SET high = excluded.high, updated_at = unixepoch()", (o, h))
                n += 1
            self._advance(o)
        return n

    def _advance(self, origin: str) -> None:
        """Move `high` over the seqs held without a gap."""
        row = self.sql.execute("SELECT high FROM sync_marks WHERE origin = ?", (origin,)).fetchone()
        high = row[0] if row else 0
        seqs = [s for (s,) in self.sql.execute("SELECT seq FROM changes WHERE origin = ? AND seq > ? ORDER BY seq",
                                               (origin, high))]
        for s in seqs:
            if s != high + 1:
                break
            high = s
        self.sql.execute("INSERT INTO sync_marks (origin, high) VALUES (?, ?) ON CONFLICT(origin) DO UPDATE"
                         " SET high = excluded.high, updated_at = unixepoch()", (origin, high))

    # ---------- upkeep and status ----------

    def trim(self, now: float | None = None) -> int:
        """Drop changes older than [federation] log_keep_days (the marks stay)."""
        days = self.fed.setting("log_keep_days", 30, 1, 3650)
        n = self.sql.execute("DELETE FROM changes WHERE received_at < ?",
                             (int((now or self.now()) - days * 86400),)).rowcount
        if n:
            self.log(f"   sync: {n} change(s) older than {days} days trimmed from the log")
        return n

    def status_text(self) -> str:
        """For the owner's `sync` command."""
        v = self.vec()
        held = ", ".join(f"{self._tag_of(o)} #{h}" for o, h in sorted(v.items(), key=lambda x: self._tag_of(x[0])))
        n = self.sql.execute("SELECT count(*) FROM changes").fetchone()[0]
        parts = []
        for p in self._peers():
            pv = self.peer_vec.get(p["id"])
            if pv is None:
                parts.append(f"{p['tag']} not heard yet")
                continue
            lack = sum(max(0, h - pv.get(o, 0)) for o, h in v.items())
            parts.append(f"{p['tag']} " + (f"lacks {lack}" if lack else "has all"))
        out = f"Changes held: {held or 'none yet'} ({n} in the log)."
        out += (" Peers: " + "; ".join(parts) + ".") if parts else " No peers in this group."
        return out
