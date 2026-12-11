"""Federated rooms (federation M4); in a federation group only with peers
outside it (F6: grouprooms.py shares every room inside the group). Design: docs/federation-build.md, "M4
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

import re
import time

import rooms
from delivery import fit

YES = ("yes", "on", "1", "true")
WIRE_MAX = 158  # a label "@Tag" may take a reply past max_reply; still under the radio's ~160 bytes
SHARED_KEEP = 50  # newest posts of a shared room kept on a visiting bot (spec 22.13; [federation] shared_room_keep)


def qualify(text: str, room: str, tag: str) -> str:
    """Name a shared room by its full name (lxtest -> lxtest@Two) in what
    goes to a member on another bot: there `lxtest` may be a room of that
    bot's own (owner, 2026-12-10). Leaves lxtest@... and longer names alone."""
    return re.sub(rf"(?<![\w-]){re.escape(room)}(?![\w@-])", f"{room}@{tag}", text)


class FedRooms:
    def __init__(self, db, fed, engine, log=print, max_reply: int = 150):
        self.db, self.fed, self.engine, self.log, self.max_reply = db, fed, engine, log, max_reply
        fed.on("ROOM_OFFER", self._offer)
        fed.on("ROOM_CLOSE", self._close)
        fed.on("ROOM_CMD", self._cmd)
        fed.on("ROOM_DELIVER", self._deliver)
        fed.on("ROOM_RESULT", self._result)
        fed.hello_hooks.append(self.offer_all)

    @property
    def sql(self):
        return self.db.state

    # ---------- home side ----------

    def federated(self, name: str) -> bool:
        return str(rooms.setting(self.db, name, "federate", "no") or "no").strip().lower() in YES

    def set_federate(self, name: str, value: str, by: str) -> str:
        out = self._set_federate(name, value, by)
        if self.fed.group()[1] and value.lower() in YES + ("no", "off", "0", "false") and rooms.row(self.db, name):
            out = fit(out + f" (Group {self.fed.group()[0]} has every room already: this is for peers outside it.)", 150)
        return out

    def _set_federate(self, name: str, value: str, by: str) -> str:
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
        if self.fed.same_group(bot):
            return  # the group has every room already (F6)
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
                          to=[[a, nm] for _, a, nm in people], report=1)
            for uid, _, _ in people:  # the peer has them now
                self.sql.execute("UPDATE room_members SET last_delivered_seq = MAX(last_delivered_seq, ?)"
                                 " WHERE room_id = ? AND user_id = ?", (last, plan["room_id"], uid))
            self.log(f"   {plan['room']} #{plan['seq']}: {len(people)} member(s) via {peer['tag']}")
        return len(local) + sum(len(p) for _, p in far.values())

    def _cmd(self, bot: dict, m: dict) -> None:
        """A person on a peer bot did something in one of our rooms."""
        if self.fed.same_group(bot):  # F6: rooms travel through the group layer (grouprooms.py)
            return None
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
        elif op in ("last", "days"):
            err, dms, _, reply = rooms.playback_plan(self.db, r, uid, "user", op,
                                                     [r["name"]] + [str(w) for w in m.get("words") or []][:3],
                                                     self.max_reply)
            if err:
                text = err
            else:  # the playback, then the summary, through their bot
                dms[-1] = dms[-1].replace(f"end of {r['name']} (", f"end of {r['name']}@{self.fed.tag()} (")
                self.fed.send_dm(bot, key, name, [fit(d, WIRE_MAX) for d in dms], "playback")
                text = reply
        elif op == "admin":
            text = self._admin(bot, uid, name, r, [str(w) for w in m.get("words") or []][:8])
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
            self._answer(bot, key, name, text, r["name"])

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

    def _admin(self, bot: dict, uid: int, name: str, r: dict, w: list[str]) -> str:
        """rset / rpw / kick / member for one of our rooms, from a person on a
        peer bot: only the room's own owners (room_members role 'owner');
        being an owner of that other bot gives no rights here."""
        mem = rooms.membership(self.db, r["id"], uid)
        if not mem or mem[0] != "owner" or mem[2]:
            return f"Only {r['name']}'s owners can change it (from another bot too)."
        by, rn = f"{name}@{bot['tag']}", r["name"]
        cmd = w[0].lower() if w else ""
        if cmd == "rset" and len(w) == 4:
            if w[2].lower() == "federate":
                return self.set_federate(rn, w[3], by)
            return rooms.set_flag(self.db, rn, w[2], w[3], by)
        if cmd == "rpw" and len(w) == 3:
            return rooms.set_password(self.db, rn, w[2], by)
        import profiles
        if cmd == "kick" and len(w) >= 3:
            p, err = profiles.pick(self.db, " ".join(w[1:-1]))
            return err or rooms.leave(self.db, p[0], rn, by)
        if cmd == "member" and len(w) >= 4 and w[1].lower() in ("add", "del"):
            role = w[-1].lower() if w[-1].lower() in ("reader", "member", "owner") else "member"
            who = w[3:-1] if role != "member" or w[-1].lower() == "member" else w[3:]
            p, err = profiles.pick(self.db, " ".join(who))
            if err:
                return err
            if w[1].lower() == "del":
                return rooms.leave(self.db, p[0], rn, by)
            return rooms.add(self.db, p[0], rn, role, by)[0]
        return "rset ROOM flag on|off, rpw ROOM pw|-, kick NAME ROOM, member add|del ROOM NAME"

    def _answer(self, bot: dict, key: str, name: str, text: str, room: str | None = None) -> None:
        if room:
            text = qualify(fit(text, self.max_reply), room, self.fed.tag())
        self.fed.send_dm(bot, key, name, [fit(text, WIRE_MAX)], "receipt")

    # ---------- peer side ----------

    def _offer(self, bot: dict, m: dict) -> None:
        if self.fed.same_group(bot):  # F6: rooms travel through the group layer (grouprooms.py)
            return None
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
        if self.fed.same_group(bot):  # F6: rooms travel through the group layer (grouprooms.py)
            return None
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
        if self.fed.same_group(bot):  # F6: rooms travel through the group layer (grouprooms.py)
            return None
        room = str(m.get("room") or "").lower()
        proxy = self.sql.execute("SELECT id FROM rooms WHERE home_bot_id = ? AND name = ?",
                                 (bot["id"], room)).fetchone()
        to = [(str(k), str(nm)) for k, nm in m.get("to") or [] if k]
        n = 0
        # posts come as "[room] Name: text"; here they show as [room@Home]
        label = f"[{room}@{bot['tag']}] "
        relabel = lambda t: fit(label + t[len(room) + 3:], WIRE_MAX) if t.startswith(f"[{room}] ") else t
        if proxy:
            try:
                self.keep_copy(proxy[0], room, m.get("posts") or [], to)
            except Exception as exc:
                self.log(f"   federation: {room}: couldn't keep a copy: {exc}")
        if m.get("report") and proxy:
            # new posts: kept as room messages of the proxy room, so the engine
            # tells room_done() when they've all settled (-> ROOM_RESULT home)
            uids = [u for u in (self.engine.user_id(k, nm) for k, nm in to) if u]
            for seq, text in m.get("posts") or []:
                n = self.engine.enqueue_room(proxy[0], int(seq), relabel(str(text)), None, "", uids)
                self.sql.execute("UPDATE messages SET origin_bot_id = ? WHERE room_id = ? AND room_seq = ?",
                                 (bot["id"], proxy[0], int(seq)))
        else:  # catch-up: just deliver
            posts = [relabel(str(t)) for _, t in (m.get("posts") or [])]
            for key, name in to:
                n += bool(self.engine.enqueue_many(key, name, posts, "room", origin_bot_id=bot["id"]))
        self.log(f"   federation: {room} post(s) from {bot['tag']}: queued to {n} here")

    def keep_copy(self, proxy_id: int, room: str, posts: list, to: list) -> None:
        """Keep the newest SHARED_KEEP posts of a shared room here (for the web
        pages), and note for each person here the newest one they were sent."""
        keep = self.db.get_int("federation", "shared_room_keep", SHARED_KEEP)
        head = f"[{room}] "
        top = None
        for seq, text in posts:
            text = str(text)
            body = text[len(head):] if text.startswith(head) else text
            who, sep, said = body.partition(": ")
            who, said = (who, said) if sep else ("?", body)
            self.sql.execute("INSERT OR REPLACE INTO room_posts (room_id, seq, author_label, text)"
                             " VALUES (?, ?, ?, ?)", (proxy_id, int(seq), who[:60], said))
            top = int(seq) if top is None else max(top, int(seq))
        if top is None:
            return
        self.sql.execute("DELETE FROM room_posts WHERE room_id = ? AND seq NOT IN (SELECT seq FROM room_posts"
                         " WHERE room_id = ? ORDER BY seq DESC LIMIT ?)", (proxy_id, proxy_id, keep))
        for key, name in to:
            uid = self.engine.user_id(key, name)
            if uid:
                self.sql.execute("INSERT INTO shared_seen (room_id, user_id, last_seq) VALUES (?, ?, ?)"
                                 " ON CONFLICT(room_id, user_id) DO UPDATE SET"
                                 " last_seq = MAX(last_seq, excluded.last_seq), at = unixepoch()",
                                 (proxy_id, uid, top))

    def room_done(self, message_id: str) -> bool:
        """Engine callback, peer side: all copies of a post from a home bot
        settled here. Report it home (ROOM_RESULT). True if it was one."""
        row = self.sql.execute(
            "SELECT r.name, m.room_seq, r.home_bot_id FROM messages m JOIN rooms r ON r.id = m.room_id"
            " WHERE m.id = ? AND r.home_bot_id IS NOT NULL", (message_id,)).fetchone()
        if not row:
            return False
        rows = self.sql.execute(
            "SELECT d.state, u.name FROM deliveries d JOIN users u ON u.id = d.recipient_id"
            " WHERE d.message_id = ? AND d.state != 'cancelled'", (message_id,)).fetchall()
        self.fed.send(row[2], "ROOM_RESULT", room=row[0], seq=row[1],
                      ok=sum(1 for s, _ in rows if s == "acked"),
                      held=[n for s, n in rows if s != "acked"][:20])
        return True

    def _result(self, bot: dict, m: dict) -> None:
        """Home side: how a post went for the members near a peer bot; told
        to the author like the post's own summary (setting `summary`)."""
        r = rooms.row(self.db, str(m.get("room") or ""))
        if r is None:
            return
        post = self.sql.execute("SELECT p.text, u.addr, u.name FROM room_posts p JOIN users u ON u.id = p.author_id"
                                " WHERE p.room_id = ? AND p.seq = ?", (r["id"], int(m.get("seq") or 0))).fetchone()
        if not post or not post[1]:
            return
        part = rooms.PART_RE.search(post[0] or "")
        if part and part.group(1) != part.group(2):
            return  # a split post: one summary, after its last part
        mode = str(rooms.setting(self.db, r["name"], "summary", "held")).strip().lower()
        held = [str(x) for x in m.get("held") or []]
        okn = int(m.get("ok") or 0)
        if mode not in ("all", "held") or (mode == "held" and not held):
            return
        tail = f" ({', '.join(held)} held)" if held else ""
        text = fit(f"{r['name']} #{m.get('seq')} via {bot['tag']}: {okn}/{okn + len(held)} delivered{tail}",
                   self.max_reply)
        self.log(f"   {text}")
        to = self.fed.route(post[1]) if not post[1].startswith("lxmf:") else None
        if to is not None:
            self.fed.send_dm(to, post[1], post[2], [text], "receipt")
        else:
            self.engine.enqueue(post[1], post[2], text, "receipt")
