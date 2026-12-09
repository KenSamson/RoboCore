"""Shared helpers for the read-only viewers (show_config.py, show_history.py,
watch_channel.py): open the databases read-only, colours, event lines.

The viewers never write; they're safe to run while the listener runs.
Set ROBOCORE_DATA to look at databases somewhere other than ./data.
"""
import json
import os
import shutil
import sqlite3
import sys
import textwrap
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("ROBOCORE_DATA") or HERE / "data")
STATE_DB = "robocore.db"
LOG_DB = "robocore-log.db"


def connect(name: str) -> sqlite3.Connection:
    path = DATA / name
    if not path.exists():
        sys.exit(f"{path} not found (create it with: .venv/bin/python db_init.py)")
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=5)
    con.row_factory = sqlite3.Row
    return con


# ---------- colours (only on a terminal; NO_COLOR or --no-color turns off) ----------

class Colors:
    def __init__(self) -> None:
        self.on = sys.stdout.isatty() and not os.environ.get("NO_COLOR")

    def _c(self, code: str, s) -> str:
        return f"\033[{code}m{s}\033[0m" if self.on else str(s)

    def dim(self, s):    return self._c("2", s)
    def bold(self, s):   return self._c("1", s)
    def cyan(self, s):   return self._c("36", s)
    def green(self, s):  return self._c("32", s)
    def yellow(self, s): return self._c("33", s)
    def red(self, s):    return self._c("31", s)
    def blue(self, s):   return self._c("34", s)


C = Colors()


def width() -> int | None:
    """Terminal width, or None when the output isn't a terminal (no wrapping)."""
    return shutil.get_terminal_size((100, 24)).columns if sys.stdout.isatty() else None


def wrap(prefix_plain: str, prefix_shown: str, body: str) -> str:
    """prefix + body, body wrapped under itself to the terminal width."""
    w = width()
    if not w or w - len(prefix_plain) < 20:
        return prefix_shown + body
    lines = textwrap.wrap(body, w - len(prefix_plain)) or [""]
    pad = " " * len(prefix_plain)
    return prefix_shown + lines[0] + "".join("\n" + pad + l for l in lines[1:])


def local(ts: int, fmt: str = "%Y-%m-%d %H:%M:%S") -> str:
    return time.strftime(fmt, time.localtime(ts))


def note_of(info: str | None) -> str:
    if not info:
        return ""
    try:
        d = json.loads(info)
    except ValueError:
        return info
    if isinstance(d, dict):
        note = d.get("note", "")
        extra = {k: v for k, v in d.items() if k != "note"}
        return " ".join([note] + [f"{k}={v}" for k, v in extra.items()]).strip()
    return str(d)


# ---------- event lines ----------

ARROW = {"in": "<-", "out": "->", "sys": "**"}
DM_KINDS = {"cmd", "reply", "report", "reboot-notice", "ignored", "dup",
            "ack", "retry", "noack", "dm"}


class EventPrinter:
    """Prints events one per line, with a date header whenever the day changes.

    13:40:39 <- chan    #test          RadioManAlpha: !info
    13:40:42 -> chan    #test          RoboCore-One: #test: Test channel | ...
    13:39:54 -> reply   RadioManAlpha  Channels: Public logged, ...
    """

    def __init__(self, show_info: bool = False, place_width: int = 14):
        self.show_info = show_info
        self.place_width = place_width
        self.day = None

    def print(self, r: sqlite3.Row) -> None:
        day = local(r["ts"], "%A %Y-%m-%d")
        if day != self.day:
            self.day = day
            print(C.bold(f"--- {day} ---"))
        kind, direction = r["kind"], r["direction"]
        arrow = ARROW.get(direction, "  ")
        note = note_of(r["info"])

        if kind in ("chan", "room"):
            place = r["channel"] or r["room"] or "?"
            who = r["peer_name"] or "?"
            if r["text"] is None:
                body = C.dim(f"{who}: (not logged)") if direction == "in" else C.dim("(not logged)")
                body_plain = None
            else:
                body_plain = f"{who}: {r['text']}"
                body = None
        else:
            place = r["peer_name"] or r["channel"] or ""
            body_plain = r["text"] if r["text"] is not None else None
            body = None if body_plain is not None else C.dim(note or "")

        if body_plain is not None and self.show_info and note:
            body_plain = f"{body_plain}  [{note}]"

        t = local(r["ts"], "%H:%M:%S")
        place = place[:self.place_width]
        plain = f"{t} {arrow} {kind:<8.8} {place:<{self.place_width}} "
        arrow_c = {"in": C.green, "out": C.cyan}.get(direction, C.yellow)(arrow)
        kind_c = C.red(f"{kind:<8.8}") if kind in ("noack", "ignored") else \
            C.yellow(f"{kind:<8.8}") if kind in ("retry", "dup") else f"{kind:<8.8}"
        shown = f"{C.dim(t)} {arrow_c} {kind_c} {C.blue(f'{place:<{self.place_width}}')} "
        if body_plain is not None:
            print(wrap(plain, shown, body_plain))
        else:
            print(shown + body)


def channel_names(state: sqlite3.Connection) -> dict[str, sqlite3.Row]:
    """lower-case channel name -> v_channel_info row."""
    try:
        return {r["name"].lower(): r for r in state.execute("SELECT * FROM v_channel_info")}
    except sqlite3.Error:
        return {}


def resolve_channel(arg: str, known: dict[str, sqlite3.Row]) -> str:
    """'test' / '#TEST' / 'public' -> the channel's stored name."""
    a = arg.strip().lower()
    for cand in (a, "#" + a.lstrip("#")):
        if cand in known:
            return known[cand]["name"]
    return arg if arg.startswith("#") or arg.lower() == "public" else "#" + arg
