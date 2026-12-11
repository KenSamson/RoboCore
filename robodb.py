"""RoboCore database access for the listener: settings and the log.

    db = RoboDB(log=log); db.open()
    db.get_int("delivery", "retry_after_s", 30)      # [delivery] retry_after_s
    db.chan("#test", "logged")                        # [channel:#test] then [channel:*]
    db.event("chan", "in", channel="#test", peer_name="Alice", text="hi")

Every method is safe to call when the database couldn't be opened or a write
fails: settings fall back to the default given, log writes are dropped, and
the problem goes to the listener log. The listener must never stop because
of the database.

Schema and seed settings: db/*.sql (applied by db_init.py, also on open()).
"""
import json
import os
import re
import sqlite3
import time
from collections import deque
from pathlib import Path

import db_init

HERE = Path(__file__).resolve().parent
YES = {"yes", "y", "true", "on", "1"}


# One-time web codes (webauth.py) are DMed as "... code 123456 ...": they
# never reach a log. Everything that logs message text goes through this.
_CODE = re.compile(r"\b(code:? )\d{6}\b", re.IGNORECASE)


def mask_codes(text):
    """'code 482913' -> 'code ######' (anything else unchanged)."""
    return _CODE.sub(r"\1######", text) if isinstance(text, str) else text


def channel_kind(name: str) -> str:
    if name.startswith("#"):
        return "hashtag"
    if name.lower() == "public":
        return "public"
    return "private"


def split_sender(text: str) -> tuple[str | None, str]:
    """'Alice: hello' -> ('Alice', 'hello'). Channel texts carry the sender."""
    name, sep, body = text.partition(": ")
    if sep and name and len(name) <= 32:
        return name, body
    return None, text


