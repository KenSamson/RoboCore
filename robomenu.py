#!/usr/bin/env python3
"""RoboCore menu: the routine jobs on a Pi, picked from a numbered list.

    python3 ~/robomenu.py          (or ~/robomenu.py; ~ has a link to the repo copy)
    python3 ~/robomenu.py --last   just print when each job was last done

Updates (apt), backups, the bot's services, health checks, the group
sync: a compare (audit) or a full sync with each other bot of the group,
one line per bot (NODES below), and the logs. Every job the menu runs
is written to logs/robomenu.log, and "When was each job last done"
shows the last run of each, plus what the Pi itself knows (the last apt
change, the nightly backup, the last audit with each peer, ...).

A compare or full sync is asked of the running listener ([console] sync
in the config table; listener.console_step runs `sync audit|full PEER`
as the owner would over the mesh, and writes the reply back).

A new bot in the group: add it to NODES (robomenu.md says what else).
"""
from __future__ import annotations

import os
import shlex
import sqlite3
import subprocess
import sys
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent          # ~/RoboCore (through the link in ~)
VENV_PY = HERE / ".venv" / "bin" / "python"
if VENV_PY.exists() and Path(sys.prefix).resolve() != (HERE / ".venv").resolve() and not os.environ.get("ROBOMENU_NO_VENV"):
    os.execv(str(VENV_PY), [str(VENV_PY), str(HERE / "robomenu.py"), *sys.argv[1:]])
sys.path.insert(0, str(HERE))

# Every bot of the federation group, by tag. Each other bot gets its own
# "Compare with" and "Full sync from" lines. A new bot: add it here
# (robomenu.md, "A new node").
NODES = ["One", "Two", "Zero"]

LOGS = Path(os.environ.get("ROBOCORE_LOGS") or HERE / "logs")
MENU_LOG = LOGS / "robomenu.log"
SERVICES = ["robocore-listener", "robocore-lxmf", "robocore-web", "rnsd", "cloudflared"]
SYNC_WAIT_S = 20

# ---------- small helpers ----------


def stamp(t: float | None = None) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t if t is not None else time.time()))


def log_job(key: str, result: str, detail: str = "") -> None:
    """One line per job run from the menu: time, job, result, what ran."""
    LOGS.mkdir(parents=True, exist_ok=True)
    with open(MENU_LOG, "a", encoding="utf-8") as f:
        f.write(f"{stamp()}\t{key}\t{result}\t{detail}\n")


def last_runs(path: Path = MENU_LOG) -> dict[str, tuple[str, str]]:
    """The newest (time, result) per job from robomenu.log."""
    out: dict[str, tuple[str, str]] = {}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return out
    for line in lines:
        p = line.split("\t")
        if len(p) >= 3:
            out[p[1]] = (p[0], p[2])
    return out


def ask(q: str) -> bool:
    try:
        return input(f"{q} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def run(cmd: str, logfile: Path | None = None, cwd: Path = HERE) -> int:
    """Run a shell command in the terminal (it can ask for the sudo password).
    With logfile, its output also goes there, as cron's would."""
    print(f"\n$ {cmd}\n")
    if logfile is None:
        return subprocess.call(cmd, shell=True, cwd=cwd)
    logfile.parent.mkdir(parents=True, exist_ok=True)
    with open(logfile, "a", encoding="utf-8") as f:
        p = subprocess.Popen(cmd, shell=True, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, errors="replace")
        for line in p.stdout:
            print(line, end="")
            f.write(line)
        return p.wait()


def cron_cmd(tag: str) -> str | None:
    """The command of this Pi's cron job with that tag (# robocore-...), or None."""
    try:
        tab = subprocess.run(["crontab", "-l"], capture_output=True, text=True).stdout
    except OSError:
        return None
    for line in tab.splitlines():
        if line.rstrip().endswith(f"# {tag}") and not line.lstrip().startswith("#"):
            fields = line.split(None, 5)
            return fields[5].rsplit("#", 1)[0].strip() if len(fields) == 6 else None
    return None


# ---------- the database (read; the sync request writes one setting) ----------


def state_db() -> Path:
    return Path(os.environ.get("ROBOCORE_DATA") or HERE / "data") / "robocore.db"


def q(sql: str, args=()) -> list:
    """Read-only query on the bot's database; [] if it isn't there."""
    p = state_db()
    if not p.exists():
        return []
    con = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=5)
    try:
        return con.execute(sql, args).fetchall()
    except sqlite3.Error:
        return []
    finally:
        con.close()


