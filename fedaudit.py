"""Audit and full sync, per data area (backlog B3 step F1a; spec 23.2a).

The change log (fedsync.py) carries changes as they happen, but it is
trimmed after [federation] log_keep_days. This checks that two peers
hold the same data, and repairs what differs, without the log:

- Each data area (people, profiles, STATREPs, ... registered by steps
  F2-F8 with `add_area`) lists its records as (key, version, content);
  version = [time, origin]. A record's hash is a hash of its content; an
  area's digest hashes all its (key, version, hash) sorted by key. Same
  digest = same data, checked 100 %.
- AUDIT: one digest per area. Areas that differ are split into 256
  buckets (first byte of a hash of the key): AUDIT_R gives the bucket
  digests, KEYS the (key, version, hash) lists of the buckets that
  differ, NEED what the other side lacks or has older, ROWS the records.
  Both sides end up with the newest of each: (version, hash) compared,
  so a record changed by hand without a new version is caught too, and
  both pick the same one.
- Records newer than [federation] audit_settle_s (300) are left out
  (still on their way); each area leaves out what it doesn't keep.
- Full sync = an audit where the side asking is brought up: at the end
  the other side sends ADVANCE (its change-log marks), so the change log
  carries on from there. Asked for by `sync full PEER`, and by a peer
  that finds this bot further behind than its log reaches (FULL_PLEASE).
- Each night at [federation] audit_hour (4) every pair of peers is
  audited once (quiet).
- Full sync first (owner, 2026-12-11): a bot audits only while it has
  had a full sync from a good peer within [federation] full_sync_days
  (30): [federation] last_full_sync. Until then it starts no audits by
  itself, answers peers' nightly ones with NOT_READY, and asks a ready peer for a
  full sync (a new or rebuilt bot at once; every bot again each month,
  at audit_hour, a few days before it runs out). A good peer is a ready
  one. The bot that starts a group is ready; on upgrade a bot that has
  audited before counts from that audit. If every peer says NOT_READY
  (all ran out), the lowest origin id that still holds the group's data
  takes it as good and the owners are told. Audits an owner starts
  (`sync audit`, `sync full`, `group merge`) run anyway, unless the peer
  is a new bot still waiting for its first full sync (it holds the change
  log back meanwhile: SYNC hold). Owners are told only when an audit fails or
  repairs more than [federation] audit_tell (20) records.
- Everything goes in batches within the peer's byte budget (shared
  with fedsync).
"""
from __future__ import annotations

import hashlib
import json
import secrets
import time
from collections import deque

BATCH_BYTES = 6000
BUCKETS = 256


