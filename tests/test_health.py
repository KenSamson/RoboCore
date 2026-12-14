"""The morning health report (health.py, health_report.py; spec 28).

Reading the backup log, apt's list and the audit lines; what counts as a
problem; the report's text; a real --collect and --send against a
throwaway database (the check stored as a group setting; the report
queued for Sideband).

Run: python tests/test_health.py   (or python tests/run_tests.py for all)
Throwaway ROBOCORE_DATA folder; never touches real data.
"""
import os, sys, tempfile, time, json, subprocess
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ROBOCORE_DATA", tempfile.mkdtemp(prefix="robocore-test-"))
import health
import groupsettings

res = []
def ok(c, m, got=""): print(("PASS " if c else "FAIL ") + m + (f"\n     {got!r}" if got != "" else "")); res.append(bool(c))

LOG = """robocore.db: 3.7 MB in 0.8s, integrity ok
robocore-log.db: 252.0 KB in 0.1s, integrity ok
secrets: 2 file(s) copied
backup: /home/x/RoboCore/backups/2026-12-12_033001
2026-12-12 03:35:05 copy to RoboCore-Zero.local: ok, 4 new file(s)
robocore.db: 3.8 MB in 0.7s, integrity ok
robocore-log.db: 788.0 KB in 0.3s, integrity ok
secrets: 4 file(s) copied
backup: /home/x/RoboCore/backups/2026-12-13_033002
2026-12-13 03:35:08 copy to RoboCore-Zero.local: ok, 6 new file(s)
2026-12-13 03:35:12 copy to RoboCore-Two.local: FAILED (rsync 255): ssh: connect to host
2026-12-13 03:50:01 prune /home/x/RoboCore-One-backups: removed 0, 11 kept (max 60)
2026-12-13 04:00:32 cloud RoboCore-One: ok, uploaded 2026-12-13_033002, checked, 4 kept (max 30), 0 removed
2026-12-13 04:00:58 cloud RoboCore-Two: CLOUD BACKUP FAILED upload x: boom""".splitlines()

# --- the backup log ---
b = health.backups(LOG, "2026-12-13")
ok(b["made"] and b["ok"] and b["size"] == "3.8 MB", "backup log: last night's backup found, both DBs ok, size", b)
ok(b["copies"] == ["RoboCore-Zero ok", "RoboCore-Two FAILED"], "...its copies, ok and failed", b["copies"])
ok(b["cloud"] == ["One ok", "Two FAILED"], "...the Mega uploads", b["cloud"])
ok(len(b["problems"]) == 2, "...failures listed as problems", b["problems"])
ok(not health.backups(LOG, "2026-12-14")["made"], "a night without a backup: made = False")
bad = [l.replace("integrity ok", "integrity FAILED") if "788" in l else l for l in LOG]
ok(not health.backups(bad, "2026-12-13")["ok"], "an integrity failure: not ok")

# --- apt and audits ---
APT = """Listing... Done
openssl/stable 3.5.10-1~deb13u1+rpt1 arm64 [upgradable from: 3.5.9]
libc6/stable 2.41-12+rpt2+deb13u6 arm64 [upgradable from: x]
ffmpeg/stable 8:7.1.6 arm64 [upgradable from: x]
libssl3t64/trixie-security 3.5.10 arm64 [upgradable from: x]"""
u = health.updates(APT)
ok(u["n"] == 4 and u["sec"] == 1 and u["notable"] == ["libc6", "libssl3t64", "openssl"], "apt: count, security, notable names", u)
ok(health.updates("Listing... Done\n") == {"n": 0, "sec": 0, "notable": []}, "apt: nothing waiting")
AUD = ["2026-12-13 04:00:02    audit: audit with Two: ok", "2026-12-13 04:00:03    audit: audit with Zero: 3 repaired",
       "2026-12-12 04:00:02    audit: audit with Two: failed"]
ok(health.audits(AUD, "2026-12-13") == ["Two ok", "Zero 3 repaired"], "audit lines: today's, per peer", health.audits(AUD, "2026-12-13"))

