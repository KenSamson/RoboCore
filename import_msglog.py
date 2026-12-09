#!/usr/bin/env python3
"""One-time import of logs/messages.log (and its rotated copies) into the
log database (data/robocore-log.db).

    .venv/bin/python import_msglog.py            dry run: counts only
    .venv/bin/python import_msglog.py --write    import

Only lines older than the first event the listener itself wrote to the
database are imported, so nothing is doubled; running it twice imports
nothing the second time. Imported rows carry "imported": "messages.log" in
their info. Channel text follows the channel's current `logged` setting.
Times in the TSV are the Pi's local time. Can run while the listener runs.
"""
import argparse
import gzip
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

from robodb import RoboDB, split_sender

HERE = Path(__file__).resolve().parent
LOGS = HERE / "logs"
NUM = r"(-?[0-9.]+|None)"
INFO_RE = re.compile(rf"snr={NUM} path_len={NUM} sent_at={NUM}")


def files() -> list[Path]:
    found = sorted(LOGS.glob("messages.log-*"))  # rotated: -YYYYMMDD[.gz]
    if (LOGS / "messages.log").exists():
        found.append(LOGS / "messages.log")
    return found


def lines(path: Path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8", errors="replace") as f:
        for line in f:
            yield line.rstrip("\n")


def num(v, typ):
    return None if v in (None, "None") else typ(float(v)) if typ is int else typ(v)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()

    db = RoboDB(log=print)
    if not db.open():
        return 1
    first = db.logdb.execute(
        "SELECT MIN(ts) FROM events WHERE info IS NULL"
        " OR json_extract(info, '$.imported') IS NULL").fetchone()[0]
    done = db.logdb.execute(
        "SELECT MAX(ts) FROM events WHERE json_extract(info, '$.imported') IS NOT NULL"
    ).fetchone()[0]
    cutoff = first or int(time.time()) + 1
    print(f"importing lines before {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(cutoff))}"
          + (f", after already-imported {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(done))}"
             if done else ""))

    rows, bad, skipped, kinds = [], 0, 0, {}
    for path in files():
        for line in lines(path):
            parts = line.split("\t")
            if len(parts) != 7:
                bad += 1
                continue
            when, direction, kind, peer, key, text, info = parts
            try:
                ts = int(time.mktime(time.strptime(when, "%Y-%m-%d %H:%M:%S")))
            except ValueError:
                bad += 1
                continue
            if ts >= cutoff or (done and ts <= done):
                skipped += 1
                continue
            ev = {"ts": ts, "peer_name": peer or None, "peer_key": key or None,
                  "text": text or None,
                  "info": {"note": info, "imported": "messages.log"}}
            m = INFO_RE.search(info)
            if m:
                ev["snr"] = num(m.group(1), float)
                ev["path_len"] = num(m.group(2), int)
                ev["sender_ts"] = num(m.group(3), int)
            if kind == "chan":
                sender, body = split_sender(text)
                ev.update(channel=peer, peer_name=sender, peer_key=None, text=body or None)
                if not db.chan_logged(peer):
                    ev["text"] = None
            rows.append((kind, direction, ev))
            kinds[kind] = kinds.get(kind, 0) + 1

    rows.sort(key=lambda r: r[2]["ts"])
    print(f"{len(rows)} to import ({', '.join(f'{k} {n}' for k, n in sorted(kinds.items()))}); "
          f"{skipped} skipped (already in DB), {bad} unreadable lines")
    if not args.write:
        print("dry run; add --write to import")
        return 0
    db.logdb.execute("BEGIN")
    for kind, direction, ev in rows:
        db.event(kind, direction, **ev)
    db.logdb.execute("COMMIT")
    n = db.logdb.execute("SELECT COUNT(*) FROM events WHERE json_extract(info, '$.imported')"
                         " IS NOT NULL").fetchone()[0]
    print(f"done: {n} imported rows in the log DB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
