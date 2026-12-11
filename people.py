"""People group-wide (backlog B3 step F2; spec 23.4).

One person = one key (users.addr: a MeshCore key or lxmf:<address>), the
same on every bot of the federation group. What the group shares, per
person, field by field: role (not Pi owners: they stay per bot), name,
alias, share, receipts, gowner (group owner) and each tag ("tag:statrep").
Each field keeps when and on which bot it was last changed
(person_versions); "last change wins", (time, origin) compared.

- A change here (robodb.person_changed / on_role) goes into the change
  log as person.set {f, v} (fedsync), so every peer applies it.
- The audit (fedaudit) has an area "people": one record per person and
  field, so a peer that missed changes is repaired.
- The one-time merge (owner: `group merge`, then `group merge yes`):
  each bot gives the fields it already has a version (old times, so any
  real change wins), then they audit each other. The dry run asks each
  peer for its list and reports what each side would get. People are
  matched by key, never by id, so RadioManAlpha and RadioManAlpha_p
  stay two people.
- Group owners: owners on every bot in the group, except for what's
  about one bot's hardware (PI_ONLY in the listener). Only a group owner
  names another; while there are none, a Pi owner names the first.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import fedaudit

FLAGS = ("share", "receipts", "gowner")
FIELDS = ("role", "name", "alias") + FLAGS
ROLES = ("user", "admin", "guest", "blocked")   # Pi owners ("owner") never travel


def share_from(db, log=print) -> "People":
    """For another process (the web pages): changes made there go into the
    change log too; the listener sends them on (it reads the log each step)."""
    import federation
    import fedsync
    fed = federation.Federation(db, log)
    fs = fedsync.FedSync(fed, log)
    p = People(db, fed, fs, None, log, listen=False)
    db.on_role = p.role_changed
    db.on_person = lambda addr, f, v, by: p.changed(addr, f, v, by)
    return p


class People:
    def __init__(self, db, fed, fsync, faudit, log=print, listen: bool = True):
        self.db, self.fed, self.fsync, self.faudit, self.log = db, fed, fsync, faudit, log
        self.snaps: dict[int, list] = {}      # peer bot id -> its people list (merge dry run)
        self.report_to = None                 # fn(text): who asked for the dry run
        self.settings = None                  # groupsettings.GroupSettings: in the merge too (F3)
        self.now = time.time
        if not listen:
            return  # only records changes (the web process)
        fsync.on_apply("person.set", self._apply_change)
        faudit.add_area(fedaudit.Area("people", self._rows, self._get, self._put))
        fed.on("PEOPLE_ASK", self._ask_in)
        fed.on("PEOPLE_SNAP", self._snap_in)
        fed.on("PEOPLE_MERGE", self._merge_in)

    @property
    def sql(self):
        return self.db.state

    # ---------- values ----------

    def _uid(self, addr: str, name: str | None = None, make: bool = False) -> int | None:
        row = self.sql.execute("SELECT id FROM users WHERE addr = ?", (addr,)).fetchone()
        if row or not make:
            return row[0] if row else None
        return self.fed.user_id(addr, name)

    def value(self, addr: str, field: str):
        if field.startswith("tag:"):
            return int(bool(self.sql.execute("SELECT 1 FROM user_tags t JOIN users u ON u.id = t.user_id"
                                             " WHERE u.addr = ? AND t.tag = ?", (addr, field[4:])).fetchone()))
        col = {"gowner": "group_owner"}.get(field, field)
        if col not in ("role", "name", "alias", "share", "receipts", "group_owner"):
            return None
        row = self.sql.execute(f"SELECT {col} FROM users WHERE addr = ?", (addr,)).fetchone()
        return row[0] if row else None

    def _store(self, addr: str, field: str, v, at: int, origin: str) -> bool:
        """Write a value that came from a peer (no change recorded). False = not applied."""
        uid = self._uid(addr, v if field == "name" and isinstance(v, str) else None, make=True)
        if uid is None:
            return False
        try:
            if field == "role":
                if v not in ROLES or self.value(addr, "role") == "owner":
                    return False
                name = self.value(addr, "name") or addr[:12]
                self.db.set_role(addr, name, v, by="peer:sync", at=at)
            elif field == "name":
                if not isinstance(v, str) or not v.strip():
                    return False
                self.sql.execute("UPDATE users SET name = ? WHERE id = ?", (v[:40], uid))
            elif field == "alias":
                self.sql.execute("UPDATE users SET alias = ? WHERE id = ?", ((str(v)[:20] if v else None), uid))
            elif field in FLAGS:
                col = {"gowner": "group_owner"}.get(field, field)
                self.sql.execute(f"UPDATE users SET {col} = ? WHERE id = ?", (int(bool(v)), uid))
            elif field.startswith("tag:") and 1 <= len(field) - 4 <= 20:
                if v:
                    self.sql.execute("INSERT INTO user_tags (user_id, tag, set_by) VALUES (?, ?, 'sync')"
                                     " ON CONFLICT DO NOTHING", (uid, field[4:]))
                else:
                    self.sql.execute("DELETE FROM user_tags WHERE user_id = ? AND tag = ?", (uid, field[4:]))
            else:
                return False
        except Exception as exc:   # e.g. an alias someone else has here
            self.log(f"   people: {addr[:12]} {field} not applied: {exc}")
            return False
        self._version(addr, field, at, origin)
        return True

    def _version(self, addr: str, field: str, at: int, origin: str) -> None:
        self.sql.execute("INSERT INTO person_versions (addr, field, at, origin) VALUES (?, ?, ?, ?)"
                         " ON CONFLICT(addr, field) DO UPDATE SET at = excluded.at, origin = excluded.origin",
                         (addr, field, int(at), origin))

    def _ver(self, addr: str, field: str) -> tuple | None:
        row = self.sql.execute("SELECT at, origin FROM person_versions WHERE addr = ? AND field = ?",
                               (addr, field)).fetchone()
        return (row[0], row[1]) if row else None

    # ---------- changes made here ----------

    def changed(self, addr: str, field: str, v, by: str = "") -> None:
        """A shared field was changed on this bot (already written): version it
        and send it to the group."""
        if self.sql is None or not addr or (field == "role" and v not in ROLES):
            return
        if not self.fed.group()[1]:
            return  # no group: nothing to share it with
        at = int(self.now())
        seq = self.fsync.record("person.set", addr, {"f": field, "v": v})
        if seq is not None:   # None: the clock isn't synced (logged there)
            self._version(addr, field, at, self.fsync.origin())

    def role_changed(self, addr: str, name: str, role: str, at: int) -> None:
        """robodb.on_role: group peers get it as person.set, others as ROLE."""
        self.changed(addr, "role", role)
        self.fed.role_changed(addr, name, role, at)

    def _apply_change(self, c: dict) -> None:
        b = c["body"] or {}
        field, v = str(b.get("f") or ""), b.get("v")
        cur = self._ver(c["key"], field)
        if cur is None or (c["at"], c["origin"]) > cur:
            if self._store(c["key"], field, v, c["at"], c["origin"]):
                self.log(f"   people: {self.value(c['key'], 'name') or c['key'][:12]} {field} -> {v}"
                         f" (from {self.fsync._tag_of(c['origin'])})")

    # ---------- the audit area ----------

    def _rows(self):
        for addr, field, at, origin in self.sql.execute("SELECT addr, field, at, origin FROM person_versions").fetchall():
            yield f"{addr} {field}", [at, origin], {"v": self.value(addr, field)}

    def _get(self, key: str):
        addr, _, field = key.partition(" ")
        ver = self._ver(addr, field)
        return ([ver[0], ver[1]], {"v": self.value(addr, field)}) if ver else None

    def _put(self, key: str, ver: list, content: dict) -> None:
        addr, _, field = key.partition(" ")
        if not self._store(addr, field, (content or {}).get("v"), int(ver[0]), str(ver[1])):
            self._version(addr, field, int(ver[0]), str(ver[1]))  # keep the audit from asking again

    # ---------- the one-time merge ----------

    def proposed(self) -> list[list]:
        """What this bot would share: its versioned fields, plus a version for
        each field it has but never versioned (old times, so real changes win).
        [addr, field, at, origin, value, name]."""
        out, mine = [], self.fsync.origin()
        have = {(a, f) for a, f in self.sql.execute("SELECT addr, field FROM person_versions")}
        for a, f, at, o in self.sql.execute("SELECT addr, field, at, origin FROM person_versions").fetchall():
            out.append([a, f, at, o, self.value(a, f), self.value(a, "name")])
        for uid, a, name, role, role_ts, alias, share, rec, gown, first, last in self.sql.execute(
                "SELECT id, addr, name, role, role_ts, alias, share, receipts, group_owner, first_seen,"
                " COALESCE(last_heard, first_seen) FROM users WHERE addr IS NOT NULL").fetchall():
            cand = [("name", name, last)]
            if role in ("user", "admin", "blocked") or (role == "guest" and role_ts):
                cand.append(("role", role, role_ts or first))
            if alias:
                cand.append(("alias", alias, first))
            for f, v in (("share", share), ("receipts", rec), ("gowner", gown)):
                if v:
                    cand.append((f, 1, first))
            for t, at in self.sql.execute("SELECT tag, set_at FROM user_tags WHERE user_id = ?", (uid,)):
                cand.append((f"tag:{t.lower()}", 1, at))
            for f, v, at in cand:
                if (a, f) not in have:
                    out.append([a, f, int(at or 0), mine, v, name])
        return out

    def bootstrap(self) -> int:
        """Give every unversioned field here its version (the merge, this side)."""
        n = 0
        mine = self.fsync.origin()
        for a, f, at, o, v, _ in self.proposed():
            if o == mine and self._ver(a, f) is None:
                self._version(a, f, at, o)
                n += 1
        self.db.set("federation", "people_merged", time.strftime("%Y-%m-%d %H:%M"), "people merge")
        return n

    def merge_dry_run(self, report_to=None) -> str:
        peers = self.fsync._peers()
        if not peers:
            return "No peers in this bot's federation group."
        self.report_to = report_to
        for p in peers:
            self.snaps.pop(p["id"], None)
            self.fed.send(p["id"], "PEOPLE_ASK")
        return (f"Asked {', '.join(p['tag'] for p in peers)} for their people; the report follows in a"
                f" minute (full list: logs/merge-report.txt). Nothing changes until: group merge yes")

    def _ask_in(self, bot: dict, msg: dict) -> None:
        if any(p["id"] == bot["id"] for p in self.fsync._peers()):
            self.fed.send(bot["id"], "PEOPLE_SNAP", people=self.proposed(),
                          settings=self.settings.proposed() if self.settings else [])

    def _snap_in(self, bot: dict, msg: dict) -> None:
        if not any(p["id"] == bot["id"] for p in self.fsync._peers()):
            return
        text, lines = self.compare(bot["tag"], msg.get("people") or [], msg.get("settings") or [])
        self.log(f"   people: merge dry run with {bot['tag']}: {text}")
        path = Path(self.db.data).parent / "logs" / "merge-report.txt"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("\n".join([f"Merge dry run with {bot['tag']}, {time.strftime('%Y-%m-%d %H:%M')}",
                                       text, ""] + lines) + "\n", encoding="utf-8")
        except OSError as exc:
            self.log(f"   people: merge report not written: {exc}")
        if self.report_to:
            self.report_to(text)

    def compare(self, tag: str, theirs: list, their_settings: list | None = None) -> tuple[str, list[str]]:
        """The dry-run report: what each side would get. (summary, detail lines)"""
        me = self.fed.tag()
        mine = {(r[0], r[1]): r for r in self.proposed()}
        them = {}
        for r in theirs:
            try:
                them[(str(r[0]), str(r[1]))] = [str(r[0]), str(r[1]), int(r[2]), str(r[3]), r[4], r[5]]
            except (TypeError, ValueError, IndexError):
                continue
        people_me = {a for a, _ in mine}
        people_them = {a for a, _ in them}
        new_here = people_them - people_me
        new_there = people_me - people_them
        lines, differ = [], 0
        for a in sorted(new_here):
            lines.append(f"{me} gets new person {them.get((a, 'name'), [0] * 6)[4] or a[:12]} ({a[:12]})")
        for a in sorted(new_there):
            lines.append(f"{tag} gets new person {mine.get((a, 'name'), [0] * 6)[4] or a[:12]} ({a[:12]})")
        for k in sorted(set(mine) & set(them)):
            m, t = mine[k], them[k]
            if m[4] == t[4]:
                continue
            differ += 1
            win = m if (m[2], m[3]) >= (t[2], t[3]) else t
            nm = m[5] or t[5] or k[0][:12]
            lines.append(f"{nm} ({k[0][:12]}) {k[1]}: {me} {m[4]!r}, {tag} {t[4]!r} -> {win[4]!r}"
                         f" (changed later on {me if win is m else tag})")
        only = 0
        for k in sorted(set(them) - set(mine)):
            if k[0] in people_me:
                only += 1
                t = them[k]
                lines.append(f"{t[5] or k[0][:12]} ({k[0][:12]}) {k[1]}: set only on {tag} ({t[4]!r}) -> {me} gets it")
        for k in sorted(set(mine) - set(them)):
            if k[0] in people_them:
                only += 1
                m = mine[k]
                lines.append(f"{m[5] or k[0][:12]} ({k[0][:12]}) {k[1]}: set only on {me} ({m[4]!r}) -> {tag} gets it")
        text = (f"{me} has {len(people_me)} people, {tag} {len(people_them)}: {me} gets {len(new_here)} new,"
                f" {tag} gets {len(new_there)} new; {differ} field(s) differ, {only} set on one side only.")
        if self.settings is not None:
            sd, so, sl = self.settings.compare(me, tag, their_settings or [])
            lines += sl
            text += f" Settings, profiles, STATREPs: {sd} differ, {so} on one side only."
        text += " Send group merge yes to do it."
        return text, lines

    def merge(self) -> str:
        peers = self.fsync._peers()
        if not peers:
            return "No peers in this bot's federation group."
        n = self.bootstrap() + (self.settings.bootstrap() if self.settings else 0)
        for p in peers:
            self.fed.send(p["id"], "PEOPLE_MERGE")
        self.log(f"   people: merge: {n} field(s) versioned here; asked {', '.join(p['tag'] for p in peers)}")
        return (f"Merging: {n} field(s) here; {', '.join(p['tag'] for p in peers)} do the same and audit with"
                f" this bot. `sync` shows the result.")

    def _merge_in(self, bot: dict, msg: dict) -> None:
        if not any(p["id"] == bot["id"] for p in self.fsync._peers()):
            return
        n = self.bootstrap() + (self.settings.bootstrap() if self.settings else 0)
        self.log(f"   people: merge asked by {bot['tag']}: {n} field(s) versioned here; auditing with it")
        self.faudit.start_soon(bot["id"])

    # ---------- group owners ----------

    def group_owners(self) -> list[tuple[str, str]]:
        return [tuple(r) for r in self.sql.execute(
            "SELECT name, addr FROM users WHERE group_owner = 1 ORDER BY name COLLATE NOCASE")]

    def set_group_owner(self, addr: str, name: str, on: bool, by_group_owner: bool, by_pi_owner: bool,
                        by: str = "") -> str:
        if not self.fed.group()[0]:
            return "This bot is in no federation group: group owners belong to a group."
        owners = self.group_owners()
        if not by_group_owner and not (by_pi_owner and not owners):
            return ("Only a group owner names or removes group owners." if owners else
                    "Only this bot's own owners name the first group owner.")
        uid = self._uid(addr, name, make=True)
        if uid is None:
            return f"{name}: unknown."
        cur = bool(self.value(addr, "gowner"))
        if cur == on:
            return f"{name} is {'already' if on else 'not'} a group owner."
        if not on and len(owners) == 1:
            return f"{name} is the last group owner; name another first."
        self.sql.execute("UPDATE users SET group_owner = ? WHERE id = ?", (int(on), uid))
        self.db.event("role", "sys", peer_name=name, peer_key=addr[:12], transport=None,
                      text=f"{name}: group owner {'on' if on else 'off'}", info={"by": by})
        self.changed(addr, "gowner", int(on))
        return f"{name} is {'now a group owner (an owner on every bot in the group)' if on else 'no longer a group owner'}."

    def is_group_owner(self, prefix: str) -> bool:
        """By MeshCore key prefix (12+ hex) or lxmf:<address>."""
        if self.sql is None or not prefix:
            return False
        try:
            if prefix.startswith("lxmf:"):
                row = self.sql.execute("SELECT group_owner FROM users WHERE lxmf_hash = ?", (prefix[5:],)).fetchone()
            else:
                p = prefix.lower()
                row = self.sql.execute("SELECT max(group_owner) FROM users WHERE pubkey >= ? AND pubkey < ?",
                                       (p, p + "g")).fetchone()
        except Exception:
            return False
        return bool(row and row[0])
