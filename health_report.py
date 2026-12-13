#!/usr/bin/env python3
"""The morning health report (spec 28): check this bot, or send the group's report.

    .venv/bin/python health_report.py --collect     # check this bot; store [health] <tag> (cron 07:05, every bot)
    .venv/bin/python health_report.py --send        # the group's report to Sideband (cron 07:20, RoboCore-Zero)
    .venv/bin/python health_report.py               # print the report from the checks this bot has
    .venv/bin/python health_report.py --collect --show   # check now and print this bot's facts (JSON)
    .venv/bin/python health_report.py --send --to NAME   # to another LXMF person (by name)

--send goes to [report] to (LXMF person names, comma-separated; a group
setting), else to [lxmf] owner_address. The checks reach every bot as group
settings (they can take up to 10 minutes), so the sender waits 15 minutes
after the collect. A bot whose check is older than 6 hours shows as "no
check today". Honours ROBOCORE_DATA. Prints and stores no message text,
addresses or positions.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import health
import lxmfq
import tell_lxmf
from robodb import RoboDB

ROOT = Path(__file__).resolve().parent


def expected(db) -> tuple[str, list[str]]:
    """This bot's tag and every bot of its group (peers in the same group)."""
    import federation
    fed = federation.Federation(db, log=lambda *a, **k: None)
    tags = [fed.tag()]
    try:
        tags += [p["tag"] for p in fed.peers() if fed.same_group(p)]
    except Exception:
        pass
    return fed.tag(), tags


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--collect", action="store_true", help="check this bot and store the result")
    ap.add_argument("--show", action="store_true", help="with --collect: print this bot's facts")
    ap.add_argument("--send", action="store_true", help="send the group's report on Sideband")
    ap.add_argument("--to", help="an LXMF person's name instead of [report] to")
    args = ap.parse_args()
    db = RoboDB(log=lambda *a, **k: None)
    if not db.open() or db.state is None:
        print("no database")
        return 1
    tag, tags = expected(db)
    if args.collect:
        h = health.collect(db, ROOT)
        db.set(health.TOPIC, tag, json.dumps(h, separators=(",", ":")), "health_report")
        if args.show:
            print(json.dumps(h, indent=1))
        else:
            print(f"health check stored for {tag}: {len(health.problems(tag, h, h['at']))} problem(s)")
        if not args.send:
            return 0
    text = health.report(health.checks_from(db), expect=tags)
    if not args.send:
        print(text)
        return 0
    names = [args.to] if args.to else db.get_list("report", "to", [])
    sent = 0
    for name in names:
        found = tell_lxmf.find(db, name)
        if isinstance(found, str):
            print(found)
            continue
        sent += tell_lxmf.send(db, found[0], found[1], text, tool="health_report") is not None
    if not names:
        owner = lxmfq.addr(db.get("lxmf", "owner_address") or "")
        if lxmfq.is_addr(owner):
            sent += tell_lxmf.send(db, "owner", owner, text, tool="health_report") is not None
        else:
            print("no [report] to and no [lxmf] owner_address: nobody to send it to")
    print(f"report queued for {sent} recipient(s); robocore-lxmf sends it")
    return 0 if sent else 1


if __name__ == "__main__":
    sys.exit(main())
