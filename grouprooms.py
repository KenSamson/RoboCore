"""Rooms, group-wide (backlog B3 step F6; spec 23.5).

In a federation group every room of every bot is the group's: the room
row, its members, posts, bans and each member's read position are on
every bot, through the group layer (groupsettings.py, schema v25
triggers). rooms.py is unchanged: it still works on this bot's rows.

- Posts keep a group id `gid` = <origin_id>:<that bot's #>; each bot
  numbers them its own way (seq). Playback shows them in time order.
- Read positions travel as {origin: furthest #}, merged by taking the
  furthest; this bot's own cursor (last_delivered_seq) is turned into
  that and back.
- Exactly one bot delivers a post to a person: the one that heard them
  last (here or a peer, fed_heard); nobody heard them: the bot where the
  post was made. A bot that becomes someone's deliverer sends them what's
  unread (by the merged read position) once it's 10 minutes old.
- Proxy rows of rooms on same-group peers (federation M4, fedrooms.py)
  go; ROOM_* stays only for peers outside the group.
- Posts older than the room's ttl_days aren't sent or taken (and leave
  the audit), so bots that trim alike agree.
"""
from __future__ import annotations

import json
import time

import groupsettings as G
import rooms

CATCHUP_AGE_S = 600     # unread posts older than this go to a person who moved here
SCAN_EVERY_S = 60
HOUSE_EVERY_S = 600


def _max_marks(a, b) -> dict:
    out = dict(a or {})
    for o, n in (b or {}).items():
        try:
            out[str(o)] = max(int(out.get(o, 0)), int(n))
        except (TypeError, ValueError):
            continue
    return out


RANK = {"reader": 0, "member": 1, "owner": 2}


def _higher_role(mine: dict, theirs: dict) -> dict:
    """`group merge` joining two copies of a room: a person keeps the higher
    role they had in either (owner > member > reader); still in if in either."""
    out = dict(mine)
    if RANK.get(theirs.get("role"), 1) > RANK.get(mine.get("role"), 1):
        out["role"] = theirs.get("role")
    if mine.get("left_at") and not theirs.get("left_at"):
        out["left_at"] = None
    return out


def _gid(gid: str) -> tuple[str, int]:
    o, _, n = (gid or "").rpartition(":")
    try:
        return o, int(n)
    except ValueError:
        return o, 0


