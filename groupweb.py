"""Web accounts, group-wide (backlog B3 step F7; spec 23.6).

A person's web account is the group's: username, password hash, state
(invited / active / disabled), lock, who invited them, when the password
was set. So the same password works on every bot's pages, and a password
change, lock or disable on one reaches all of them (schema v26 triggers,
the group layer in groupsettings.py, last change wins).

Per bot (per site): wrong-password count, last login, sessions, trusted
browsers, one-time codes; logging in on another bot's pages from a new
browser still asks for a code there.

The password hash is only sent over the bots' encrypted LXMF link and is
never shown: the merge report gives the username and state.
"""
from __future__ import annotations

import groupsettings as G

FIELDS = ("username", "pw_hash", "pw_set_at", "created_at", "invited_by", "state", "locked_until")


class GroupWeb:
    def __init__(self, db, fed, gs, log=print):
        self.db, self.fed, self.log = db, fed, log
        gs.register("web_account", G.Kind("web accounts", self._value, self._write, self._proposed,
                                          noun="web account",
                                          show=lambda v: f"{v.get('username') or '(not set up)'} ({v.get('state')})"))

    @property
    def sql(self):
        return self.db.state

    def _value(self, addr: str):
        row = self.sql.execute(f"SELECT {', '.join('w.' + f for f in FIELDS)} FROM web_accounts w"
                               " JOIN users u ON u.id = w.user_id WHERE u.addr = ?", (addr,)).fetchone()
        return dict(zip(FIELDS, row)) if row else None

    def _write(self, addr: str, v) -> bool:
        uid = self.fed.user_id(addr)
        if uid is None:
            return False
        if v is None:
            self.sql.execute("DELETE FROM web_accounts WHERE user_id = ?", (uid,))
            return True
        state = v.get("state") if v.get("state") in ("invited", "active", "disabled") else "invited"
        name = v.get("username")
        if name and self.sql.execute("SELECT 1 FROM web_accounts WHERE username = ? COLLATE NOCASE AND user_id != ?",
                                     (name, uid)).fetchone():
            self.log(f"   web accounts: username {name!r} is someone else's here; {addr[:12]}'s account kept without it")
            name = None
        self.sql.execute("INSERT INTO web_accounts (user_id, username, pw_hash, pw_set_at, created_at, invited_by,"
                         " state, locked_until) VALUES (?, ?, ?, ?, COALESCE(?, unixepoch()), ?, ?, ?)"
                         " ON CONFLICT(user_id) DO UPDATE SET username = excluded.username, pw_hash = excluded.pw_hash,"
                         " pw_set_at = excluded.pw_set_at, invited_by = excluded.invited_by, state = excluded.state,"
                         " locked_until = excluded.locked_until, created_at = excluded.created_at",
                         (uid, name, v.get("pw_hash"), v.get("pw_set_at"), v.get("created_at"), v.get("invited_by"),
                          state, v.get("locked_until")))
        return True

    def _proposed(self):
        return self.sql.execute("SELECT u.addr, COALESCE(w.pw_set_at, w.created_at) FROM web_accounts w"
                                " JOIN users u ON u.id = w.user_id WHERE u.addr IS NOT NULL").fetchall()