def me() -> str:
    r = q("SELECT value FROM config WHERE topic = 'federation' AND field = 'tag'")
    if r and (r[0][0] or "").strip():
        return r[0][0].strip()
    from federation import default_tag
    return default_tag()


def open_db():
    """The bot's database through robodb (quietly: it prints its schema check)."""
    import contextlib
    import io
    import robodb
    db = robodb.RoboDB()
    with contextlib.redirect_stdout(io.StringIO()):
        db.open()
    return db


def group_peers() -> list[str]:
    """Tags of the bots this one syncs with (same group), from the database."""
    try:
        import health_report
        db = open_db()
        return health_report.expected(db)[1][1:]
    except Exception:
        return []


def others(self_tag: str) -> list[str]:
    return [t for t in NODES if t.lower() != self_tag.lower()]


def missing_nodes(self_tag: str, peers: list[str]) -> list[str]:
    """Peers in the group that NODES doesn't list (robomenu.md: add them)."""
    known = {t.lower() for t in NODES}
    return [p for p in peers if p.lower() not in known and p.lower() != self_tag.lower()]


def ask_listener(cmd: str, wait_s: float = SYNC_WAIT_S) -> str:
    """Hand `sync <cmd>` to the running listener; its reply, or why there's none."""
    db = open_db()
    if db.state is None:
        return "No database."
    rid = uuid.uuid4().hex[:8]
    db.set("console", "sync", f"{rid} {cmd}".strip(), "robomenu")
    end = time.monotonic() + wait_s
    while time.monotonic() < end:
        got = db.get("console", "sync_result") or ""
        if got.startswith(rid + " "):
            return got[len(rid) + 1:]
        time.sleep(0.5)
    if (db.get("console", "sync") or "").startswith(rid):
        db.unset("console", "sync", "robomenu (no answer)")
        return "The listener didn't pick it up (is robocore-listener running? Restarted just now?)."
    return "The listener took it but hasn't answered yet; `Sync status` shows the result."


# ---------- what the Pi itself knows (for "last done") ----------


def _mtime(*paths) -> float | None:
    ts = []
    for p in paths:
        try:
            ts.append(Path(p).stat().st_mtime)
        except OSError:
            pass
    return max(ts) if ts else None


def last_apt_change() -> str | None:
    """The newest Start-Date in apt's history (upgrades, installs, unattended ones)."""
    try:
        text = Path("/var/log/apt/history.log").read_text(errors="replace")
    except OSError:
        return None
    dates = [l.split(":", 1)[1].strip() for l in text.splitlines() if l.startswith("Start-Date:")]
    return dates[-1].replace("  ", " ") if dates else None


def last_backup() -> str | None:
    d = HERE / "backups"
    try:
        names = sorted(n.name for n in d.iterdir() if n.is_dir() and n.name.startswith("20"))
    except OSError:
        return None
    return names[-1] if names else None


def boot_time() -> float | None:
    try:
        return time.time() - float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError):
        return None


def audits() -> dict[str, tuple[float, str]]:
    """The last audit or full sync with each peer: tag -> (time, state)."""
    return {tag.lower(): (at, st) for tag, at, st in q(
        "SELECT b.tag, a.at, a.state FROM sync_audits a JOIN bots b ON b.id = a.bot_id WHERE a.area = ''")}


def known_elsewhere(key: str) -> str:
    """When the Pi did this last by any means (cron, the mesh, by hand), if it can tell."""
    def t(x):
        return stamp(x)[:16] if x else ""
    if key == "apt-update":
        return t(_mtime("/var/lib/apt/periodic/update-success-stamp", "/var/lib/apt/lists"))
    if key in ("apt-upgrade", "apt-autoremove"):
        return (last_apt_change() or "")[:16]
    if key == "reboot":
        return "booted " + t(boot_time()) if boot_time() else ""
    if key == "backup":
        b = last_backup()
        return f"{b[:10]} {b[11:13]}:{b[13:15]}" if b and len(b) >= 15 else (b or "")
    if key == "backup-copy":
        try:
            lines = (LOGS / "backup.log").read_text(errors="replace").splitlines()
        except OSError:
            return ""
        hits = [l for l in lines if " copy to " in l]
        return (hits[-1][:16] + (" ok" if ": ok" in hits[-1] else " FAILED")) if hits else ""
    if key == "backup-cloud":
        try:
            return (HERE / "logs" / "cloud_backup.last").read_text().strip()[:16]
        except OSError:
            return ""
    if key == "code-update":
        return t(_mtime(HERE / ".git" / "FETCH_HEAD"))
    if key == "health":
        r = q("SELECT value FROM config WHERE topic = 'health' AND field = ? COLLATE NOCASE", (me(),))
        try:
            import json
            return t(json.loads(r[0][0]).get("at")) if r else ""
        except Exception:
            return ""
    if key.startswith("full-"):
        r = q("SELECT value FROM config WHERE topic = 'federation' AND field = 'last_full_sync'")
        return f"last full sync (any peer) {t(int(r[0][0]))}" if r and str(r[0][0]).isdigit() else ""
    if key.startswith("audit-"):
        a = audits().get(key[6:].lower())
        return f"{t(a[0])} {a[1]}" if a else ""
    return ""


