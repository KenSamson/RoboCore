#!/usr/bin/env python3
"""STATREPs at a glance, on the Pi (read-only: opens the database read-only,
changes nothing, sends nothing). Spec 22.5a.

    ./show_statreps.py                everyone's current status: RED, YELLOW,
                                      GREEN, NO REPORT (last 7 days)
    ./show_statreps.py NAME           one person: current status, every
                                      category's newest answer, history
    ./show_statreps.py --missing      who hasn't reported (since the STATREP
                                      call if one is open)
    ./show_statreps.py --since 6h     only reports in the last 6 h count
                                      (also 2d, 90m)
    ./show_statreps.py --area Lawrence   only people whose loc/county matches
    ./show_statreps.py --csv          every report, all fields, as CSV
    ./show_statreps.py --plain        no colours
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import statrep  # noqa: E402

COLOUR = {"R": "\033[1;31m", "Y": "\033[1;33m", "G": "\033[1;32m", "": "\033[2m"}
RESET = "\033[0m"


class ReadOnlyDB:
    """Just what statrep.py's views need: .state, .get, .get_int."""

    def __init__(self, path: Path):
        self.state = sqlite3.connect(f"file:{path}?mode=ro", uri=True)

    def get(self, topic, field, default=None):
        row = self.state.execute("SELECT value FROM config WHERE topic = ? AND field = ?",
                                 (topic, field)).fetchone()
        return row[0] if row else default

    def get_int(self, topic, field, default):
        try:
            return int(self.get(topic, field, default))
        except (TypeError, ValueError):
            return default


def span(text: str) -> int:
    m = re.fullmatch(r"(\d+)([mhd])", text.strip().lower())
    if not m:
        raise argparse.ArgumentTypeError("e.g. 90m, 6h, 2d")
    return int(m.group(1)) * {"m": 60, "h": 3600, "d": 86400}[m.group(2)]


def area_ok(db, uid: int, area: str | None) -> bool:
    if not area:
        return True
    vals = [v or "" for (v,) in db.state.execute(
        "SELECT value FROM user_info WHERE user_id = ? AND field IN ('loc', 'county')", (uid,))]
    return any(area.lower() in v.lower() for v in vals)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("name", nargs="*", help="one person")
    ap.add_argument("--since", type=span, help="window for 'current' (default [statrep] current_days)")
    ap.add_argument("--area", help="loc or county contains this")
    ap.add_argument("--missing", action="store_true")
    ap.add_argument("--csv", action="store_true")
    ap.add_argument("--plain", action="store_true")
    a = ap.parse_args()
    data = Path(os.environ.get("ROBOCORE_DATA") or HERE / "data")
    db = ReadOnlyDB(data / "robocore.db")
    try:
        db.state.execute("SELECT 1 FROM statreps LIMIT 1")
    except sqlite3.Error:
        print("No statreps table yet (restart the listener once to migrate to v10).")
        return 1
    plain = a.plain or not sys.stdout.isatty()
    col = (lambda c: "") if plain else (lambda c: COLOUR.get(c, ""))
    end = "" if plain else RESET

    if a.csv:
        cur = db.state.execute(
            "SELECT s.*, u.name, u.role FROM statreps s JOIN users u ON u.id = s.user_id ORDER BY s.created_at")
        w = csv.writer(sys.stdout)
        w.writerow([c[0] for c in cur.description] + ["when"])
        for r in cur:
            w.writerow(list(r) + [time.strftime("%Y-%m-%d %H:%M", time.localtime(r[2]))])
        return 0

    if a.name:
        import profiles
        p, err = profiles.pick(db, " ".join(a.name))
        if err:
            print(err)
            return 1
        for line in statrep.detail(db, p[0], 10, full=True):
            print(line)
        return 0

    if a.missing:
        at = statrep.call_open(db)
        print(f"Not reported since the STATREP call ({statrep.age(at)} ago):" if at else "No current STATREP:")
        for line in statrep.missing(db):
            print("  " + line)
        return 0

    labels = {q["field"]: q["label"] for q in statrep.questions(db, False)}
    cur = [d for d in statrep.current(db, a.since) if area_ok(db, d["user_id"], a.area)]
    days = (a.since or db.get_int("statrep", "current_days", 7) * 86400)
    at = statrep.call_open(db)
    print(f"STATREPs, last {statrep.age(int(time.time()) - days)}"
          + (f" | STATREP call open, {statrep.age(at)} ago" if at else "")
          + (f" | area {a.area}" if a.area else ""))
    width = max([len(d["label"]) for d in cur] + [10])
    for c, title in (("R", "RED"), ("Y", "YELLOW"), ("G", "GREEN")):
        group = [d for d in cur if d["overall"] == c]
        print(f"\n{col(c)}{title} ({len(group)}){end}")
        for d in group:
            bad = statrep._bad_cats(d, labels)
            print(f"  {d['label']:<{width}}  {col(c)}{c}{end} {statrep.age(d['at']):>4}  \"{d['text']}\""
                  + (f"   {bad}" if bad else ""))
    have = {d["user_id"] for d in statrep.current(db, a.since)}
    none = [statrep._label(db, u) for u in statrep.expected(db) if u not in have and area_ok(db, u, a.area)]
    print(f"\n{col('')}NO REPORT ({len(none)}){end}" + (f"  {', '.join(none)}" if none else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
