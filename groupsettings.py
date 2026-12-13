"""Group settings (backlog B3 step F3; spec 23.1, owner decision 3).

Some settings belong to the federation group, not to one bot: set once,
the same on every bot. GROUP below lists them; everything else (radio,
airtime, delivery, channels, the bot's owners, its web address) stays
per bot. Also group-wide: the STATREP questions (statrep_fields) and
the profile field list (profile_fields), row by row.

How a change travels:
- Triggers (schema v22) mark every change to config, statrep_fields and
  profile_fields in setting_dirty, however it was made (a command, the
  web, set_config.py, sqlite by hand).
- step() (the listener, every second): a marked group-wide key goes into
  the change log as setting.set {v: ...} (fedsync) with this bot's
  version; per-bot keys are just unmarked. While the clock isn't synced
  (or the bot is in no group) a mark waits.
- A peer applies it if newer ("last change wins", (at, origin)); the
  audit (fedaudit) has an area "settings".
- The one-time merge (`group merge`, people.py) also lists settings
  that differ and versions the ones an owner changed (seed values that
  were never changed don't count).
"""
from __future__ import annotations

import time

import fedaudit

# (topic, field): "*" = every field of that topic
GROUP = {
    ("statrep", "*"),                     # guests, current_days, remind_h, call_at, timeout_min
    ("room:*", "*"),                      # defaults for every room (rooms are group-wide)
    ("places", "*"),
    ("health", "*"), ("report", "*"),     # each bot's morning check (health.py), who gets the report
    ("users", "*"),                       # profile limits, default visibility, open_signup
    ("relay", "*"),
    ("web", "signup"), ("web", "trust_days"), ("web", "admin_always_code"), ("web", "idle_h"),
    ("bot", "public_commands"), ("bot", "user_commands"), ("bot", "welcome_on_allow"),
    ("federation", "share_places"), ("federation", "log_keep_days"), ("federation", "audit_hour"),
    ("federation", "audit_tell"), ("federation", "audit_settle_s"), ("federation", "audit_timeout_min"), ("federation", "full_sync_days"),
}
TABLES = ("statrep_fields", "profile_fields")


def is_group(topic: str, field: str) -> bool:
    t, f = topic.lower(), field.lower()
    if t.startswith("room:"):  # every room's settings (F6: rooms are group-wide), and the defaults
        return True
    return (t, f) in GROUP or (t, "*") in GROUP


SKIP = "skip"   # a kind's write(): not taken, by design (e.g. a post past its room's ttl): no version, no retry

class Kind:
    """A kind of group key another module adds (F6 rooms): how to read and
    write it, its audit area, and how it merges. merge(local, incoming) ->
    the content to keep; None = last change wins (the default)."""
    def __init__(self, area: str, value, write, proposed=None, merge=None, settle_s: int = 0,
                 noun: str = "", show=None, resolve=None):
        # resolve(mine, theirs) -> the value to keep when `group merge` joins two
        # copies (e.g. the higher room role); None = the later change wins
        self.resolve = resolve
        self.area, self.value, self.write, self.proposed = area, value, write, proposed
        self.merge, self.settle_s, self.noun, self.show = merge, settle_s, noun or area.rstrip("s"), show


KINDS: dict[str, Kind] = {}


def is_group_key(key: str) -> bool:
    kind, _, rest = key.partition(":")
    if kind in TABLES:
        return bool(rest)
    if kind == "user_info":   # a person's profile field (F4): user_info:<addr> <field>
        addr, _, field = rest.partition(" ")
        return bool(addr) and bool(field)
    if kind in ("statrep", "statrep_expect"):   # a filed STATREP (by gid) / who's expected (F5)
        return bool(rest)
    if kind in KINDS:
        return bool(rest)
    if kind == "config":
        topic, _, field = rest.rpartition(".")
        return bool(topic) and is_group(topic, field)
    return False


STATREP_SETTLE_S = 20   # a report being answered changes every few seconds: share it once quiet
_LOCAL_COLS = ("id", "user_id", "gid")


