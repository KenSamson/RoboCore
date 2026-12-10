"""Federated rooms (federation M4). Design: docs/federation-build.md, "M4
design"; spec §7 "Federated rooms", §10.1.

The home bot is the only authority for a room (members, numbers,
passwords, bans: rooms.py, unchanged). Rooms are local unless their owner
says `rset ROOM federate yes`; then every peer gets a ROOM_OFFER and keeps
a proxy row in `rooms` (home_bot_id = the home peer) so its people can
join, post, `use` and `who` it; those commands travel as ROOM_CMD and the
home answers with a receipt DM. Posts reach members near another bot as
one ROOM_DELIVER per peer.
"""
from __future__ import annotations

import time

import rooms
from delivery import fit

YES = ("yes", "on", "1", "true")


class FedRooms:
    def __init__(self, db, fed, engine, log=print, max_reply: int = 150):
        self.db, self.fed, self.engine, self.log, self.max_reply = db, fed, engine, log, max_reply
        fed.on("ROOM_OFFER", self._offer)
        fed.on("ROOM_CLOSE", self._close)
        fed.on("ROOM_CMD", self._cmd)
        fed.on("ROOM_DELIVER", self._deliver)
        fed.hello_hooks.append(self.offer_all)

    @property
    def sql(self):
        return self.db.state

    # ---------- home side ----------

    def federated(self, name: str) -> bool:
        return str(rooms.setting(self.db, name, "federate", "no") or "no").strip().lower() in YES

    def set_federate(self, name: str, value: str, by: str) -> str:
        r = rooms.row(self.db, name)
        if r is None:
            return f"No room {name[:20]} here (only its home bot can federate it)."
        v = value.lower()
        if v not in YES + ("no", "off", "0", "false"):
            return f"rset {r['name']} federate yes|no"
        on = v in YES
        self.db.set(f"room:{r['name']}", "federate", "yes" if on else "no", by)
        rooms._log(self.db, f"federate {'yes' if on else 'no'}", r["name"], by)
        if on:
            n = self.fed.broadcast("ROOM_OFFER", room=r["name"], desc=self._desc(r["name"]))
            return (f"{r['name']}: federated; offered to {n} peer bot(s). Their people join with "
                    f"join {r['name']}." if n else f"{r['name']}: federated (no peers yet).")
        n = self.fed.broadcast("ROOM_CLOSE", room=r["name"])
        return f"{r['name']}: local only again ({n} peer bot(s) told; members there get nothing now)."

    def _desc(self, name: str) -> str:
        d = str(rooms.setting(self.db, name, "description", "") or "")
        return "" if d.startswith("(no description") else d[:60]

    def offer_all(self, bot: dict) -> None:
        """A peer said hello: tell it about our federated rooms."""
        for (name,) in self.sql.execute("SELECT name FROM rooms WHERE home_bot_id IS NULL"
                                        " AND closed_at IS NULL").fetchall():
            if self.federated(name):
                self.fed.send(bot["id"], "ROOM_OFFER", room=name, desc=self._desc(name))

    def fanout(self, plan: dict, author_id: int | None, author_name: str) -> int:
        """Queue a stored post (rooms.post's plan) to its recipients: through
        this bot's engine, or, in a federated room, as one ROOM_DELIVER per
        peer bot for the members near it. Returns how many people."""
        local, far = list(plan["recipients"]), {}
        if self.federated(plan["room"]) and local:
            q = ",".join("?" * len(local))
            local = []
            for uid, addr, name in self.sql.execute(
                    f"SELECT id, addr, name FROM users WHERE id IN ({q})", plan["recipients"]).fetchall():
                peer = self.fed.route(addr or "")
                if peer is None:
                    local.append(uid)
                else:
                    far.setdefault(peer["id"], (peer, []))[1].append((uid, addr, name))
        n = 0
        for seq, text in plan["posts"]:
            n = self.engine.enqueue_room(plan["room_id"], seq, text, author_id, author_name,
                                         local, plan["ttl_s"]) if local else 0
        last = plan["posts"][-1][0]
        for peer, people in far.values():
            self.fed.send(peer["id"], "ROOM_DELIVER", room=plan["room"], posts=plan["posts"],
                          to=[[a, nm] for _, a, nm in people])
            for uid, _, _ in people:  # the peer has them now
                self.sql.execute("UPDATE room_members SET last_delivered_seq = MAX(last_delivered_seq, ?)"
                                 " WHERE room_id = ? AND user_id = ?", (last, plan["room_id"], uid))
            self.log(f"   {plan['room']} #{plan['seq']}: {len(people)} member(s) via {peer['tag']}")
        return len(local) + sum(len(p) for _, p in far.values())

    def _cmd(self, bot: dict, m: dict) -> None:
        """A person on a peer bot did something in one of our rooms."""
        key, name, op = str(m.get("key") or ""), str(m.get("name") or "?"), m.get("op")
        room = str(m.get("room") or "")
        r = rooms.row(self.db, room)
        if r is None or not self.federated(r["name"]):
            return self._answer(bot, key, name, f"No room {room[:20]} at {self.fed.tag()} (or not shared).")
        uid = self.fed.user_id(key, name)
        role = self.sql.execute("SELECT role FROM users WHERE id = ?", (uid,)).fetchone() if uid else None
        if uid is None or (role and role[0] == "blocked"):
            return None
        text = None
        if op == "join":
            text, since = rooms.join(self.db, uid, "user", r["name"], m.get("pw") or None)
            text += self._catchup(bot, r, uid, key, name, since)
        elif op == "leave":
            text = rooms.leave(self.db, uid, r["name"])
        elif op == "mute":
            text = rooms.mute(self.db, uid, r["name"], m.get("arg") or None)
        elif op == "who":
            if not rooms.is_in(self.db, r["id"], uid):
                text = f"who {r['name']} is for its members."
            else:
                nm, people = rooms.who(self.db, r["name"])
                text = f"{nm} ({len(people)}): " + ", ".join(people)
        elif op == "post":
            err, plan = rooms.post(self.db, uid, name, "user", r["name"], str(m.get("text") or ""),
                                   self.max_reply)
            if err:
                text = err
            else:
                n = self.fanout(plan, uid, name)
                self.log(f"   {plan['room']} #{plan['seq']} from {name} via {bot['tag']}: queued to {n}")
                if not plan["recipients"]:
                    text = f"{plan['room']} #{plan['seq']} kept; nobody else is in {plan['room']} yet."
        else:
            self.log(f"   federation: unknown room op {op!r} from {bot['tag']}")
        if text:
            self._answer(bot, key, name, text)

    def _catchup(self, bot: dict, r: dict, uid: int, key: str, name: str, since: int | None) -> str:
        """A member back in a room from a peer bot: send what they missed
        there (the newest catchup_max), like queue_catchup does here."""
        if since is None:
            return ""
        posts, skipped = rooms.catchup(self.db, r["id"], uid, since)
        if posts:
            self.fed.send(bot["id"], "ROOM_DELIVER", room=r["name"], posts=posts, to=[[key, name]])
            self.sql.execute("UPDATE room_members SET last_delivered_seq = MAX(last_delivered_seq, ?)"
                             " WHERE room_id = ? AND user_id = ?", (posts[-1][0], r["id"], uid))
        self.log(f"   catch-up {r['name']} for {name} via {bot['tag']}: {len(posts)} post(s), {skipped} skipped")
        if skipped:
            return f" {len(posts)} missed post(s) coming; {skipped} older: last {r['name']} {len(posts) + skipped}"
        return f" {len(posts)} missed post(s) coming." if posts else ""

    def _answer(self, bot: dict, key: str, name: str, text: str) -> None:
        self.fed.send_dm(bot, key, name, [fit(text, self.max_reply)], "receipt")

    # ---------- peer side ----------

    def _offer(self, bot: dict, m: dict) -> None:
        room = str(m.get("room") or "").lower()
        if not rooms.NAME_RE.match(room):
            return
        row = self.sql.execute("SELECT id FROM rooms WHERE home_bot_id = ? AND name = ?",
                               (bot["id"], room)).fetchone()
        if row:
            self.sql.execute("UPDATE rooms SET closed_at = NULL WHERE id = ?", (row[0],))
        else:
            self.sql.execute("INSERT INTO rooms (name, home_bot_id, remote_room_id) VALUES (?, ?, ?)",
                             (room, bot["id"], room))
        if m.get("desc"):
            self.db.set(f"room:{room}@{bot['tag']}", "description", str(m["desc"])[:60], f"peer:{bot['tag']}")
        self.log(f"   federation: room {room} offered by {bot['tag']}")

    def _close(self, bot: dict, m: dict) -> None:
        room = str(m.get("room") or "").lower()
        row = self.sql.execute("SELECT id FROM rooms WHERE home_bot_id = ? AND name = ?",
                               (bot["id"], room)).fetchone()
        if row:
            self.sql.execute("UPDATE rooms SET closed_at = ? WHERE id = ?", (int(time.time()), row[0]))
            self.sql.execute("UPDATE users SET current_room_id = NULL WHERE current_room_id = ?", (row[0],))
            self.log(f"   federation: room {room} at {bot['tag']} is local there again")

    def remote(self, name: str | None) -> dict | None:
        """An open proxy room by name ('lobby' or 'lobby@One'), with its home peer."""
        if not name or self.sql is None:
            return None
        room, _, tag = name.lstrip(">").lower().partition("@")
        rows = self.sql.execute(
            "SELECT r.id, r.name, b.id, b.tag FROM rooms r JOIN bots b ON b.id = r.home_bot_id"
            " WHERE r.name = ? AND r.closed_at IS NULL AND b.trust = 'peer'", (room,)).fetchall()
        rows = [x for x in rows if not tag or x[3].lower() == tag]
        if len(rows) != 1:
            return None
        rid, rname, bid, btag = rows[0]
        return {"id": rid, "name": rname, "bot_id": bid, "tag": btag, "label": f"{rname}@{btag}"}

    def forward(self, rr: dict, op: str, key: str, name: str, **kw) -> None:
        self.fed.send(rr["bot_id"], "ROOM_CMD", op=op, room=rr["name"], key=key, name=name, **kw)
        self.log(f"   federation: {op} {rr['label']} for {name} -> {rr['tag']}")

    def listing(self) -> list[str]:
        out = []
        for name, tag in self.sql.execute(
                "SELECT r.name, b.tag FROM rooms r JOIN bots b ON b.id = r.home_bot_id"
                " WHERE r.closed_at IS NULL AND b.trust = 'peer' ORDER BY r.name").fetchall():
            d = self.db.get(f"room:{name}@{tag}", "description") or ""
            out.append(f"{name}@{tag}" + (f" {d[:40]}" if d else ""))
        return out

    def _deliver(self, bot: dict, m: dict) -> None:
        posts = [str(t) for _, t in (m.get("posts") or [])]
        n = 0
        for key, name in m.get("to") or []:
            n += bool(self.engine.enqueue_many(str(key), str(name), posts, "room", origin_bot_id=bot["id"]))
        self.log(f"   federation: {m.get('room')} post(s) from {bot['tag']}: queued to {n} here")
