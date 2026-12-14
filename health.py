"""Morning health check and report (owner, 2026-12-13; spec 28).

Every bot checks itself once a day (cron, health_report.py --collect,
07:05, after the nightly backups and the morning system updates) and
stores the result as the group setting [health] <its tag>, a short JSON
text. Group settings travel to every bot of the federation group (spec
23.1b), so any bot can then write the whole group's report;
RoboCore-Zero sends it (health_report.py --send, 07:20) to the owner on
Sideband ([report] to, else [lxmf] owner_address).

collect()  this bot's facts (read-only; nothing here needs sudo)
report()   the text: a headline (all OK / the problems), then a few lines
           per bot, then the group; plain ASCII (Sideband: no emoji,
           proportional font)

Nothing here holds message text, addresses or positions.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

TOPIC = "health"                 # [health] <tag> = JSON (a group setting)
SERVICES = ("robocore-listener", "robocore-lxmf", "robocore-web", "rnsd", "cloudflared")
NOTABLE = ("openssl", "libssl", "libc6", "linux-image", "raspi-firmware", "raspberrypi-kernel",
           "openssh", "sudo", "wpasupplicant", "systemd", "python3.13", "cloudflared", "rclone")
STALE_S = 6 * 3600               # a bot's check older than this: "no check from X today"
# warning levels
DISK_PCT, MEM_MB, TEMP_C, SWAP_PCT = 85, 40, 75, 80


def _run(*cmd: str, timeout: int = 60) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except Exception:
        return ""


def _meminfo() -> dict:
    out = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            k, _, v = line.partition(":")
            out[k] = int(v.split()[0]) // 1024   # MB
    except Exception:
        pass
    return out


def _temp() -> float | None:
    try:
        return round(int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000, 1)
    except Exception:
        return None


def _uptime() -> int | None:
    try:
        return int(float(Path("/proc/uptime").read_text().split()[0]))
    except Exception:
        return None


def updates(text: str) -> dict:
    """`apt list --upgradable` -> count, how many from a security archive, notable names."""
    names, sec = [], 0
    for line in text.splitlines():
        if "/" not in line or line.startswith("Listing"):
            continue
        names.append(line.split("/")[0])
        sec += "-security" in line.split()[0]
    notable = sorted({n for n in names for k in NOTABLE if n.startswith(k)})
    return {"n": len(names), "sec": sec, "notable": notable[:6]}


def backups(lines: list[str], day: str) -> dict:
    """The backup log's story for one night (day = 'YYYY-MM-DD'): this bot's
    backup (integrity of each DB, size), its copies, prunes, cloud uploads."""
    out = {"made": False, "ok": False, "size": "", "copies": [], "cloud": [], "problems": []}
    dbs = []
    for i, line in enumerate(lines):
        m = re.match(r"backup: \S*/(\d{4}-\d\d-\d\d)_\d{6}$", line.strip())
        if m and m.group(1) == day:
            out["made"] = True
            dbs = [l for l in lines[max(0, i - 4):i] if re.match(r"robocore(-log)?\.db: ", l)]
        if not line.startswith(day):
            continue
        m = re.match(r"\S+ \S+ copy to (\S+?)(?:\.local)?: (ok|FAILED)", line)
        if m:
            out["copies"].append(f"{m.group(1)} {'ok' if m.group(2) == 'ok' else 'FAILED'}")
        m = re.match(r"\S+ \S+ cloud (\S+?): (ok|CLOUD BACKUP FAILED|nothing)", line)
        if m:
            out["cloud"].append(f"{m.group(1).replace('RoboCore-', '')} {'ok' if m.group(2) == 'ok' else 'FAILED'}")
        if "FAILED" in line or "prune: no " in line:
            out["problems"].append(re.sub(r"^\S+ \S+ ", "", line)[:80])
    if out["made"]:
        out["ok"] = len(dbs) >= 2 and all("integrity ok" in l for l in dbs)
        m = re.match(r"robocore\.db: ([\d.]+ \w+)", dbs[-2] if len(dbs) >= 2 else "")
        out["size"] = m.group(1) if m else ""
        if not out["ok"]:
            out["problems"].append("integrity check not ok")
    return out


def log_counts(paths: list[Path], since: float) -> dict:
    """Errors and failed deliveries in the runtime logs since a time."""
    errors = failed = 0
    stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(since))
    for p in paths:
        try:
            for line in p.read_text(errors="replace").splitlines():
                if line[:19] < stamp or not line[:4].isdigit():
                    continue
                low = line.lower()
                if "traceback" in low or re.search(r"\berror\b", low):
                    errors += 1
                if "not delivered" in low:
                    failed += 1
        except Exception:
            pass
    return {"errors": errors, "not_delivered": failed}


def audits(lines: list[str], day: str) -> list[str]:
    out = {}
    for line in lines:
        m = re.match(rf"{day} \S+\s+audit: audit with (\S+): (.+)$", line)
        if m:
            out[m.group(1)] = "ok" if m.group(2).strip().startswith("ok") else m.group(2).strip()[:40]
    return [f"{k} {v}" for k, v in sorted(out.items())]


def db_facts(db, since: float) -> dict:
    q = lambda sql, *a: db.state.execute(sql, a).fetchone()[0]
    old = int(time.time()) - 3600
    out = {
        "stuck": q("SELECT count(*) FROM deliveries d JOIN users u ON u.id = d.recipient_id WHERE d.state IN"
                   " ('queued','inflight') AND d.created_at < ? AND u.parked = 0", old),
        "parked": q("SELECT count(*) FROM users WHERE parked = 1"),
        "held": q("SELECT count(*) FROM deliveries WHERE state IN ('held','parked')"),
        "failed": q("SELECT count(*) FROM deliveries WHERE state IN ('failed','expired') AND created_at >= ?", int(since)),
        "lxmf_stuck": q("SELECT count(*) FROM lxmf_queue WHERE dir = 'out' AND state IN ('new','sending')"
                        " AND created < ?", int(time.time()) - 900),
        "statreps": q("SELECT count(*) FROM statreps WHERE created_at >= ?", int(since)),
    }
    try:
        out["msgs"] = db.logdb.execute("SELECT count(*) FROM events WHERE direction = 'in' AND ts >= ?",
                                       (int(since),)).fetchone()[0]
    except Exception:
        out["msgs"] = None
    return out


def digest(db) -> dict:
    """The group's data as one short hash (all bots should show the same)
    and when the last full sync was."""
    import hashlib
    import group_digest
    fed, faudit = group_digest.setup(db)
    d = faudit.digests()
    # every audit area's keys and versions, but not the morning checks themselves
    # ([health] rows: each bot writes its own at a slightly different time)
    parts = []
    for area in sorted(d):
        parts += [[area, k, str(v)] for k, v in sorted(faudit.entries(area).items())
                  if not k.startswith(f"config:{TOPIC}.")]
    h = hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:10]
    return {"hash": h, "counts": {k: c for k, (_, c) in d.items() if k in ("statreps", "rooms", "people")},
            "full_sync": int(faudit.full_at() or 0)}


def menu_reboot(lines: list[str], boot_at: float, before_s: int = 600, after_s: int = 60) -> bool:
    """Was this boot asked for from the owner's menu (robomenu.py)? Its log,
    logs/robomenu.log, has "time<TAB>reboot<TAB>ok<TAB>..." written just
    before the Pi goes down; a line from up to 10 minutes before the boot
    counts."""
    for line in reversed(lines):
        f = line.split("\t")
        if len(f) >= 3 and f[1] == "reboot" and f[2] == "ok":
            try:
                t = time.mktime(time.strptime(f[0], "%Y-%m-%d %H:%M:%S"))
            except ValueError:
                continue
            if boot_at - before_s <= t <= boot_at + after_s:
                return True
    return False


def collect(db, root: Path, now: float | None = None) -> dict:
    """This bot's facts for the morning report."""
    now = now or time.time()
    since = now - 24 * 3600
    day = time.strftime("%Y-%m-%d", time.localtime(now))
    logs = root / "logs"
    read = lambda n: (logs / n).read_text(errors="replace").splitlines() if (logs / n).exists() else []
    mem = _meminfo()
    du = shutil.disk_usage(str(root))
    svc = {}
    for s in SERVICES:
        st = _run("systemctl", "is-active", s, timeout=10).strip() or "?"
        if st in ("inactive", "unknown") and s == "cloudflared" and \
                _run("systemctl", "is-enabled", s, timeout=10).strip() not in ("enabled",):
            continue   # no tunnel on this bot
        svc[s.replace("robocore-", "")] = st
    started = _run("systemctl", "show", "robocore-listener", "-p", "ActiveEnterTimestampMonotonic", "--value").strip()
    up = _uptime()
    try:
        listener_up = int(up - int(started) / 1e6) if up is not None and started else None
    except ValueError:
        listener_up = None
    port = db.get("radio", "port", "/dev/ttyACM0") or "/dev/ttyACM0"
    thr = _run("vcgencmd", "get_throttled", timeout=10).strip().partition("=")[2]
    h = {
        "v": 1, "at": int(now),
        "host": os.uname().nodename if hasattr(os, "uname") else os.environ.get("COMPUTERNAME", "?"),
        "up": up, "listener_up": listener_up,
        "svc": svc,
        "disk": round(100 * du.used / du.total), "disk_free_gb": round(du.free / 2**30, 1),
        "mem_mb": mem.get("MemAvailable"), "swap_mb": (mem.get("SwapTotal", 0) - mem.get("SwapFree", 0)) if mem else None,
        "swap_pct": round(100 * (mem["SwapTotal"] - mem["SwapFree"]) / mem["SwapTotal"]) if mem.get("SwapTotal") else 0,
        "temp": _temp(), "throttled": thr or None,
        "clock": _run("timedatectl", "show", "-p", "NTPSynchronized", "--value", timeout=10).strip() or None,
        "reboot_needed": Path("/var/run/reboot-required").exists(),
        "updates": updates(_run("apt", "list", "--upgradable", timeout=120)),
        "radio": os.path.exists(port),
        "backup": backups(read("backup.log"), day),
        "audits": audits(read("listener.log"), day),
        "logs": log_counts([logs / "listener.log", logs / "lxmf.log", logs / "web.log"], since),
    }
    try:
        h["db"] = db_facts(db, since)
    except Exception as exc:
        h["db"] = {"error": exc.__class__.__name__}
    try:
        h["digest"] = digest(db)
    except Exception as exc:
        h["digest"] = {"error": exc.__class__.__name__}
    if up is not None and up < 24 * 3600 and menu_reboot(read("robomenu.log"), now - up):
        h["reboot_by"] = "menu"
    return h


