#!/usr/bin/env python3
"""Show the delivery queue: DMs waiting to go out, in flight, parked.

    ./show_queue.py            what's waiting now, per person, plus parked people
    ./show_queue.py --done 20  also the last 20 finished deliveries (acked/failed/expired)

Read-only and safe while the listener runs. Over the mesh the owner can
send `queue` (summary) and `unpark NAME` (retry a parked person now).
"""
import argparse
import sys
import time

from dbview import C, STATE_DB, connect, local


def ago(ts) -> str:
    if not ts:
        return "-"
    s = int(time.time() - ts)
    if s < 0:
        return f"in {-s}s"
    return f"{s}s ago" if s < 120 else f"{s // 60}m ago" if s < 7200 else f"{s // 3600}h ago"


def main() -> int:
    ap = argparse.ArgumentParser(description="Show the delivery queue.")
    ap.add_argument("--done", type=int, default=0, metavar="N",
                    help="also show the last N finished deliveries")
    ap.add_argument("--no-color", action="store_true")
    args = ap.parse_args()
    if args.no_color:
        C.on = False
    con = connect(STATE_DB)
    if con.execute("PRAGMA user_version").fetchone()[0] < 3:
        print("The state DB is older than schema v3; restart the listener to upgrade it.")
        return 1
    rows = con.execute(
        "SELECT d.id, u.name, u.parked AS person_parked, COALESCE(m.log_kind, m.kind) AS kind,"
        " d.priority, d.state, d.attempts, d.route, d.created_at, d.next_try_at,"
        " d.last_error, m.text"
        " FROM deliveries d JOIN messages m ON m.id = d.message_id"
        " JOIN users u ON u.id = d.recipient_id"
        " WHERE d.state IN ('queued', 'inflight', 'parked')"
        " ORDER BY u.name COLLATE NOCASE, d.priority, d.id").fetchall()
    colour = {"inflight": C.cyan, "queued": C.green, "parked": C.yellow}
    if not rows:
        print(C.green("Queue empty: nothing waiting to be sent."))
    else:
        print(C.bold(f"{len(rows)} waiting") + C.dim("  (one in flight per person; "
                                                   "priority 0 = command replies first)"))
        who = None
        for r in rows:
            if r["name"] != who:
                who = r["name"]
                print("\n" + C.bold(who) + (C.yellow("  PARKED until heard again")
                                            if r["person_parked"] else ""))
            st = colour.get(r["state"], str)(f"{r['state']:8}")
            extra = ""
            if r["state"] == "inflight":
                extra = f" attempt {r['attempts']} {r['route'] or ''}, next step {ago(r['next_try_at'])}"
            elif r["last_error"]:
                extra = f" ({r['last_error']})"
            print(f"  {st} {r['kind']:13} p{r['priority']} queued {ago(r['created_at']):8}"
                  f"{C.dim(extra)}  {r['text'][:50]!r}")
    if args.done:
        done = con.execute(
            "SELECT u.name, COALESCE(m.log_kind, m.kind) AS kind, d.state, d.attempts,"
            " d.route, d.rtt_ms, d.created_at, d.delivered_at, d.last_error, m.text"
            " FROM deliveries d JOIN messages m ON m.id = d.message_id"
            " JOIN users u ON u.id = d.recipient_id"
            " WHERE d.state IN ('acked', 'failed', 'expired', 'cancelled')"
            " ORDER BY d.id DESC LIMIT ?", (args.done,)).fetchall()
        print("\n" + C.bold(f"Last {len(done)} finished") +
              C.dim(" (kept [delivery] keep_done_h; the log DB has everything)"))
        for r in reversed(done):
            ok = r["state"] == "acked"
            how = (f"{r['rtt_ms']}ms, {r['attempts']} send(s), {r['route']}" if ok
                   else r["last_error"] or "")
            print(f"  {local(r['created_at'], '%m-%d %H:%M')} "
                  f"{(C.green if ok else C.red)(f'{r['state']:8}')} {r['name'][:14]:14} "
                  f"{r['kind']:13} {C.dim(how)}  {r['text'][:40]!r}")
    parked = con.execute("SELECT name FROM users WHERE parked = 1 ORDER BY name").fetchall()
    if parked:
        print("\n" + C.yellow("Parked: " + ", ".join(p[0] for p in parked)) +
              C.dim("  (resume over the mesh: unpark NAME)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
