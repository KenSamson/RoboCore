"""Channel playback: `last` and `days` (spec section 13).

    last <channel> [N | all]      the last N messages (default 10)
    days <channel> D [all]        messages from the last D days
    stop                          cancel the rest of my playback

- At most `[playback] max_messages` (100) unless asked explicitly: an N above
  100, or `all`, goes up to the channel's `keep` (500).
- Always a full replay, seen or not, oldest first, the requester's own posts
  included.
- Logged channels replay from the log DB; unlogged ones from the RAM ring
  (only what arrived since the last restart).
- Each line: `12/9 2:25p Alice: hello`. Short lines are packed into one DM
  (up to the 150-byte limit) to save airtime; a long one is cut with `...`.
- Rights: the channel's `playback` setting. auto = anyone allowed to use the
  command for Public/hashtag channels, members only for private ones
  (owners always). anyone / members / no.
- Rate limit: `[playback] per_user_per_hour` (4) requests; owners exempt.

The listener's commands call `request()`, which returns the reply text and
the DMs to queue; the delivery engine sends them (low priority, round-robin,
ACKed).
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from delivery import fit, short_time
from robodb import YES, channel_kind

SEC_PER_DM = 3  # rough time per DM through the queue (send + ACK + tick)


@dataclass
class Plan:
    reply: str                         # the command's answer (goes first)
    messages: list[str] = field(default_factory=list)   # DMs to queue, in order
    channel: str = ""
    mode: str = ""
    n: int = 0
    matched: int = 0
    shown: int = 0


def parse(words: list[str], mode: str) -> tuple[str | None, str | None, bool, str | None]:
    """['#test', '20'] -> (channel arg, number, all, error)."""
    if not words:
        ex = "last #test 10" if mode == "last" else "days #test 2"
        return None, None, False, f"Which channel? e.g. {ex}"
    chan, rest = words[0], [w.lower() for w in words[1:]]
    explicit_all = "all" in rest
    nums = [w for w in rest if w != "all"]
    if len(nums) > 1 or (nums and not nums[0].isdigit()):
        ex = "last #test 20 / last #test all" if mode == "last" else "days #test 2 / days #test 7 all"
        return None, None, False, f"Didn't understand '{' '.join(words[1:])[:30]}'. e.g. {ex}"
    return chan, (nums[0] if nums else None), explicit_all, None


def may_play(db, channel: str, role: str, user_id: int | None) -> str | None:
    """None if allowed, else the reason."""
    if role == "owner":
        return None
    if user_id is not None and db.state is not None:
        from members import active_ban, ban_text, channel_row
        row = channel_row(db, channel)
        ban = active_ban(db, user_id, row[0] if row else None)
        if ban:
            return ban_text(ban, channel)
    rule = str(db.chan(channel, "playback", "auto")).strip().lower()
    if rule == "no":
        return f"Playback is off for {channel}."
    if rule in ("anyone", "yes"):
        return None
    if rule == "auto" and channel_kind(channel) != "private":
        return None
    # members only
    if user_id is not None and db.state is not None:
        row = db.state.execute(
            "SELECT 1 FROM channel_members m JOIN channels c ON c.id = m.channel_id"
            " WHERE m.user_id = ? AND c.name = ? COLLATE NOCASE AND c.radio_id = ?",
            (user_id, channel, db.radio_id)).fetchone()
        if row:
            return None
    return f"{channel} is private: playback is for its members. Ask the owner."


def rate_limited(db, user_id: int | None, role: str) -> str | None:
    if role == "owner" or user_id is None or db.state is None:
        return None
    limit = db.get_int("playback", "per_user_per_hour", 4)
    n = db.state.execute(
        "SELECT count(*) FROM playback_requests WHERE user_id = ? AND created_at > ?",
        (user_id, int(time.time()) - 3600)).fetchone()[0]
    if n >= limit:
        return f"That's {n} playbacks this hour (limit {limit}). Try again later."
    return None


def fetch(db, channel: str, since: int | None, limit: int) -> tuple[list[tuple], int]:
    """Newest `limit` messages (ts, sender, text), returned oldest first,
    plus how many there are in the range in total."""
    if db.chan_logged(channel):
        if db.logdb is None:
            return [], 0
        where = "channel = ? COLLATE NOCASE AND kind = 'chan' AND text IS NOT NULL"
        args: list = [channel]
        if since is not None:
            where += " AND ts >= ?"
            args.append(since)
        total = db.logdb.execute(f"SELECT count(*) FROM events WHERE {where}", args).fetchone()[0]
        rows = db.logdb.execute(
            f"SELECT ts, peer_name, text FROM events WHERE {where}"
            " ORDER BY ts DESC, id DESC LIMIT ?", (*args, limit)).fetchall()
        return rows[::-1], total
    ring = [r for r in db.rings.get(channel, ()) if since is None or r[0] >= since]
    return ring[-limit:] if limit else [], len(ring)


def lines_to_dms(lines: list[str], max_bytes: int) -> list[str]:
    """Pack lines (newline-separated) into as few DMs as fit."""
    out, cur = [], ""
    for line in lines:
        line = fit(line, max_bytes)
        if cur and len((cur + "\n" + line).encode("utf-8")) <= max_bytes:
            cur += "\n" + line
        else:
            if cur:
                out.append(cur)
            cur = line
    if cur:
        out.append(cur)
    return out


def request(db, *, mode: str, words: list[str], find_channel, role: str,
            user_id: int | None, max_bytes: int = 150, now: float | None = None) -> Plan:
    """Work out a `last`/`days` request: the reply and the DMs to queue."""
    now = now or time.time()
    chan_arg, num, explicit_all, err = parse(words, mode)
    if err:
        return Plan(err)
    found = find_channel(chan_arg)
    if not found:
        return Plan(f"No channel '{chan_arg[:20]}'. Try: info")
    channel = found[1]
    why = may_play(db, channel, role, user_id) or rate_limited(db, user_id, role)
    if why:
        return Plan(why)

    default_n = db.get_int("playback", "default_n", 10)
    cap = db.get_int("playback", "max_messages", 100)
    keep = db.chan_int(channel, "keep", 500)
    note = ""
    if mode == "last":
        if explicit_all:
            n = keep
        elif num is not None:
            n = max(1, int(num))
            if n > keep:
                note = f" ({n} asked; {keep} is the most held)"
                n = keep
        else:
            n = default_n
        since = None
        rows, total = fetch(db, channel, None, n)
        what = f"last {len(rows)} of {total}"
    else:
        max_days = db.get_int("playback", "max_days", 14)
        days = int(num) if num is not None else 1
        if days < 1:
            return Plan("days must be 1 or more, e.g. days #test 2")
        if days > max_days:
            note = f" ({days} asked; {max_days} is the most)"
            days = max_days
        n = keep if explicit_all else cap
        since = int(now - days * 86400)
        rows, total = fetch(db, channel, since, n)
        what = f"{len(rows)} from the last {days} day{'s' if days != 1 else ''}"
        if total > len(rows):
            more = f"days {channel} {days} all" if not explicit_all else ""
            what += f" (newest {len(rows)} of {total}" + (f"; all: {more}" if more else "") + ")"
        n = days

    unlogged = not db.chan_logged(channel)
    if not rows:
        where = " held since the last restart (not logged)" if unlogged else ""
        return Plan(f"{channel}: nothing{where} in that range.", channel=channel, mode=mode, n=n)

    lines = [f"{short_time(ts)} {who or '?'}: {text}" for ts, who, text in rows]
    dms = lines_to_dms(lines, max_bytes)
    end = f"end of {channel} ({len(rows)})"
    if len((dms[-1] + "\n" + end).encode("utf-8")) <= max_bytes:
        dms[-1] += "\n" + end
    else:
        dms.append(end)
    eta = len(dms) * SEC_PER_DM
    eta_txt = f"~{eta // 60 + 1} min" if eta >= 60 else f"~{eta}s"
    reply = (f"{channel}: {what}{note}, oldest first, {len(dms)} msg{'s' if len(dms) != 1 else ''} "
             f"{eta_txt}" + (" (RAM only, since restart)" if unlogged else "") +
             (". stop to cancel" if len(dms) > 3 else ""))
    return Plan(fit(reply, max_bytes), dms, channel, mode, n, total, len(rows))


def record(db, user_id: int | None, plan: Plan) -> int | None:
    """playback_requests row (for rate limits and stop); returns its id."""
    if db.state is None or user_id is None or not plan.messages:
        return None
    try:
        row = db.state.execute(
            "SELECT id FROM channels WHERE name = ? COLLATE NOCASE AND radio_id = ?",
            (plan.channel, db.radio_id)).fetchone()
        if not row:
            return None
        cur = db.state.execute(
            "INSERT INTO playback_requests (user_id, target_kind, channel_id, mode, n,"
            " matched, queued, state) VALUES (?, 'channel', ?, ?, ?, ?, ?, 'sending')",
            (user_id, row[0], plan.mode, max(1, plan.n), plan.matched, plan.shown))
        return cur.lastrowid
    except Exception as exc:
        db._fail("playback request", exc)
        return None
