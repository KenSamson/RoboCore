#!/usr/bin/env python3
"""Show message history from the log database, without SQL.

    .venv/bin/python show_history.py                  last 50 events
    .venv/bin/python show_history.py 200              last 200
    .venv/bin/python show_history.py --days 2         everything from the last 2 days
    .venv/bin/python show_history.py -c test          #test only (# optional)
    .venv/bin/python show_history.py -c public 20     last 20 in Public
    .venv/bin/python show_history.py -m               messages only (no acks/adverts/retries)
    .venv/bin/python show_history.py -p RadioManAlpha DMs and posts by/to that name
    .venv/bin/python show_history.py -k noack,retry   only those kinds
    .venv/bin/python show_history.py -s antenna       full-text search
    .venv/bin/python show_history.py -i               also show the info notes

Options combine (e.g. -c test --days 7 -s meeting). Oldest first, newest at
the bottom. Unlogged channels show who/when only. Pipe to `less -R` for long
output. Read-only; safe while the listener runs.
"""
import argparse
import time

from dbview import C, LOG_DB, STATE_DB, EventPrinter, channel_names, connect, resolve_channel

MESSAGE_KINDS = ["chan", "room", "dm", "cmd", "reply", "report", "reboot-notice", "playback"]


def main() -> int:
    ap = argparse.ArgumentParser(description="Show RoboCore message history.")
    ap.add_argument("count", nargs="?", type=int,
                    help="how many events (default 50; with --days: all)")
    ap.add_argument("-d", "--days", type=float, help="only the last D days")
    ap.add_argument("-c", "--channel", help="only this channel (e.g. test, #test, public)")
    ap.add_argument("-p", "--peer", help="only this person/node name (part of it is enough)")
    ap.add_argument("-k", "--kind", help="only these kinds, comma-separated "
                    "(chan, cmd, reply, report, ack, retry, noack, advert, ignored, dup, system)")
    ap.add_argument("-m", "--messages", action="store_true",
                    help="messages only: " + ", ".join(MESSAGE_KINDS))
    ap.add_argument("-s", "--search", help="full-text search in message text")
    ap.add_argument("-i", "--info", action="store_true", help="show info notes (route, ack, snr)")
    ap.add_argument("--no-color", action="store_true")
    args = ap.parse_args()
    if args.no_color:
        C.on = False

    log = connect(LOG_DB)
    where, params = [], []
    title = []
    if args.channel:
        name = resolve_channel(args.channel, channel_names(connect(STATE_DB)))
        where.append("e.channel = ? COLLATE NOCASE")
        params.append(name)
        title.append(name)
    if args.peer:
        # start of the name (uses the index); anywhere in it if that finds nobody
        like = f"{args.peer}%" if log.execute(
            "SELECT 1 FROM events WHERE peer_name LIKE ? LIMIT 1",
            (f"{args.peer}%",)).fetchone() else f"%{args.peer}%"
        where.append("e.peer_name LIKE ?")
        params.append(like)
        title.append(f"peer ~ {args.peer}")
    kinds = []
    if args.kind:
        kinds = [k.strip() for k in args.kind.split(",") if k.strip()]
    elif args.messages:
        kinds = MESSAGE_KINDS
    if kinds:
        where.append(f"e.kind IN ({','.join('?' * len(kinds))})")
        params += kinds
        title.append("kinds " + ",".join(kinds))
    if args.days:
        where.append("e.ts >= ?")
        params.append(int(time.time() - args.days * 86400))
        title.append(f"last {args.days:g} days")
    src = "events e"
    if args.search:
        src = "events_fts f JOIN events e ON e.id = f.rowid"
        where.append("events_fts MATCH ?")
        # each word must appear; quotes keep punctuation from breaking FTS syntax
        params.append(" ".join('"' + w.replace('"', '""') + '"' for w in args.search.split()))
        title.append(f"text has: {args.search}")

    limit = args.count if args.count is not None else (None if args.days else 50)
    sql = (f"SELECT e.* FROM {src}" + (f" WHERE {' AND '.join(where)}" if where else "")
           + " ORDER BY e.ts DESC, e.id DESC" + (f" LIMIT {int(limit)}" if limit else ""))
    rows = log.execute(sql, params).fetchall()[::-1]

    total = log.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    print(C.dim(f"{len(rows)} events" + (f" ({'; '.join(title)})" if title else "")
                + f", of {total} in the log"))
    printer = EventPrinter(show_info=args.info)
    for r in rows:
        printer.print(r)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