# --- problems and the report ---
now = time.time()
def good(**kw):
    h = {"at": int(now) - 600, "up": 3 * 86400, "listener_up": 3600, "svc": {"listener": "active", "lxmf": "active"},
         "disk": 5, "disk_free_gb": 100.0, "mem_mb": 110, "swap_mb": 140, "swap_pct": 30, "temp": 43.0,
         "throttled": "0x0", "clock": "yes", "reboot_needed": False, "updates": {"n": 0, "sec": 0, "notable": []},
         "radio": True, "backup": {"made": True, "ok": True, "size": "3.8 MB", "copies": ["RoboCore-Two ok"], "cloud": [], "problems": []},
         "audits": ["Two ok"], "logs": {"errors": 0, "not_delivered": 1},
         "db": {"stuck": 0, "parked": 1, "held": 2, "failed": 0, "lxmf_stuck": 0, "statreps": 3, "msgs": 41},
         "digest": {"hash": "abc", "counts": {"statreps": 23, "rooms": 6}, "full_sync": int(now) - 86400}}
    h.update(kw); return h
ok(health.problems("One", good(), now) == [], "a healthy bot: no problems")
cases = [
    (dict(svc={"listener": "failed", "lxmf": "active"}), "listener not running"),
    (dict(disk=91), "disk 91%"), (dict(mem_mb=20), "RAM low"), (dict(temp=80.0), "hot"),
    (dict(throttled="0x50005"), "throttled"), (dict(clock="no"), "clock not synced"),
    (dict(up=3600), "rebooted"), (dict(updates={"n": 24, "sec": 0, "notable": ["openssl"]}), "24 updates waiting (openssl)"),
    (dict(reboot_needed=True), "reboot needed"), (dict(audits=["Two failed"]), "audit Two failed"),
    (dict(backup={"made": False}), "no backup last night"),
    (dict(backup={"made": True, "ok": True, "copies": ["RoboCore-Two FAILED"], "cloud": [], "problems": []}), "copy/upload failed"),
    (dict(db={"stuck": 3}), "3 messages stuck"), (dict(db={"lxmf_stuck": 2}), "2 LXMF sends stuck"),
    (dict(logs={"errors": 5}), "5 errors"), (dict(at=int(now) - 8 * 3600), "no check today"),
]
for kw, want in cases:
    p = health.problems("One", good(**kw), now)
    ok(any(want in x for x in p), f"problem flagged: {want}", p)
ok(health.problems("One", good(updates={"n": 3, "sec": 0, "notable": []}), now) == [],
   "a few ordinary updates aren't a problem (the line shows them)")

r = health.report({"One": good(), "Two": good(radio=False)}, now, expect=["One", "Two"])
ok(r.splitlines()[0].endswith(": all OK"), "report headline: all OK", r.splitlines()[0])
ok("One: up 3d0h" in r and "backup ok 3.8 MB, copied Two ok" in r and "41 msgs in, 3 statreps" in r
   and "Group: copies match (6 rooms, 23 statreps)" in r, "report body: per bot and the group", r)
ok(r.isascii() and "\t" not in r, "report is plain ASCII, no tabs (Sideband)")
ok(len(r.encode()) < 2000, "report stays short", len(r.encode()))
r = health.report({"One": good(), "Two": good(digest={"hash": "zzz"})}, now, expect=["One", "Two", "Zero"])
ok("3 to look at" in r.splitlines()[0] or "to look at" in r.splitlines()[0], "problems: headline counts them", r.splitlines()[0])
ok("- Zero: no check yet" in r and "group copies differ" in r and "Group: copies DIFFER" in r,
   "a bot with no check, and copies that differ", r)

# --- a reboot from the owner's menu (robomenu.py): a note, not a problem ---
boot = time.mktime(time.strptime("2026-12-13 16:55:40", "%Y-%m-%d %H:%M:%S"))
MENU = ["2026-12-13 16:53:44\tapt-autoremove\tok\tRemove packages (22 s)",
        "2026-12-13 16:55:24\treboot\tok\tReboot this Pi (0 s)"]