class RoboDB:
    def __init__(self, data_dir: Path | None = None, log=print):
        self.data = Path(data_dir or os.environ.get("ROBOCORE_DATA") or HERE / "data")
        self._log = log
        self.state: sqlite3.Connection | None = None
        self.logdb: sqlite3.Connection | None = None
        self.radio_id: int | None = None
        self.radio_name: str | None = None
        self.rings: dict[str, deque] = {}  # unlogged channel -> recent messages (RAM only)
        self._failures = 0

    # ---------- open ----------

    def open(self) -> bool:
        old = os.umask(0o077)
        try:
            self.data.mkdir(mode=0o700, parents=True, exist_ok=True)
            for name, spec in db_init.DATABASES.items():
                db_init.init_db(self.data / name, spec,
                                out=lambda m: self._log(f"db: {m}"))
            self.state = self._connect("robocore.db")
            self.logdb = self._connect("robocore-log.db")
            return True
        except Exception as exc:
            self._log(f"db: OPEN FAILED, running without database: {exc}")
            self.state = self.logdb = None
            return False
        finally:
            os.umask(old)

    def _connect(self, name: str) -> sqlite3.Connection:
        con = sqlite3.connect(self.data / name, isolation_level=None)
        con.execute("PRAGMA foreign_keys = ON")
        con.execute("PRAGMA busy_timeout = 5000")
        con.execute("PRAGMA synchronous = NORMAL")
        return con

    def _fail(self, what: str, exc: Exception) -> None:
        self._failures += 1
        if self._failures <= 20 or self._failures % 100 == 0:
            self._log(f"db: {what} failed ({self._failures}): {exc}")

    # ---------- settings ----------

    def get(self, topic: str, field: str, default=None):
        if self.state is None:
            return default
        try:
            row = self.state.execute(
                "SELECT value FROM config WHERE topic = ? AND field = ?",
                (topic, field)).fetchone()
        except Exception as exc:
            self._fail(f"config {topic}.{field}", exc)
            return default
        return row[0] if row else default

    def get_int(self, topic: str, field: str, default: int) -> int:
        try:
            return int(str(self.get(topic, field, default)).strip())
        except ValueError:
            return default

    def get_bool(self, topic: str, field: str, default: bool) -> bool:
        v = self.get(topic, field)
        return default if v is None else str(v).strip().lower() in YES

    def get_list(self, topic: str, field: str, default: list[str]) -> list[str]:
        v = self.get(topic, field)
        if v is None:
            return list(default)
        return [x.strip() for x in str(v).replace(" ", ",").split(",") if x.strip()]

    def set(self, topic: str, field: str, value: str, by: str) -> bool:
        """Write a setting (insert or update) and log the change."""
        if self.state is None:
            return False
        try:
            old = self.get(topic, field)
            self.state.execute(
                "INSERT INTO config (topic, field, value, updated_at, updated_by)"
                " VALUES (?,?,?,?,?) ON CONFLICT(topic, field) DO UPDATE SET"
                "  value = excluded.value, updated_at = excluded.updated_at,"
                "  updated_by = excluded.updated_by",
                (topic, field, value, int(time.time()), by))
        except Exception as exc:
            self._fail(f"set {topic}.{field}", exc)
            return False
        self.event("config", "sys", text=f"[{topic}] {field} = {value}",
                   peer_name=by, transport=None, info={"old": old})
        return True

    def unset(self, topic: str, field: str, by: str) -> bool:
        """Remove a setting so the default ([channel:*] etc.) applies again."""
        if self.state is None:
            return False
        try:
            old = self.get(topic, field)
            if old is None:
                return True  # nothing to remove
            self.state.execute("DELETE FROM config WHERE topic = ? AND field = ?",
                               (topic, field))
        except Exception as exc:
            self._fail(f"unset {topic}.{field}", exc)
            return False
        self.event("config", "sys", text=f"[{topic}] {field} removed (default applies)",
                   peer_name=by, transport=None, info={"old": old})
        return True

    def chan(self, name: str, field: str, default=None):
        """A channel setting: [channel:<name>] first, then [channel:*]."""
        v = self.get(f"channel:{name}", field)
        if v is None or v == "":
            v = self.get("channel:*", field, default)
        return v

    def chan_logged(self, name: str) -> bool:
        return str(self.chan(name, "logged", "yes")).strip().lower() in YES

    # ---------- log ----------

    def event(self, kind: str, direction: str, *, text=None, info=None,
              peer_name=None, peer_key=None, channel=None, room=None,
              msg_id=None, path_len=None, snr=None, sender_ts=None,
              transport="meshcore", ts=None, cmd=None) -> None:
        if self.logdb is None:
            return
        if isinstance(info, str):
            info = {"note": info} if info else None
        text = mask_codes(text)
        if cmd:  # the command word, so stats don't have to parse text (spec 22.9a)
            info = dict(info or {}, cmd=str(cmd)[:30])
        info_d = info or {}
        self.count(kind, direction, transport or "",
                   channel or room or info_d.get("cmd") or info_d.get("state") or "",
                   int(info_d.get("n") or 1) if kind == "delivery" else 1, ts)
        try:
            self.logdb.execute(
                "INSERT INTO events (ts, sender_ts, kind, direction, transport, radio,"
                " channel, room, peer_key, peer_name, msg_id, path_len, snr, text, info)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (int(ts or time.time()), sender_ts, kind, direction.lower(), transport,
                 self.radio_name, channel, room, peer_key or None, peer_name or None,
                 msg_id, path_len, snr, text if text != "" else None,
                 json.dumps(info, separators=(",", ":")) if info else None))
        except Exception as exc:
            self._fail(f"log {kind}", exc)

    def count(self, kind: str, direction: str, transport: str = "", name: str = "",
              n: int = 1, ts=None) -> None:
        """Add to today's counter (log DB stats_daily; counts only, no text)."""
        if self.logdb is None:
            return
        day = time.strftime("%Y-%m-%d", time.localtime(ts or time.time()))
        try:
            self.logdb.execute(
                "INSERT INTO stats_daily (day, kind, direction, transport, name, n) VALUES (?,?,?,?,?,?)"
                " ON CONFLICT DO UPDATE SET n = n + excluded.n",
                (day, kind, direction.lower(), transport or "", str(name or "")[:40], n))
        except Exception as exc:
            if "no such table" not in str(exc):  # before log v3
                self._fail("stats", exc)

    def remember(self, channel: str, sender, text: str) -> None:
        """Keep an unlogged channel's message in RAM only (last `keep`)."""
        keep = self.chan_int(channel, "keep", 500)
        ring = self.rings.get(channel)
        if ring is None or ring.maxlen != keep:
            ring = deque(ring or (), maxlen=keep)
            self.rings[channel] = ring
        ring.append((int(time.time()), sender, text))

    def chan_int(self, name: str, field: str, default: int) -> int:
        try:
            return int(str(self.chan(name, field, default)).strip())
        except ValueError:
            return default

    # ---------- radio, channels, users, contacts ----------

    def sync_radio(self, name: str, port: str, info: dict) -> None:
        self.radio_name = name
        if self.state is None:
            return
        try:
            self.state.execute(
                "INSERT INTO radios (name, port, node_key, freq_mhz, bw_khz, sf, cr, tx_dbm)"
                " VALUES (?,?,?,?,?,?,?,?)"
                " ON CONFLICT(name) DO UPDATE SET port = excluded.port,"
                "  node_key = excluded.node_key, freq_mhz = excluded.freq_mhz,"
                "  bw_khz = excluded.bw_khz, sf = excluded.sf, cr = excluded.cr,"
                "  tx_dbm = excluded.tx_dbm",
                (name, port, info.get("public_key"), info.get("radio_freq"),
                 info.get("radio_bw"), info.get("radio_sf"), info.get("radio_cr"),
                 info.get("tx_power")))
            self.radio_id = self.state.execute(
                "SELECT id FROM radios WHERE name = ?", (name,)).fetchone()[0]
        except Exception as exc:
            self._fail("radio", exc)

    def sync_channels(self, chans: dict[int, str]) -> list[str]:
        """Record the radio's channels; returns names seen for the first time."""
        if self.state is None or self.radio_id is None:
            return []
        new = []
        try:
            self.state.execute("BEGIN")
            known = {r[0].lower() for r in self.state.execute(
                "SELECT name FROM channels WHERE radio_id = ?", (self.radio_id,))}
            for slot, name in chans.items():
                if name.lower() not in known:
                    new.append(name)
                self.state.execute(
                    "INSERT INTO channels (radio_id, name, kind, slot) VALUES (?,?,?,?)"
                    " ON CONFLICT(radio_id, name) DO UPDATE SET slot = excluded.slot,"
                    "  active = 1",
                    (self.radio_id, name, channel_kind(name), slot))
            names = [n.lower() for n in chans.values()]
            self.state.execute(
                "UPDATE channels SET active = 0, slot = NULL WHERE radio_id = ? AND"
                f" lower(name) NOT IN ({','.join('?' * len(names)) or 'NULL'})",
                (self.radio_id, *names))
            self.state.execute("COMMIT")
        except Exception as exc:
            try:
                self.state.execute("ROLLBACK")
            except Exception:
                pass
            self._fail("channels", exc)
        return new

    def channel_heard(self, name: str) -> None:
        if self.state is None or self.radio_id is None:
            return
        try:
            self.state.execute(
                "UPDATE channels SET last_heard = ? WHERE radio_id = ? AND name = ?",
                (int(time.time()), self.radio_id, name))
        except Exception as exc:
            self._fail("channel heard", exc)

    on_person = None  # callback(addr, field, value, by): a group-wide field changed here (people.py)

    def person_changed(self, who, field: str, value, by: str = "") -> None:
        """A person's shared field (share, receipts, alias, tag:X, name) was
        changed on this bot; `who` = users.id or addr. The group gets it."""
        if self.on_person is None or self.state is None:
            return
        try:
            addr = who if isinstance(who, str) else (
                self.state.execute("SELECT addr FROM users WHERE id = ?", (who,)).fetchone() or [None])[0]
            if addr:
                self.on_person(addr, field, value, by)
        except Exception as exc:
            self._log(f"person hook error: {exc}")

    def user_heard(self, pubkey: str, name: str, owner: bool = False) -> None:
        """A MeshCore person sent us something (full 64-hex key)."""
        if self.state is None or not pubkey or len(pubkey) != 64:
            return
        try:
            old = self.state.execute("SELECT name FROM users WHERE pubkey = ?", (pubkey,)).fetchone()
            self.state.execute(
                "INSERT INTO users (kind, pubkey, name, role, last_heard, last_radio_id)"
                " VALUES ('meshcore', ?, ?, ?, ?, ?)"
                " ON CONFLICT(pubkey) DO UPDATE SET name = excluded.name,"
                "  last_heard = excluded.last_heard, last_radio_id = excluded.last_radio_id",
                (pubkey, name or pubkey[:12], "owner" if owner else "guest",
                 int(time.time()), self.radio_id))
        except Exception as exc:
            self._fail("user", exc)
            return
        if name and old and old[0] != name:
            self.person_changed(pubkey, "name", name, "advert")

    def role_of(self, prefix: str) -> str | None:
        """A MeshCore user's role by key prefix (None if unknown)."""
        if self.state is None or not prefix:
            return None
        try:
            row = self.state.execute(
                "SELECT role FROM users WHERE pubkey >= ? AND pubkey < ?"  # prefix, indexed
                " ORDER BY last_heard DESC LIMIT 1",
                (prefix.lower(), prefix.lower() + "g")).fetchone()
        except Exception as exc:
            self._fail("role", exc)
            return None
        return row[0] if row else None

    on_role = None  # callback(key, name, role, at) after a local change (federation shares it)

    def set_role(self, pubkey: str, name: str, role: str, by: str,
                 at: int | None = None) -> str | None:
        """Set a user's role by MeshCore key or 'lxmf:<address>'; returns the
        old role ('' if new). None means it couldn't be saved. `at` = when
        the change was made (users.role_ts; a peer bot's time for theirs)."""
        at = int(at or time.time())
        lx = pubkey.startswith("lxmf:") and len(pubkey) == 37
        if self.state is None or not (len(pubkey) == 64 or lx):
            return None
        try:
            row = self.state.execute("SELECT role FROM users WHERE addr = ?",
                                     (pubkey,)).fetchone()
            old = row[0] if row else ""
            if lx:
                self.state.execute(
                    "INSERT INTO users (kind, lxmf_hash, name, role, role_ts) VALUES ('lxmf', ?, ?, ?, ?)"
                    " ON CONFLICT(lxmf_hash) DO UPDATE SET role = excluded.role, role_ts = excluded.role_ts",
                    (pubkey[5:], name or pubkey[5:17], role, at))
            else:
                self.state.execute(
                    "INSERT INTO users (kind, pubkey, name, role, role_ts) VALUES ('meshcore', ?, ?, ?, ?)"
                    " ON CONFLICT(pubkey) DO UPDATE SET role = excluded.role,"
                    "  name = excluded.name, role_ts = excluded.role_ts",
                    (pubkey, name or pubkey[:12], role, at))
        except Exception as exc:
            self._fail("set role", exc)
            return None
        if old != role:
            self.event("role", "sys", peer_name=name, peer_key=pubkey[:12],
                       text=f"{name}: {old or 'new'} -> {role}", transport=None,
                       info={"by": by})
            if self.on_role is not None and not by.startswith("peer:"):
                try:
                    self.on_role(pubkey, name, role, at)
                except Exception as exc:
                    self._log(f"role hook error: {exc}")
        return old

    def users_by_role(self, roles: list[str]) -> list[tuple[str, str, str]]:
        """(name, key prefix, role) for users with these roles, by name."""
        if self.state is None:
            return []
        try:
            return [tuple(r) for r in self.state.execute(
                f"SELECT name, substr(addr, 1, 12), role FROM users WHERE role IN"
                f" ({','.join('?' * len(roles))}) ORDER BY name COLLATE NOCASE", roles)]
        except Exception as exc:
            self._fail("users", exc)
            return []

    def contact_heard(self, c: dict, on_radio: int = 1) -> None:
        """An advert from a contact (contact dict from the radio). on_radio=0
        for one the radio heard but couldn't store (contacts full)."""
        key = c.get("public_key", "")
        if self.state is None or self.radio_id is None or len(key) != 64:
            return
        lat, lon = c.get("adv_lat"), c.get("adv_lon")
        if not lat and not lon:
            lat = lon = None
        try:
            self.state.execute(
                "INSERT INTO contacts_seen (radio_id, pubkey, name, type, last_advert,"
                " lat, lon, path_len, on_radio, user_id, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,(SELECT id FROM users WHERE pubkey = ?),?)"
                " ON CONFLICT(radio_id, pubkey) DO UPDATE SET name = excluded.name,"
                "  type = excluded.type, last_advert = excluded.last_advert,"
                "  lat = COALESCE(excluded.lat, contacts_seen.lat), lon = COALESCE(excluded.lon, contacts_seen.lon),"
                " path_len = excluded.path_len,"
                "  on_radio = excluded.on_radio, user_id = excluded.user_id, updated_at = excluded.updated_at",
                (self.radio_id, key, c.get("adv_name"), c.get("type"),
                 c.get("last_advert"), lat, lon, c.get("out_path_len"), on_radio, key,
                 int(time.time())))
        except Exception as exc:
            self._fail("contact", exc)
