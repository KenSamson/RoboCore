#!/usr/bin/env python3
"""Change one RoboCore setting (the config table), without SQL.

    ./set_config.py TOPIC FIELD VALUE        set it (shows old -> new)
    ./set_config.py TOPIC FIELD --unset      remove it (the default applies again)
    ./set_config.py TOPIC FIELD              just show it

Examples:
    ./set_config.py bot user_commands "ping, where, status, info, help"
    ./set_config.py bot public_commands "info, help"
    ./set_config.py channel:#test logged no
    ./set_config.py channel:#test logged --unset      (back to [channel:*])

The listener picks changes up within a minute; no restart. A new topic or
field is refused unless you add --new (protects against typos).
Every change is logged (./show_history.py -k config). See the whole list
with ./show_config.py.
"""
import argparse
import sys

from robodb import RoboDB


def main() -> int:
    ap = argparse.ArgumentParser(description="Change one RoboCore setting.")
    ap.add_argument("topic")
    ap.add_argument("field")
    ap.add_argument("value", nargs="?")
    ap.add_argument("--unset", action="store_true", help="remove it; the default applies")
    ap.add_argument("--new", action="store_true", help="allow a topic/field that doesn't exist yet")
    ap.add_argument("--by", default="owner", help="who is changing it (for the log)")
    args = ap.parse_args()

    db = RoboDB(log=lambda m: None if m.startswith("db: robo") else print(m))
    if not db.open():
        return 1
    old = db.get(args.topic, args.field)
    known_topic = db.state.execute("SELECT 1 FROM config WHERE topic = ? LIMIT 1",
                                   (args.topic,)).fetchone()
    if args.value is None and not args.unset:
        print(f"[{args.topic}] {args.field} = {old}" if old is not None
              else f"[{args.topic}] {args.field} is not set")
        return 0
    if args.unset:
        if old is None:
            print(f"[{args.topic}] {args.field} is not set; nothing to do")
            return 0
        db.unset(args.topic, args.field, args.by)
        print(f"[{args.topic}] {args.field}: {old!r} removed (default applies)")
        return 0
    if old is None and not args.new:
        if args.topic.startswith(("channel:", "room:", "user:")):
            print(f"[{args.topic}] {args.field} isn't set yet. Per-channel/room/user "
                  f"settings are new the first time: run it again with --new.")
        else:
            topic = "" if known_topic else f" (there is no topic [{args.topic}])"
            print(f"[{args.topic}] {args.field} doesn't exist{topic}. Check the "
                  f"spelling with ./show_config.py, or add --new to create it.")
        return 2
    if not db.set(args.topic, args.field, args.value, args.by):
        print("could not save (see the message above)")
        return 1
    print(f"[{args.topic}] {args.field}: {old!r} -> {args.value!r}")
    print("The listener uses it within a minute.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
