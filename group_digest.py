#!/usr/bin/env python3
"""Print this bot's group data as one short digest per audit area.

Run it on every bot of a federation group: the lines must be the same on
all of them (same count, same digest). A line that differs is an area the
bots disagree on; the nightly audit repairs it, or `sync audit PEER` now.

    .venv/bin/python group_digest.py          # digests + full-sync state
    .venv/bin/python group_digest.py --keys   # also every key, for a diff

Read-only. Honours ROBOCORE_DATA. Prints no message text, addresses only
as short hashes.
"""
import argparse
import hashlib
import time

import robodb
import federation
import fedsync
import fedaudit
import people
import groupsettings
import grouprooms
import groupweb
import groupheard
import news
from delivery import DeliveryEngine


def setup(db):
    """The group objects, wired the way the listener does it (read-only use).
    Returns (fed, faudit)."""
    quiet = lambda *a, **k: None
    fed = federation.Federation(db, log=quiet)
    fsync = fedsync.FedSync(fed, log=quiet)
    faudit = fedaudit.FedAudit(fed, fsync, log=quiet)
    ppl = people.People(db, fed, fsync, faudit, log=quiet)
    gset = groupsettings.GroupSettings(db, fed, fsync, faudit, log=quiet)
    ppl.settings = gset
    engine = DeliveryEngine(db, quiet, lambda *a, **k: None)
    grouprooms.GroupRooms(db, fed, fsync, gset, engine, log=quiet)
    groupweb.GroupWeb(db, fed, gset, log=quiet)
    groupheard.GroupHeard(db, fed, fsync, gset, log=quiet)
    news.GroupNews(db, fed, gset, log=quiet)
    return fed, faudit


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--keys", action="store_true", help="list every key's version hash too")
    args = ap.parse_args()
    db = robodb.RoboDB()
    db.open()
    fed, faudit = setup(db)
    print(f"bot {fed.tag()}  group {db.get('federation', 'group') or '-'}")
    for name, (digest, count) in sorted(faudit.digests().items()):
        print(f"{name:14} {count:5}  {digest}")
        if args.keys:
            for key, (ver, h) in sorted(faudit.entries(name).items()):
                short = hashlib.sha256(key.encode()).hexdigest()[:12]
                print(f"    {short}  {h}  v{ver[0]}")
    at = faudit.full_at()
    print("full sync:", time.strftime("%Y-%m-%d %H:%M", time.localtime(at)) if at else "never",
          "| audits", "on" if faudit.ready() else "paused (waiting for a full sync)")


if __name__ == "__main__":
    main()