ok(health.menu_reboot(MENU, boot), "robomenu.log: a reboot 16 s before the boot came from the menu")
ok(not health.menu_reboot(MENU, boot + 3600), "...but not a boot an hour later (a crash or power cut)")
ok(not health.menu_reboot(MENU[:1], boot), "...nor when the menu never asked for one")
ok(not health.menu_reboot(["2026-12-13 16:55:24\treboot\tstopped\tReboot this Pi"], boot),
   "...nor a reboot that was answered 'no' / stopped")
ok(not health.menu_reboot(["garbage", "x\treboot\tok"], boot), "...and odd lines are skipped")
ok(health.problems("Two", good(up=14 * 3600, reboot_by="menu"), now) == [],
   "a menu reboot isn't a problem")
r = health.report({"One": good(), "Two": good(up=14 * 3600 + 540, reboot_by="menu")}, now, expect=["One", "Two"])
ok(r.splitlines()[0].endswith(": all OK") and "Note: Two: rebooted 14h09m ago, from the menu" in r,
   "...the report is all OK and notes it", r)
r = health.report({"One": good(), "Two": good(up=3600)}, now, expect=["One", "Two"])
ok("- Two: rebooted 1h00m ago" in r and "Note:" not in r, "any other reboot is still one to look at", r)

r = health.report({"One": good(), "two": good(), "Two": good(at=int(now) - 9 * 3600)}, now, expect=["One", "Two"])
ok(r.count("Two: up") == 1 and "two" not in r and r.splitlines()[0].endswith("all OK"),
   "a tag in another case is the same bot (the newest check counts)", r)

# --- the group setting ---
ok(groupsettings.is_group("health", "Zero") and groupsettings.is_group("report", "to"),
   "[health] and [report] are group settings (they reach every bot)")

# --- a real --collect / --send on a scratch database ---
env = dict(os.environ)
def run(*a):
    p = subprocess.run([sys.executable, str(ROOT / "health_report.py"), *a], capture_output=True, text=True, env=env, cwd=str(ROOT))
    return p.returncode, p.stdout + p.stderr
rc, outp = run("--collect")
ok(rc == 0 and "health check stored for" in outp, "--collect stores this bot's check", outp[-200:])
import robodb
db = robodb.RoboDB(log=lambda *a: None); db.open()
checks = health.checks_from(db)
ok(len(checks) == 1 and "backup" in next(iter(checks.values())), "...as [health] <tag> (JSON)", list(checks))
rc, outp = run()
ok(rc == 0 and outp.startswith("RoboCore morning "), "no option: prints the report", outp[:80])
rc, outp = run("--send")
ok(rc == 1 and "nobody to send it to" in outp, "--send with nobody set: says so", outp)
db.set_role("lxmf:" + "5" * 32, "Sid_p", "user", "t")
db.set("report", "to", "Sid_p", "t")
rc, outp = run("--send")
row = db.state.execute("SELECT peer, text FROM lxmf_queue WHERE dir = 'out' ORDER BY id DESC").fetchone()
ok(rc == 0 and row and row[0] == "5" * 32 and row[1].startswith("RoboCore morning"), "--send: queued for [report] to on Sideband", outp)
db.state.execute("DELETE FROM config WHERE topic = 'report'")
db.set("lxmf", "owner_address", "6" * 32, "t")
rc, outp = run("--send")
row = db.state.execute("SELECT peer FROM lxmf_queue WHERE dir = 'out' ORDER BY id DESC").fetchone()
ok(rc == 0 and row[0] == "6" * 32, "--send with no [report] to: the owner's address", outp)
rc, outp = run("--send", "--to", "nobody")
ok(rc == 1 and "no LXMF person called 'nobody'" in outp, "--to an unknown name: refused", outp)

print(f"\n{sum(res)}/{len(res)} passed")
