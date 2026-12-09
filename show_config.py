#!/usr/bin/env python3
"""Show RoboCore's settings (the config table), INI style, without SQL.

    .venv/bin/python show_config.py              everything, then the channels
    .venv/bin/python show_config.py delivery     topics containing "delivery"
    .venv/bin/python show_config.py channel      all channel topics + channel table
    .venv/bin/python show_config.py --no-notes   values only
    .venv/bin/python show_config.py --changed    only settings changed from the seed

Each line:  field = value    ; what it means   (changed <when> by <who>)
[channel:*] / [room:*] are the defaults; [channel:#name] lines override them.
Read-only; safe while the listener runs.
"""
import argparse
import sqlite3

from dbview import C, STATE_DB, connect, local, width

ORDER = ["bot", "radio", "logging", "messages", "delivery", "adverts",
         "playback", "reboot", "users", "user-fields", "channel:*", "room:*"]


def topic_key(t: str):
    tl = t.lower()
    if tl in ORDER:
        return (ORDER.index(tl), "")
    if tl.startswith("channel:"):
        return (ORDER.index("channel:*") + 0.5, tl)
    if tl.startswith("room:"):
        return (ORDER.index("room:*") + 0.5, tl)
    return (len(ORDER), tl)


def show_settings(rows, notes: bool) -> None:
    by_topic: dict[str, list] = {}
    for r in rows:
        by_topic.setdefault(r["topic"], []).append(r)
    w = width()
    for topic in sorted(by_topic, key=topic_key):
        items = sorted(by_topic[topic], key=lambda r: r["field"].lower())
        label = f"[{topic}]"
        if topic.endswith(":*"):
            label += C.dim("   defaults")
        print(C.bold(label))
        fw = max(len(r["field"]) for r in items)
        vw = min(max(len(r["value"]) for r in items), 24)
        for r in items:
            value = r["value"] if r["value"] != "" else '""'
            left = f"  {r['field']:<{fw}} = "
            line = C.cyan(left[:-2]) + "= " + C.green(f"{value:<{vw}}")
            extra = []
            if notes and r["note"]:
                extra.append(f"; {r['note']}")
            if r["updated_by"] and r["updated_by"] != "seed":
                extra.append(f"(changed {local(r['updated_at'], '%Y-%m-%d %H:%M')} "
                             f"by {r['updated_by']})")
            tail = "  ".join(extra)
            if tail:
                used = len(left) + max(len(value), vw) + 4
                if w and used + len(tail) > w:  # note on its own line
                    line += "\n" + " " * (len(left)) + C.dim(tail)
                else:
                    line += "    " + C.dim(tail)
            print(line)
        print()


def show_channels(con: sqlite3.Connection) -> None:
    try:
        rows = con.execute("SELECT * FROM v_channel_info ORDER BY slot IS NULL, slot, name").fetchall()
    except sqlite3.Error:
        return
    if not rows:
        return
    cols = set(rows[0].keys())
    print(C.bold("Channels on the radio") + C.dim("   (effective settings: own topic, else [channel:*])"))
    head = ["slot", "name", "kind", "logged", "keep", "playback", "join", "pw", "members", "active"]
    table = []
    for r in rows:
        table.append([
            "" if r["slot"] is None else str(r["slot"]), r["name"], r["kind"],
            str(r["logged"]), str(r["keep"]), str(r["playback"]),
            str(r["join_policy"]) if "join_policy" in cols else "",
            ("yes" if r["has_password"] else "no") if "has_password" in cols else "",
            str(r["members"]) if "members" in cols else "",
            "yes" if r["active"] else "no"])
    ws = [max(len(head[i]), *(len(t[i]) for t in table)) for i in range(len(head))]
    print("  " + C.dim("  ".join(h.ljust(ws[i]) for i, h in enumerate(head))))
    for t, r in zip(table, rows):
        cells = [c.ljust(ws[i]) for i, c in enumerate(t)]
        cells[3] = (C.green if t[3].lower() in ("yes", "y", "true", "on", "1") else C.yellow)(cells[3])
        print("  " + "  ".join(cells))
        print("  " + " " * (ws[0] + 2) + C.dim(f"description: {r['description']}"))
    print()


def main() -> int:
    ap = argparse.ArgumentParser(description="Show RoboCore settings (config table).")
    ap.add_argument("topics", nargs="*", help="only topics containing these words")
    ap.add_argument("--no-notes", action="store_true", help="hide the explanations")
    ap.add_argument("--changed", action="store_true", help="only settings changed from the seed")
    ap.add_argument("--no-color", action="store_true")
    args = ap.parse_args()
    if args.no_color:
        C.on = False

    con = connect(STATE_DB)
    rows = con.execute("SELECT topic, field, value, note, updated_at, updated_by FROM config").fetchall()
    if args.topics:
        words = [t.lower() for t in args.topics]
        rows = [r for r in rows if any(w in r["topic"].lower() for w in words)]
    if args.changed:
        rows = [r for r in rows if r["updated_by"] != "seed"]
    if not rows:
        print("No matching settings.")
    else:
        show_settings(rows, notes=not args.no_notes)
        print(C.dim(f"{len(rows)} settings. Change one with SQL for now, e.g. "
                    f"UPDATE config SET value='no', updated_by='owner', updated_at=unixepoch() "
                    f"WHERE topic='channel:#test' AND field='logged';"))
        print()
    if not args.topics or any("chan" in t.lower() for t in args.topics):
        show_channels(con)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