# ---------- the report ----------

def _dur(s: int | None) -> str:
    if s is None:
        return "?"
    d, h, m = s // 86400, s % 86400 // 3600, s % 3600 // 60
    return f"{d}d{h}h" if d else (f"{h}h{m:02d}m" if h else f"{m}m")


def problems(tag: str, h: dict, now: float) -> list[str]:
    """What's wrong on one bot, as short phrases for the headline."""
    p = []
    if now - h.get("at", 0) > STALE_S:
        return [f"{tag}: no check today (last {time.strftime('%m-%d %H:%M', time.localtime(h.get('at', 0)))})"]
    down = [s for s, st in h.get("svc", {}).items() if st != "active"]
    if down:
        p.append(f"{tag}: {', '.join(down)} not running")
    b = h.get("backup", {})
    if not b.get("made"):
        p.append(f"{tag}: no backup last night")
    elif not b.get("ok"):
        p.append(f"{tag}: backup integrity")
    if any("FAILED" in c for c in b.get("copies", []) + b.get("cloud", [])) or \
            any("FAILED" in x for x in b.get("problems", [])):
        p.append(f"{tag}: backup copy/upload failed")
    if (h.get("disk") or 0) >= DISK_PCT:
        p.append(f"{tag}: disk {h['disk']}%")
    if h.get("mem_mb") is not None and h["mem_mb"] < MEM_MB:
        p.append(f"{tag}: RAM low ({h['mem_mb']}M free)")
    if (h.get("swap_pct") or 0) >= SWAP_PCT:
        p.append(f"{tag}: swap {h['swap_pct']}% used")
    if (h.get("temp") or 0) >= TEMP_C:
        p.append(f"{tag}: hot {h['temp']}C")
    if h.get("throttled") not in (None, "0x0"):
        p.append(f"{tag}: power/heat throttled ({h['throttled']})")
    if h.get("clock") == "no":
        p.append(f"{tag}: clock not synced")
    if h.get("up") is not None and h["up"] < 24 * 3600 and h.get("reboot_by") != "menu":
        p.append(f"{tag}: rebooted {_dur(h['up'])} ago")
    u = h.get("updates", {})
    if u.get("sec") or u.get("notable"):
        p.append(f"{tag}: {u['n']} updates waiting" + (f" ({', '.join(u['notable'][:3])})" if u.get("notable") else ""))
    if h.get("reboot_needed"):
        p.append(f"{tag}: reboot needed (updates)")
    a = [x for x in h.get("audits", []) if not x.endswith(" ok")]
    if a:
        p.append(f"{tag}: audit {', '.join(a)}")
    d = h.get("db", {})
    if d.get("stuck"):
        p.append(f"{tag}: {d['stuck']} messages stuck over an hour")
    if d.get("lxmf_stuck"):
        p.append(f"{tag}: {d['lxmf_stuck']} LXMF sends stuck")
    if h.get("logs", {}).get("errors"):
        p.append(f"{tag}: {h['logs']['errors']} errors in the logs")
    return p


