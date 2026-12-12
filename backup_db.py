#!/usr/bin/env python3
"""Back up RoboCore's databases (safe while the listener is running).

    ./backup_db.py                 copy both DBs to ~/RoboCore/backups/<date-time>/
    ./backup_db.py --keep 14       keep the newest 14 backups (default 10), delete older
    ./backup_db.py --dir /mnt/usb  put backups somewhere else (e.g. a USB stick)
    ./backup_db.py --list          show the backups there are

Uses SQLite's online backup, so the copy is consistent even while the bot is
writing; then checks each copy with `PRAGMA integrity_check`. Also copies
the bot's secrets/ folder (its LXMF identity, private channel keys, web
secret) into the backup's secrets/ (owner, 2026-12-11), so a restored bot
keeps its address; --no-secrets leaves it out. Backups are mode 700/600;
they go to another Pi (copy_backups.sh) and, encrypted, to Mega
(cloud_backup.sh). Never print what's in a backup's secrets/.
To restore: docs/rebuild-a-bot.md, path A.
Nightly at 03:30 from the user crontab on the Pi (installed 2026-12-09):
    30 3 * * * cd $HOME/RoboCore && .venv/bin/python backup_db.py --keep 30 >> logs/backup.log 2>&1  # robocore-backup
"""
import argparse
import os
import shutil
import sqlite3
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("ROBOCORE_DATA") or os.path.join(HERE, "data")
FILES = ("robocore.db", "robocore-log.db")
SECRETS = os.environ.get("ROBOCORE_SECRETS") or os.path.join(HERE, "secrets")


def size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def backups(root: str) -> list[str]:
    if not os.path.isdir(root):
        return []
    return sorted(d for d in os.listdir(root)
                  if os.path.isdir(os.path.join(root, d)) and d[:2] == "20")


def main() -> int:
    ap = argparse.ArgumentParser(description="Back up RoboCore's databases.")
    ap.add_argument("--dir", default=os.path.join(HERE, "backups"), help="where backups go")
    ap.add_argument("--keep", type=int, default=10, help="how many backups to keep (0 = all)")
    ap.add_argument("--list", action="store_true", help="list backups and exit")
    ap.add_argument("--no-secrets", action="store_true", help="leave the secrets/ folder out")
    a = ap.parse_args()

    if a.list:
        for d in backups(a.dir):
            p = os.path.join(a.dir, d)
            total = sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(p) for f in fs)
            sec = " + secrets" if os.path.isdir(os.path.join(p, "secrets")) else ""
            print(f"{d}  {size(total)}{sec}")
        return 0

    stamp = time.strftime("%Y-%m-%d_%H%M%S")
    dest, n = os.path.join(a.dir, stamp), 1
    while os.path.exists(dest):  # two backups in the same second
        n += 1
        dest = os.path.join(a.dir, f"{stamp}-{n}")
    os.makedirs(dest)
    ok = True
    for name in FILES:
        src = os.path.join(DATA, name)
        if not os.path.exists(src):
            print(f"{name}: not found in {DATA}, skipped")
            continue
        out = os.path.join(dest, name)
        t0 = time.time()
        with sqlite3.connect(f"file:{src}?mode=ro", uri=True, timeout=30) as s, \
                sqlite3.connect(out) as d:
            s.backup(d)
            check = d.execute("PRAGMA integrity_check").fetchone()[0]
        os.chmod(out, 0o600)  # holds people's details
        good = check == "ok"
        ok &= good
        print(f"{name}: {size(os.path.getsize(out))} in {time.time() - t0:.1f}s, "
              f"integrity {'ok' if good else 'FAILED: ' + check}")
    if not a.no_secrets and os.path.isdir(SECRETS):
        sdest = os.path.join(dest, "secrets")
        try:
            os.makedirs(sdest, mode=0o700)
            os.chmod(sdest, 0o700)
            n = 0
            for root, dirs, files in os.walk(SECRETS):
                rel = os.path.relpath(root, SECRETS)
                here = sdest if rel == "." else os.path.join(sdest, rel)
                for d in dirs:
                    os.makedirs(os.path.join(here, d), mode=0o700, exist_ok=True)
                for f in files:
                    out = os.path.join(here, f)
                    shutil.copyfile(os.path.join(root, f), out)
                    os.chmod(out, 0o600)
                    n += 1
            print(f"secrets: {n} file(s) copied")  # names and contents never printed
        except OSError as exc:
            ok = False
            print(f"secrets: FAILED to copy: {exc.__class__.__name__}")
    os.chmod(dest, 0o700)
    print(f"backup: {dest}")

    if a.keep > 0:
        old = backups(a.dir)[:-a.keep]
        for d in old:
            shutil.rmtree(os.path.join(a.dir, d))
        if old:
            print(f"removed {len(old)} older backup(s); keeping {a.keep}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
