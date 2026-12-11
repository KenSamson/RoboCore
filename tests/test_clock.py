"""clock.py: is this bot's clock right? (backlog B3 step F0, spec 23.3)

Run: python tests/test_clock.py   (or python tests/run_tests.py for all)
No real clock is changed: time, the platform and timedatectl are faked.
"""
import os, sys, types
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import clock

res = []
def ok(c, m, g=""): print(("PASS " if c else "FAIL ") + m + (f"\n     {g!r}" if g != "" else "")); res.append(bool(c))

def check(now=None, platform="linux", ntp="yes", file_age=None, force=""):
    """clock._check() with a faked world."""
    saved = (clock.time.time, clock.sys.platform, clock.subprocess.run, clock.os.path.exists, clock.os.stat,
             os.environ.get("ROBOCORE_CLOCK"))
    t = now or 1800000000.0
    clock.time.time = lambda: t
    clock.sys.platform = platform
    def run(*a, **k):
        if ntp is None:
            raise FileNotFoundError("timedatectl")
        return types.SimpleNamespace(stdout=ntp + "\n")
    clock.subprocess.run = run
    clock.os.path.exists = lambda p: file_age is not None
    def stat(p):
        if file_age is None:
            raise OSError("no file")
        return types.SimpleNamespace(st_mtime=t - file_age)
    clock.os.stat = stat
    os.environ["ROBOCORE_CLOCK"] = force
    try:
        return clock._check()
    finally:
        (clock.time.time, clock.sys.platform, clock.subprocess.run, clock.os.path.exists, clock.os.stat, env) = saved
        if env is None:
            os.environ.pop("ROBOCORE_CLOCK", None)
        else:
            os.environ["ROBOCORE_CLOCK"] = env

ok(check(file_age=720) == (True, "synced 12m ago"), "NTP synced: ok, with how long ago (timesyncd's file)", check(file_age=720))
ok(check(file_age=None) == (True, "synced"), "synced but no file: ok")
r = check(ntp="no", file_age=50)
ok(r[0] is False and "needs the internet" in r[1], "NTP not synced: not ok, says it needs the internet", r)
ok(check(ntp=None, file_age=30)[0] is True and check(ntp=None, file_age=None)[0] is False,
   "no timedatectl: timesyncd's file decides")
ok(check(ntp="garbage", file_age=None)[0] is False, "odd answer, no file: not ok")
r = check(now=1700000000.0)
ok(r[0] is False and "2023-11-14" in r[1] and "not set yet" in r[1], "a date before 2026-12: not ok whatever NTP says", r)
ok(check(platform="win32", ntp=None) == (True, "not checked (not Linux)"), "the Windows PC: not checked, ok")
ok(check(force="unsynced") == (False, "unsynced (ROBOCORE_CLOCK)") and check(ntp="no", force="synced")[0] is True,
   "ROBOCORE_CLOCK overrides (tests)")

# caching: status() asks at most once a minute unless fresh
calls = []
real = clock._check
clock._check = lambda: calls.append(1) or (True, "x")
clock._cache = None
clock.status(); clock.status(); clock.clock_ok()
ok(len(calls) == 1, "status() cached for a minute", len(calls))
clock.status(fresh=True)
ok(len(calls) == 2, "fresh=True asks again")
clock._check = real

print(f"\n{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