# ---------- the jobs ----------


class Job:
    def __init__(self, key: str, label: str, fn, confirm: str = ""):
        self.key, self.label, self.fn, self.confirm = key, label, fn, confirm


def shell(cmd: str, logfile: Path | None = None):
    return lambda: run(cmd, logfile)


def j_resources() -> int:
    for c in ("uptime", "df -h / /boot/firmware 2>/dev/null || df -h /", "free -m",
              "vcgencmd measure_temp 2>/dev/null; vcgencmd get_throttled 2>/dev/null",
              "[ -f /var/run/reboot-required ] && echo 'A reboot is needed (updates).' || echo 'No reboot needed.'"):
        run(c)
    return 0


def j_services() -> int:
    for s in SERVICES:
        r = subprocess.run(["systemctl", "is-active", s], capture_output=True, text=True).stdout.strip()
        print(f"  {s:20} {r or '?'}")
    return 0


def j_restart(svc: str):
    return lambda: run(f"sudo -n systemctl restart {svc} && systemctl is-active {svc}")


def j_code_update() -> int:
    rc = run("git pull --ff-only && git log -1 --format='%h %ad %s' --date=format:'%Y-%m-%d %H:%M'")
    if rc == 0:
        print("\nIf code changed: restart the listener first (it migrates the database), then robocore-lxmf "
              "and robocore-web (the restart lines in this menu).")
    return rc


def j_cron(tag: str, what: str):
    def go() -> int:
        cmd = cron_cmd(tag)
        if not cmd:
            print(f"This Pi has no {what} job (cron tag {tag}): nothing to do here.")
            return 0
        return run(cmd)       # the cron line appends to logs/backup.log itself
    return go


def j_sync(cmd: str):
    def go() -> int:
        print(f"\nAsking the listener: sync {cmd}".rstrip())
        reply = ask_listener(cmd)
        print("\n" + reply)
        bad = reply.startswith(("The listener didn't", "No database", "error"))
        return 1 if bad else 0
    return go


def j_show_log() -> int:
    logs = ["listener.log", "backup.log", "health.log", "lxmf.log", "web.log", "robomenu.log"]
    for i, n in enumerate(logs, 1):
        print(f"  {i}. {n}")
    try:
        c = input("Which log? ").strip()
        n = int(input("How many lines [40]? ").strip() or 40)
    except (EOFError, ValueError):
        return 0
    if c.isdigit() and 1 <= int(c) <= len(logs):
        return run(f"tail -n {n} {shlex.quote(str(LOGS / logs[int(c) - 1]))}")
    return 0


def j_last() -> int:
    print_last(jobs(me()))
    return 0


