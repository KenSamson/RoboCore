#!/usr/bin/env python3
"""Send a note to someone on Sideband (LXMF), by name, through the running bot.

    .venv/bin/python tell_lxmf.py RadioManAlpha_p "text"
    .venv/bin/python tell_lxmf.py --list              # LXMF people this bot knows

The note goes in the bot's LXMF outbox (lxmf_queue), which
robocore-lxmf sends like any reply: direct if it has a path, else through
the propagation node, where the phone picks it up on its next sync (so it
reaches a phone on mobile data too). Nothing needs stopping (unlike
lxmf_send.py, which runs its own router). The person must be known to this
bot as an LXMF user (they've messaged it, or arrived through the group).

Honours ROBOCORE_DATA (tests). The text is logged in the event log like
any LXMF reply; one-time codes are masked.
"""
from __future__ import annotations

import argparse
import sys

import lxmfq
from robodb import RoboDB, mask_codes


def find(db, name: str) -> tuple[str, str] | str:
    """(name, LXMF address) of the LXMF person called name, or why not."""
    rows = db.state.execute("SELECT name, lxmf_hash FROM users WHERE kind = 'lxmf' AND lxmf_hash IS NOT NULL"
                            " AND name = ? COLLATE NOCASE", (name,)).fetchall()
    if len(rows) != 1:
        return f"{'no' if not rows else 'more than one'} LXMF person called {name!r} (try --list)"
    return rows[0]


def send(db, name: str, peer: str, text: str, tool: str = "tell_lxmf") -> int | None:
    """Queue it for robocore-lxmf and log it; the queue row id, or None."""
    rid = lxmfq.put_out(db.state, peer, text)
    if rid is not None:
        db.event("dm", "out", peer_name=name, text=mask_codes(text), info={"via": "lxmf", "tool": tool})
    return rid


def main() -> int:
    ap = argparse.ArgumentParser(description="Send a note to an LXMF (Sideband) person by name.")
    ap.add_argument("name", nargs="?", help="their name, as the bot knows it (e.g. RadioManAlpha_p)")
    ap.add_argument("text", nargs="?", help="the note")
    ap.add_argument("--list", action="store_true", help="list the LXMF people this bot knows")
    args = ap.parse_args()
    db = RoboDB(log=lambda *a: None)
    if not db.open() or db.state is None:
        print("no database")
        return 1
    if args.list:
        for name, role in db.state.execute("SELECT name, role FROM users WHERE kind = 'lxmf' ORDER BY name"):
            print(f"{name}  ({role})")
        return 0
    if not args.name or not args.text:
        ap.error("give a name and the text (or --list)")
    found = find(db, args.name)
    if isinstance(found, str):
        print(found)
        return 1
    name, peer = found
    rid = send(db, name, peer, args.text)
    if rid is None:
        print("couldn't queue it")
        return 1
    print(f"queued for {name} (lxmf_queue #{rid}); robocore-lxmf sends it")
    return 0


if __name__ == "__main__":
    sys.exit(main())
