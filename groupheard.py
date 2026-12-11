"""Who heard whom, group-wide (backlog B3 step F8; spec 23.3).

Each bot notes when it hears someone (its radio, or an LXMF person
messaging it): group_heard (schema v27), its own row per person, at most
every 30 minutes (federation.heard()). The group layer carries those rows
to the other bots of the group, where they land in group_heard and in
fed_heard, so `where`, route() (who delivers, F6) and hand-over work as
with HEARD. With [federation] share_places (a group setting) the bot's
own position of that person goes along and is kept as "via TAG".

HEARD still goes to peers outside the group (with their [peer:TAG]
share_places switch).
"""
from __future__ import annotations

import json

import groupsettings as G


class GroupHeard:
    def __init__(self, db, fed, fsync, gs, log=print):
        self.db, self.fed, self.fsync, self.log = db, fed, fsync, log
        gs.register("heard", G.Kind("heard", self._value, self._write, self._proposed, noun="heard",
                                    show=lambda v: f"{v.get('how')} at {v.get('at')}"))
        fed.group_heard = self   # federation.heard() writes this bot's own rows here

    @property
    def sql(self):
        return self.db.state

    def active(self) -> bool:
        return self.sql is not None and bool(self.fed.group()[1])

    def note(self, key: str, name: str, how: str, at: int, place: list | None) -> None:
        """This bot heard someone (federation.heard, already throttled)."""
        uid = self.fed.user_id(key, name)
        if uid is None:
            return
        self.sql.execute("INSERT INTO group_heard (user_id, origin, how, at, name, place) VALUES (?, ?, ?, ?, ?, ?)"
                         " ON CONFLICT(user_id, origin) DO UPDATE SET how = excluded.how, at = excluded.at,"
                         " name = excluded.name, place = excluded.place",
                         (uid, self.fsync.origin(), how, int(at), (name or "")[:40] or None,
                          json.dumps(place) if place else None))

    def _value(self, rest: str):
        addr, _, origin = rest.partition(" ")
        row = self.sql.execute("SELECT h.how, h.at, h.name, h.place FROM group_heard h JOIN users u ON u.id = h.user_id"
                               " WHERE u.addr = ? AND h.origin = ?", (addr, origin)).fetchone()
        if row is None:
            return None
        out = {"how": row[0], "at": row[1], "name": row[2]}
        if row[3]:
            out["place"] = json.loads(row[3])
        return out

    def _write(self, rest: str, v) -> bool:
        addr, _, origin = rest.partition(" ")
        if not v or origin == self.fsync.origin():
            return True  # our own rows are ours
        how = v.get("how") if v.get("how") in ("meshcore", "rns-radio", "rns-net") else "meshcore"
        uid = self.fed.user_id(addr, v.get("name"))
        if uid is None:
            return False
        at = int(v.get("at") or 0)
        place = v.get("place") if isinstance(v.get("place"), list) and len(v["place"]) >= 5 else None
        self.sql.execute("INSERT INTO group_heard (user_id, origin, how, at, name, place) VALUES (?, ?, ?, ?, ?, ?)"
                         " ON CONFLICT(user_id, origin) DO UPDATE SET how = excluded.how, at = MAX(at, excluded.at),"
                         " name = excluded.name, place = excluded.place",
                         (uid, origin, how, at, v.get("name"), json.dumps(place) if place else None))
        bot = self.sql.execute("SELECT id, tag FROM bots WHERE origin_id = ?", (origin,)).fetchone()
        if place and self._share_places():   # kept even from a bot this one doesn't peer with (or a rebuilt one's old self)
            try:
                import places
                places.record(self.db, addr, float(place[0]), float(place[1]), f"via {bot[1] if bot else 'group'}",
                              place[2] if isinstance(place[2], (int, float)) else None, at=int(place[4]))
            except Exception as exc:
                self.log(f"   heard: place of {addr[:12]}: {exc}")
        if bot is None:
            return True  # a bot of the group this one doesn't peer with: kept in group_heard
        if v.get("name"):  # their name follows the peer's while this bot hasn't heard them itself
            self.sql.execute("UPDATE users SET name = ? WHERE id = ? AND last_heard IS NULL AND name != ?",
                             (v["name"][:40], uid, v["name"][:40]))
        self.sql.execute("INSERT INTO fed_heard (user_id, bot_id, how, at) VALUES (?, ?, ?, ?)"
                         " ON CONFLICT(user_id, bot_id, how) DO UPDATE SET at = MAX(at, excluded.at)",
                         (uid, bot[0], how, at))
        if how == "meshcore":
            p = self.fed.peer(bot[1])
            if p is not None:
                self.fed.hand_over(uid, addr, p)
        return True

    def _share_places(self) -> bool:
        return str(self.db.get("federation", "share_places", "yes")).strip().lower() in ("yes", "on", "1", "true")

    def _proposed(self):
        return self.sql.execute("SELECT u.addr || ' ' || h.origin, h.at FROM group_heard h JOIN users u ON u.id = h.user_id"
                                " WHERE u.addr IS NOT NULL").fetchall()
