"""Is this bot's clock right? (backlog B3 step F0; spec section 23.3)

Group-wide changes will be stamped with this clock ("last change wins"),
so a bot whose time is wrong could overwrite newer data with older. The
Pis have no clock battery: after a power cut they start at the last
saved time (fake-hwclock) until systemd-timesyncd reaches a time server
over the internet (NTP). Assumption (owner, 2026-12-11): every bot in a
federation group has an internet connection; federation itself runs
over it (LXMF), and so does the time.

    clock_ok()  -> True when the time can be trusted: NTP says synced and
                   the date is after FLOOR. Later steps refuse shared
                   changes while it's False.
    status()    -> (ok, short reason), e.g. (True, "synced 12m ago").

Checked at most every CHECK_S seconds. ROBOCORE_CLOCK=synced|unsynced
overrides it (tests; a PC). Off Linux (the Windows PC) it isn't checked
and counts as synced.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time

FLOOR = 1796083200           # 2026-12-01 00:00 UTC: no real time is earlier than this
CHECK_S = 60
SYNC_FILE = "/run/systemd/timesync/synchronized"   # touched by timesyncd on every sync

_cache: tuple[float, bool, str] | None = None


def _check() -> tuple[bool, str]:
    force = os.environ.get("ROBOCORE_CLOCK", "").strip().lower()
    if force in ("synced", "unsynced"):
        return force == "synced", f"{force} (ROBOCORE_CLOCK)"
    now = time.time()
    if now < FLOOR:
        return False, time.strftime("date is %Y-%m-%d: not set yet", time.gmtime(now))
    if not sys.platform.startswith("linux"):
        return True, "not checked (not Linux)"
    try:
        out = subprocess.run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"],
                             capture_output=True, text=True, timeout=5).stdout.strip().lower()
    except Exception:
        out = ""
    if out not in ("yes", "no"):  # no timedatectl: fall back to timesyncd's file
        out = "yes" if os.path.exists(SYNC_FILE) else "no"
    if out != "yes":
        return False, "not synced (no time server reached yet; needs the internet)"
    try:
        age = now - os.stat(SYNC_FILE).st_mtime
        return True, f"synced {_ago(age)} ago"
    except OSError:
        return True, "synced"


def status(fresh: bool = False) -> tuple[bool, str]:
    global _cache
    now = time.monotonic()
    if fresh or _cache is None or now - _cache[0] >= CHECK_S:
        ok, why = _check()
        _cache = (now, ok, why)
    return _cache[1], _cache[2]


def clock_ok() -> bool:
    return status()[0]


def _ago(s: float) -> str:
    s = max(0, int(s))
    return f"{s // 60}m" if s < 3600 else f"{s // 3600}h" if s < 172800 else f"{s // 86400}d"
