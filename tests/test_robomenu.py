"""robomenu.py, the owner's menu on each Pi, and the listener's console_step.

The menu lists a compare and a full sync for every other bot in NODES;
warns about group peers it doesn't list; logs each job and reads back the
last run per job; runs a cron job's own command; and a sync request goes
through [console] sync to the listener, which answers in [console]
sync_result as `sync ...` over the mesh would.

Run: python tests/test_robomenu.py   (or python tests/run_tests.py for all)
Uses a throwaway ROBOCORE_DATA and log folder; never touches real data.
"""
import os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("ROBOCORE_DATA", tempfile.mkdtemp(prefix="robocore-test-"))
os.environ["ROBOCORE_LOGS"] = tempfile.mkdtemp(prefix="robocore-logs-")
os.environ["ROBOMENU_NO_VENV"] = "1"
import asyncio, contextlib, io, threading, time, types
import listener as L
import robomenu as M

res = []
def ok(c, m, g=""): print(("PASS " if c else "FAIL ") + m + (f"\n     {g!r}" if g != "" else "")); res.append(bool(c))
LOGBUF = io.StringIO()

# ---------- the menu's lines ----------
keys = lambda tag: [j.key for _, js in M.jobs(tag) for j in js]
k1 = keys("One")
ok("audit-two" in k1 and "full-two" in k1 and "audit-zero" in k1 and "full-zero" in k1,
   "One: a compare and a full sync line for Two and for Zero")
ok("audit-one" not in k1 and "full-one" not in k1, "One: no lines for itself")
kz = keys("zero")
ok("audit-one" in kz and "audit-two" in kz and "audit-zero" not in kz, "Zero (tag in any case): lines for One and Two only")
ok(len(k1) == len(set(k1)), "every job key is different (they're the log's keys)")
for want in ("apt-update", "apt-upgrade", "backup", "backup-copy", "backup-cloud", "health", "code-update", "last", "show-log", "sync-status", "reboot"):
    ok(want in k1, f"the menu has {want}")
labels = {j.key: j for _, js in M.jobs("One") for j in js}
ok(labels["full-two"].confirm and labels["reboot"].confirm and labels["apt-upgrade"].confirm
   and labels["restart-listener"].confirm, "full sync, reboot, upgrade, listener restart ask first")
ok(not labels["apt-update"].confirm and not labels["audit-two"].confirm, "update check and compare don't ask")

ok(M.missing_nodes("One", ["Two", "zero"]) == [], "peers in NODES (any case): no warning")
ok(M.missing_nodes("One", ["Two", "Zero", "Three"]) == ["Three"], "a peer not in NODES is named")
old = M.NODES[:]
M.NODES.append("Three")
ok("audit-three" in keys("One") and "full-three" in keys("One"), "a tag added to NODES gets its two lines")
M.NODES[:] = old

# ---------- logging ----------
M.log_job("apt-update", "ok", "Check for updates (3 s)")
time.sleep(1.1)
M.log_job("backup", "failed (1)", "Back up")
M.log_job("apt-update", "ok", "again")
runs = M.last_runs()
ok(set(runs) == {"apt-update", "backup"}, "last_runs: one entry per job", runs)
ok(runs["backup"][1] == "failed (1)", "the result is kept", runs["backup"])
lines = M.MENU_LOG.read_text(encoding="utf-8").splitlines()
ok(len(lines) == 3 and lines[-1].split("\t")[1] == "apt-update" and runs["apt-update"][0] == lines[-1].split("\t")[0],
   "the newest line per job wins")
ok(M.last_runs(Path(os.environ["ROBOCORE_LOGS"]) / "nope.log") == {}, "no log yet: nothing, no error")

ran = []
M.run = lambda cmd, logfile=None, cwd=None: ran.append(cmd) or 0
job = types.SimpleNamespace(key="apt-list", label="List", fn=lambda: 0, confirm="")
with contextlib.redirect_stdout(LOGBUF):
    M.do(job)
ok(M.last_runs()["apt-list"][1] == "ok", "do(): a job run from the menu is logged")
with contextlib.redirect_stdout(LOGBUF):
    M.do(types.SimpleNamespace(key="last", label="Last", fn=lambda: 0, confirm=""))