def notes(tag: str, h: dict) -> list[str]:
    """Worth knowing, not a problem: a reboot the owner asked for from the menu."""
    if h and h.get("up") is not None and h["up"] < 24 * 3600 and h.get("reboot_by") == "menu":
        return [f"{tag}: rebooted {_dur(h['up'])} ago, from the menu"]
    return []


def bot_lines(tag: str, h: dict) -> list[str]:
    if not h:
        return [f"{tag}: no check yet"]
    svc = h.get("svc", {})
    down = [s for s, st in svc.items() if st != "active"]
    u, b, d, lg = h.get("updates", {}), h.get("backup", {}), h.get("db", {}), h.get("logs", {})
    l1 = (f"{tag}: up {_dur(h.get('up'))}" + (f", listener {_dur(h.get('listener_up'))}" if h.get("listener_up") is not None else "")
          + (f"; {len(svc)} services ok" if not down else f"; DOWN: {', '.join(down)}")
          + ("; radio" if h.get("radio") else "; no radio"))
    l2 = (f"  disk {h.get('disk')}% ({h.get('disk_free_gb')}G free), RAM {h.get('mem_mb')}M free, swap {h.get('swap_mb')}M"
          + (f", {h['temp']:.0f}C" if h.get("temp") is not None else "")
          + ("" if h.get("throttled") in (None, "0x0") else f", THROTTLED {h['throttled']}"))
    if b.get("made"):
        l3 = f"  backup {'ok' if b.get('ok') else 'NOT OK'} {b.get('size', '')}"
        if b.get("copies"):
            l3 += ", copied " + ", ".join(c.replace("RoboCore-", "") for c in b["copies"])
        if b.get("cloud"):
            l3 += "; Mega " + ", ".join(b["cloud"])
    else:
        l3 = "  backup: NONE last night"
    l4 = "  audits " + (", ".join(h.get("audits")) if h.get("audits") else "none today")
    l4 += f"; updates {u.get('n', '?')}" + (f" ({', '.join(u['notable'])})" if u.get("notable") else "") \
        + ("; REBOOT NEEDED" if h.get("reboot_needed") else "")
    l5 = (f"  24h: {d.get('msgs', '?')} msgs in, {d.get('statreps', 0)} statreps, {lg.get('errors', 0)} errors,"
          f" {lg.get('not_delivered', 0)} not delivered; waiting {d.get('held', 0)} for {d.get('parked', 0)} away")
    return [l1, l2, l3, l4, l5]