def _h(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def row_hash(content) -> str:
    return _h(json.dumps(content, sort_keys=True, separators=(",", ":")))[:16]


def bucket(key: str) -> str:
    return _h(key)[:2]


def _ver(v) -> tuple:
    try:
        return int(v[0]), str(v[1])
    except (TypeError, ValueError, IndexError):
        return 0, ""


class Area:
    """A data area for the audit. rows() -> iterable of (key, version,
    content) for what every bot keeps; get(key) -> (version, content) or
    None; put(key, version, content) stores a newer record."""

    def __init__(self, name: str, rows, get, put):
        self.name, self.rows, self.get, self.put = name, rows, get, put


class FedAudit:
    def __init__(self, fed, fsync, log=print):
        self.fed, self.fsync, self.db, self.log = fed, fsync, fed.db, log
        self.areas: dict[str, Area] = {}
        self.runs: dict[str, dict] = {}
        self.out: dict[int, deque] = {}
        self.last_full = 0.0
        self.done_full: list = []   # full syncs this bot asked for that ended (their ADVANCE may come after)
        self.declined: dict[int, float] = {}   # peer -> when it said NOT_READY
        self.after: set[int] = set()   # peers an audit was asked with while one ran: started when it ends
        self.now = time.time
        for t, fn in (("AUDIT", self._audit_in), ("AUDIT_R", self._audit_r_in), ("KEYS", self._keys_in),
                      ("NEED", self._need_in), ("ROWS", self._rows_in), ("ADVANCE", self._advance_in),
                      ("FULL_PLEASE", self._full_please_in), ("NOT_READY", self._not_ready_in)):
            fed.on(t, fn)
        fed.step_hooks.append(self.step)
        fsync.holding = self.holding

    @property
    def sql(self):
        return self.db.state

    def add_area(self, area: Area) -> None:
        self.areas[area.name] = area

    # ---------- digests ----------

    def entries(self, name: str, full: bool = False) -> dict[str, tuple]:
        """key -> (version tuple, hash) of what's settled (not the last few
        minutes). A full sync takes everything: its ADVANCE moves the change
        log past the newest records too, so none may be left out."""
        a = self.areas.get(name)
        if a is None:
            return {}
        settle = 0 if full else self.fed.setting("audit_settle_s", 300, 0, 86400)
        cut = self.now() - settle
        out = {}
        for key, ver, content in a.rows():
            v = _ver(ver)
            if v[0] <= cut:
                out[str(key)] = (v, row_hash(content))
        return out

    @staticmethod
    def _digest(ents) -> str:
        ents = sorted(ents)
        return _h("".join(f"{k}\x1f{v[0]}\x1f{v[1]}\x1f{h}\n" for k, (v, h) in ents))[:16] if ents else ""

    def digests(self, full: bool = False) -> dict[str, list]:
        out = {}
        for name in self.areas:
            e = self.entries(name, full)
            out[name] = [self._digest(e.items()), len(e)]
        return out

    def buckets(self, ents: dict) -> dict[str, str]:
        by: dict[str, list] = {}
        for k, vh in ents.items():
            by.setdefault(bucket(k), []).append((k, vh))
        return {b: self._digest(items) for b, items in by.items()}

    # ---------- sending (queued, within the peer's budget) ----------

    def _q(self, bid: int, type_: str, **body) -> None:
        size = len(json.dumps(body, separators=(",", ":"))) + 80
        self.out.setdefault(bid, deque()).append((type_, body, size))

    def _q_rows(self, bid: int, rid: str, area: str, rows: list) -> int:
        """Queue records in batches; returns how many."""
        batch, size = [], 0
        for r in rows:
            n = len(json.dumps(r, separators=(",", ":"))) + 2
            if batch and size + n > BATCH_BYTES:
                self._q(bid, "ROWS", rid=rid, area=area, rows=batch)
                batch, size = [], 0
            batch.append(r)
            size += n
        if batch:
            self._q(bid, "ROWS", rid=rid, area=area, rows=batch)
        return len(rows)

    def _drain(self) -> None:
        for bid, q in self.out.items():
            while q and self.fsync._budget_left(bid) > 0:
                type_, body, size = q.popleft()
                self.fed.send(bid, type_, **body)
                self.fsync.spent.setdefault(bid, []).append((self.now(), size))

    # ---------- peers ----------

    def _peer(self, bot: dict) -> dict | None:
        return next((p for p in self.fsync._peers() if p["id"] == bot["id"]), None)

    # ---------- full sync first ----------

    def full_days(self) -> int:
        return self.fed.setting("full_sync_days", 30, 1, 365)

    def full_at(self) -> int:
        v = self.db.get("federation", "last_full_sync")
        if v is None:   # upgrade: a bot that has audited counts from its last good audit
            row = self.sql.execute("SELECT max(at) FROM sync_audits WHERE area = '' AND state IN ('ok', 'repaired')").fetchone()
            v = str(int(row[0] or 0))
            self.db.set("federation", "last_full_sync", v, "fedaudit (upgrade)")
        try:
            return int(v)
        except ValueError:
            return 0

    def ready(self) -> bool:
        """A full sync from a good peer within full_sync_days: this bot may audit."""
        return self.now() - self.full_at() < self.full_days() * 86400

    def _not_ready_in(self, bot: dict, msg: dict) -> None:
        """The peer has had no full sync lately: it can't be audited with, or synced from."""
        run = self.runs.get(str(msg.get("rid") or ""))
        if not run or run["peer"] != bot["id"] or run["role"] != "i":
            return
        self.runs.pop(run["rid"])
        self.declined[bot["id"]] = self.now()
        self.log(f"   audit: {bot['tag']} has had no full sync lately: {'full sync' if run['full'] else 'audit'} not done")

    def _want_full(self, mine: str, peers: list) -> None:
        """Not ready: ask a ready peer for a full sync (the lowest origin first;
        one that said NOT_READY is left an hour)."""
        if self.runs or any(self.now() - r["started"] < 3600 for r in self.done_full):
            return
        now = self.now()
        free = [(o, p) for o, p in sorted(peers, key=lambda x: x[0]) if now - self.declined.get(p["id"], 0) > 3600]
        if free:
            o, p = free[0]
            self.log(f"   audit: no full sync in {self.full_days()} days: asking {p['tag']} for one")
            self.start(p["id"], full=True, auto=True)
            return
        # every peer said NOT_READY: the group has no ready bot. The lowest origin
        # that holds the group's data carries on as the good one.
        if all(mine < o for o, _ in peers) and not self._new_here(mine, peers):
            self.db.set("federation", "last_full_sync", str(int(now)), "fedaudit (no ready peer)")
            self.log("   audit: no peer has had a full sync lately: this bot (lowest origin) counts as the good one")
            if self.fed.notify:
                self.fed._tell("Sync: no bot of the group had a full sync lately; this one now counts as the good "
                               "copy and the others sync from it.")

    def holding(self) -> bool:
        """A new bot waiting for its first full sync: peers hold the change log
        back meanwhile (the full sync brings it all, then the log carries on)."""
        if self.ready():
            return False
        mine = self.fsync.origin()
        return not any(n for o, n in self.fsync.vec().items() if o != mine)

    def busy(self, bid: int) -> bool:
        return any(r["peer"] == bid for r in self.runs.values())

    def start_soon(self, bid: int) -> None:
        """An audit now, or right after the one running with that peer (a merge
        asked while a full sync was still going)."""
        if self.start(bid) is None:
            self.after.add(bid)

    def start(self, bid: int, full: bool = False, auto: bool = False) -> str | None:
        """Audit with a peer (full: bring this bot up from it). None if one is
        running. auto: started by the bot itself (nightly, first audits, the
        monthly full sync): the peer takes part only if it's ready too. One an
        owner starts (sync audit/full, group merge) runs unless the peer is a
        new bot still waiting for its first full sync."""
        if self.busy(bid):
            return None
        rid = secrets.token_hex(6)
        self.runs[rid] = {"rid": rid, "peer": bid, "role": "i", "full": full, "started": self.now(), "areas": {}, "same": []}
        if full:
            self.last_full = self.now()
        self._q(bid, "AUDIT", rid=rid, full=full, areas=self.digests(full), ready=self.ready(), auto=int(auto))
        self.log(f"   audit: {'full sync from' if full else 'audit with'} {self._tag(bid)} started")
        return rid

    def _tag(self, bid: int) -> str:
        row = self.sql.execute("SELECT tag FROM bots WHERE id = ?", (bid,)).fetchone()
        return row[0] if row else f"#{bid}"

    @staticmethod
    def _area_run() -> dict:
        return {"expect": 0, "got": 0, "applied": 0, "sent": 0, "last": False}

    # ---------- the steps ----------

    def _audit_in(self, bot: dict, msg: dict) -> None:
        """Responder: compare area digests; give bucket digests of those that differ."""
        if not self._peer(bot):
            return
        rid = str(msg.get("rid") or "")[:16]
        if msg.get("auto") and not self.ready():
            self._q(bot["id"], "NOT_READY", rid=rid, ready=self.ready())
            return   # no audit before a full sync: neither ours nor theirs
        theirs = msg.get("areas") or {}
        names = sorted(set(self.areas) | set(theirs))
        full = bool(msg.get("full"))
        mine = self.digests(full)
        same, diff = [], {}
        for n in names:
            d = (mine.get(n) or ["", 0])[0]
            if d == ((theirs.get(n) or ["", 0])[0]):
                same.append(n)
            elif n in self.areas:
                diff[n] = self.buckets(self.entries(n, full))
        run = {"rid": rid, "peer": bot["id"], "role": "r", "full": bool(msg.get("full")), "started": self.now(),
               "areas": {n: self._area_run() for n in diff}, "same": same}
        if run["full"]:
            run["vec"] = self.fsync.vec()
        self.runs[rid] = run
        self._q(bot["id"], "AUDIT_R", rid=rid, same=same, buckets=diff)
        self._check(rid)

    def _audit_r_in(self, bot: dict, msg: dict) -> None:
        """Initiator: send our (key, version, hash) lists of the buckets that differ."""
        rid = str(msg.get("rid") or "")
        run = self.runs.get(rid)
        if not run or run["peer"] != bot["id"] or run["role"] != "i":
            return
        run["same"] = list(msg.get("same") or [])
        run["got_r"] = True
        for name, theirs in (msg.get("buckets") or {}).items():
            if name not in self.areas:
                continue
            run["areas"][name] = self._area_run()
            ents = self.entries(name, run["full"])
            mine = self.buckets(ents)
            differ = sorted(b for b in set(mine) | set(theirs) if mine.get(b) != theirs.get(b))
            lists: dict[str, list] = {b: [] for b in differ}
            for k, (v, h) in ents.items():
                b = bucket(k)
                if b in lists:
                    lists[b].append([k, list(v), h])
            chunk, size = {}, 0
            for b in differ:
                n = sum(len(k) + 40 for k, _, _ in lists[b])
                if chunk and size + n > BATCH_BYTES:
                    self._q(bot["id"], "KEYS", rid=rid, area=name, buckets=chunk, last=False)
                    chunk, size = {}, 0
                chunk[b] = lists[b]
                size += n
            self._q(bot["id"], "KEYS", rid=rid, area=name, buckets=chunk, last=True)
        self._check(rid)

    def _keys_in(self, bot: dict, msg: dict) -> None:
        """Responder: what each side lacks in these buckets."""
        rid, name = str(msg.get("rid") or ""), str(msg.get("area") or "")
        run = self.runs.get(rid)
        if not run or run["peer"] != bot["id"] or name not in run["areas"]:
            return
        ar, area = run["areas"][name], self.areas[name]
        settle = 0 if run["full"] else self.fed.setting("audit_settle_s", 300, 0, 86400)
        mine = self.entries(name, run["full"])
        send, need = [], []
        for b, lst in (msg.get("buckets") or {}).items():
            theirs = {str(k): (_ver(v), str(h)) for k, v, h in lst}
            for k in set(theirs) | {k for k in mine if bucket(k) == b}:
                t, m = theirs.get(k), mine.get(k)
                if m is None:
                    cur = area.get(k)  # maybe recent (left out above): then it's on its way, leave it
                    if cur is not None and _ver(cur[0])[0] > self.now() - settle:
                        continue
                    need.append(k)
                elif t is None or (m[0], m[1]) > (t[0], t[1]):
                    cur = area.get(k)
                    if cur is not None:
                        send.append([k, list(_ver(cur[0])), cur[1]])
                elif (t[0], t[1]) > (m[0], m[1]):
                    need.append(k)
        ar["expect"] += len(need)
        ar["sent"] += len(send)
        self._q(bot["id"], "NEED", rid=rid, area=name, keys=sorted(need), sending=len(send), last=bool(msg.get("last")))
        self._q_rows(bot["id"], rid, name, send)
        if msg.get("last"):
            ar["last"] = True
        self._check(rid)

    def _need_in(self, bot: dict, msg: dict) -> None:
        """Initiator: send what the peer asked for; expect what it's sending."""
        rid, name = str(msg.get("rid") or ""), str(msg.get("area") or "")
        run = self.runs.get(rid)
        if not run or run["peer"] != bot["id"] or name not in run["areas"]:
            return
        ar, area = run["areas"][name], self.areas[name]
        rows = []
        for k in msg.get("keys") or []:
            cur = area.get(str(k))
            if cur is not None:
                rows.append([str(k), list(_ver(cur[0])), cur[1]])
        ar["sent"] += self._q_rows(bot["id"], rid, name, rows)
        ar["expect"] += int(msg.get("sending") or 0)
        if msg.get("last"):
            ar["last"] = True
        self._check(rid)

    def _rows_in(self, bot: dict, msg: dict) -> None:
        if not self._peer(bot):
            return
        name = str(msg.get("area") or "")
        area = self.areas.get(name)
        if area is None:
            return
        applied = 0
        for r in msg.get("rows") or []:
            try:
                k, v, content = str(r[0]), _ver(r[1]), r[2]
            except (TypeError, IndexError):
                continue
            cur = area.get(k)
            if cur is None or (v, row_hash(content)) > (_ver(cur[0]), row_hash(cur[1])):
                area.put(k, list(v), content)
                applied += 1
        run = self.runs.get(str(msg.get("rid") or ""))
        if run and run["peer"] == bot["id"] and name in run["areas"]:
            ar = run["areas"][name]
            ar["got"] += len(msg.get("rows") or [])
            ar["applied"] += applied
            self._check(str(msg["rid"]))

    def _advance_in(self, bot: dict, msg: dict) -> None:
        """The end of a full sync we asked for: carry on the change log from its marks."""
        rid = str(msg.get("rid") or "")
        run = self.runs.get(rid) or next((r for r in self.done_full if r["rid"] == rid), None)
        if not run or not run["full"] or run["role"] != "i" or run["peer"] != bot["id"]:
            return  # only the end of a full sync this bot asked for
        n = self.fsync.raise_marks(msg.get("marks") or {})
        for p in self.fsync._peers():
            self.fsync.send_sync(p["id"])
        self.log(f"   audit: full sync from {bot['tag']}: change log carries on from its marks ({n} raised)")

    def _full_please_in(self, bot: dict, msg: dict) -> None:
        """A peer found this bot further behind than its log reaches."""
        if not self._peer(bot):
            return
        if any(r.get("full") for r in self.runs.values()) or self.now() - self.last_full < 3600:
            return
        self.log(f"   audit: {bot['tag']} says this bot is behind its change log: full sync")
        self.start(bot["id"], full=True, auto=True)

    # ---------- finishing ----------

    def _check(self, rid: str) -> None:
        run = self.runs.get(rid)
        if not run or (run["role"] == "i" and not run.get("got_r")):
            return  # the initiator waits for AUDIT_R first
        if all(a["last"] and a["got"] >= a["expect"] for a in run["areas"].values()):
            self._finish(rid)

    def _finish(self, rid: str, failed: str = "") -> None:
        run = self.runs.pop(rid)
        bid = run["peer"]
        total, parts = 0, []
        for name in run.get("same", []):
            if name in self.areas:
                self._record(bid, name, "ok", 0, "")
        for name, a in run["areas"].items():
            fixed = a["applied"] + a["sent"]
            total += fixed
            if failed and (not a["last"] or a["got"] < a["expect"]):
                self._record(bid, name, "failed", fixed, f"{a['got']} of {a['expect']} records came")
            else:
                self._record(bid, name, "repaired" if fixed else "ok", fixed,
                             f"{a['applied']} fixed here, {a['sent']} sent" if fixed else "")
            if fixed:
                parts.append(f"{name} {fixed}")
        tag = self._tag(bid)
        what = "full sync" if run["full"] else "audit"
        if failed:
            state, detail = "failed", failed
        else:
            state, detail = ("repaired" if total else "ok"), ", ".join(parts)
        self._record(bid, "", state, total, detail)
        self.log(f"   audit: {what} with {tag}: {state}" + (f" ({detail})" if detail else ""))
        self.db.event("fed", "sys", peer_name=tag, text=f"sync {what}: {state}", transport="lxmf",
                      info={"fixed": total, "detail": detail, "role": run["role"]})
        tell = self.fed.setting("audit_tell", 20, 0, 1_000_000)
        if (failed or total > tell) and self.fed.notify:
            self.fed._tell(f"Sync {what} with {tag}: {state}" + (f": {detail}" if detail else "")
                           + (f" ({total} records)" if total and not failed else ""))
        if run["role"] == "r" and run["full"] and not failed:
            self._q(bid, "ADVANCE", rid=rid, marks=run.get("vec") or {})
        if bid in self.after and not self.busy(bid):
            self.after.discard(bid)
            self.start(bid)
        if run["role"] == "i" and run["full"]:
            self.done_full = [r for r in self.done_full if self.now() - r["started"] < 86400] + [run]
            if not failed:
                self.db.set("federation", "last_full_sync", str(int(self.now())), f"full sync from {tag}")
                for p in self.fsync._peers():
                    self.fsync.send_sync(p["id"])   # no longer holding: the change log carries on

    def _record(self, bid: int, area: str, state: str, fixed: int, detail: str) -> None:
        self.sql.execute("INSERT INTO sync_audits (bot_id, area, at, state, fixed, detail) VALUES (?, ?, ?, ?, ?, ?)"
                         " ON CONFLICT(bot_id, area) DO UPDATE SET at = excluded.at, state = excluded.state,"
                         " fixed = excluded.fixed, detail = excluded.detail",
                         (bid, area, int(self.now()), state, fixed, detail))

    # ---------- every second ----------

    def step(self) -> None:
        if self.sql is None:
            return
        now = self.now()
        limit = self.fed.setting("audit_timeout_min", 60, 1, 1440) * 60
        for rid, run in list(self.runs.items()):
            if now - run["started"] > limit:
                self._finish(rid, failed=f"no answer within {limit // 60} min")
        self._nightly(now)
        self._first_audits()
        self._drain()

    def _first_audits(self) -> None:
        """Not ready (a new or rebuilt bot, or no full sync for full_sync_days):
        ask a ready peer for a full sync. Ready: a peer of this group never
        audited with gets a plain audit now (the lower origin id starts it)."""
        mine = self.fsync.origin()
        peers = []
        for p in self.fsync._peers():
            theirs = (self.sql.execute("SELECT origin_id FROM bots WHERE id = ?", (p["id"],)).fetchone() or [None])[0]
            if theirs and p["id"] in self.fsync.peer_vec:
                peers.append((theirs, p))
        if not peers:
            return
        if not self.ready():
            self._want_full(mine, peers)
            return
        now = self.now()
        for theirs, p in peers:
            if (mine > theirs or self.busy(p["id"]) or self._peer_new(mine, p["id"])
                    or now - self.declined.get(p["id"], 0) < 3600
                    or self.sql.execute("SELECT 1 FROM sync_audits WHERE bot_id = ? AND area = ''", (p["id"],)).fetchone()):
                continue
            self.start(p["id"], auto=True)

    def _new_here(self, mine: str, peers: list) -> bool:
        """Nothing from any other bot of the group yet, while they have changes."""
        vec = self.fsync.vec()
        if any(n for o, n in vec.items() if o != mine):
            return False
        return any(n for _, p in peers for o, n in self.fsync.peer_vec[p["id"]].items() if o != mine)

    def _peer_new(self, mine: str, bid: int) -> bool:
        """That peer has nothing from the group but its own changes: it asks for a full sync itself."""
        pv = self.fsync.peer_vec.get(bid) or {}
        theirs = (self.sql.execute("SELECT origin_id FROM bots WHERE id = ?", (bid,)).fetchone() or [None])[0]
        return not any(n for o, n in pv.items() if o != theirs) and any(n for o, n in self.fsync.vec().items() if o != theirs)

    def _nightly(self, now: float) -> None:
        hour = self.fed.setting("audit_hour", 4, 0, 23)
        lt = time.localtime(now)
        if lt.tm_hour != hour or not self.ready():
            return   # no audits without a full sync lately (_first_audits asks for one)
        mine = self.fsync.origin()
        renew = now - self.full_at() > (self.full_days() - 3) * 86400   # the monthly full sync, before it runs out
        for p in self.fsync._peers():
            theirs = (self.sql.execute("SELECT origin_id FROM bots WHERE id = ?", (p["id"],)).fetchone() or [None])[0]
            if not theirs or (mine > theirs and lt.tm_min < 30) or now - self.declined.get(p["id"], 0) < 3600:
                continue  # the lower origin goes first; the other at :30 if it hasn't happened
            if renew and not self.runs and not any(now - r["started"] < 3600 for r in self.done_full):
                self.log(f"   audit: monthly full sync from {p['tag']}")
                self.start(p["id"], full=True, auto=True)
                return
            last = self.sql.execute("SELECT at FROM sync_audits WHERE bot_id = ? AND area = ''", (p["id"],)).fetchone()
            if (last and now - last[0] < 20 * 3600) or self.busy(p["id"]):
                continue
            self.start(p["id"], auto=True)

    # ---------- status ----------

    def status(self) -> list[str]:
        at = self.full_at()
        if self.ready():
            out = [f"full sync {time.strftime('%m-%d', time.localtime(at))}" if at else "ready"]
        else:
            out = ["no audits: waiting for a full sync" + (f" (last {time.strftime('%m-%d', time.localtime(at))})" if at else "")]
        for tag, at, state, fixed, detail in self.sql.execute(
                "SELECT b.tag, a.at, a.state, a.fixed, COALESCE(a.detail, '') FROM sync_audits a JOIN bots b"
                " ON b.id = a.bot_id WHERE a.area = '' ORDER BY b.tag"):
            when = time.strftime("%m-%d %H:%M", time.localtime(at))
            out.append(f"{tag} {state} {when}" + (f" ({fixed})" if fixed else ""))
        for run in self.runs.values():
            out.append(f"{self._tag(run['peer'])} {'full sync' if run['full'] else 'audit'} running")
        return out