ok("last" not in M.last_runs(), "looking at the log isn't logged as a job")
M.ask = lambda q: False
with contextlib.redirect_stdout(LOGBUF):
    M.do(types.SimpleNamespace(key="reboot", label="Reboot", fn=lambda: ran.append("REBOOT") or 0, confirm="Reboot?"))
ok("REBOOT" not in ran and "reboot" not in M.last_runs(), "a job answered 'no' isn't run or logged")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    M.print_last(M.jobs("One"))
out = buf.getvalue()
ok("Check for updates" in out and "never" in out and "Compare with Two" in out, "the last-done table lists jobs, 'never' for new ones")

(M.LOGS / "backup.log").write_text("2026-12-12 03:35:05 copy to RoboCore-Two.local: ok, 4 new file(s)\n"
                                    "secrets: 2 file(s) copied\n"
                                    "2026-12-13 03:35:06 copy to RoboCore-Two.local: FAILED (no route)\n", encoding="utf-8")
ok(M.known_elsewhere("backup-copy") == "2026-12-13 03:35 FAILED", "the last copy from backup.log, failed shown",
   M.known_elsewhere("backup-copy"))

# ---------- cron jobs ----------
tab = ("30 3 * * * cd $HOME/RoboCore && .venv/bin/python backup_db.py --keep 30 >> logs/backup.log 2>&1  # robocore-backup\n"
       "35 3 * * * cd $HOME/RoboCore && bash copy_backups.sh RoboCore-Two.local >> logs/backup.log 2>&1  # robocore-backup-copy\n"
       "#0 4 * * * old  # robocore-backup-cloud\n")
real = M.subprocess.run
M.subprocess.run = lambda *a, **k: types.SimpleNamespace(stdout=tab, returncode=0)
ok(M.cron_cmd("robocore-backup-copy") == "cd $HOME/RoboCore && bash copy_backups.sh RoboCore-Two.local >> logs/backup.log 2>&1",
   "cron_cmd: the job's command, without the time or tag", M.cron_cmd("robocore-backup-copy"))
ok(M.cron_cmd("robocore-backup") .endswith("--keep 30 >> logs/backup.log 2>&1"), "the tag must match exactly (backup, not backup-copy)")
ok(M.cron_cmd("robocore-backup-cloud") is None, "a commented-out job: none")
ran.clear()
with contextlib.redirect_stdout(LOGBUF):
    rc = M.j_cron("robocore-backup-cloud", "Mega upload")()
ok(rc == 0 and not ran, "no such job on this Pi: nothing run, not a failure")
with contextlib.redirect_stdout(LOGBUF):
    M.j_cron("robocore-backup-copy", "copy")()
ok(ran and "copy_backups.sh RoboCore-Two.local" in ran[-1], "the copy line runs the Pi's own cron command")
M.subprocess.run = real

# ---------- a sync request through the listener ----------
db = L.db
with contextlib.redirect_stdout(LOGBUF):
    db.open()
async def step():
    with contextlib.redirect_stdout(LOGBUF):
        await L.console_step()

db.set("console", "sync", "abc12345 audit Nobody", "test")
asyncio.run(step())
ok(db.get("console", "sync") is None, "console_step takes the request")
r = db.get("console", "sync_result") or ""
ok(r.startswith("abc12345 ") and "Nobody" in r and "not a peer" in r, "...and answers as `sync audit Nobody` would", r)
db.set("console", "sync", "def67890", "test")
asyncio.run(step())
r = db.get("console", "sync_result") or ""
ok(r.startswith("def67890 ") and len(r) > 9, "no command: the sync status", r)
before = db.get("console", "sync_result")
asyncio.run(step())
ok(db.get("console", "sync_result") == before, "nothing asked: nothing done")

out = {}
th = threading.Thread(target=lambda: out.update(got=M.ask_listener("full Nobody", wait_s=5)), daemon=True)
th.start()
for _ in range(30):              # the listener's loop, here in the main thread
    if not th.is_alive():
        break
    asyncio.run(step())
    time.sleep(0.2)
th.join(); got = out.get("got", "")
ok("Nobody" in got and "not a peer" in got, "ask_listener: the listener's reply comes back to the menu", got)
got = M.ask_listener("audit Two", wait_s=1.2)
ok(got.startswith("The listener didn't pick it up"), "no listener: the menu says so", got)
ok(db.get("console", "sync") is None, "...and takes its request back (no stale request runs later)")

print(f"\n{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