def area_of(key: str) -> str:
    kind = key.partition(":")[0]
    if kind in KINDS:
        return KINDS[kind].area
    return {"user_info": "profiles", "statrep": "statreps", "statrep_expect": "statreps"}.get(kind, "settings")


def noun(key: str) -> str:
    kind = key.partition(":")[0]
    if kind in KINDS:
        return KINDS[kind].noun
    return {"profiles": "profile", "statreps": "statrep", "settings": "setting"}[area_of(key)]


class GroupSettings:
    def __init__(self, db, fed, fsync, faudit, log=print):
        self.db, self.fed, self.fsync, self.log = db, fed, fsync, log
        self.now = time.time
        self.cols: dict[str, list[str]] = {}
        self.settle_s = STATREP_SETTLE_S
        self.faudit = None
        self.kinds: dict[str, Kind] = {}
        self._theirs: dict = {}   # the peer's values from the last merge dry run (resolve at merge time)
        self._quiet: dict[str, tuple] = {}
        self._later: dict[str, tuple] = {}   # key -> (version, value, first try): came before what it needs
        self._later_at = 0.0
        fsync.on_apply("setting.set", self._apply_change)
        if faudit is not None:
            self.faudit = faudit
            for area in ("settings", "profiles", "statreps"):
                faudit.add_area(fedaudit.Area(area, lambda a=area: self._rows(a), self._get, self._put))
        fed.step_hooks.append(self.step)

    def register(self, kind: str, k: Kind) -> None:
        KINDS.setdefault(kind, k)   # the names (is_group_key, area_of): the same for every instance
        self.kinds[kind] = k        # the handlers: this bot's
        if self.faudit is not None and k.area not in self.faudit.areas:
            self.faudit.add_area(fedaudit.Area(k.area, lambda a=k.area: self._rows(a), self._get, self._put))

    @property
    def sql(self):
        return self.db.state

    # ---------- values ----------

    def _columns(self, table: str) -> list[str]:
        if table not in self.cols:
            self.cols[table] = [r[1] for r in self.sql.execute(f"PRAGMA table_info({table})")]
        return self.cols[table]

    def value(self, key: str):
        k = self.kinds.get(key.partition(":")[0])
        if k is not None:
            return k.value(key.partition(":")[2])
        return self._value(key)

    def _value(self, key: str):
        """What the group compares: {"v": text} for a setting, the row for a
        question/field, None if it isn't there."""
        kind, _, rest = key.partition(":")
        if kind == "config":
            topic, _, field = rest.rpartition(".")
            row = self.sql.execute("SELECT value FROM config WHERE topic = ? AND field = ?", (topic, field)).fetchone()
            return {"v": row[0]} if row else None
        if kind in TABLES:
            cols = self._columns(kind)
            row = self.sql.execute(f"SELECT {', '.join(cols)} FROM {kind} WHERE field = ?", (rest,)).fetchone()
            return dict(zip(cols, row)) if row else None
        if kind == "user_info":
            addr, _, field = rest.partition(" ")
            row = self.sql.execute("SELECT i.value, i.visibility FROM user_info i JOIN users u ON u.id = i.user_id"
                                   " WHERE u.addr = ? AND i.field = ?", (addr, field)).fetchone()
            return {"value": row[0], "vis": row[1]} if row else None
        if kind == "statrep":
            cols = [c for c in self._columns("statreps") if c not in _LOCAL_COLS]
            row = self.sql.execute(f"SELECT {', '.join('s.' + c for c in cols)}, u.addr, u.name FROM statreps s"
                                   f" JOIN users u ON u.id = s.user_id WHERE s.gid = ?", (rest,)).fetchone()
            if row is None:
                return None
            out = dict(zip(cols, row[:-2]))
            out.update({"who": row[-2]} if row[-2] else {"web": row[-1]})  # web-only reporters by name
            return out
        if kind == "statrep_expect":
            row = self.sql.execute("SELECT e.expected FROM statrep_expect e JOIN users u ON u.id = e.user_id"
                                   " WHERE u.addr = ?", (rest,)).fetchone()
            return {"expected": row[0]} if row else None
        return None

    def _write(self, key: str, content) -> bool:
        kind, _, rest = key.partition(":")
        if kind in self.kinds:
            try:
                res = self.kinds[kind].write(rest, content)
                return None if res == SKIP else res is not False   # None: not taken, by design (no retry)
            except Exception as exc:
                self.log(f"   {self.kinds[kind].area}: {key} not applied: {exc}")
                return False
            finally:
                self.sql.execute("DELETE FROM setting_dirty WHERE key = ?", (key,))
        try:
            if kind == "config":
                topic, _, field = rest.rpartition(".")
                if content is None:
                    self.sql.execute("DELETE FROM config WHERE topic = ? AND field = ?", (topic, field))
                else:
                    self.sql.execute("INSERT INTO config (topic, field, value, updated_at, updated_by) VALUES"
                                     " (?, ?, ?, unixepoch(), 'peer:sync') ON CONFLICT(topic, field) DO UPDATE SET"
                                     " value = excluded.value, updated_at = excluded.updated_at,"
                                     " updated_by = excluded.updated_by", (topic, field, str(content.get("v", ""))))
            elif kind in TABLES:
                if content is None:
                    self.sql.execute(f"DELETE FROM {kind} WHERE field = ?", (rest,))
                else:
                    cols = [c for c in self._columns(kind) if c in content]
                    if "field" not in cols:
                        return False
                    self.sql.execute(f"INSERT OR REPLACE INTO {kind} ({', '.join(cols)}) VALUES"
                                     f" ({', '.join('?' * len(cols))})", [content[c] for c in cols])
            elif kind == "user_info":
                addr, _, field = rest.partition(" ")
                if content is None:
                    self.sql.execute("DELETE FROM user_info WHERE field = ? AND user_id ="
                                     " (SELECT id FROM users WHERE addr = ?)", (field, addr))
                else:
                    uid = self.fed.user_id(addr)  # someone new to this bot: made (a guest)
                    vis = content.get("vis") if content.get("vis") in ("private", "local", "shared") else "local"
                    if uid is None:
                        return False
                    self.sql.execute("INSERT INTO user_info (user_id, field, value, visibility, updated_at)"
                                     " VALUES (?, ?, ?, ?, unixepoch()) ON CONFLICT(user_id, field) DO UPDATE SET"
                                     " value = excluded.value, visibility = excluded.visibility,"
                                     " updated_at = excluded.updated_at", (uid, field, str(content.get("value", "")), vis))
            elif kind == "statrep":
                if content is None:
                    self.sql.execute("DELETE FROM statreps WHERE gid = ?", (rest,))
                else:
                    if content.get("who"):
                        uid = self.fed.user_id(str(content["who"]))
                    else:
                        import statrep
                        uid = statrep.web_person(self.db, str(content.get("web") or "?"))
                    if uid is None:
                        return False
                    cols = [c for c in self._columns("statreps") if c not in _LOCAL_COLS and c in content]
                    vals = [content[c] for c in cols]
                    have = self.sql.execute("SELECT id FROM statreps WHERE gid = ?", (rest,)).fetchone()
                    if have:
                        self.sql.execute(f"UPDATE statreps SET user_id = ?, {', '.join(c + ' = ?' for c in cols)}"
                                         f" WHERE id = ?", [uid, *vals, have[0]])
                    else:
                        self.sql.execute(f"INSERT INTO statreps (gid, user_id, {', '.join(cols)}) VALUES"
                                         f" (?, ?, {', '.join('?' * len(cols))})", [rest, uid, *vals])
            elif kind == "statrep_expect":
                uid = self.fed.user_id(rest)
                if uid is None:
                    return False
                if content is None:
                    self.sql.execute("DELETE FROM statrep_expect WHERE user_id = ?", (uid,))
                else:
                    self.sql.execute("INSERT INTO statrep_expect (user_id, expected) VALUES (?, ?) ON CONFLICT(user_id)"
                                     " DO UPDATE SET expected = excluded.expected", (uid, 1 if content.get("expected") else 0))
            else:
                return False
        except Exception as exc:
            self.log(f"   settings: {key} not applied: {exc}")
            return False
        finally:
            self.sql.execute("DELETE FROM setting_dirty WHERE key = ?", (key,))  # ours, not a local change
        return True

    def _version(self, key: str, at: int, origin: str) -> None:
        self.sql.execute("INSERT INTO setting_versions (key, at, origin) VALUES (?, ?, ?) ON CONFLICT(key)"
                         " DO UPDATE SET at = excluded.at, origin = excluded.origin", (key, int(at), origin))

    def _ver(self, key: str):
        row = self.sql.execute("SELECT at, origin FROM setting_versions WHERE key = ?", (key,)).fetchone()
        return (row[0], row[1]) if row else None

    # ---------- changes made here ----------

    def step(self) -> None:
        if self.sql is None:
            return
        if self._later and self.now() - self._later_at >= 30:
            self._retry_later()
        if not self.sql.execute("SELECT 1 FROM setting_dirty LIMIT 1").fetchone() \
                and not self.sql.execute("SELECT 1 FROM statreps WHERE gid IS NULL LIMIT 1").fetchone():
            return
        grouped = bool(self.fed.group()[1])
        now = int(self.now())
        self._fill_gids()
        for key, at in self.sql.execute("SELECT key, at FROM setting_dirty").fetchall():
            kk = self.kinds.get(key.partition(":")[0])
            settle = self.settle_s if key.startswith("statrep:") else (kk.settle_s if kk else 0)
            if grouped and settle:
                seen = self._quiet.get(key)   # (its mark's time, when we first saw that mark) on our clock
                if seen is None or seen[0] != at:
                    self._quiet[key] = (at, now)
                    continue
                if now - seen[1] < settle:
                    continue  # still being answered: wait until it's quiet
                self._quiet.pop(key, None)
            if not is_group_key(key):
                self.sql.execute("DELETE FROM setting_dirty WHERE key = ?", (key,))
                continue
            if grouped:
                self._share(key)
            # else it waits: shared once this bot is in a group (or by the merge)

    def _wait(self, key: str, ver, v) -> None:
        """Couldn't be written yet (a read position before its membership,
        a member before the room): tried again every 30 s for a day."""
        old = self._later.get(key)
        if old is None or tuple(ver) >= tuple(old[0]):
            self._later[key] = (list(ver), v, old[2] if old else self.now())

    def _retry_later(self) -> None:
        self._later_at = self.now()
        for key, (ver, v, first) in list(self._later.items()):
            self._later.pop(key, None)
            if self.now() - first > 86400:
                self.log(f"   {area_of(key)}: {key} dropped: still couldn't be applied after a day")
                continue
            self._put(key, ver, {"v": v})
            if key in self._later:   # waits again: keep its first try
                self._later[key] = self._later[key][:2] + (first,)

    def _fill_gids(self) -> None:
        """Reports filed before this bot had an origin id get one now (and are marked)."""
        o = self.fsync.origin()
        if o:
            for (rid,) in self.sql.execute("SELECT id FROM statreps WHERE gid IS NULL").fetchall():
                self.sql.execute("UPDATE statreps SET gid = ? WHERE id = ? AND gid IS NULL", (f"{o}:{rid}", rid))

    def _share(self, key: str) -> bool:
        """Record this bot's change to a group setting (False: the clock isn't synced)."""
        at = int(self.now())
        if self.fsync.record("setting.set", key, {"v": self.value(key)}) is None:
            return False  # tried again next step
        self._version(key, at, self.fsync.origin())
        self.sql.execute("DELETE FROM setting_dirty WHERE key = ?", (key,))
        self.log(f"   {area_of(key)}: {key} shared with the group")
        return True

    def _apply_change(self, c: dict) -> None:
        if not is_group_key(c["key"]):
            return
        if self.sql.execute("SELECT 1 FROM setting_dirty WHERE key = ?", (c["key"],)).fetchone() \
                and self.fed.group()[1]:
            self._share(c["key"])  # changed here too and not sent yet: record ours first, then compare
        kk = self.kinds.get(c["key"].partition(":")[0])
        if kk is not None and kk.merge is not None:
            return self._merge_in(kk, c["key"], [c["at"], c["origin"]], (c["body"] or {}).get("v"))
        cur = self._ver(c["key"])
        if cur is None or (c["at"], c["origin"]) > cur:
            res = self._write(c["key"], (c["body"] or {}).get("v"))
            if res is False:
                self._wait(c["key"], [c["at"], c["origin"]], (c["body"] or {}).get("v"))
            elif res:
                self._version(c["key"], c["at"], c["origin"])
                self.db.event("config", "sys", text=f"{c['key']} from {self.fsync._tag_of(c['origin'])}",
                              transport=None, info={"group": True})
                self.log(f"   {area_of(c['key'])}: {c['key']} from {self.fsync._tag_of(c['origin'])}")

    # ---------- audit area ----------

    def _rows(self, area: str):
        for key, at, origin in self.sql.execute("SELECT key, at, origin FROM setting_versions").fetchall():
            if is_group_key(key) and area_of(key) == area:
                yield key, [at, origin], {"v": self.value(key)}

    def _get(self, key: str):
        ver = self._ver(key)
        return ([ver[0], ver[1]], {"v": self.value(key)}) if ver else None

    def _merge_in(self, kk: Kind, key: str, ver: list, incoming) -> None:
        """A kind that merges (read positions: the furthest of both): keep the
        merge; if it's more than what came, share ours back so both agree."""
        mine = self.value(key)
        merged = kk.merge(mine, incoming)
        if merged != mine:
            res = self._write(key, merged)
            if not res:
                if res is False:
                    self._wait(key, ver, incoming)
                return
        cur = self._ver(key)
        if cur is None or tuple(ver) > tuple(cur):
            self._version(key, int(ver[0]), str(ver[1]))
        if merged != incoming:
            self.sql.execute("INSERT INTO setting_dirty (key) VALUES (?) ON CONFLICT(key) DO NOTHING", (key,))

    def _put(self, key: str, ver: list, content: dict) -> None:
        kk = self.kinds.get(key.partition(":")[0])
        if kk is not None and kk.merge is not None:
            return self._merge_in(kk, key, ver, (content or {}).get("v"))
        if not is_group_key(key):
            return
        res = self._write(key, (content or {}).get("v"))
        if res:
            self._version(key, int(ver[0]), str(ver[1]))
        elif res is False:
            self._wait(key, ver, (content or {}).get("v"))

    # ---------- the one-time merge ----------

    def proposed(self) -> list[list]:
        """[key, at, origin, value]: versioned keys, plus each group-wide setting
        an owner changed here (updated_at) and every question/field row (time 0:
        it wins only where the other side has nothing)."""
        mine = self.fsync.origin()
        out = [[k, at, o, self.value(k)] for k, at, o in
               self.sql.execute("SELECT key, at, origin FROM setting_versions").fetchall() if is_group_key(k)]
        have = {r[0] for r in out}
        for topic, field, at, by in self.sql.execute("SELECT topic, field, updated_at, updated_by FROM config").fetchall():
            key = f"config:{topic.lower()}.{field.lower()}"
            if is_group(topic, field) and by != "seed" and key not in have:
                out.append([key, int(at or 0), mine, self.value(key)])
        for t in TABLES:
            for (f,) in self.sql.execute(f"SELECT field FROM {t}").fetchall():
                key = f"{t}:{f.lower()}"
                if key not in have:
                    out.append([key, 0, mine, self.value(key)])
        for addr, f, at in self.sql.execute("SELECT u.addr, i.field, i.updated_at FROM user_info i JOIN users u"
                                            " ON u.id = i.user_id WHERE u.addr IS NOT NULL").fetchall():
            key = f"user_info:{addr} {f.lower()}"
            if key not in have:
                out.append([key, int(at or 0), mine, self.value(key)])
        self._fill_gids()
        for gid, at in self.sql.execute("SELECT gid, created_at FROM statreps WHERE gid IS NOT NULL").fetchall():
            key = f"statrep:{gid}"
            if key not in have:
                out.append([key, int(at or 0), mine, self.value(key)])
        for addr, in self.sql.execute("SELECT u.addr FROM statrep_expect e JOIN users u ON u.id = e.user_id"
                                      " WHERE u.addr IS NOT NULL").fetchall():
            key = f"statrep_expect:{addr}"
            if key not in have:
                out.append([key, 0, mine, self.value(key)])
        for kind, kk in self.kinds.items():
            if kk.proposed is not None:
                for rest, at in kk.proposed():
                    key = f"{kind}:{rest}"
                    if key not in have:
                        out.append([key, int(at or 0), mine, self.value(key)])
        return out

    def bootstrap(self) -> int:
        n, mine = 0, self.fsync.origin()
        resolved = []
        for key, at, o, val in self.proposed():
            if o == mine and self._ver(key) is None:
                self._version(key, at, o)
                n += 1
            kk = self.kinds.get(key.partition(":")[0])
            if kk is not None and kk.resolve is not None and key in self._theirs and val and self._theirs[key]:
                keep = kk.resolve(val, self._theirs[key])
                if keep != val or keep != self._theirs[key]:
                    resolved.append((key, keep, keep != val))
        for key, keep, changed in resolved:   # both had it: keep the better of the two, as a change made now (it wins)
            if (not changed or self._write(key, keep)) and self._share(key):
                self.log(f"   {area_of(key)}: {key} kept from both sides at the merge")
        self.sql.execute("DELETE FROM setting_dirty")  # what they'd say is in the versions now
        return n

    def compare(self, me: str, tag: str, theirs: list) -> tuple[int, int, list[str]]:
        """(differ, one side only, lines) for the merge report."""
        mine = {r[0]: r for r in self.proposed()}
        them = {}
        for r in theirs:
            try:
                them[str(r[0])] = [str(r[0]), int(r[1]), str(r[2]), r[3]]
            except (TypeError, ValueError, IndexError):
                continue
        differ, only, lines = 0, 0, []
        self._theirs = {k: v[3] for k, v in them.items()}

        def show(v):
            if isinstance(v, dict) and set(v) == {"v"}:
                return repr(v.get("v"))
            if isinstance(v, dict) and "vis" in v:
                return f"{v.get('value')!r} ({v.get('vis')})"
            if isinstance(v, dict) and "overall" in v:
                return f"{v.get('overall')} {v.get('status_text')!r} by {v.get('who', '')[:12] or v.get('web')}"
            kk = self.kinds.get(str(cur_key[0]).partition(":")[0])
            if kk is not None and kk.show is not None and v:
                return kk.show(v)
            if isinstance(v, dict) and "expected" in v:
                return "expected" if v.get("expected") else "not expected"
            return "(a question/field row)" if v else "none"
        cur_key = [""]
        for k in sorted(set(mine) | set(them)):
            cur_key[0] = k
            m, t = mine.get(k), them.get(k)
            if m and t:
                if m[3] == t[3]:
                    continue
                differ += 1
                if not max(m[1], t[1]):
                    lines.append(f"{noun(k)} {k}: differs ({me} and {tag} rows never changed by a command):"
                                 f" one of the two is kept on both; check it after")
                    continue
                win = m if (m[1], m[2]) >= (t[1], t[2]) else t
                lines.append(f"{noun(k)} {k}: {me} {show(m[3])}, {tag} {show(t[3])} -> {show(win[3])}"
                             f" (changed later on {me if win is m else tag})")
            elif t:
                only += 1
                lines.append(f"{noun(k)} {k}: only on {tag} ({show(t[3])}) -> {me} gets it")
            elif m:
                only += 1
                lines.append(f"{noun(k)} {k}: only on {me} ({show(m[3])}) -> {tag} gets it")
        return differ, only, lines
