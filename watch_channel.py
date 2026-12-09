#!/usr/bin/env python3
"""Watch a channel live from the log database (like `tail -f`).

    .venv/bin/python watch_channel.py test            #test (# optional)
    .venv/bin/python watch_channel.py public -n 30    start with the last 30
    .venv/bin/python watch_channel.py                 every channel
    .venv/bin/python watch_channel.py --everything    every event (DMs, acks, adverts...)
    .venv/bin/python watch_channel.py test --every 5  check every 5 s (default 10)

Shows the last few messages for context, then checks for new ones every 10
seconds and prints them as the conversation goes on. Ctrl-C to stop.
The bot's own posts in the channel show too. For a channel with
logged = no only who/when is stored, so the text can't be shown here.
Read-only; safe while the listener runs.
"""
import argparse
import sqlite3
import sys
import time

from dbview import C, LOG_DB, STATE_DB, EventPrinter, channel_names, connect, resolve_channel


def main() -> int:
    ap = argparse.ArgumentParser(description="Watch a channel live.")
    ap.add_argument("channel", nargs="?", help="channel name (default: all channels)")
    ap.add_argument("-n", "--context", type=int, default=10,
                    help="messages to show first (default 10)")
    ap.add_argument("--every", type=float, default=10, help="seconds between checks (default 10)")
    ap.add_argument("--everything", action="store_true", help="all events, not just channels")
    ap.add_argument("-i", "--info", action="store_true", help="show info notes")
    ap.add_argument("--no-color", action="store_true")
    args = ap.parse_args()
    sys.stdout.reconfigure(line_buffering=True)  # show lines at once, even piped
    if args.no_color:
        C.on = False

    log = connect(LOG_DB)
    known = channel_names(connect(STATE_DB))
    where, params = [], []
    if args.everything:
        what = "everything"
    else:
        where.append("kind = 'chan'")
        what = "all channels"
    if args.channel:
        name = resolve_channel(args.channel, known)
        where.append("channel = ? COLLATE NOCASE")
        params.append(name)
        what = name
        row = known.get(name.lower())
        if row is None:
            print(C.yellow(f"{name} isn't one of the radio's channels "
                           f"({', '.join(r['name'] for r in known.values()) or 'none known'}); "
                           "watching anyway."))
        elif str(row["logged"]).lower() not in ("yes", "y", "true", "on", "1"):
            print(C.yellow(f"{name} is not logged: only who/when is stored, no text."))
    cond = " AND ".join(where) if where else "1"

    printer = EventPrinter(show_info=args.info)
    rows = log.execute(f"SELECT * FROM events WHERE {cond} ORDER BY ts DESC, id DESC LIMIT ?",
                       (*params, max(args.context, 0))).fetchall()[::-1]
    for r in rows:
        printer.print(r)
    last = log.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0]
    print(C.dim(f"--- watching {what}: new messages every {args.every:g}s, Ctrl-C to stop ---"))

    try:
        while True:
            time.sleep(args.every)
            try:
                new = log.execute(f"SELECT * FROM events WHERE id > ? AND {cond} ORDER BY id",
                                  (last, *params)).fetchall()
                top = log.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0]
            except sqlite3.OperationalError as exc:  # busy for a moment; try next round
                print(C.dim(f"(database busy: {exc}; retrying)"))
                continue
            for r in new:
                printer.print(r)
            last = max(last, top)
    except KeyboardInterrupt:
        print(C.dim("\nstopped"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