class GroupRooms:
    def __init__(self, db, fed, fsync, gs, engine=None, log=print):
        self.db, self.fed, self.fsync, self.gs, self.engine, self.log = db, fed, fsync, gs, engine, log
        self.now = time.time
        self._scan_at = 0.0
        self._house_at = 0.0
        gs.register("room", G.Kind("rooms", self._room_value, self._room_write, self._room_proposed,
                                   noun="room", show=lambda v: "(room settings)"))
        gs.register("room_member", G.Kind("rooms", self._member_value, self._member_write, self._member_proposed,
                                          noun="room member", show=lambda v: f"{v.get('role')}" + (" (left)" if v.get("left_at") else ""),
                                          resolve=_higher_role))
        gs.register("room_ban", G.Kind("rooms", self._ban_value, self._ban_write, self._ban_proposed, noun="room ban",
                                       show=lambda v: "lifted" if v.get("lifted_at") else "banned"))
        gs.register("room_post", G.Kind("room posts", self._post_value, self._post_write, self._post_proposed,
                                        noun="room post", show=lambda v: f"{v.get('label')}: {str(v.get('text'))[:40]!r}"))
        gs.register("room_read", G.Kind("room reads", self._read_value, self._read_write, self._read_proposed,
                                        merge=_max_marks, settle_s=5, noun="read position",
                                        show=lambda v: json.dumps(v, sort_keys=True)))
        fed.step_hooks.append(self.step)
        if self.sql is not None:
            fsync.origin()  # made now, so the first post already gets its group id (the v25 trigger reads it)

    @property
    def sql(self):
        return self.db.state

    def active(self) -> bool:
        return self.sql is not None and bool(self.fed.group()[1])

    # ---------- helpers ----------

    def _room_id(self, name: str, make: bool = False) -> int | None:
        row = self.sql.execute("SELECT id FROM rooms WHERE name = ? COLLATE NOCASE AND home_bot_id IS NULL",
                               (name,)).fetchone()
        if row:
            return row[0]
        if not make or not rooms.NAME_RE.match(name):
            return None
        rid = self.sql.execute("INSERT INTO rooms (name) VALUES (?)", (name.lower(),)).lastrowid
        # a placeholder for a peer's member/post/record: not a change of ours (else it would be
        # shared with a newer version and beat the real room record, creator and time)
        self.sql.execute("DELETE FROM setting_dirty WHERE key = ?", (f"room:{name.lower()}",))
        return rid

    def _uid(self, addr: str | None) -> int | None:
        return self.fed.user_id(addr) if addr else None

    def _addr(self, uid: int | None) -> str | None:
        if not uid:
            return None
        row = self.sql.execute("SELECT addr FROM users WHERE id = ?", (uid,)).fetchone()
        return row[0] if row else None

    @staticmethod
    def _split(rest: str) -> tuple[str, str]:
        name, _, other = rest.partition(" ")
        return name, other

    # ---------- room ----------

    def _room_value(self, name: str):
        row = self.sql.execute("SELECT pw_hash, pw_salt, invite_only, read_only, max_members, ttl_s, closed_at,"
                               " created_by, created_at FROM rooms WHERE name = ? COLLATE NOCASE AND home_bot_id IS NULL",
                               (name,)).fetchone()
        if row is None:
            return None
        keys = ("pw_hash", "pw_salt", "invite_only", "read_only", "max_members", "ttl_s", "closed_at")
        out = dict(zip(keys, row[:7]))
        out["by"] = self._addr(row[7])
        out["created_at"] = row[8]
        return out

    def _room_write(self, name: str, v) -> bool:
        new = v is not None and self._room_id(name) is None
        rid = self._room_id(name, make=v is not None)
        if new and rid is not None and v.get("created_at"):   # made just now for this: it's the group's room, its time
            self.sql.execute("UPDATE rooms SET created_at = ? WHERE id = ?", (int(v["created_at"]), rid))
        if v is None:
            if rid is not None:
                self.sql.execute("UPDATE rooms SET closed_at = COALESCE(closed_at, unixepoch()) WHERE id = ?", (rid,))
            return True
        if rid is None:
            return False
        self.sql.execute("UPDATE rooms SET pw_hash = ?, pw_salt = ?, invite_only = ?, read_only = ?, max_members = ?,"
                         " ttl_s = ?, closed_at = ?, created_by = COALESCE(?, created_by),"
                         " created_at = COALESCE(?, created_at) WHERE id = ?",
                         (v.get("pw_hash"), v.get("pw_salt"), int(bool(v.get("invite_only"))), int(bool(v.get("read_only"))),
                          v.get("max_members"), v.get("ttl_s"), v.get("closed_at"), self._uid(v.get("by")),
                          v.get("created_at"), rid))
        return True

    def _room_proposed(self):
        return self.sql.execute("SELECT lower(name), created_at FROM rooms WHERE home_bot_id IS NULL").fetchall()

    # ---------- members ----------

    def _member_value(self, rest: str):
        name, addr = self._split(rest)
        row = self.sql.execute("SELECT m.role, m.muted_until, m.left_at, m.joined_at FROM room_members m"
                               " JOIN rooms r ON r.id = m.room_id JOIN users u ON u.id = m.user_id"
                               " WHERE r.name = ? COLLATE NOCASE AND r.home_bot_id IS NULL AND u.addr = ?",
                               (name, addr)).fetchone()
        return dict(zip(("role", "muted_until", "left_at", "joined_at"), row)) if row else None

    def _member_write(self, rest: str, v) -> bool:
        name, addr = self._split(rest)
        rid, uid = self._room_id(name, make=v is not None), self._uid(addr)
        if rid is None or uid is None:
            return v is None
        if v is None:
            self.sql.execute("DELETE FROM room_members WHERE room_id = ? AND user_id = ?", (rid, uid))
            return True
        role = v.get("role") if v.get("role") in ("owner", "member", "reader") else "member"
        self.sql.execute("INSERT INTO room_members (room_id, user_id, role, muted_until, left_at, joined_at)"
                         " VALUES (?, ?, ?, ?, ?, COALESCE(?, unixepoch())) ON CONFLICT(room_id, user_id) DO UPDATE SET"
                         " role = excluded.role, muted_until = excluded.muted_until, left_at = excluded.left_at,"
                         " joined_at = COALESCE(?, joined_at)",   # all of the shared value, or the copies never agree
                         (rid, uid, role, v.get("muted_until"), v.get("left_at"), v.get("joined_at"), v.get("joined_at")))
        return True

    def _member_proposed(self):
        return self.sql.execute("SELECT lower(r.name) || ' ' || u.addr, m.joined_at FROM room_members m"
                                " JOIN rooms r ON r.id = m.room_id JOIN users u ON u.id = m.user_id"
                                " WHERE r.home_bot_id IS NULL AND u.addr IS NOT NULL").fetchall()

    # ---------- bans (one room) ----------

    def _ban_value(self, rest: str):
        name, addr = self._split(rest)
        row = self.sql.execute("SELECT b.reason, b.created_at, b.expires_at, b.lifted_at, b.banned_by FROM bans b"
                               " JOIN rooms r ON r.id = b.room_id JOIN users u ON u.id = b.user_id"
                               " WHERE b.scope = 'room' AND r.name = ? COLLATE NOCASE AND r.home_bot_id IS NULL"
                               " AND u.addr = ? ORDER BY b.lifted_at IS NULL DESC, b.created_at DESC LIMIT 1",
                               (name, addr)).fetchone()
        if row is None:
            return None
        return {"reason": row[0], "created_at": row[1], "expires_at": row[2], "lifted_at": row[3],
                "by": self._addr(row[4])}

    def _ban_write(self, rest: str, v) -> bool:
        name, addr = self._split(rest)
        rid, uid = self._room_id(name, make=v is not None), self._uid(addr)
        if rid is None or uid is None:
            return v is None
        if v is None:
            self.sql.execute("UPDATE bans SET lifted_at = unixepoch() WHERE scope = 'room' AND room_id = ?"
                             " AND user_id = ? AND lifted_at IS NULL", (rid, uid))
            return True
        open_ = self.sql.execute("SELECT id FROM bans WHERE scope = 'room' AND room_id = ? AND user_id = ?"
                                 " AND lifted_at IS NULL", (rid, uid)).fetchone()
        if open_:
            self.sql.execute("UPDATE bans SET reason = ?, expires_at = ?, lifted_at = ? WHERE id = ?",
                             (v.get("reason"), v.get("expires_at"), v.get("lifted_at"), open_[0]))
        elif not v.get("lifted_at"):
            self.sql.execute("INSERT INTO bans (user_id, scope, room_id, reason, banned_by, created_at, expires_at)"
                             " VALUES (?, 'room', ?, ?, ?, COALESCE(?, unixepoch()), ?)",
                             (uid, rid, v.get("reason"), self._uid(v.get("by")), v.get("created_at"), v.get("expires_at")))
        return True

    def _ban_proposed(self):
        return self.sql.execute("SELECT lower(r.name) || ' ' || u.addr, MAX(b.created_at) FROM bans b"
                                " JOIN rooms r ON r.id = b.room_id JOIN users u ON u.id = b.user_id"
                                " WHERE b.scope = 'room' AND r.home_bot_id IS NULL AND u.addr IS NOT NULL"
                                " GROUP BY r.id, u.id").fetchall()

    # ---------- posts ----------

    def _oldest(self, name: str) -> int:
        return int(self.now()) - rooms.setting_int(self.db, name, "ttl_days", 15) * 86400

    def _post_value(self, rest: str):
        name, gid = self._split(rest)
        row = self.sql.execute("SELECT p.author_id, p.author_label, p.text, p.ts FROM room_posts p"
                               " JOIN rooms r ON r.id = p.room_id WHERE r.name = ? COLLATE NOCASE"
                               " AND r.home_bot_id IS NULL AND p.gid = ?", (name, gid)).fetchone()
        if row is None:
            return None
        return {"author": self._addr(row[0]), "label": row[1], "text": row[2], "ts": row[3]}

    def _post_write(self, rest: str, v) -> bool:
        name, gid = self._split(rest)
        rid = self._room_id(name, make=v is not None)
        if rid is None:
            return v is None
        if v is None:
            self.sql.execute("DELETE FROM room_posts WHERE room_id = ? AND gid = ?", (rid, gid))
            return True
        if self.sql.execute("SELECT 1 FROM room_posts WHERE room_id = ? AND gid = ?", (rid, gid)).fetchone():
            return True  # posts don't change
        ts = int(v.get("ts") or self.now())
        if ts < self._oldest(name):
            return G.SKIP  # past the room's ttl: not taken
        author = self._uid(v.get("author"))
        label = str(v.get("label") or "?")
        seq = self.sql.execute("UPDATE rooms SET next_seq = next_seq + 1 WHERE id = ? RETURNING next_seq - 1",
                               (rid,)).fetchone()[0]
        self.sql.execute("INSERT INTO room_posts (room_id, seq, author_id, author_label, text, ts, gid)"
                         " VALUES (?, ?, ?, ?, ?, ?, ?)", (rid, seq, author, label, str(v.get("text") or ""), ts, gid))
        if author:  # the author has it: their place moves on
            self.sql.execute("UPDATE room_members SET last_delivered_seq = MAX(last_delivered_seq, ?)"
                             " WHERE room_id = ? AND user_id = ? AND last_delivered_seq = ?", (seq, rid, author, seq - 1))
        keep = rooms.setting_int(self.db, name, "keep", 500)
        self.sql.execute("DELETE FROM room_posts WHERE room_id = ? AND seq <= ?", (rid, seq - keep))
        self._deliver(rid, name, seq, gid, author, label, str(v.get("text") or ""), ts)
        return True

    def _post_proposed(self):
        out = []
        for name, gid, ts in self.sql.execute("SELECT lower(r.name), p.gid, p.ts FROM room_posts p JOIN rooms r"
                                              " ON r.id = p.room_id WHERE r.home_bot_id IS NULL AND p.gid IS NOT NULL"
                                              ).fetchall():
            if ts >= self._oldest(name):
                out.append((f"{name} {gid}", ts))
        return out

    # ---------- read positions ----------

    def _read_value(self, rest: str):
        name, addr = self._split(rest)
        row = self.sql.execute("SELECT m.read_marks FROM room_members m JOIN rooms r ON r.id = m.room_id"
                               " JOIN users u ON u.id = m.user_id WHERE r.name = ? COLLATE NOCASE"
                               " AND r.home_bot_id IS NULL AND u.addr = ?", (name, addr)).fetchone()
        if row is None:
            return None
        try:
            return json.loads(row[0] or "{}") or None
        except ValueError:
            return None

    def _read_write(self, rest: str, v) -> bool:
        name, addr = self._split(rest)
        rid, uid = self._room_id(name), self._uid(addr)
        if rid is None or uid is None or not v:
            return True
        row = self.sql.execute("SELECT read_marks, last_delivered_seq FROM room_members WHERE room_id = ? AND user_id = ?",
                               (rid, uid)).fetchone()
        if row is None:
            return False  # not a member (yet): the membership comes first
        marks = _max_marks(json.loads(row[0] or "{}"), v)
        cursor = self._cursor_for(rid, uid, marks, row[1])
        self.sql.execute("UPDATE room_members SET read_marks = ?, last_delivered_seq = ?, marks_seq = MAX(marks_seq, ?)"
                         " WHERE room_id = ? AND user_id = ?",
                         (json.dumps(marks, sort_keys=True), cursor, cursor, rid, uid))
        return True

    def _read_proposed(self):
        return [(k, 0) for (k,) in self.sql.execute(
            "SELECT lower(r.name) || ' ' || u.addr FROM room_members m JOIN rooms r ON r.id = m.room_id"
            " JOIN users u ON u.id = m.user_id WHERE r.home_bot_id IS NULL AND u.addr IS NOT NULL"
            " AND m.read_marks != '{}'").fetchall()]

    def _covered(self, gid: str, marks: dict) -> bool:
        o, n = _gid(gid)
        return n <= int(marks.get(o, 0) or 0)

    def _cursor_for(self, rid: int, uid: int, marks: dict, cursor: int) -> int:
        """This bot's cursor from the merged marks: up to the first post that's
        neither covered nor the member's own."""
        top = cursor
        for seq, gid, author in self.sql.execute("SELECT seq, gid, author_id FROM room_posts WHERE room_id = ?"
                                                 " AND seq > ? ORDER BY seq", (rid, cursor)).fetchall():
            if author == uid or (gid and self._covered(gid, marks)):
                top = seq
            else:
                break
        return top

    def _marks_from_cursors(self) -> None:
        """A member's cursor moved here (delivered, or they posted): turn it into
        {origin: furthest #} so the group knows."""
        for rid, uid, cursor, marks_seq, marks in self.sql.execute(
                "SELECT m.room_id, m.user_id, m.last_delivered_seq, m.marks_seq, m.read_marks FROM room_members m"
                " JOIN rooms r ON r.id = m.room_id WHERE r.home_bot_id IS NULL"
                " AND m.last_delivered_seq > m.marks_seq").fetchall():
            new = {}
            for gid, in self.sql.execute("SELECT gid FROM room_posts WHERE room_id = ? AND seq > ? AND seq <= ?"
                                         " AND gid IS NOT NULL", (rid, marks_seq, cursor)).fetchall():
                o, n = _gid(gid)
                new[o] = max(new.get(o, 0), n)
            merged = _max_marks(json.loads(marks or "{}"), new)
            self.sql.execute("UPDATE room_members SET read_marks = ?, marks_seq = ? WHERE room_id = ? AND user_id = ?",
                             (json.dumps(merged, sort_keys=True), cursor, rid, uid))

    # ---------- who delivers ----------

    def deliverer_here(self, uid: int, post_origin: str) -> bool:
        """Exactly one bot delivers to a person: the one that heard them last;
        nobody heard them: the bot where the post was made."""
        row = self.sql.execute("SELECT addr, kind, last_heard FROM users WHERE id = ?", (uid,)).fetchone()
        if row is None or not row[0]:
            return False
        here = row[2] or 0
        if row[1] == "meshcore":
            adv = self.sql.execute("SELECT MAX(last_advert) FROM contacts_seen WHERE pubkey = ?", (row[0],)).fetchone()[0]
            here = max(here, adv or 0)
        best_peer = 0
        for tag, _how, at in self.fed.heard_by(uid):
            p = self.fed.peer(tag) if hasattr(self.fed, "peer") else None
            if p is None or self.fed.same_group(p):
                best_peer = max(best_peer, at or 0)
        if not here and not best_peer:
            return post_origin == self.fsync.origin()
        return here >= best_peer

    def _recipients(self, rid: int, author: int | None) -> list[int]:
        now = int(self.now())
        return [u for (u,) in self.sql.execute(
            "SELECT m.user_id FROM room_members m JOIN users u ON u.id = m.user_id WHERE m.room_id = ?"
            " AND m.left_at IS NULL AND m.user_id != IFNULL(?, 0) AND (m.muted_until IS NULL OR m.muted_until < ?)"
            " AND u.addr IS NOT NULL AND u.role != 'blocked'", (rid, author, now))]

    def _deliver(self, rid: int, name: str, seq: int, gid: str, author: int | None, label: str, text: str,
                 ts: int) -> int:
        if self.engine is None:
            return 0
        origin = _gid(gid)[0]
        to = []
        for uid in self._recipients(rid, author):
            marks = json.loads((self.sql.execute("SELECT read_marks FROM room_members WHERE room_id = ? AND user_id = ?",
                                                 (rid, uid)).fetchone() or ["{}"])[0] or "{}")
            if not self._covered(gid, marks) and self.deliverer_here(uid, origin):
                to.append(uid)
        if to:
            ttl = max(60, ts + rooms.setting_int(self.db, name, "ttl_days", 15) * 86400 - int(self.now()))
            self.engine.enqueue_room(rid, seq, rooms.header(name, label) + text, author, label, to, ttl)
        return len(to)

    def fanout(self, plan: dict, author_id: int | None) -> int:
        """A post made here (rooms.post's plan): queue it to the members this
        bot delivers to; the others get it from their bot, through the group."""
        me = self.fsync.origin()
        to = [u for u in plan["recipients"] if self.deliverer_here(u, me)]
        if to:
            for seq, text in plan["posts"]:
                self.engine.enqueue_room(plan["room_id"], seq, text, author_id, "", to, plan["ttl_s"])
        return len(plan["recipients"])

    def _catch_up(self) -> None:
        """People this bot delivers to now: what nobody has given them yet."""
        if self.engine is None:
            return
        now = int(self.now())
        for rid, name, uid, marks_txt, cursor in self.sql.execute(
                "SELECT m.room_id, r.name, m.user_id, m.read_marks, m.last_delivered_seq FROM room_members m"
                " JOIN rooms r ON r.id = m.room_id JOIN users u ON u.id = m.user_id"
                " WHERE r.home_bot_id IS NULL AND r.closed_at IS NULL AND m.left_at IS NULL"
                " AND (m.muted_until IS NULL OR m.muted_until < ?) AND u.addr IS NOT NULL AND u.role != 'blocked'"
                " AND EXISTS (SELECT 1 FROM room_posts p WHERE p.room_id = m.room_id AND p.seq > m.last_delivered_seq)",
                (now,)).fetchall():
            marks = json.loads(marks_txt or "{}")
            due = []
            for seq, gid, author, label, text, ts in self.sql.execute(
                    "SELECT seq, gid, author_id, author_label, text, ts FROM room_posts WHERE room_id = ? AND seq > ?"
                    " AND ts >= ? AND ts <= ? AND IFNULL(author_id, 0) != ? ORDER BY seq",
                    (rid, cursor, self._oldest(name), now - CATCHUP_AGE_S, uid)).fetchall():
                if gid and self._covered(gid, marks):
                    continue
                if self.sql.execute("SELECT 1 FROM deliveries d JOIN messages g ON g.id = d.message_id"
                                    " WHERE g.room_id = ? AND g.room_seq = ? AND d.recipient_id = ?",
                                    (rid, seq, uid)).fetchone():
                    continue  # queued here already (or delivered from here)
                due.append((seq, gid, author, label, text, ts))
            if not due or not self.deliverer_here(uid, _gid(due[0][1] or "")[0]):
                continue
            cap = rooms.setting_int(self.db, name, "catchup_max", 100)
            for seq, gid, author, label, text, ts in due[-cap:]:
                self.engine.enqueue_room(rid, seq, rooms.header(name, label) + text, author, label, [uid],
                                         max(60, ts + rooms.setting_int(self.db, name, "ttl_days", 15) * 86400 - now))
            self.log(f"   rooms: catch-up {name} for user {uid}: {len(due[-cap:])} post(s) unread in the group")

    # ---------- every step ----------

    def step(self) -> None:
        if not self.active():
            return
        self._fill_gids()
        self._marks_from_cursors()
        now = self.now()
        if now - self._house_at >= HOUSE_EVERY_S:
            self._house_at = now
            self._housekeeping()
        if now - self._scan_at >= SCAN_EVERY_S:
            self._scan_at = now
            self._drop_proxies()
            self._catch_up()

    def _fill_gids(self) -> None:
        """Posts made before this bot had an origin id get one now (and are marked)."""
        o = self.fsync.origin()
        if not o:
            return
        for rid, seq, name in self.sql.execute(
                "SELECT p.room_id, p.seq, lower(r.name) FROM room_posts p JOIN rooms r ON r.id = p.room_id"
                " WHERE p.gid IS NULL AND r.home_bot_id IS NULL").fetchall():
            gid = f"{o}:{seq}"
            self.sql.execute("UPDATE room_posts SET gid = ? WHERE room_id = ? AND seq = ?", (gid, rid, seq))
            self.sql.execute("INSERT INTO setting_dirty (key) VALUES (?) ON CONFLICT(key) DO NOTHING",
                             (f"room_post:{name} {gid}",))

    def _drop_proxies(self) -> None:
        # proxies of rooms on same-group peers (M4): the room itself is here now
        gone = 0
        for p in self.fed.peers():
            if self.fed.same_group(p):
                gone += self.sql.execute("DELETE FROM rooms WHERE home_bot_id = ?", (p["id"],)).rowcount
        if gone:
            self.log(f"   rooms: {gone} proxy room(s) of same-group peers removed (the rooms are group-wide now)")

    def _housekeeping(self) -> None:
        # versions of posts that are gone here (trimmed or past the ttl): out of the audit
        for (key,) in self.sql.execute("SELECT key FROM setting_versions WHERE key LIKE 'room_post:%'").fetchall():
            name, gid = self._split(key.partition(":")[2])
            row = self.sql.execute("SELECT p.ts FROM room_posts p JOIN rooms r ON r.id = p.room_id WHERE"
                                   " r.name = ? COLLATE NOCASE AND r.home_bot_id IS NULL AND p.gid = ?",
                                   (name, gid)).fetchone()
            if row is None or row[0] < self._oldest(name):
                self.sql.execute("DELETE FROM setting_versions WHERE key = ?", (key,))
