#!/usr/bin/env python3
"""Create or check RoboCore's SQLite databases.

    .venv/bin/python db_init.py            create/upgrade both DBs, seed config
    .venv/bin/python db_init.py --check    report versions, tables, row counts
    .venv/bin/python db_init.py --data DIR use another folder (for tests)

Databases (in ~/RoboCore/data, folder mode 700, files mode 600, gitignored):
    robocore.db       state: config, users, channels, rooms, queues
    robocore-log.db   log: every event, kept forever, full-text search

Safe to run any number of times: schemas are applied only when the file's
schema version (PRAGMA user_version) is older, and seed settings use
INSERT OR IGNORE, so values the owner changed are kept.

Doesn't touch the radio; the listener can keep running.
"""
import argparse
import os
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCHEMA_DIR = HERE / "db"

# application_id marks the files as RoboCore's ('RBCS' / 'RBCL').
DATABASES = {
    "robocore.db": {
        "app_id": 0x52424353,
        "migrations": {1: ["state_schema.sql"], 2: ["state_v2.sql"], 3: ["state_v3.sql"], 4: ["state_v4.sql"], 5: ["state_v5.sql"], 6: ["state_v6.sql"], 7: ["state_v7.sql"], 8: ["state_v8.sql"], 9: ["state_v9.sql"], 10: ["state_v10.sql"], 11: ["state_v11.sql"], 12: ["state_v12.sql"], 13: ["state_v13.sql"], 14: ["state_v14.sql"], 15: ["state_v15.sql"], 16: ["state_v16.sql"], 17: ["state_v17.sql"], 18: ["state_v18.sql"], 19: ["state_v19.sql"], 20: ["state_v20.sql"], 21: ["state_v21.sql"], 22: ["state_v22.sql"], 23: ["state_v23.sql"], 24: ["state_v24.sql"], 25: ["state_v25.sql"], 26: ["state_v26.sql"], 27: ["state_v27.sql"], 28: ["state_v28.sql"]},
        "seed": ["seed_config.sql"],
    },
    "robocore-log.db": {
        "app_id": 0x5242434C,
        "migrations": {1: ["log_schema.sql"], 2: ["log_v2.sql"], 3: ["log_v3.sql"]},
        "seed": [],
    },
}


def connect(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(path, isolation_level=None)  # explicit transactions
    con.execute("PRAGMA foreign_keys = ON")
    return con


def init_db(path: Path, spec: dict, out=print) -> None:
    new = not path.exists()
    con = connect(path)
    try:
        app_id = con.execute("PRAGMA application_id").fetchone()[0]
        version = con.execute("PRAGMA user_version").fetchone()[0]
        if not new and app_id not in (0, spec["app_id"]):
            raise ValueError(f"{path.name}: not a RoboCore database (application_id {app_id:#x})")

        if con.execute("PRAGMA journal_mode = WAL").fetchone()[0].lower() != "wal":
            out(f"{path.name}: warning, WAL mode not set")

        target = max(spec["migrations"])
        for v in range(version + 1, target + 1):
            sql = "".join((SCHEMA_DIR / f).read_text(encoding="utf-8")
                          for f in spec["migrations"][v])
            con.execute("BEGIN")
            try:
                for stmt in split_sql(sql):
                    con.execute(stmt)
                con.execute(f"PRAGMA user_version = {v}")
                con.execute(f"PRAGMA application_id = {spec['app_id']}")
                con.execute("COMMIT")
            except Exception:
                con.execute("ROLLBACK")
                raise
            out(f"{path.name}: schema version {v} applied")
        if version >= target:
            out(f"{path.name}: schema version {version}, up to date")

        for f in spec["seed"]:
            before = con.total_changes
            con.execute("BEGIN")
            for stmt in split_sql((SCHEMA_DIR / f).read_text(encoding="utf-8")):
                con.execute(stmt)
            con.execute("COMMIT")
            out(f"{path.name}: {f}: {con.total_changes - before} new rows")

        con.execute("PRAGMA optimize")
    finally:
        con.close()
    for p in (path, Path(str(path) + "-wal"), Path(str(path) + "-shm")):
        if p.exists():
            os.chmod(p, 0o600)


def split_sql(sql: str):
    """Split a script into statements (handles triggers' inner semicolons)."""
    buf = ""
    for line in sql.splitlines(keepends=True):
        buf += line
        if sqlite3.complete_statement(buf):
            stmt = buf.strip()
            buf = ""
            if stmt and not all(l.strip().startswith("--") or not l.strip()
                                for l in stmt.splitlines()):
                yield stmt
    if buf.strip() and not all(l.strip().startswith("--") or not l.strip()
                               for l in buf.splitlines()):
        raise ValueError(f"incomplete SQL statement at end: {buf[:80]!r}")


def check(data: Path) -> int:
    bad = 0
    for name, spec in DATABASES.items():
        path = data / name
        if not path.exists():
            print(f"{name}: missing")
            bad += 1
            continue
        con = connect(path)
        v = con.execute("PRAGMA user_version").fetchone()[0]
        mode = con.execute("PRAGMA journal_mode").fetchone()[0]
        ok = con.execute("PRAGMA integrity_check").fetchone()[0]
        fk = con.execute("PRAGMA foreign_key_check").fetchall()
        size = path.stat().st_size
        print(f"{name}: version {v}, {mode}, integrity {ok}, "
              f"fk problems {len(fk)}, {size // 1024} KB, mode {oct(path.stat().st_mode & 0o777)}")
        rows = con.execute(
            "SELECT type, name FROM sqlite_master WHERE type IN ('table','view') "
            "AND name NOT LIKE 'sqlite_%' AND name NOT LIKE '%_fts_%' ORDER BY type, name").fetchall()
        n_idx = con.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='index' "
                            "AND name NOT LIKE 'sqlite_%'").fetchone()[0]
        for typ, t in rows:
            if typ == "table":
                n = con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                print(f"  table {t:<20} {n:>7} rows")
            else:
                print(f"  view  {t}")
        print(f"  {n_idx} indexes")
        if ok != "ok" or fk or v < max(spec["migrations"]):
            bad += 1
        con.close()
    return 1 if bad else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, default=Path(os.environ.get("ROBOCORE_DATA") or HERE / "data"))
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()

    if args.check:
        return check(args.data)

    old = os.umask(0o077)
    try:
        args.data.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(args.data, 0o700)
        for name, spec in DATABASES.items():
            init_db(args.data / name, spec)
    finally:
        os.umask(old)
    return check(args.data)


if __name__ == "__main__":
    sys.exit(main())