def report(checks: dict[str, dict], now: float | None = None, expect: list[str] | None = None) -> str:
    """The morning report from every bot's [health] check."""
    now = now or time.time()
    # tags in any case (a peer's copy of a group setting can be lower case): one per bot,
    # shown as the group knows it (expect), the newest check
    merged, names = {}, {}
    for t in list(expect or []) + sorted(checks):
        names.setdefault(t.lower(), t)
    for t, h in checks.items():
        if h and (t.lower() not in merged or h.get("at", 0) > merged[t.lower()].get("at", 0)):
            merged[t.lower()] = h
    checks = {names[k]: v for k, v in merged.items()}
    tags = sorted({names[k] for k in names}, key=str.lower)
    probs = []
    for t in tags:
        probs += problems(t, checks[t], now) if checks.get(t) else [f"{t}: no check yet"]
    digests = {t: (checks[t].get("digest") or {}).get("hash") for t in tags if checks.get(t)}
    agree = len({v for v in digests.values() if v}) <= 1
    if not agree:
        probs.append("group copies differ (" + ", ".join(f"{t} {v}" for t, v in digests.items()) + ")")
    head = f"RoboCore morning {time.strftime('%Y-%m-%d', time.localtime(now))}: " + \
        ("all OK" if not probs else f"{len(probs)} to look at")
    out = [head] + [f"- {p}" for p in probs]
    out += [f"Note: {n}" for t in tags for n in notes(t, checks.get(t) or {})] + [""]
    for t in tags:
        out += bot_lines(t, checks.get(t) or {})
    dg = next((checks[t]["digest"] for t in tags if checks.get(t) and "hash" in (checks[t].get("digest") or {})), None)
    if dg:
        c = dg.get("counts", {})
        fs = time.strftime("%m-%d", time.localtime(dg["full_sync"])) if dg.get("full_sync") else "never"
        out += ["", f"Group: copies {'match' if agree else 'DIFFER'} ("
                + ", ".join(f"{v} {k}" for k, v in sorted(c.items())) + f"); last full sync {fs}"]
    return "\n".join(out)


def checks_from(db) -> dict[str, dict]:
    out = {}
    for field, value in db.state.execute("SELECT field, value FROM config WHERE topic = ?", (TOPIC,)):
        try:
            out[field] = json.loads(value)
        except Exception:
            pass
    return out