def jobs(self_tag: str) -> list[tuple[str, list[Job]]]:
    """The menu, in sections. Keys stay the same (they're in robomenu.log)."""
    py = ".venv/bin/python" if VENV_PY.exists() else sys.executable
    backup_log = LOGS / "backup.log"
    sync = [Job("sync-status", "Sync status (what each peer lacks, last audits)", j_sync(""))]
    for t in others(self_tag):
        sync.append(Job(f"audit-{t.lower()}", f"Compare with {t} (audit: check, repair differences)", j_sync(f"audit {t}")))
        sync.append(Job(f"full-{t.lower()}", f"Full sync from {t} (copy all group data from {t})", j_sync(f"full {t}"),
                        f"A full sync replaces this bot's group data with {t}'s. Go on?"))
    return [
        ("System", [
            Job("apt-update", "Check for updates (sudo apt update)", shell("sudo apt update")),
            Job("apt-list", "List the updates waiting", shell("apt list --upgradable 2>/dev/null")),
            Job("apt-upgrade", "Install the updates (sudo apt full-upgrade)", shell("sudo apt full-upgrade"),
                "Install all waiting updates now?"),
            Job("apt-autoremove", "Remove packages no longer needed (sudo apt autoremove)",
                shell("sudo apt autoremove"), "Remove unneeded packages?"),
            Job("resources", "Disk, memory, temperature, reboot needed?", j_resources),
            Job("services", "Services running?", j_services),
            Job("reboot", "Reboot this Pi", shell("sudo -n /usr/sbin/reboot || sudo reboot"),
                "Reboot now? The bot is off the air for 1-2 minutes."),
        ]),
        ("RoboCore", [
            Job("code-update", "Update the RoboCore code (git pull)", j_code_update),
            Job("restart-listener", "Restart the listener", j_restart("robocore-listener"),
                "Restart the listener? It sends a flood advert and a report to the mesh."),
            Job("restart-lxmf", "Restart the LXMF bot", j_restart("robocore-lxmf"), "Restart robocore-lxmf?"),
            Job("restart-web", "Restart the web pages", j_restart("robocore-web"), "Restart robocore-web?"),
            Job("health", "Health check of this bot now (shared with the group)",
                shell(f"{py} health_report.py --collect --show", LOGS / "health.log")),
            Job("report", "Show the group's morning report", shell(f"{py} health_report.py")),
            Job("report-send", "Send the morning report to Sideband now", shell(f"{py} health_report.py --send"),
                "Send the report to Sideband now?"),
            Job("check-setup", "Check this Pi's setup (check_setup.sh)", shell("bash check_setup.sh")),
            Job("digest", "Do the group's copies agree? (group_digest.py)", shell(f"{py} group_digest.py")),
            Job("queue", "Messages waiting to go out (show_queue.py)", shell(f"{py} show_queue.py")),
        ]),
        ("Backups", [
            Job("backup", "Back up the databases now (backup_db.py)",
                shell(f"{py} backup_db.py --keep 30", backup_log)),
            Job("backup-list", "List the backups here", shell(f"{py} backup_db.py --list")),
            Job("backup-copy", "Copy new backups to the other Pi now (as at 03:35)",
                j_cron("robocore-backup-copy", "copy-to-another-Pi")),
            Job("backup-cloud", "Upload backups to Mega now (as at 04:00)",
                j_cron("robocore-backup-cloud", "Mega upload")),
        ]),
        ("Group sync", sync),
        ("Logs", [
            Job("last", "When was each job last done", j_last),
            Job("show-log", "Show the end of a log", j_show_log),
        ]),
    ]


NOT_LOGGED = {"last", "show-log"}   # looking, not doing


def print_last(sections) -> None:
    runs = last_runs()
    print(f"\n{'Job':58} {'Last from this menu':26} Known on the Pi")
    for title, js in sections:
        print(f"-- {title}")
        for j in js:
            if j.key in NOT_LOGGED:
                continue
            m = runs.get(j.key)
            print(f"   {j.label[:55]:55} {(m[0][:16] + ' ' + m[1]) if m else 'never':26} {known_elsewhere(j.key)}")


def do(job: Job) -> None:
    if job.confirm and not ask(job.confirm):
        print("Not done.")
        return
    t0 = time.time()
    try:
        rc = job.fn()
    except KeyboardInterrupt:
        rc = "stopped"
        print("\nStopped.")
    result = "ok" if rc == 0 else ("stopped" if rc == "stopped" else f"failed ({rc})")
    if job.key not in NOT_LOGGED:
        log_job(job.key, result, f"{job.label} ({time.time() - t0:.0f} s)")
    print(f"\n[{job.label}: {result}]")


def menu() -> None:
    self_tag = me()
    while True:
        sections = jobs(self_tag)
        flat: list[Job] = []
        print(f"\n===== RoboCore menu: {self_tag} ({os.uname().nodename if hasattr(os, 'uname') else ''}) =====")
        miss = missing_nodes(self_tag, group_peers())
        if miss:
            print(f"!! {', '.join(miss)} in the group but not in this menu: add to NODES (see ~/robomenu.md)")
        for title, js in sections:
            print(f"\n {title}")
            for j in js:
                flat.append(j)
                print(f"  {len(flat):2}. {j.label}")
        print("\n   q. Quit")
        try:
            c = input("\nPick a number: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if c in ("q", "quit", "exit"):
            return
        if c.isdigit() and 1 <= int(c) <= len(flat):
            do(flat[int(c) - 1])
            try:
                input("\nEnter for the menu...")
            except (EOFError, KeyboardInterrupt):
                return
        else:
            print("Pick one of the numbers.")


if __name__ == "__main__":
    os.chdir(HERE)
    if "--last" in sys.argv[1:]:
        print_last(jobs(me()))
    else:
        menu()
