#!/usr/bin/env python3
"""RoboCore command listener.

Stays connected to the MeshCore companion radio and answers direct messages:

    ping    -> pong (with signal info when available)
    temp    -> Pi CPU temperature
    status  -> uptime, load, memory, disk, temp, throttling, radio battery,
               messages handled (since last report / since boot)
    where   -> what the bot knows of your own position, then (by radio) a
               second message with your radio's live telemetry. where NAME:
               their place, distance and heading from you, only if they
               share it with you (share location everyone|searchteam|off);
               where bot / where TAG: a bot of the group (spec 26)
    advert  -> send a flood advert now (restarts the 12-hour timer); refused
               if any advert went out in the last 5 minutes
    reboot  -> reboot the Pi after 10 s (needs passwordless sudo, see README)
    describe #ch text -> set a channel's description (shown by info/!info);
               `describe #ch` shows it, `describe #ch -` clears it
    last #ch [N|all] / days #ch D [all] -> replay a channel by DM, oldest
               first, with times; stop cancels the rest (playback.py)
    me, fields, set F V, clear F|all, vis F private|local|shared, share on|off,
    share location everyone|searchteam|off,
    whois NAME, forget me [yes] -> profile info people choose to give
               (profiles.py); owner: user NAME, setinfo NAME F V|-
    join #ch [pw] / leave #ch / verify #ch -> channel membership (members.py);
               owner: join #new also puts a new hashtag channel on the radio
    addchan/delchan #name -> put a hashtag channel on the radio / remove it (owner)
    members #ch, member add|del #ch NAME, chanpw #ch pw|-, ban/unban NAME #ch|all,
    bans    -> membership admin (owner)
    @name text, re text, receipts on|off -> DM relay to someone via the bot (relay.py)
    >room text, rooms, who ROOM, use ROOM|-, mute ROOM 2h|off, join/leave ROOM
            -> bot-hosted rooms (rooms.py); owner: radd, rdel, rpw, rset, kick
    queue   -> what's waiting to be sent, per person (owner)
    contacts -> the radio's contact list: count, who's kept, who goes next;
               contacts tidy|drop NAME|add NAME|keep NAME|keep -NAME (owner)
    unpark NAME -> resume a parked person's messages now (owner)
    allow/deny/block NAME, users -> who may use the bot (owner):
               allowed users get [bot] user_commands, guests only
               [bot] public_commands, blocked people are ignored;
               perms NAME cmd,cmd gives one person their own list
    info    -> every channel and whether it's logged; `info #test` for one
               (also answered for anyone, not just ALLOWED_SENDERS, see
               [bot] public_commands)
    help    -> list of commands

In a channel, anyone can post `!info` (what this channel is, whether it's
logged) or `!help`; the bot answers in the channel, at most once per
[channel:*] info_cooldown_s per channel.

Who may use what: owners ([bot] allowed_senders) everything, allowed users
their command list, guests [bot] public_commands, blocked people nothing.

Every DM the bot sends goes through the round-robin delivery engine
(delivery.py): queued in the state DB, one in flight per person, ACK-tracked
with resends at 30 s (same route) and 60 s (flood), then parked until the
person is heard again.

Settings come from the `config` table in data/robocore.db (see
db/seed_config.sql; the values below are only fallbacks) and are re-read
every minute. Every message, ACK, retry and advert is logged to
data/robocore-log.db (and to logs/messages.log while [logging] tsv = yes).
Channel messages follow the channel's `logged` setting: unlogged channels
keep text only in RAM (last `keep` messages), never on disk.
On startup it also sets the radio's clock from the Pi once NTP has synced,
so it replaces the separate sync_radio_time.py boot job. It sends a flood
advert at startup and every 12 hours after that.

Runs as the systemd service robocore-listener (see systemd/). The radio's
serial port can only be used by one program at a time: stop the service
(sudo systemctl stop robocore-listener) before running radio_info.py or
sync_radio_time.py by hand.

Usage:
    python listener.py                 # uses /dev/ttyACM0
    python listener.py /dev/ttyACM1
"""

import asyncio
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime

from meshcore import EventType, MeshCore

import clock
import contacts
import federation
import fedrooms
import fedsync
import fedaudit
import lxmfq
import members
import relay
import rooms
import playback
import profiles
import statrep
import webauth
import webtalk
import places
import people
import groupsettings
import grouprooms
import groupweb
import groupheard
import news
from delivery import DeliveryEngine, fit
from robodb import YES, RoboDB, channel_kind, mask_codes, split_sender
from sync_radio_time import ntp_synced, wait_for_ntp

PORT_ARG = sys.argv[1] if len(sys.argv) > 1 else None
PORT = PORT_ARG or "/dev/ttyACM0"
BAUD = 115200
RECONNECT_DELAY_S = 10

# Public-key prefixes (hex, first 6 bytes) allowed to send commands.
# "*" in the set lets anyone on the mesh query the Pi; an empty set, nobody.
ALLOWED_SENDERS = {
    "0ef56ae89e98",  # RadioManAlpha
}

MAX_REPLY = 150  # MeshCore direct messages are limited to ~160 bytes
CHAN_MAX = 130   # channel posts: 160 bytes includes "RoboCore-One: "
PUBLIC_COMMANDS = {"info", "help"}  # DM commands anyone may use ([bot] public_commands)
# DM commands for people the owner has allowed ([bot] user_commands)
USER_COMMANDS = {"ping", "temp", "status", "where", "channels", "info", "help"}
PUBLIC_COOLDOWN_S = 30      # per sender, for those
_public_reply_at: dict[str, float] = {}
_chan_reply_at: dict[str, float] = {}  # channel -> last in-channel reply

ADVERT_EVERY_S = 12 * 3600  # flood advert interval; the first goes out at startup
_last_advert: float | None = None  # monotonic time of last advert, survives reconnects
_seen_msgs: dict[tuple, float] = {}  # (key prefix, sender_timestamp, text) -> monotonic time
DUP_WINDOW_S = 15 * 60  # how long a message id is remembered for duplicate checks
_channels: dict[int, str] = {}  # channel index -> name, read from the radio
MAX_CHANNELS = 40  # upper bound when listing channel slots
_channel_slots = 0  # how many channel slots the radio has (found by load_channels)

# Who gets the status report sent with each flood advert.
REPORT_TO = "0ef56ae89e98"  # RadioManAlpha

# Messages handled (received from allowed senders and answered).
# "since boot" is really since the listener started, which is at boot via cron.
_msgs_since_boot = 0
_msgs_since_report = 0


def log(msg: str) -> None:
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {mask_codes(msg)}", flush=True)


db = RoboDB(log=log)


MSG_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "logs", "messages.log")


DM_KINDS = {"cmd", "reply", "report", "reboot-notice", "ignored", "dup",
            "ack", "retry", "noack", "welcome"}


def cmd_name(text: str) -> str:
    """What a DM counts as in the stats (spec 22.9a): the command word,
    post (>room), relay (@name), (text) for anything else, (empty).
    db/log_v3.sql does the same for events logged before."""
    text = (text or "").strip()
    if not text:
        return "(empty)"
    if text.startswith(">") and len(text) > 1:
        return "post"
    if text.startswith("@") and len(text) > 1:
        return "relay"
    word = text.split()[0].lower()
    return word if word in COMMANDS else "(text)"


def msglog(direction: str, kind: str, peer: str, key: str,
           text: str, info: str = "", **ev) -> None:
    """Log one message event: the log DB, plus logs/messages.log (TSV).

    TSV columns: time, IN/OUT, kind, peer name, peer key prefix, text, info
    kind: cmd | reply | report | reboot-notice | advert | ignored | dup |
          chan | ack (IN: a DM was delivered) | retry (OUT: resent, at 30 s
          direct, at 60 s flood) | noack (OUT: no ACK by 90 s, gave up)
    ev: extra log-DB columns (channel, snr, path_len, sender_ts, msg_id,
        peer_name) and db_text to store different text than the TSV shows.
    """
    if db.get_bool("logging", "tsv", True):
        clean = lambda s: str(s).replace("\t", " ").replace("\n", " ")
        line = "\t".join(clean(x) for x in (
            f"{datetime.now():%Y-%m-%d %H:%M:%S}", direction, kind,
            peer, key, mask_codes(text), info))
        try:
            os.makedirs(os.path.dirname(MSG_LOG), exist_ok=True)
            with open(MSG_LOG, "a") as f:
                f.write(line + "\n")
        except OSError as exc:
            log(f"message log write failed: {exc}")
    fields = {"peer_name": peer, "peer_key": key, "text": text, "info": info}
    if "db_text" in ev:
        fields["text"] = ev.pop("db_text")
    fields.update(ev)
    if kind in DM_KINDS and not db.get_bool("logging", "dms", True):
        fields["text"] = None
    db.event(kind, direction, **fields)


engine = DeliveryEngine(db, log, msglog)  # every DM goes through its queue
engine.radio_text = statrep.radio_text    # statreps alerts: a coloured ball by radio (spec 27)
fed = federation.Federation(db, log)      # other RoboCores over LXMF (docs/federation-build.md)
db.on_role = fed.role_changed             # roles follow people to every peer bot
fed.engine = engine
fed.notify = lambda text: tell_owners(text)  # group news (joined, refused)
froom = fedrooms.FedRooms(db, fed, engine, log, MAX_REPLY)  # federated rooms (M4)
fsync = fedsync.FedSync(fed, log)         # the group-wide change log (backlog B3 F1, spec 23.2)
faudit = fedaudit.FedAudit(fed, fsync, log)  # audit and full sync per data area (F1a, spec 23.2a)
folk = people.People(db, fed, fsync, faudit, log)  # people group-wide (F2, spec 23.4)
db.on_role = folk.role_changed            # group peers: the change log; others: ROLE
db.on_person = lambda addr, f, v, by: folk.changed(addr, f, v, by)
gset = groupsettings.GroupSettings(db, fed, fsync, faudit, log)  # group-wide settings (F3)
folk.settings = gset
grooms = grouprooms.GroupRooms(db, fed, fsync, gset, engine, log)  # rooms group-wide (F6)
gweb = groupweb.GroupWeb(db, fed, gset, log)  # web accounts group-wide (F7)
gheard = groupheard.GroupHeard(db, fed, fsync, gset, log)  # who heard whom group-wide (F8)
gnews = news.GroupNews(db, fed, gset, log)  # landing page and news group-wide (spec 25)


def load_settings() -> None:
    """(Re)read settings from the config table; missing ones keep defaults."""
    global PORT, BAUD, RECONNECT_DELAY_S, ALLOWED_SENDERS, REPORT_TO, MAX_REPLY
    global ADVERT_EVERY_S, ADVERT_MIN_GAP_S, ADVERT_ACK_DELAY_S, DUP_WINDOW_S
    global MAX_CHANNELS, REBOOT_DELAY_S, CHAN_MAX, PUBLIC_COMMANDS, PUBLIC_COOLDOWN_S
    global USER_COMMANDS
    PORT = PORT_ARG or db.get("radio", "port", PORT) or PORT
    BAUD = db.get_int("radio", "baud", BAUD)
    RECONNECT_DELAY_S = db.get_int("radio", "reconnect_delay_s", RECONNECT_DELAY_S)
    MAX_CHANNELS = db.get_int("radio", "max_channels", MAX_CHANNELS)
    ALLOWED_SENDERS = {k.lower() for k in
                       db.get_list("bot", "allowed_senders", sorted(ALLOWED_SENDERS))}
    REPORT_TO = (db.get("bot", "report_to", REPORT_TO) or REPORT_TO).lower()
    MAX_REPLY = db.get_int("messages", "max_reply", MAX_REPLY)
    DUP_WINDOW_S = db.get_int("messages", "dup_window_s", DUP_WINDOW_S)
    CHAN_MAX = db.get_int("messages", "max_chan_reply", CHAN_MAX)
    PUBLIC_COMMANDS = {c.lower() for c in
                       db.get_list("bot", "public_commands", sorted(PUBLIC_COMMANDS))}
    PUBLIC_COOLDOWN_S = db.get_int("bot", "public_cooldown_s", PUBLIC_COOLDOWN_S)
    USER_COMMANDS = {c.lower() for c in
                     db.get_list("bot", "user_commands", sorted(USER_COMMANDS))}
    ADVERT_EVERY_S = db.get_int("adverts", "every_h", ADVERT_EVERY_S // 3600) * 3600
    ADVERT_MIN_GAP_S = db.get_int("adverts", "min_gap_s", ADVERT_MIN_GAP_S)
    ADVERT_ACK_DELAY_S = db.get_int("adverts", "ack_delay_s", ADVERT_ACK_DELAY_S)
    REBOOT_DELAY_S = db.get_int("reboot", "delay_s", REBOOT_DELAY_S)
    engine.load_settings()
    ensure_searchteam()
    ensure_alert_room()


def ensure_searchteam() -> None:
    """Owners get the searchteam tag (spec 26.11): every owner identity this
    bot knows (allowed_senders, LXMF owners, group owners) that lacks it.
    Owners count as the search team anyway; the tag makes it visible.
    Losing the owner role doesn't take it away (an owner can untag)."""
    if db.state is None:
        return
    try:
        ids = set()
        for k in owner_keys():
            ids |= {u for (u,) in db.state.execute(
                "SELECT id FROM users WHERE kind = 'meshcore' AND pubkey LIKE ?", (k.lower() + "%",))}
        for a in lxmf_owners():
            ids |= {u for (u,) in db.state.execute("SELECT id FROM users WHERE addr = ?", (LXMF_PREFIX + a,))}
        ids |= {u for (u,) in db.state.execute("SELECT id FROM users WHERE group_owner = 1")}
        for uid in sorted(ids):
            if not places.on_team(db, uid, ""):
                name = (db.state.execute("SELECT name FROM users WHERE id = ?", (uid,)).fetchone() or ["?"])[0]
                log(f"searchteam: {statrep.tag(db, uid, name, places.TEAM, 'auto (owner)', True)}")
    except Exception as exc:
        log(f"searchteam: {exc}")


def ensure_alert_room() -> None:
    """The room `statreps` is always there (spec 27.3): made, empty, if no
    room of that name exists (open or closed: a closed one is the owners'
    choice; alerts then tell them). Rooms are group-wide by name, so the
    group gets one. A bot waiting for its first full sync doesn't make it
    (the group's own room is on its way)."""
    if db.state is None:
        return
    try:
        if db.state.execute("SELECT 1 FROM rooms WHERE name = ? COLLATE NOCASE AND home_bot_id IS NULL",
                            (statrep.ALERT_ROOM,)).fetchone():
            return
        if grooms.active() and fsync.holding():
            return
        log(f"statrep alerts: {rooms.create(db, statrep.ALERT_ROOM, None, 'auto (statrep alerts)', list(_channels.values()))}")
    except Exception as exc:
        log(f"statrep alerts room: {exc}")


def bot_label() -> str:
    """This bot's name as people see it (an alert's author)."""
    return _self_info.get("name") or db.get("lxmf", "display_name") or f"RoboCore-{fed.tag()}"


def statrep_alerts() -> None:
    """Yellow and red reports filed here go to the statreps room, once each
    (spec 27): only this bot posts them (gid origin), never the bots they
    sync to. A closed or missing room: the owners are told instead."""
    try:
        todo = statrep.pending_alerts(db, fsync.origin())
    except Exception as exc:
        log(f"statrep alerts: {exc}")
        return
    for a in todo:
        try:
            if a["overall"] in ("Y", "R"):
                text = statrep.alert_text(db, a["id"], a["uid"], a["overall"], a["text"])
                if rooms.row(db, statrep.ALERT_ROOM) is None:
                    why = "is closed" if db.state.execute(
                        "SELECT 1 FROM rooms WHERE name = ? COLLATE NOCASE AND home_bot_id IS NULL",
                        (statrep.ALERT_ROOM,)).fetchone() else "doesn't exist"
                    went = tell_owners(f"STATREP alert not posted: room {statrep.ALERT_ROOM} {why}. {text}")
                    log(f"statrep alert #{a['id']}: room {why}; owners told ({went})")
                else:
                    err, plan = rooms.post(db, None, bot_label(), "owner", statrep.ALERT_ROOM, text, MAX_REPLY)
                    if err:
                        log(f"statrep alert #{a['id']}: {err}")
                    else:
                        n = grooms.fanout(plan, None) if grooms.active() else froom.fanout(plan, None, bot_label())
                        log(f"statrep alert #{a['id']} {a['overall']}: {plan['room']} #{plan['seq']} to {n}")
        except Exception as exc:
            log(f"statrep alert #{a['id']}: {exc}")
        statrep.alert_done(db, a["id"])


def settings_text() -> str:
    return (f"port={PORT} senders={','.join(sorted(ALLOWED_SENDERS))} "
            f"report_to={REPORT_TO} advert_every={ADVERT_EVERY_S // 3600}h "
            f"{engine.settings_text()} "
            f"max_reply={MAX_REPLY} dup_window={DUP_WINDOW_S}s")


# ---------- Pi readings ----------

def cpu_temp_c() -> float:
    with open("/sys/class/thermal/thermal_zone0/temp") as f:
        return int(f.read().strip()) / 1000


def uptime_text() -> str:
    with open("/proc/uptime") as f:
        secs = int(float(f.read().split()[0]))
    days, rem = divmod(secs, 86400)
    hours, rem = divmod(rem, 3600)
    mins = rem // 60
    return f"{days}d{hours}h{mins}m" if days else f"{hours}h{mins}m"


def load_1m() -> str:
    with open("/proc/loadavg") as f:
        return f.read().split()[0]


def mem_available_mb() -> int:
    with open("/proc/meminfo") as f:
        for line in f:
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    return -1


def disk_used_pct() -> int:
    usage = shutil.disk_usage("/")
    return round(usage.used * 100 / usage.total)


def db_size_mb() -> float:
    """Size of the bot's databases (settings + log), in MB."""
    total = 0
    for f in db.data.glob("*.db*"):
        try:
            total += f.stat().st_size
        except OSError:
            pass
    return total / 1e6


def throttled() -> str:
    try:
        out = subprocess.run(["vcgencmd", "get_throttled"],
                             capture_output=True, text=True, timeout=5)
        return out.stdout.strip().split("=")[-1] or "?"
    except Exception:
        return "?"


# ---------- Commands ----------

async def cmd_ping(mc: MeshCore, msg: dict) -> str:
    extras = []
    if msg.get("SNR") is not None:
        extras.append(f"snr {msg['SNR']}dB")
    path_len = msg.get("path_len")
    if path_len is not None and path_len != 255:
        extras.append(f"{path_len} hops")
    return "pong" + (f" ({', '.join(extras)})" if extras else "")


async def cmd_temp(mc: MeshCore, msg: dict) -> str:
    return f"CPU {cpu_temp_c():.1f}C"


async def cmd_status(mc: MeshCore, msg: dict) -> str:
    return await status_text(mc)


async def status_text(mc: MeshCore) -> str:
    parts = [
        f"up {uptime_text()}",
        f"load {load_1m()}",
        f"mem {mem_available_mb()}M",
        f"disk {disk_used_pct()}%",
        f"db {db_size_mb():.0f}M",
        f"CPU {cpu_temp_c():.1f}C",
        f"thr {throttled()}",
    ]
    bat = await mc.commands.get_bat()
    if bat.type != EventType.ERROR and "level" in bat.payload:
        parts.append(f"radio {bat.payload['level'] / 1000:.2f}V")
    # "new" = since the last 12-hour report; "boot" = since the listener started
    parts.append(f"msgs {_msgs_since_report} new/{_msgs_since_boot} boot")
    if not clock.clock_ok():
        parts.append("clock NOT synced")
    return " | ".join(parts)


REBOOT_CMD = ["sudo", "-n", "/usr/sbin/reboot"]
REBOOT_DELAY_S = 10  # time for the reply to get out before the Pi goes down


def reboot_allowed() -> bool:
    """True if sudo lets this user run reboot without a password."""
    out = subprocess.run(["sudo", "-n", "-l", "/usr/sbin/reboot"],
                         capture_output=True, text=True)
    return out.returncode == 0


async def reboot_later() -> None:
    await asyncio.sleep(REBOOT_DELAY_S)
    log("rebooting the Pi (requested over the mesh)")
    subprocess.run(REBOOT_CMD)


async def cmd_reboot(mc: MeshCore, msg: dict) -> str:
    if not reboot_allowed():
        return "Can't reboot: passwordless sudo for /usr/sbin/reboot not set up"
    asyncio.get_running_loop().create_task(reboot_later())
    return f"Rebooting in {REBOOT_DELAY_S}s"


async def fresh_contact(mc: MeshCore, prefix: str) -> dict | None:
    """Re-read contacts from the radio and return the one matching prefix."""
    r = await mc.commands.get_contacts()
    if r.type == EventType.ERROR:
        return None
    for key, c in r.payload.items():
        if key.startswith(prefix):
            return c
    return None


def has_loc(lat, lon) -> bool:
    return lat is not None and lon is not None and (lat, lon) != (0.0, 0.0)


def km_between(lat1, lon1, lat2, lon2) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def gps_from_lpp(lpp) -> tuple[float, float] | None:
    for item in lpp or []:
        if item.get("type") == "gps" and isinstance(item.get("value"), dict):
            v = item["value"]
            if has_loc(v.get("latitude"), v.get("longitude")):
                return v["latitude"], v["longitude"]
    return None


async def cmd_where(mc: MeshCore, msg: dict) -> str:
    """where: what the bot knows of your own position (by radio it also asks
    your radio). where NAME: their newest position, distance and heading
    from you, if they share it with you (spec 26, 26.11), then asks their
    radio. where bot / where TAG: a bot of the group (spec 26.8). Nothing
    is ever measured from a bot."""
    prefix = msg.get("pubkey_prefix", "")
    words = (msg.get("text") or "").split()
    if len(words) > 1:
        arg = " ".join(words[1:])
        tag = bot_tag(arg)
        if tag:
            return where_bot(msg, tag)
        return await where_other(mc, msg, arg)
    if prefix.startswith(LXMF_PREFIX):
        p = places.last(db, prefix)
        if not p:
            me = _self_info.get("name") or db.get("lxmf", "display_name") or "the bot"
            return (f"No position from your Sideband yet. Turn on its telemetry (location) for {me};"
                    " it then comes with your messages.")
        return where_line("You", p, None, True, device(p["source"]), you=False)
    contact = await fresh_contact(mc, prefix) if mc is not None else None
    note_contact_place(contact)
    p = places_of_asker(prefix)
    if p:
        head = where_line("You", p, None, False, device(p["source"]), you=False)
    else:
        head = "You: no position yet (send an advert with your location)"
    if mc is None:
        return head + " | radio not connected, can't ask"
    if contact is None:
        return head + " | not in my contacts, can't ask"
    if prefix in _telemetry_pending:
        return head + " | already asking your radio"
    _telemetry_pending.add(prefix)
    asyncio.get_running_loop().create_task(telemetry_followup(mc, contact, prefix))
    return head + " | asking your radio..."


_telemetry_pending: set[str] = set()
_self_info: dict = {}  # radio's own info (name, location); set on connect


async def ask_position(mc: MeshCore, contact: dict):
    """Ask a contact's radio for telemetry; keep any GPS in their places.
    Returns the LPP readings, or None if it didn't answer."""
    name = contact.get("adv_name", contact.get("public_key", "")[:12])
    try:
        lpp = await mc.commands.req_telemetry_sync(contact, min_timeout=15)
    except Exception as exc:
        log(f"telemetry request to {name} failed: {exc}")
        return None
    if lpp is not None:
        log(f"   telemetry from {name}: {lpp}")
        gps = gps_from_lpp(lpp)
        if gps:
            alt = next((i.get("value", {}).get("altitude") for i in lpp
                        if i.get("type") == "gps" and isinstance(i.get("value"), dict)), None)
            try:
                places.record(db, contact.get("public_key", ""), gps[0], gps[1], "telemetry", alt)
                fed.heard(contact.get("public_key", ""), name)  # the group gets the new place now
            except Exception as exc:
                log(f"places: {exc}")
    return lpp


def note_contact_place(contact: dict | None) -> None:
    """The radio's contact may hold a newer advert position than the bot
    logged (adverts the radio took in by itself): keep it, tell the group."""
    if not contact or (contact.get("type") or 1) != contacts.CHAT:
        return
    key = contact.get("public_key", "")
    if len(key) != 64 or not has_loc(contact.get("adv_lat"), contact.get("adv_lon")):
        return
    at = int(contact.get("last_advert") or 0)
    have = places.last(db, key)
    if not at or (have and have["last_at"] >= at):
        return  # nothing newer than what the bot has
    try:
        places.record(db, key, contact["adv_lat"], contact["adv_lon"], "advert", at=at)
        fed.heard(key, contact.get("adv_name") or key[:12])
    except Exception as exc:
        log(f"places: {exc}")


async def telemetry_followup(mc: MeshCore, contact: dict, prefix: str, to: str | None = None) -> None:
    """The telemetry answer as a DM: to the person themself (`where`) or to
    whoever asked (`where NAME`: `to` is their prefix, MeshCore or
    lxmf:<address>), measured from the asker's newest position (spec 26.3)."""
    name = contact.get("adv_name", prefix)
    try:
        await asyncio.sleep(2)  # let the first reply go out first
        lpp = await ask_position(mc, contact)
        me = _self_info.get("name") or "the bot"
        if lpp is None:
            text = (f"Telemetry: no reply (allow telemetry/location for {me}?)" if to is None else
                    f"{name}: no telemetry reply (their radio must allow telemetry/location for {me}).")
        else:
            text = telemetry_text(lpp) if to is None else now_text(name, lpp, places_of_asker(to))
        if to and to.startswith(LXMF_PREFIX):
            engine.enqueue(to, "owner", text, "reply")
        else:
            await send_dm(mc, to or prefix, text, "reply")
    finally:
        _telemetry_pending.discard(prefix)


def places_of_asker(prefix: str) -> dict | None:
    """The asker's own newest place, any source (MeshCore key prefix or
    lxmf:<address>): "you" is the identity that asked (spec 26.2)."""
    if not prefix or db.state is None:
        return None
    if prefix.startswith(LXMF_PREFIX):
        return places.last(db, prefix)
    row = db.state.execute("SELECT pubkey FROM users WHERE pubkey LIKE ?", (prefix.lower() + "%",)).fetchone()
    return places.last(db, row[0]) if row else None


def asker_uid(mc: MeshCore | None, msg: dict) -> int | None:
    """users.id of the one asking (radio or Sideband), None if unknown."""
    prefix = msg.get("pubkey_prefix", "")
    if db.state is None or not prefix:
        return None
    if prefix.startswith(LXMF_PREFIX):
        row = db.state.execute("SELECT id FROM users WHERE addr = ?", (prefix,)).fetchone()
        return row[0] if row else None
    return sender_uid(mc, msg)


def uid_of(addr: str) -> int | None:
    row = db.state.execute("SELECT id FROM users WHERE addr = ?", (addr,)).fetchone() if db.state else None
    return row[0] if row else None


def device(source: str) -> str:
    """Which device a place came from: 'radio advert', 'radio', 'phone',
    or 'via One' (a peer bot passed it on)."""
    return {"advert": "radio advert", "telemetry": "radio", "sideband": "phone", "self": "radio"}.get(source, source)


NO_YOU = {True: "no position for you: turn on Sideband telemetry",
          False: "no position for you: send an advert with your location"}


def _cut_bytes(text: str, n: int) -> str:
    return text.encode()[:n].decode(errors="ignore")


def where_line(label: str, p: dict, mine: dict | None, lxmf: bool, word: str, tail: str = "",
               you: bool = True) -> str:
    """One `where` reply (spec 26.3): 'NAME: 2.3 km at 205 deg SW | radio 12m
    ago | JN55ab 45.05000,10.05000 | you: phone 3m ago | asking...'. `p` is
    described from `mine` (the asker) when there is one. Over the radio it
    must fit MAX_REPLY bytes: lat/long goes first, then your age, then the
    name is shortened. you=False: about yourself (no 'you:' part)."""
    age = places.fmt_age(p["last_at"])
    latlon = f"{p['lat']:.5f},{p['lon']:.5f}"
    yf = ys = ""
    if you and mine:
        old = " (old)" if time.time() - (mine.get("last_at") or 0) > 3600 else ""
        yf = f"you: {device(mine['source'])} {places.fmt_age(mine['last_at'])}{old}"
        ys = f"you: {device(mine['source'])}{old}"
    elif you:
        yf = ys = NO_YOU[lxmf]

    def build(lab: str, ll: str, y: str) -> str:
        parts = [p.get("leg") if mine else None, f"{word} {age}", f"{p['grid']} {ll}".strip(), y, tail]
        return f"{lab}: " + " | ".join(x for x in parts if x)
    if lxmf:
        return build(label, latlon, yf)
    for ll, y in ((latlon, yf), ("", yf), ("", ys)):
        text = build(label, ll, y)
        if len(text.encode()) <= MAX_REPLY:
            return text
    over = len(text.encode()) - MAX_REPLY
    short = _cut_bytes(label, max(4, len(label.encode()) - over - 3)) + "..."
    return _cut_bytes(build(short, "", ys), MAX_REPLY)


def bot_tag(arg: str) -> str | None:
    """`where bot` = this bot; `where One` = the group's bot with that tag
    (tags win over people with the same name, spec 26.8)."""
    a = arg.strip().lower()
    mine = fed.tag()
    if a == "bot":
        return mine
    tags = [mine]
    if db.state is not None:
        try:
            tags += [t for (t,) in db.state.execute("SELECT tag FROM bots WHERE is_self = 0 AND trust = 'peer'")]
        except Exception as exc:
            log(f"where bot: {exc}")
    return next((t for t in tags if t and t.lower() == a), None)


def where_bot(msg: dict, tag: str) -> str:
    """A bot's radio position measured from you (spec 26.8)."""
    if msg.get("_role") not in ("user", "owner"):
        return "where bot is for users."
    h = places.home(db) if tag.lower() == fed.tag().lower() else places.bot_place(db, tag)
    if not h:
        return f"{tag}: no position (no radio)"
    prefix = msg.get("pubkey_prefix", "")
    mine = places_of_asker(prefix)
    return where_line(tag, places.describe(db, dict(h, source="self"), mine), mine,
                      prefix.startswith(LXMF_PREFIX), "radio")


async def where_other(mc: MeshCore | None, msg: dict, arg: str) -> str:
    """where NAME: only if they share their location with you (spec 26.11),
    then their newest place measured from you; MeshCore people with this
    bot's radio connected are also asked for a live fix (second message)."""
    hits = find_people(mc, arg, known=True)
    if not hits:
        return f"No contact '{arg[:20]}'."
    if len(hits) > 1:
        return "Which one? " + ", ".join(n for _, n in hits[:6])
    key, name = hits[0]
    if not places.may_find(db, asker_uid(mc, msg), msg.get("_role", "guest"), uid_of(key)):
        return f"{name} doesn't share their location with you."
    asker = msg.get("pubkey_prefix", "")
    lx = asker.startswith(LXMF_PREFIX)
    contact = (mc.contacts or {}).get(key) if mc and not key.startswith(LXMF_PREFIX) else None
    note_contact_place(contact)
    if mc is not None and not lx:
        me_c = (mc.contacts or {}).get(next((k for k in (mc.contacts or {}) if k.startswith(asker.lower())), ""))
        note_contact_place(me_c)
    mine = places_of_asker(asker)
    p = places.last(db, key, mine)
    if key.startswith(LXMF_PREFIX):
        tail = "" if p else "their Sideband hasn't sent one: its telemetry is off"
    elif contact is None:
        tail = (("no radio here, can't ask" if not had_radio() else "radio not connected, can't ask")
                if mc is None else "not on the radio, can't ask")
    elif key[:12] in _telemetry_pending:
        tail = "already asking"
    else:
        _telemetry_pending.add(key[:12])
        asyncio.get_running_loop().create_task(telemetry_followup(mc, contact, key[:12], to=asker))
        tail = "asking their radio..."
    if not p:
        return _cut_bytes(f"{name}: no position yet" + (f" | {tail}" if tail else ""), 10**6 if lx else MAX_REPLY)
    return where_line(name, p, mine, lx, device(p["source"]), tail)


# How to show each LPP reading type: (label, unit, format)
LPP_FORMATS = {
    "voltage": ("batt", "V", "{:.2f}"),
    "temperature": ("temp", "C", "{:.1f}"),
    "humidity": ("hum", "%", "{:.0f}"),
    "barometer": ("baro", "hPa", "{:.0f}"),
    "altitude": ("alt", "m", "{:.0f}"),
    "percentage": ("", "%", "{:.0f}"),
    "current": ("cur", "A", "{:.3f}"),
    "power": ("pwr", "W", "{:.1f}"),
    "illuminance": ("lux", "", "{:.0f}"),
}


def lpp_parts(lpp) -> tuple[dict | None, list[str]]:
    """(GPS {lat, lon, alt} or None, every other reading as 'batt 4.13V')."""
    gps, parts = None, []
    for item in lpp or []:
        kind, val, ch = item.get("type"), item.get("value"), item.get("channel")
        suffix = f"#{ch}" if ch not in (None, 1) else ""  # channel 1 = the node itself
        if kind == "gps" and isinstance(val, dict):
            if has_loc(val.get("latitude"), val.get("longitude")):
                gps = {"lat": val["latitude"], "lon": val["longitude"], "alt": val.get("altitude")}
            continue
        label, unit, fmt = LPP_FORMATS.get(kind, (kind, "", "{}"))
        try:
            shown = fmt.format(val)
        except (ValueError, TypeError):
            shown = str(val)
        parts.append(f"{label}{suffix} {shown}{unit}".strip())
    return gps, parts


def telemetry_text(lpp) -> str:
    """Your own radio's answer (where): GPS (+altitude) first, then every
    other reading: 'Telemetry: 45.05010,10.05020 alt 262m | batt 4.13V'."""
    gps, parts = lpp_parts(lpp)
    head = "no GPS"
    if gps:
        head = f"{gps['lat']:.5f},{gps['lon']:.5f}" + (f" alt {gps['alt']:.0f}m" if gps["alt"] is not None else "")
    return " | ".join([f"Telemetry: {head}"] + parts)


def now_text(name: str, lpp, mine: dict | None) -> str:
    """Their radio's live fix for whoever asked (spec 26.3): 'NAME now: 2.4 km
    at 207 deg SW | JN55ab | alt 262m | batt 4.13V'; with no position for the
    asker, the grid and lat/long instead of the distance."""
    gps, parts = lpp_parts(lpp)
    if not gps:
        return " | ".join([f"{name} now: no GPS"] + parts)
    g = places.grid(gps["lat"], gps["lon"])
    head = (f"{name} now: {places.leg(mine, gps, places.units(db))} | {g}" if mine
            else f"{name} now: {g} {gps['lat']:.5f},{gps['lon']:.5f}")
    alt = [f"alt {gps['alt']:.0f}m"] if gps["alt"] is not None else []
    return " | ".join([head] + alt + parts)


# --- Sending DMs -----------------------------------------------------------
# Every DM goes through the delivery engine (delivery.py): queued in the
# state DB, sent round-robin (one in flight per person), ACK-tracked with
# the 30/60/90 s retry ladder, parked after a noack until the person is
# heard again. Log lines: OUT <kind> ... sent direct ack=..; OUT retry;
# IN ack ... delivered; OUT noack.

async def send_text(mc: MeshCore, dst, text: str):
    """send_msg with an explicit timestamp (untracked fallback only)."""
    ts = int(time.time())
    return await mc.commands.send_msg(dst, text, timestamp=ts), ts


async def send_dm(mc: MeshCore, prefix: str, text: str, kind: str,
                  contact: dict | None = None) -> bool:
    """Queue a DM to a contact (by key prefix). Without a queue (no
    database, or a contact we have no full key for) it is sent once,
    untracked."""
    text = text[:MAX_REPLY]
    contact = contact or mc.get_contact_by_key_prefix(prefix)
    name = contact["adv_name"] if contact else prefix
    if engine.enqueue((contact or {}).get("public_key", ""), name, text, kind):
        return True
    r, _ = await send_text(mc, contact or prefix, text)
    failed = r.type == EventType.ERROR
    route = "flood" if (r.payload or {}).get("type") == 1 else "direct"
    log(f"-> {name}: {text!r} (not queued)" +
        (f"  (send failed: {r.payload})" if failed else ""))
    msglog("OUT", kind, name, prefix, text,
           f"FAILED {r.payload}" if failed else f"sent {route} (untracked: not queued)")
    return not failed


ADVERT_MIN_GAP_S = 5 * 60  # `advert` command refuses if any advert went out sooner
ADVERT_ACK_DELAY_S = 3     # pause before a commanded advert so our ACK goes first


async def cmd_advert(mc: MeshCore, msg: dict) -> str:
    global _last_advert
    if _last_advert is not None:
        ago = time.monotonic() - _last_advert
        if ago < ADVERT_MIN_GAP_S:
            wait = int(ADVERT_MIN_GAP_S - ago)
            return (f"Advert skipped: last one {int(ago)}s ago. "
                    f"Try again in {wait // 60}m{wait % 60:02d}s")
    previous = _last_advert
    _last_advert = time.monotonic()  # claim the slot before waiting
    # Let the radio's ACK for this command get out before the advert takes the
    # air; a lost ACK makes the sender's app resend the command.
    await asyncio.sleep(ADVERT_ACK_DELAY_S)
    r = await mc.commands.send_advert(flood=True)
    if r.type == EventType.ERROR:
        msglog("OUT", "advert", "(flood)", "", "", f"FAILED {r.payload}")
        _last_advert = previous
        return f"Flood advert failed: {r.payload}"
    msglog("OUT", "advert", "(flood)", "", "", "sent (by command)")
    _last_advert = time.monotonic()  # next scheduled one is 12 h from now
    log("flood advert sent (by command)")
    return "Flood advert sent"


HASHTAG_RE = re.compile(r"^#[a-z0-9][a-z0-9_-]{0,30}$")


def hashtag_arg(msg: dict) -> str | None:
    """The `#name` argument of a join/leave command, lower-cased, or None."""
    parts = (msg.get("text") or "").split()
    if len(parts) != 2:
        return None
    name = parts[1].lower()
    if not name.startswith("#"):
        name = "#" + name
    return name if HASHTAG_RE.match(name) else None


async def cmd_channels(mc: MeshCore, msg: dict) -> str:
    await load_channels(mc)
    used = ", ".join(f"{i}={n}" for i, n in _channels.items()) or "none"
    return f"Channels ({len(_channels)}/{_channel_slots} slots): {used}"


async def cmd_addchan(mc: MeshCore, msg: dict) -> str:
    """addchan #name: put a hashtag channel on the radio (key from the name)."""
    name = hashtag_arg(msg)
    if name is None:
        return "Usage: addchan #name (hashtag channels only; a-z 0-9 _ -)"
    await load_channels(mc)
    if name in _channels.values():
        return f"Already in {name}"
    free = next((i for i in range(_channel_slots) if i not in _channels), None)
    if free is None:
        return f"No free channel slot ({_channel_slots} used). delchan one first"
    r = await mc.commands.set_channel(free, name)  # key = sha256(name)[:16]
    if r.type == EventType.ERROR:
        return f"join {name} failed: {r.payload}"
    await load_channels(mc)
    log(f"joined {name} in slot {free}")
    return f"Joined {name} (slot {free}); its messages are now logged"


async def cmd_delchan(mc: MeshCore, msg: dict) -> str:
    """delchan #name: remove a hashtag channel from the radio (private
    channels: add_channel.py on the Pi)."""
    name = hashtag_arg(msg)
    if name is None:
        return "Usage: delchan #name (hashtag channels only)"
    await load_channels(mc)
    idx = next((i for i, n in _channels.items() if n.lower() == name), None)
    if idx is None:
        return f"Not in {name}"
    r = await mc.commands.set_channel(idx, "", bytes(16))  # empty slot
    if r.type == EventType.ERROR:
        return f"leave {name} failed: {r.payload}"
    await load_channels(mc)
    log(f"left {name} (slot {idx})")
    return f"Left {name} (slot {idx} free)"


def pack(items: list[str], head: str = "", tail: str = "") -> list[str]:
    """Join items with ', ' into as few messages of <= MAX_REPLY as needed."""
    out, cur = [], head
    for it in items:
        add = it if cur in ("", head) else ", " + it
        if len(cur) + len(add) > MAX_REPLY and cur not in ("", head):
            out.append(cur)
            cur, add = "", it
        cur += add
    if tail and len(cur) + len(tail) <= MAX_REPLY:
        cur += tail
        tail = ""
    out.append(cur)
    if tail:
        out.append(tail.strip(" ."))
    return out


# About one bot's own hardware, radio and peering: only its Pi owners
# ([bot] allowed_senders, [lxmf] owners), not group owners (spec 23.1).
PI_ONLY = {"reboot", "advert", "channels", "join", "leave", "verify", "addchan", "delchan", "chanpw",
           "info", "describe", "last", "days", "airtime", "contacts", "peer", "queue", "unpark", "stop"}


def pi_owner(prefix: str) -> bool:
    """This bot's own owner, by key prefix or lxmf:<address> ('' = yes, for help)."""
    if not prefix or "*" in ALLOWED_SENDERS or prefix[:12] in ALLOWED_SENDERS:
        return True
    return prefix.startswith(LXMF_PREFIX) and prefix[len(LXMF_PREFIX):] in lxmf_owners()


def sender_role(prefix: str) -> str:
    """owner (allowed_senders, or a group owner) | user (allowed by the owner) | blocked | guest."""
    if "*" in ALLOWED_SENDERS or prefix in ALLOWED_SENDERS or folk.is_group_owner(prefix):
        return "owner"
    r = db.role_of(prefix)
    if r == "blocked":
        return "blocked"
    return "user" if r in ("user", "admin", "owner") else "guest"


def own_commands(prefix: str) -> set[str] | None:
    """A person's own command list ([user:<key prefix>] commands), if set."""
    if not prefix:
        return None
    topic = f"user:{prefix[:12].lower()}"
    if not db.get(topic, "commands"):
        return None
    return {c.lower() for c in db.get_list(topic, "commands", [])}


STATREP_COMMANDS = {"st", "ok", "statrep", "statreps"}  # anyone ([statrep] guests), spec 22.5b
WEB_COMMANDS = {"web"}  # anyone: answers only people an owner invited (webinvite)
NEWS_COMMANDS = {"news"}  # anyone (members-only posts: users and owners), spec 25


def commands_for(role: str, prefix: str = "") -> list[str]:
    user = own_commands(prefix) if role == "user" else None
    if user is None:
        user = USER_COMMANDS
    sr = STATREP_COMMANDS if db.state is not None and db.get_bool("statrep", "guests", True) else set()
    allowed = {"owner": set(COMMANDS), "user": user | PUBLIC_COMMANDS | {"help"} | sr | WEB_COMMANDS | NEWS_COMMANDS,
               "guest": PUBLIC_COMMANDS | sr | WEB_COMMANDS | NEWS_COMMANDS}.get(role, set())
    if role == "owner" and not pi_owner(prefix):
        allowed = allowed - PI_ONLY  # a group owner: not this bot's hardware
    return [c for c in COMMANDS if c in allowed]


USAGE = {  # how to use the commands that take something; help shows those you have
    "info": "info #ch", "last": "last #ch 20", "days": "days #ch 2",
    "set": "set call KA0XXX", "whois": "whois name", "join": "join #ch [password]",
    "verify": "verify #ch", "member": "member add|del #ch name", "members": "members #ch",
    "chanpw": "chanpw #ch pw|-", "ban": "ban name #ch|all [7d] [why]",
    "unban": "unban name [#ch]", "addchan": "addchan/delchan #ch",
    "relay": "@name text", "re": "re text", "receipts": "receipts on|off",
    "post": ">room text", "who": "who room", "use": "use room|-", "mute": "mute room 2h|off",
    "radd": "radd room", "rdel": "rdel room", "rpw": "rpw room pw|-",
    "rset": "rset room invite|readonly on|off", "kick": "kick name room",
    "describe": "describe #ch text", "allow": "allow/deny/block name",
    "perms": "perms name cmd,cmd", "user": "user name",
    "setinfo": "setinfo name field value", "unpark": "unpark name",
    "contacts": "contacts [tidy|drop|add|keep name]",
    "peer": "peer add TAG addr | del TAG", "group": "group [owners|owner add NAME|merge]", "sync": "sync [audit [PEER]|full PEER]",
    "st": "st g|y|r a few words", "statrep": "statrep [same|me|NAME|call]",
    "statreps": "statreps [all|missing]", "tag": "tag name TAG", "untag": "untag name TAG", "news": "news [N]",
    "web": "web [reset]", "webinvite": "webinvite name", "webcode": "webcode name",
}


async def cmd_help(mc: MeshCore, msg: dict) -> str | list[str]:
    role = msg.get("_role", "owner")
    cmds = commands_for(role, msg.get("pubkey_prefix", ""))
    if msg.get("_lxmf"):
        cmds = [c for c in cmds if c in LXMF_COMMANDS]
    out = pack(cmds, "Commands: ")
    hints = [u for c, u in USAGE.items() if c in cmds]
    if hints:
        usage = pack(hints, "e.g. ")
        if len(usage) == 1 and len(out[-1]) + 2 + len(usage[0]) <= MAX_REPLY:
            out[-1] += ". " + usage[0]
        else:
            out += usage
    return out if len(out) > 1 else out[0]


# ---------- info ----------

def find_channel(arg: str) -> tuple[int, str] | None:
    """A channel on the radio by name, ignoring case; '#' optional."""
    arg = arg.strip().lower()
    for idx, name in _channels.items():
        if name.lower() in (arg, "#" + arg.lstrip("#")):
            return idx, name
    return None


def logged_text(name: str, short: bool = False) -> str:
    if db.chan_logged(name):
        return "logged: yes" if short else "logged: yes, text kept"
    keep = db.chan_int(name, "keep", 500)
    return "logged: no" if short else f"logged: no (last {keep} in RAM only)"


def channel_info(name: str, limit: int) -> str:
    """One line about a channel, cut to limit (description is cut first)."""
    tail = f" | {logged_text(name)}"
    desc = str(db.chan(name, "description", "") or "")
    room = limit - len(name) - 2 - len(tail)
    if len(desc) > room:  # ASCII "...": limits are in bytes
        desc = desc[:max(room - 3, 0)] + "..."
    return f"{name}: {desc}{tail}"[:limit]


async def cmd_info(mc: MeshCore, msg: dict) -> str | list[str]:
    parts = (msg.get("text") or "").split(maxsplit=1)
    await load_channels(mc)
    if len(parts) > 1:
        found = find_channel(parts[1])
        r = _room(parts[1]) if found is None else None
        if r is not None:
            desc = str(rooms.setting(db, r["name"], "description", "") or "")
            desc = "" if desc.startswith("(no description") else desc + " | "
            flags = ", ".join(f for f, on in (("password", r["pw_hash"]), ("invite-only", r["invite_only"]),
                                              ("read-only", r["read_only"])) if on) or "open"
            logged = str(rooms.setting(db, r["name"], "logged", "yes")).lower() in YES
            return fit(f"room {r['name']}: {desc}{rooms._count(db, r['id'])} members, {flags} | "
                       f"logged: {'yes' if logged else 'no'}", MAX_REPLY)
        if found is None:
            return f"No channel or room '{parts[1][:20]}' here. Try: info, rooms"
        idx, name = found
        line = channel_info(name, MAX_REPLY - 20)
        return f"{line} ({channel_kind(name)}, slot {idx})"[:MAX_REPLY]
    if not _channels:
        return "No channels"
    items = [f"{n} {'logged' if db.chan_logged(n) else 'not logged'}"
             for n in _channels.values()]
    out = pack(items, "Channels: ", ". info #name for more")
    return out if len(out) > 1 else out[0]


async def chan_command(mc: MeshCore, idx: int, chan: str, sender, word: str) -> None:
    """Answer !info / !help posted in a channel (on that channel)."""
    if str(db.chan(chan, "commands", "yes")).strip().lower() not in YES:
        return
    cool = db.chan_int(chan, "info_cooldown_s", 300)
    now = time.monotonic()
    last = _chan_reply_at.get(chan)
    if last is not None and now - last < cool:
        log(f"   {word} in {chan} from {sender}: cooldown, "
            f"{int(cool - (now - last))}s left")
        return
    _chan_reply_at[chan] = now
    me = _self_info.get("name") or "the bot"
    if word == "!info":
        text = channel_info(chan, CHAN_MAX)
    else:
        text = f"!info = about this channel and if it's logged. DM {me}: info"
    text = text[:CHAN_MAX]
    # let repeaters finish carrying the post we're answering
    await asyncio.sleep(ADVERT_ACK_DELAY_S)
    r = await mc.commands.send_chan_msg(idx, text)
    engine.spend(f"{me}: {text}")
    failed = r.type == EventType.ERROR
    log(f"-> [{chan}] {text!r}" + (f"  (send failed: {r.payload})" if failed else ""))
    logged = db.chan_logged(chan)
    msglog("OUT", "chan", chan, "", text if logged else "",
           f"FAILED {r.payload}" if failed else f"sent (answer to {word} from {sender})",
           channel=chan, peer_name=me, db_text=text if logged else None)


CHAN_COMMANDS = {"!info", "!help"}


# ---------- people: allow / deny / block / users ----------

def find_people(mc: MeshCore | None, arg: str, known: bool = False) -> list[tuple[str, str]]:
    """(full key, name) of chat contacts on the radio, plus LXMF people the
    bot has heard from (key 'lxmf:<address>'), matching a name or a key /
    address prefix. Exact name first (any case), then names starting with it.
    known: also MeshCore people in the users table who aren't on this radio
    (a bot without a radio, or one a peer told us about) -- for where."""
    arg = arg.strip()
    people = [(k, c.get("adv_name") or k[:12]) for k, c in ((mc.contacts if mc else None) or {}).items()
              if c.get("type", 1) == 1 and len(k) == 64]
    if db.state is not None:
        try:
            if known:
                have = {k for k, _ in people}
                people += [(k, n) for k, n in db.state.execute(
                    "SELECT pubkey, name FROM users WHERE kind = 'meshcore' AND length(pubkey) = 64")
                    if k not in have]
            people += [(LXMF_PREFIX + h, n) for h, n in db.state.execute(
                "SELECT lxmf_hash, name FROM users WHERE kind = 'lxmf' AND lxmf_hash IS NOT NULL")]
        except Exception as exc:
            log(f"find people: {exc}")
    bare = arg[len(LXMF_PREFIX):] if arg.lower().startswith(LXMF_PREFIX) else arg
    if re.fullmatch(r"[0-9a-fA-F]{6,64}", bare):
        hits = [p for p in people if p[0].removeprefix(LXMF_PREFIX).startswith(bare.lower())]
        if hits:
            return hits
    exact = [p for p in people if p[1].lower() == arg.lower()]
    if exact:
        return exact
    return [p for p in people if p[1].lower().startswith(arg.lower())]


async def cmd_airtime(mc: MeshCore, msg: dict) -> str:
    """Owner. airtime: the radio's transmit time in the last 10 min, and who
    it went to. airtime NAME: theirs and their limit. airtime NAME <s> |
    default: set their own limit (seconds per 10 min; 0 = no limit)."""
    words = (msg.get("text") or "").split()
    if len(words) == 1:
        used, per = engine.airtime_used(), engine.airtime_by_person()
        names = dict(db.state.execute("SELECT id, name FROM users")) if per else {}
        top = sorted(per.items(), key=lambda x: -x[1])[:4]
        lim = f" of {engine.budget_s}s" if engine.budget_s else " (no limit)"
        return (f"Airtime last 10 min: {used:.1f}s{lim}; each person {engine.person_s or 'no limit'}s."
                + (" To: " + ", ".join(f"{names.get(u, '?')} {s:.1f}s" for u, s in top) if top else ""))[:MAX_REPLY]
    value = words[-1].lower() if len(words) > 2 and (words[-1].isdigit() or words[-1].lower() == "default") else None
    person = await pick_person(mc, msg, " ".join(words[1:-1] if value is not None else words[1:]))
    if isinstance(person, str):
        return person
    key, name = person
    if key.startswith(LXMF_PREFIX):
        return f"{name} is on Sideband: no airtime to count."
    topic = f"user:{key[:12].lower()}"
    if value is not None:
        by = msg.get("_sender_name") or "owner"
        if value == "default":
            db.unset(topic, "airtime_s", f"airtime ({by})")
        else:
            db.set(topic, "airtime_s", value, f"airtime ({by})")
        db.event("config", "sys", peer_name=name, text=f"airtime limit for {name}: {value}")
    uid = db.state.execute("SELECT id FROM users WHERE pubkey = ?", (key,)).fetchone()
    used = engine.airtime_by_person().get(uid[0], 0) if uid else 0
    lim = engine.person_limit(uid[0]) if uid else engine.person_s
    own = db.get(topic, "airtime_s") not in (None, "")
    return (f"{name}: {used:.1f}s sent to them in 10 min; limit {lim or 'none'}"
            + ("s (their own)" if own and lim else "s" if lim else "") + ("" if own else " (default)"))[:MAX_REPLY]


async def pick_person(mc: MeshCore, msg: dict,
                      who: str | None = None) -> tuple[str, str] | str:
    """The person named in a command, or a reply explaining the problem."""
    parts = (msg.get("text") or "").split(maxsplit=1)
    word = parts[0].lower() if parts else ""
    if who is not None:
        parts = [word, who] if who else [word]
    if len(parts) < 2:
        return f"Usage: {word} <name or key prefix>"
    try:
        if mc is not None:
            await mc.ensure_contacts()
    except Exception:
        pass
    hits = find_people(mc, parts[1])
    if not hits:
        return (f"No contact '{parts[1][:20]}'. They need to advert first "
                f"(or use their key prefix).")
    if len(hits) > 1:
        names = ", ".join(f"{n} {k.removeprefix(LXMF_PREFIX)[:8]}" for k, n in hits[:5])
        return f"More than one: {names}. Use: {word} <key prefix>"[:MAX_REPLY]
    return hits[0]


async def welcome_later(mc: MeshCore | None, key: str, name: str) -> None:
    await asyncio.sleep(5)  # after the owner's reply
    me = _self_info.get("name") or db.get("lxmf", "display_name") or "the bot"
    text = f"Hi {name}, you can now use {me}. Send help for commands, info for channels."
    if key.startswith(LXMF_PREFIX) or mc is None:
        engine.enqueue(key, name, text, "welcome")  # over LXMF, or queued for the radio
    else:
        await send_dm(mc, key[:12], text, "welcome")


async def change_role(mc: MeshCore, msg: dict, role: str) -> str | list[str]:
    person = await pick_person(mc, msg)
    if isinstance(person, str):
        return person
    key, name = person
    if key[:12] in ALLOWED_SENDERS or key.removeprefix(LXMF_PREFIX) in lxmf_owners():
        return f"{name} is an owner; not changed"
    by = msg.get("_sender_name") or "?"
    old = db.set_role(key, name, role, by)
    if old is None:
        return "Could not save it (database problem, see listener.log)"
    log(f"   {name} ({key[:12]}): {old or 'new'} -> {role} by {by}")
    if old == role:
        return f"{name} is already {role}"
    if role != "user":  # deny/block drop a personal command list
        db.unset(f"user:{key[:12]}", "commands", by)
    if role == "user":
        if db.get_bool("bot", "welcome_on_allow", True):
            asyncio.create_task(welcome_later(mc, key, name))
        out = pack(commands_for("user", key[:12]), f"{name} ({key.removeprefix(LXMF_PREFIX)[:8]}) allowed: ")
        return out if len(out) > 1 else out[0]
    short = key.removeprefix(LXMF_PREFIX)[:8]
    if role == "blocked":
        return f"{name} ({short}) blocked: the bot ignores them. deny {name} to undo"
    return f"{name} ({short}) is back to guest: {', '.join(commands_for('guest'))} only"


async def cmd_allow(mc: MeshCore, msg: dict) -> str | list[str]:
    return await change_role(mc, msg, "user")


async def cmd_deny(mc: MeshCore, msg: dict) -> str:
    return await change_role(mc, msg, "guest")


async def cmd_block(mc: MeshCore, msg: dict) -> str:
    return await change_role(mc, msg, "blocked")


async def cmd_perms(mc: MeshCore, msg: dict) -> str | list[str]:
    """perms NAME              -> what NAME may use
       perms NAME cmd,cmd,...  -> exactly these (plus help); allows NAME
       perms NAME default      -> back to [bot] user_commands"""
    words = (msg.get("text") or "").split()
    if len(words) < 2:
        return "Usage: perms <name> [cmd,cmd,... | default]"
    # The list is the trailing words that are command names, "default", or
    # contain a comma: "perms Bob Smith ping, where" -> name "Bob Smith".
    def list_word(w: str) -> bool:
        w = w.lower()
        return "," in w or w.strip(",") in COMMANDS or w == "default"
    cut = len(words)
    while cut > 2 and list_word(words[cut - 1]):
        cut -= 1
    is_list = cut < len(words)
    last = " ".join(words[cut:]).lower()
    listed = [c for c in re.split(r"[,\s]+", last) if c]
    person = await pick_person(mc, msg, " ".join(words[1:cut]))
    if isinstance(person, str):
        return person
    key, name = person
    prefix = key[:12]
    role = (lxmf_role(key[len(LXMF_PREFIX):]) if key.startswith(LXMF_PREFIX)
            else sender_role(prefix))
    if not is_list:
        own = own_commands(prefix)
        what = ", ".join(commands_for(role, prefix)) or "nothing"
        how = "own list" if own is not None and role == "user" else role
        return f"{name} ({how}): {what}"[:MAX_REPLY]
    if role == "owner":
        return f"{name} is an owner: every command"
    if role == "blocked":
        return f"{name} is blocked. deny {name} first"
    by = msg.get("_sender_name") or "?"
    if last == "default":
        db.unset(f"user:{prefix}", "commands", by)
    else:
        bad = [c for c in listed if c not in COMMANDS]
        if bad:
            return f"Unknown command(s): {', '.join(bad)[:60]}. See: help"
        if not db.set(f"user:{prefix}", "commands", ", ".join(listed), by):
            return "Could not save it (database problem, see listener.log)"
    if role != "user":
        if db.set_role(key, name, "user", by) is None:
            return "Could not save it (database problem, see listener.log)"
        if db.get_bool("bot", "welcome_on_allow", True):
            asyncio.create_task(welcome_later(mc, key, name))
    log(f"   perms for {name} ({prefix}) set by {by}: {last}")
    return pack(commands_for("user", prefix), f"{name} can use: ")[0]


async def cmd_users(mc: MeshCore, msg: dict) -> str | list[str]:
    people = db.users_by_role(["user", "admin", "blocked"])
    allowed = [n + ("*" if own_commands(k) is not None else "")
               for n, k, r in people if r != "blocked"]
    blocked = [n for n, _, r in people if r == "blocked"]
    out = pack(allowed, "Allowed: ") if allowed else ["Allowed: nobody yet (allow <name>)"]
    if any(a.endswith("*") for a in allowed):
        out[-1] += " (*own command list)"
    if blocked:
        out += pack(blocked, "Blocked: ")
    return out if len(out) > 1 else out[0]


async def cmd_describe(mc: MeshCore, msg: dict) -> str:
    """describe #ch            -> show the description
       describe #ch <text>     -> set it
       describe #ch -          -> remove it (back to the [channel:*] default)"""
    parts = (msg.get("text") or "").split(maxsplit=2)
    if len(parts) < 2:
        return "Usage: describe #name <text>  (- to clear, no text to show)"
    await load_channels(mc)
    found = find_channel(parts[1])
    if found is None:
        return f"No channel '{parts[1][:20]}' here. Try: info"
    _, name = found
    topic = f"channel:{name}"
    if len(parts) == 2:
        own = db.get(topic, "description")
        return (f"{name}: {own}" if own else
                f"{name} has no description (default: {db.chan(name, 'description', '')})"
                )[:MAX_REPLY]
    who = msg.get("_sender_name") or msg.get("pubkey_prefix", "?")
    text = " ".join(parts[2].split())  # one line
    if text == "-":
        if not db.unset(topic, "description", who):
            return "Could not clear it (database problem, see listener.log)"
        return f"{name}: description cleared"
    if not db.set(topic, "description", text, who):
        return "Could not save it (database problem, see listener.log)"
    log(f"   description of {name} set by {who}: {text!r}")
    return f"Saved. {channel_info(name, MAX_REPLY)}"


# --- Channel membership (members.py; spec section 12) ---------------------------

SECRET_ARG = {"join": 2, "chanpw": 2, "rpw": 2}   # command -> index of a password word


def redact(text: str) -> str:
    """Mask passwords before a command is logged anywhere."""
    words = text.split()
    i = SECRET_ARG.get(words[0].lower()) if words else None
    if i is not None and len(words) > i:
        words[i:] = ["****"]
        return " ".join(words)
    return text


def _chan_arg(arg: str) -> str | None:
    found = find_channel(arg) if arg else None
    return found[1] if found else None


def _split_name_chan(words: list[str]) -> tuple[str, str | None, list[str]] | None:
    """'Bob Smith #fam 7d spam' -> ('Bob Smith', '#fam', ['7d', 'spam']).
    'all' as the channel -> None. No channel word -> None overall."""
    for i, w in enumerate(words):
        if i and (w.lower() == "all" or _chan_arg(w) or _room(w)):
            chan = None if w.lower() == "all" else _chan_arg(w)
            if chan is None and w.lower() != "all":
                r = _room(w)
                return " ".join(words[:i]), (r["id"], r["name"]), words[i + 1:]
            return " ".join(words[:i]), chan, words[i + 1:]
    return None


async def _member_cmd(mc: MeshCore, msg: dict, fn) -> str | list[str]:
    uid = sender_uid(mc, msg)
    if uid is None:
        return "Membership needs the database and your full contact (send an advert)."
    try:
        return fn(uid)
    except Exception as exc:
        log(f"membership error: {exc}")
        return "Couldn't do that (database problem, see listener.log)"


async def cmd_join(mc: MeshCore, msg: dict) -> str:
    """join #ch [password]: become a member. Owner + a hashtag channel the
    radio doesn't have yet: put it on the radio first (the old join)."""
    words = (msg.get("text") or "").split()
    if len(words) < 2:
        return "join #ch [password]. info lists the channels."
    chan = _chan_arg(words[1])
    r = _room(words[1]) if chan is None else None
    rr = froom.remote(words[1]) if chan is None and r is None else None
    if rr is not None:
        key, sname = sender_key(mc, msg)
        if not key:
            return "Rooms need your full contact (send an advert)."
        froom.forward(rr, "join", key, sname, pw=words[2] if len(words) > 2 else None)
        return f"{rr['label']} is at {rr['tag']}: asked it to add you; its answer follows."
    if r is not None:
        uid = sender_uid(mc, msg)
        if uid is None:
            return "Rooms need the database and your full contact (send an advert)."
        reply, since = rooms.join(db, uid, msg.get("_role", "user"), r["name"],
                                  words[2] if len(words) > 2 else None)
        return reply + queue_catchup(r, uid, since)
    if chan is None and msg.get("_role") == "owner" and words[1].startswith("#"):
        added = await cmd_addchan(mc, {"text": f"addchan {words[1]}"})
        chan = _chan_arg(words[1])
        if chan is None:
            return added
    if chan is None:
        return f"No channel '{words[1][:20]}'. Try: info"
    pw = words[2] if len(words) > 2 else None
    return await _member_cmd(mc, msg, lambda uid: members.join(
        db, uid, msg.get("_role", "user"), chan, pw))


async def cmd_leave(mc: MeshCore, msg: dict) -> str:
    words = (msg.get("text") or "").split()
    chan = _chan_arg(words[1]) if len(words) > 1 else None
    r = _room(words[1]) if chan is None and len(words) > 1 else None
    rr = froom.remote(words[1]) if chan is None and r is None and len(words) > 1 else None
    if rr is not None:
        key, sname = sender_key(mc, msg)
        if key:
            froom.forward(rr, "leave", key, sname)
            db.state.execute("UPDATE users SET current_room_id = NULL WHERE addr = ? AND current_room_id = ?",
                             (key, rr["id"]))
        return f"Asked {rr['tag']} to take you out of {rr['label']}."
    if r is not None:
        return await _member_cmd(mc, msg, lambda uid: rooms.leave(db, uid, r["name"]))
    if chan is None:
        return "leave #ch or leave ROOM"
    return await _member_cmd(mc, msg, lambda uid: members.leave(db, uid, chan))


async def cmd_verify(mc: MeshCore, msg: dict) -> str:
    words = (msg.get("text") or "").split()
    chan = _chan_arg(words[1]) if len(words) > 1 else None
    if chan is None:
        return "verify #ch: I DM you a code to post in that channel."
    return await _member_cmd(mc, msg, lambda uid: members.start_verify(
        db, uid, msg.get("_role", "user"), chan)[0])


async def on_channel_verify(mc: MeshCore, chan: str, body: str) -> None:
    """A `!verify 1234` posted in a channel: make the code's owner a member."""
    try:
        hit = members.channel_verify(db, chan, body)
    except Exception as exc:
        log(f"verify error: {exc}")
        return
    if not hit:
        return
    uid, name = hit
    row = db.state.execute("SELECT pubkey, name FROM users WHERE id = ?", (uid,)).fetchone()
    if row and row[0]:
        log(f"   {row[1]} verified in {name}: now a member")
        await send_dm(mc, row[0][:12], f"Verified: you're a member of {name}.", "reply")


async def cmd_members(mc: MeshCore, msg: dict) -> str | list[str]:
    words = (msg.get("text") or "").split()
    chan = _chan_arg(words[1]) if len(words) > 1 else None
    if chan is None or db.state is None:
        return "members #ch"
    name, who = members.members(db, chan)
    return pack(who, f"{name} ({len(who)}): ") if who else f"{name}: no members yet."


async def cmd_member(mc: MeshCore, msg: dict) -> str:
    """member add|del #ch NAME (owner)."""
    words = (msg.get("text") or "").split()
    if len(words) < 4 or words[1].lower() not in ("add", "del"):
        return "member add|del #ch|ROOM NAME [reader|owner]"
    if _chan_arg(words[2]) is None and _remote_admin(mc, msg, words, 2):
        return []
    r = _room(words[2]) if _chan_arg(words[2]) is None else None
    if r is not None:
        role = words[-1].lower() if words[-1].lower() in ("reader", "member", "owner") else "member"
        who_words = words[3:-1] if role != "member" or words[-1].lower() == "member" else words[3:]
        p, err = profiles.pick(db, " ".join(who_words))
        if err:
            return err
        if words[1].lower() == "del":
            return rooms.leave(db, p[0], r["name"], msg.get("_sender_name", "owner"))
        reply, since = rooms.add(db, p[0], r["name"], role, msg.get("_sender_name", "owner"))
        return reply + queue_catchup(r, p[0], since)
    chan = _chan_arg(words[2])
    if chan is None:
        return f"No channel '{words[2][:20]}'."
    p, err = profiles.pick(db, " ".join(words[3:]))
    if err:
        return err
    who = msg.get("_sender_name", "owner")
    fn = members.member_add if words[1].lower() == "add" else members.member_del
    return fn(db, p[0], chan, who)


async def cmd_chanpw(mc: MeshCore, msg: dict) -> str:
    """chanpw #ch <password>|- (owner). Never logged in clear."""
    words = (msg.get("text") or "").split()
    chan = _chan_arg(words[1]) if len(words) > 1 else None
    if chan is None or len(words) != 3:
        return "chanpw #ch <password> (one word), or chanpw #ch - to remove it"
    return members.set_password(db, chan, words[2], msg.get("_sender_name", "owner"))


async def cmd_ban(mc: MeshCore, msg: dict) -> str:
    """ban NAME #ch|all [30m|12h|7d|2w] [reason] (owner)."""
    split = _split_name_chan((msg.get("text") or "").split()[1:])
    if split is None or not split[0]:
        return "ban NAME #ch|all [7d] [reason]"
    p, err = profiles.pick(db, split[0])
    if err:
        return err
    room = split[1] if isinstance(split[1], tuple) else None
    return members.ban(db, p[0], None if room else split[1], split[2], sender_uid(mc, msg),
                       msg.get("_sender_name", "owner"), room=room)


async def cmd_unban(mc: MeshCore, msg: dict) -> str:
    """unban NAME [#ch|all] (owner); no channel = every ban."""
    words = (msg.get("text") or "").split()[1:]
    split = _split_name_chan(words) or (" ".join(words), None, [])
    if not split[0]:
        return "unban NAME [#ch]"
    p, err = profiles.pick(db, split[0])
    if err:
        return err
    room = split[1] if isinstance(split[1], tuple) else None
    return members.unban(db, p[0], None if room else split[1], sender_uid(mc, msg),
                         msg.get("_sender_name", "owner"), room=room)


async def cmd_bans(mc: MeshCore, msg: dict) -> str | list[str]:
    rows = members.bans(db) if db.state else []
    return pack(rows, "Bans: ") if rows else "No bans."


# --- DM relay (relay.py; spec section 8) -----------------------------------------

def on_relay(d: dict, event: str) -> None:
    """Engine callback: a relayed DM was held (recipient away) or delivered.
    The note goes back to the bot the relay came from, if another one."""
    n = relay.notice(db, d, event)
    if n:
        pubkey, text = n
        row = db.state.execute("SELECT name FROM users WHERE addr = ?", (pubkey,)).fetchone()
        name = row[0] if row else pubkey[:12]
        o = db.state.execute("SELECT b.tag FROM messages m JOIN bots b ON b.id = m.origin_bot_id"
                             " WHERE m.id = ? AND b.trust = 'peer'", (d.get("message_id"),)).fetchone()
        peer = fed.peer(o[0]) if o else fed.route(pubkey)
        if peer:
            fed.send_dm(peer, pubkey, name, [text], "receipt")
        else:
            engine.enqueue(pubkey, name, text, "receipt")


async def _relay_to(mc: MeshCore, msg: dict, to: tuple, text: str) -> str | list[str]:
    uid = sender_uid(mc, msg)
    if uid is None:
        return "Relays need the database and your full contact (send an advert)."
    key = to[2] or ""
    peer = fed.route(key)  # someone near another RoboCore: that bot delivers
    has_contact = (key.startswith(LXMF_PREFIX)  # LXMF: no contact list
                   or peer is not None
                   or (mc is not None and mc.get_contact_by_key_prefix(key[:12]) is not None)
                   or contacts.known(db, key))  # re-added when it's sent
    err, outs = relay.check(db, uid, msg.get("_role", "user"), to, text, MAX_REPLY, has_contact)
    if err:
        return err
    if peer is not None:
        me = db.state.execute("SELECT addr, name, receipts FROM users WHERE id = ?", (uid,)).fetchone()
        fed.send_dm(peer, key, to[1], outs, "relay", author_key=me[0], author_name=me[1],
                    receipts=bool(me[2]))
        db.event("relay", "sys", peer_name=msg.get("_sender_name"), peer_key=msg.get("pubkey_prefix"),
                 info={"to": to[1], "to_key": key[:12], "via": peer["tag"], "parts": len(outs),
                       "from_t": "lxmf" if msg.get("_lxmf") else "meshcore",
                       "to_t": "lxmf" if key.startswith(LXMF_PREFIX) else "meshcore"})
        log(f"   relay {msg.get('_sender_name')} -> {to[1]} via {peer['tag']}")
        return []
    if engine.enqueue_many(to[2], to[1], outs, "relay", author_id=uid) != len(outs):
        return "Couldn't queue it (database problem, see listener.log)"
    db.event("relay", "sys", peer_name=msg.get("_sender_name"), peer_key=msg.get("pubkey_prefix"),
             info={"to": to[1], "to_key": to[2][:12], "parts": len(outs),
                   "from_t": "lxmf" if msg.get("_lxmf") else "meshcore",
                   "to_t": "lxmf" if (to[2] or "").startswith(LXMF_PREFIX) else "meshcore"})
    log(f"   relay {msg.get('_sender_name')} -> {to[1]}"
        + (f" in {len(outs)} parts" if len(outs) > 1 else ""))
    return []  # the radio's ACK says the bot has it; notes follow if Bob is away


async def cmd_relay(mc: MeshCore, msg: dict) -> str | list[str]:
    """@name text: send text to someone through the bot."""
    words = (msg.get("text") or "").strip()[1:].split()
    if db.state is None:
        return "No database."
    to, rest, err = relay.resolve(db, words)
    if err:
        return err
    return await _relay_to(mc, msg, to, " ".join(rest))


async def cmd_re(mc: MeshCore, msg: dict) -> str | list[str]:
    """re text: answer whoever last relayed to me."""
    text = (msg.get("text") or "").split(maxsplit=1)
    uid = sender_uid(mc, msg)
    if uid is None:
        return "Relays need the database and your full contact (send an advert)."
    to = relay.last_from(db, uid)
    if to is None:
        return "Nobody has relayed to you lately (2 days). Use @name text."
    if len(text) < 2:
        return f"re <text> goes to {to[1]}."
    return await _relay_to(mc, msg, to, text[1])


async def cmd_receipts(mc: MeshCore, msg: dict) -> str:
    words = (msg.get("text") or "").split()
    uid = sender_uid(mc, msg)
    if uid is None:
        return "Receipts need the database and your full contact."
    return relay.set_receipts(db, uid, words[1] if len(words) > 1 else None)


# --- Rooms (rooms.py; spec sections 7 and 15) -----------------------------------

def _room(arg: str | None) -> dict | None:
    return rooms.row(db, arg) if arg and db.state is not None else None


def queue_catchup(r: dict, uid: int, since: int | None) -> str:
    """A member back in a room: queue what they missed (after `since`)."""
    if since is None:
        return ""
    posts, skipped = rooms.catchup(db, r["id"], uid, since)
    for seq, text in posts:
        engine.enqueue_room(r["id"], seq, text, None, "", [uid],
                            rooms.setting_int(db, r["name"], "ttl_days", 15) * 86400)
    log(f"   catch-up {r['name']} for user {uid}: {len(posts)} post(s), {skipped} skipped")
    if skipped:
        return f" {len(posts)} missed post(s) coming; {skipped} older: last {r['name']} {len(posts) + skipped}"
    return f" {len(posts)} missed post(s) coming." if posts else ""


def on_room_done(message_id: str) -> None:
    """Engine callback: every member's copy of a post has settled."""
    try:
        if froom.room_done(message_id):  # a post from a shared room's home bot
            return
        s = rooms.summary(db, message_id)
    except Exception as exc:
        log(f"room summary error: {exc}")
        return
    if s:
        pubkey, text = s
        row = db.state.execute("SELECT name FROM users WHERE addr = ?", (pubkey,)).fetchone()
        engine.enqueue(pubkey, row[0] if row else pubkey[:12], text, "receipt")


async def cmd_post(mc: MeshCore, msg: dict) -> str | list[str]:
    """>room text, or plain text with a current room (use room)."""
    text = (msg.get("text") or "").strip()
    if text.startswith(">"):
        parts = text[1:].split(maxsplit=1)
        name, body = (parts[0] if parts else ""), (parts[1] if len(parts) > 1 else "")
    else:
        name, body = msg.get("_room", ""), text
    key, sname = sender_key(mc, msg)
    if not key:
        return "Rooms need your full contact (send an advert)."
    uid = sender_uid(mc, msg) if not froom.remote(name) or _room(name) else None
    reply, _ok = room_post(key, uid, msg.get("_sender_name", sname), msg.get("_role", "user"), name, body)
    return reply


def room_post(key: str, uid: int | None, author: str, role: str, name: str, body: str) -> tuple[str | list, bool]:
    """Post to a room here, or hand it to the room's home bot: (reply, ok).
    The mesh (>room text) and the web (spec 22.13) both come through here."""
    rr = froom.remote(name) if not _room(name) else None
    if rr is not None:  # a room on another bot: its home stores and sends it
        if not body.strip():
            return f"Nothing to post. >{rr['label']} your text", False
        froom.forward(rr, "post", key, author, text=body)
        return [], True
    if uid is None:
        return "Rooms need the database and your full contact (send an advert).", False
    err, plan = rooms.post(db, uid, author, role, name, body, MAX_REPLY)
    if err:
        return err, False
    n = grooms.fanout(plan, uid) if grooms.active() else froom.fanout(plan, uid, author)  # F6: the group delivers
    parts = f" in {len(plan['posts'])} parts" if len(plan["posts"]) > 1 else ""
    log(f"   {plan['room']} #{plan['seq']} from {author}{parts}: queued to {n}")
    if not plan["recipients"]:
        return f"{plan['room']} #{plan['seq']}{parts} kept; nobody else is in {plan['room']} yet.", True
    return [], True  # the radio's ACK is the receipt; a summary follows if someone's held


async def cmd_rooms(mc: MeshCore, msg: dict) -> str | list[str]:
    if db.state is None:
        return "No database."
    rows = rooms.listing(db, sender_uid(mc, msg)) + froom.listing()
    if not rows:
        return "No rooms yet."
    out = pack(rows, "Rooms: ", ". * = yours. join NAME")
    return out if len(out) > 1 else out[0]


async def cmd_who(mc: MeshCore, msg: dict) -> str | list[str]:
    words = (msg.get("text") or "").split()
    r = _room(words[1] if len(words) > 1 else None)
    rr = froom.remote(words[1]) if r is None and len(words) > 1 else None
    if rr is not None:
        key, sname = sender_key(mc, msg)
        if key:
            froom.forward(rr, "who", key, sname)
        return []  # the home bot answers
    if r is None:
        return "who ROOM (rooms lists them)"
    uid = sender_uid(mc, msg)
    if msg.get("_role") != "owner" and not (uid and rooms.is_in(db, r["id"], uid)):
        return f"who {r['name']} is for its members."
    name, people = rooms.who(db, r["name"])
    out = pack(people, f"{name} ({len(people)}): ")
    return out if len(out) > 1 else out[0]


async def cmd_use(mc: MeshCore, msg: dict) -> str:
    words = (msg.get("text") or "").split()
    uid = sender_uid(mc, msg)
    if uid is None:
        return "Rooms need the database and your full contact (send an advert)."
    if len(words) < 2:
        cur = rooms.current(db, uid)
        return f"Current room: {cur}. use - to stop." if cur else "use ROOM: plain text posts there."
    rr = froom.remote(words[1]) if words[1] != "-" and not _room(words[1]) else None
    if rr is not None:  # membership is checked by its home bot when you post
        db.state.execute("UPDATE users SET current_room_id = ? WHERE id = ?", (rr["id"], uid))
        return f"Plain text now posts to {rr['label']} (commands still work). use - to stop."
    return rooms.use(db, uid, words[1])


async def cmd_mute(mc: MeshCore, msg: dict) -> str:
    words = (msg.get("text") or "").split()
    rr = froom.remote(words[1]) if len(words) > 1 and not _room(words[1]) else None
    if rr is not None:  # muting is part of the membership, kept by the home bot
        key, sname = sender_key(mc, msg)
        if key:
            froom.forward(rr, "mute", key, sname, arg=words[2] if len(words) > 2 else None)
        return []  # the home bot answers
    uid = sender_uid(mc, msg)
    if uid is None or len(words) < 2:
        return "mute ROOM 2h|1d|off"
    return rooms.mute(db, uid, words[1], words[2] if len(words) > 2 else None)


async def cmd_radd(mc: MeshCore, msg: dict) -> str:
    """radd NAME: create a room here (or reopen a closed one). Owner."""
    words = (msg.get("text") or "").split()
    if len(words) != 2:
        return "radd NAME (a-z 0-9 _ -, up to 20)"
    if mc is not None:  # room names mustn't clash with channel names
        await load_channels(mc)
    return rooms.create(db, words[1], sender_uid(mc, msg), msg.get("_sender_name", "owner"),
                        list(_channels.values()))


async def cmd_rdel(mc: MeshCore, msg: dict) -> str:
    words = (msg.get("text") or "").split()
    if len(words) != 2:
        return "rdel ROOM (closes it; radd ROOM reopens it)"
    return rooms.close(db, words[1], msg.get("_sender_name", "owner"))


async def cmd_rpw(mc: MeshCore, msg: dict) -> str:
    words = (msg.get("text") or "").split()
    if len(words) != 3:
        return "rpw ROOM <password> (one word), or rpw ROOM - to remove it"
    if _remote_admin(mc, msg, words, 1):
        return []
    return rooms.set_password(db, words[1], words[2], msg.get("_sender_name", "owner"))


def _remote_admin(mc: MeshCore, msg: dict, words: list[str], at: int) -> bool:
    """Room admin for a shared room at another bot: send it there (the home
    bot checks the sender owns that room and answers). True if sent."""
    if len(words) <= abs(at) or _room(words[at]) is not None:
        return False
    rr = froom.remote(words[at])
    if rr is None:
        return False
    key, sname = sender_key(mc, msg)
    if not key:
        return False
    w = list(words)
    w[at] = rr["name"]
    froom.forward(rr, "admin", key, sname, words=w)
    return True


async def cmd_rset(mc: MeshCore, msg: dict) -> str:
    words = (msg.get("text") or "").split()
    if len(words) == 4 and _remote_admin(mc, msg, words, 1):
        return []
    if len(words) != 4:
        return "rset ROOM invite|readonly|federate on|off"
    if words[2].lower() == "federate":
        return froom.set_federate(words[1], words[3], msg.get("_sender_name", "owner"))
    return rooms.set_flag(db, words[1], words[2], words[3], msg.get("_sender_name", "owner"))


async def cmd_kick(mc: MeshCore, msg: dict) -> str:
    """kick NAME ROOM: remove someone from a room (they may rejoin; ban to stop that)."""
    words = (msg.get("text") or "").split()
    if len(words) >= 3 and _remote_admin(mc, msg, words, -1):
        return []
    if len(words) < 3 or _room(words[-1]) is None:
        return "kick NAME ROOM"
    p, err = profiles.pick(db, " ".join(words[1:-1]))
    if err:
        return err
    return rooms.leave(db, p[0], words[-1], msg.get("_sender_name", "owner"))


def lxmf_wording(msg: dict, reply: str) -> str:
    """Playback replies count MeshCore DMs and airtime; over LXMF the
    parts go as one message."""
    if not msg.get("_lxmf"):
        return reply
    reply = re.sub(r", \d+ msgs? ~\d+ ?(?:s|min)", ", as one message", reply)
    return reply.replace(". stop to cancel", "")


async def _room_playback(mc: MeshCore, msg: dict, mode: str, r: dict, words: list[str]) -> str:
    pubkey, name = sender_key(mc, msg)
    if not pubkey or db.state is None:
        return "Can't queue playback for you (unknown contact or no database)."
    uid = engine.user_id(pubkey, name)
    err, dms, rid, reply = rooms.playback_plan(db, r, uid, msg.get("_role", "user"), mode, words, MAX_REPLY)
    if err:
        return err
    if not engine.enqueue_many(pubkey, name, dms, "playback", request_id=rid):
        return "Playback couldn't be queued (database problem, see listener.log)"
    log(f"   playback {mode} {r['name']} for {name}: {len(dms)} DMs")
    return lxmf_wording(msg, reply)


# --- STATREP (statrep.py; spec section 22.5a-22.6) ------------------------------

def _sr_via(msg: dict) -> str:
    return "lxmf" if msg.get("_lxmf") else "mesh"


async def cmd_st(mc: MeshCore, msg: dict) -> str:
    """st g|y|r a few words: a STATREP's required two in one DM."""
    uid = sender_uid(mc, msg)
    if uid is None:
        return "STATREPs need the database and your full contact (send an advert)."
    return statrep.quick(db, uid, (msg.get("text") or "").split()[1:], _sr_via(msg))


async def cmd_ok(mc: MeshCore, msg: dict) -> str:
    """ok [a few words]: st g."""
    uid = sender_uid(mc, msg)
    if uid is None:
        return "STATREPs need the database and your full contact (send an advert)."
    return statrep.quick(db, uid, ["g"] + (msg.get("text") or "").split()[1:], _sr_via(msg))


async def cmd_statrep(mc: MeshCore, msg: dict) -> str | list[str]:
    """statrep | statrep same | statrep 1y 3g | statrep me | statrep NAME [n]"""
    uid = sender_uid(mc, msg)
    if uid is None:
        return "STATREPs need the database and your full contact (send an advert)."
    words = (msg.get("text") or "").split()[1:]
    via = _sr_via(msg)
    if not words:
        return statrep.start(db, uid, via)
    w0 = words[0].lower()
    if w0 == "same":
        return statrep.same(db, uid, via)
    if w0 == "call":
        if msg.get("_role") != "owner":
            return "statrep call is for owners."
        return statrep.call(db, words[1:], msg.get("_sender_name", "owner"))
    if re.fullmatch(r"\d+[a-z]+", w0):
        return statrep.by_number(db, uid, words, via)
    full = statrep.may_see_details(db, uid, msg.get("_role", "guest"))
    if w0 == "me":
        return pack_bar(statrep.detail(db, uid, int(words[1]) if len(words) > 1 and words[1].isdigit() else 1, True))
    n = int(words[-1]) if len(words) > 1 and words[-1].isdigit() else 1
    p, err = profiles.pick(db, " ".join(words[:-1] if n > 1 or words[-1] == "1" else words))
    if err:
        return err
    return pack_bar(statrep.detail(db, p[0], n, full))


async def cmd_statreps(mc: MeshCore, msg: dict) -> list[str]:
    """statreps [all|missing]: who is red, yellow, green (short form)."""
    if db.state is None:
        return ["No database."]
    a = (msg.get("text") or "").split()[1:]
    if a and a[0].lower() == "missing":
        uid = sender_uid(mc, msg)
        if not statrep.may_see_details(db, uid, msg.get("_role", "guest")):
            return ["statreps missing is for owners and the statrep tag."]
        miss = statrep.missing(db)
        if not miss:
            return ["Everyone expected has reported."]
        head = "Not since the call:" if statrep.call_open(db) else "No current STATREP:"
        return ["\n".join([head] + miss)] if msg.get("_lxmf") else pack_lines([head] + miss)
    lx = bool(msg.get("_lxmf"))
    parts = statrep.summary(db, show_green=bool(a and a[0].lower() == "all"), lxmf=lx)
    return ["\n".join(parts)] if lx else pack_lines(parts)


async def _tag(msg: dict, on: bool) -> str:
    words = (msg.get("text") or "").split()
    if len(words) < 3:
        return f"{'tag' if on else 'untag'} NAME TAG (e.g. tag bob statrep: sees full STATREPs)"
    p, err = profiles.pick(db, " ".join(words[1:-1]))
    if err:
        return err
    return statrep.tag(db, p[0], p[1], words[-1], msg.get("_sender_name", "owner"), on)


async def cmd_tag(mc: MeshCore, msg: dict) -> str:
    return await _tag(msg, True)


async def cmd_untag(mc: MeshCore, msg: dict) -> str:
    return await _tag(msg, False)


async def cmd_tags(mc: MeshCore, msg: dict) -> list[str]:
    if db.state is None:
        return ["No database."]
    return ["\n".join(statrep.tag_list(db))] if msg.get("_lxmf") else pack_lines(statrep.tag_list(db))


async def cmd_news(mc: MeshCore, msg: dict) -> list[str]:
    """news | news N: the group's news headlines (pinned first), or one post
    (spec 25). Members-only posts: users and owners only."""
    if db.state is None:
        return ["No database."]
    members = msg.get("_role") in ("user", "owner")
    a = (msg.get("text") or "").split()[1:]
    if a and a[0].isdigit():
        lines = news.mesh_one(db, int(a[0]), members)
        if lines is None:
            return [f"No news {a[0]}. news lists them."]
    else:
        lines = news.mesh_list(db, members)
    return ["\n".join(lines)] if msg.get("_lxmf") else news.chunks(lines, MAX_REPLY)


# --- Web accounts (webauth.py; spec 22.8) --------------------------------------

async def cmd_webinvite(mc: MeshCore, msg: dict) -> str:
    """webinvite NAME (owner): make NAME a web account; they get a setup code by DM."""
    words = (msg.get("text") or "").split()
    if len(words) < 2:
        return "webinvite NAME: they get a setup code by DM and make their own username and password."
    if db.state is None:
        return "No database."
    p, err = profiles.pick(db, " ".join(words[1:]))
    if err:
        return err
    if webauth.role(db, p[0]) == "blocked":
        return f"{p[1]} is blocked."
    how = webauth.invite(db, p[0], msg.get("_sender_name", "owner"))
    if how == "active":
        return f"{p[1]} already has a web account ({webauth.account(db, p[0])['username']})."
    r = webauth.deliver_code(db, engine, p[0], "setup", fed)
    if not r["ok"]:  # the owner gets the code to pass on themselves
        return (f"{p[1]} invited: code {r['code']} (24 h). {r['note']}")[:MAX_REPLY]
    return (f"Invited {p[1]}: code {r['code']} (24 h) sent {r['how']}. {r['note']}").strip()[:MAX_REPLY]


async def cmd_web(mc: MeshCore, msg: dict) -> list[str] | str:
    """web: a fresh setup code (invited) or where to sign in; web reset: a reset code."""
    if db.state is None:
        return "No database."
    uid = sender_uid(mc, msg)
    if uid is None:
        return "I need your full contact first: send an advert."
    a = webauth.account(db, uid)
    if a is None:
        return "No web account. Ask an owner (they send webinvite with your name)."
    if a["state"] == "disabled":
        return "Your web account is turned off. Ask an owner."
    want_reset = (msg.get("text") or "").lower().split()[1:2] == ["reset"]
    if a["state"] == "invited" or not a["username"]:
        ok, note = webauth.send_code(db, engine, uid, "setup", fed)
        return [] if ok else note
    if want_reset:
        ok, note = webauth.send_code(db, engine, uid, "reset", fed)
        return [] if ok else note
    return (f"Web account {a['username']}: sign in at {webauth.base_url(db)}"
            + ("" if db.get("web", "url") else " (home network)") + ". Forgot the password? web reset")[:MAX_REPLY]


async def cmd_webcode(mc: MeshCore, msg: dict) -> str:
    """webcode NAME (owner): a one-off sign-in code for NAME, to give them by voice."""
    words = (msg.get("text") or "").split()
    if len(words) < 2:
        return "webcode NAME: a one-off sign-in code for them (10 min), when their own can't arrive."
    if db.state is None:
        return "No database."
    p, err = profiles.pick(db, " ".join(words[1:]))
    if err:
        return err
    a = webauth.account(db, p[0])
    if a is None or a["state"] != "active":
        return f"{p[1]} has no web account in use (webinvite {p[1]})."
    code = webauth.new_code(db, p[0], "login")
    webauth._event(db, "one-off code made", p[0], by=msg.get("_sender_name", "owner"))
    return webauth.code_text(db, "oneoff", code, p[1])[:MAX_REPLY]


def statrep_answering(mc: MeshCore | None, msg: dict, word: str) -> int | None:
    """users.id if this DM is an answer in the sender's STATREP conversation."""
    if db.state is None or (word in COMMANDS and word not in statrep.STOP):
        return None
    uid = sender_uid(mc, msg)
    return uid if statrep.session(db, uid) else None


def statrep_reminder(mc: MeshCore | None, msg: dict, word: str) -> str | None:
    if db.state is None or word in STATREP_COMMANDS:
        return None
    try:
        return statrep.reminder(db, sender_uid(mc, msg))
    except Exception as exc:
        log(f"statrep reminder error: {exc}")
        return None


# --- Profile commands (profiles.py; spec section 14) ---------------------------

def pack_bar(parts: list[str]) -> list[str]:
    """Join parts with ' | ' into as few replies of <= MAX_REPLY as fit."""
    out, cur = [], ""
    for p in parts:
        p = p[:MAX_REPLY]
        if cur and len(cur) + 3 + len(p) <= MAX_REPLY:
            cur += " | " + p
        else:
            if cur:
                out.append(cur)
            cur = p
    return out + ([cur] if cur else [])


def pack_lines(parts: list[str]) -> list[str]:
    """One part per line, as many lines per reply as fit in MAX_REPLY bytes
    (a new line costs 1 byte where ' | ' costs 3). A part too long for one
    reply is cut at a character boundary."""
    def nbytes(t: str) -> int:
        return len(t.encode("utf-8"))
    out, cur = [], ""
    for p in parts:
        if nbytes(p) > MAX_REPLY:
            p = p.encode("utf-8")[:MAX_REPLY - 3].decode("utf-8", "ignore") + "..."
        if cur and nbytes(cur) + 1 + nbytes(p) <= MAX_REPLY:
            cur += "\n" + p
        else:
            if cur:
                out.append(cur)
            cur = p
    return out + ([cur] if cur else [])


def sender_key(mc: MeshCore | None, msg: dict) -> tuple[str, str]:
    """(key, name) of whoever sent this: the MeshCore public key, or
    'lxmf:<address>' for LXMF senders (users.addr). ('', name) if unknown."""
    if msg.get("_lxmf"):
        return LXMF_PREFIX + msg["_lxmf"], msg.get("_sender_name") or msg["_lxmf"][:12]
    prefix = msg.get("pubkey_prefix", "")
    contact = mc.get_contact_by_key_prefix(prefix) if mc is not None else None
    pubkey = (contact or {}).get("public_key", "")
    return (pubkey if len(pubkey) == 64 else ""), (contact or {}).get("adv_name", prefix)


def sender_uid(mc: MeshCore | None, msg: dict) -> int | None:
    """users.id of whoever sent this (None without a DB or full key)."""
    key, name = sender_key(mc, msg)
    if db.state is None or not key:
        return None
    return engine.user_id(key, name)


def _args(msg: dict, n: int) -> list[str]:
    """The words after the command, the last one taking the rest."""
    return (msg.get("text") or "").split(maxsplit=n)[1:]


async def _profile(mc: MeshCore, msg: dict, fn) -> str | list[str]:
    uid = sender_uid(mc, msg)
    if uid is None:
        return "Profiles need the database and your full contact (send an advert)."
    try:
        return fn(uid)
    except Exception as exc:
        log(f"profile error: {exc}")
        return "Couldn't do that (database problem, see listener.log)"


async def cmd_me(mc: MeshCore, msg: dict) -> list[str]:
    return await _profile(mc, msg, lambda uid: pack_bar(
        profiles.me(db, uid, msg.get("_role", "user"))))


async def cmd_fields(mc: MeshCore, msg: dict) -> list[str]:
    a = _args(msg, 1)
    return pack_bar(profiles.list_fields(db, a[0] if a else None)) if db.state else "No database."


async def cmd_set(mc: MeshCore, msg: dict) -> str:
    a = _args(msg, 2)
    if len(a) < 2:
        return "set FIELD VALUE, e.g. set call KA0XXX. fields lists them."
    who = msg.get("_sender_name", "")
    return await _profile(mc, msg, lambda uid: profiles.set_field(db, uid, a[0], a[1], who))


async def cmd_clear(mc: MeshCore, msg: dict) -> str:
    a = _args(msg, 1)
    if not a:
        return "clear FIELD, or clear all"
    who = msg.get("_sender_name", "")
    return await _profile(mc, msg, lambda uid: profiles.clear(db, uid, a[0].strip(), who))


async def cmd_vis(mc: MeshCore, msg: dict) -> str:
    a = _args(msg, 2)
    if len(a) < 2:
        return "vis FIELD private|local|shared (private = only you and the owner)"
    return await _profile(mc, msg, lambda uid: profiles.visibility(db, uid, a[0], a[1].strip()))


async def cmd_share(mc: MeshCore, msg: dict) -> str:
    a = _args(msg, 1)
    w = a[0].split() if a else []
    if w and w[0].lower() in ("location", "loc"):
        return await share_location(mc, msg, w[1:])
    return await _profile(mc, msg, lambda uid: profiles.share(db, uid, a[0].strip() if a else ""))


async def share_location(mc: MeshCore, msg: dict, w: list[str]) -> str:
    """share location everyone|searchteam|off: who may find you with where
    (spec 26.11). Owners: share location NAME everyone|searchteam|off (for
    now, owner's answer 2026-12-12: needed for debugging)."""
    by = msg.get("_sender_name") or "?"
    if len(w) >= 2 and msg.get("_role") == "owner":
        p, err = profiles.pick(db, " ".join(w[:-1]))
        if err:
            return err
        out = places.set_sharing(db, p[0], p[1], w[-1], f"{by} (owner)")
        db.event("tag", "sys", peer_name=p[1], text=out, info={"by": by})
        return out
    uid = asker_uid(mc, msg)
    if uid is None:
        return "Location sharing needs your full contact (send an advert)."
    name = (db.state.execute("SELECT name FROM users WHERE id = ?", (uid,)).fetchone() or [by])[0]
    out = places.set_sharing(db, uid, name, w[0] if w else "", by)
    if w:
        db.event("tag", "sys", peer_name=name, text=out, info={"by": by})
    return out.replace(f" for {name}: ", ": ").replace("find them", "find you")


async def cmd_whois(mc: MeshCore, msg: dict) -> str:
    a = _args(msg, 1)
    if not a:
        return "whois NAME"
    role = msg.get("_role", "user")
    return await _profile(mc, msg, lambda uid: profiles.whois(db, a[0], uid, role))


async def cmd_forget(mc: MeshCore, msg: dict) -> str:
    words = (msg.get("text") or "").lower().split()[1:]
    if not words or words[0] != "me":
        return "forget me: delete your profile, alias and memberships"
    who = msg.get("_sender_name", "")
    return await _profile(mc, msg, lambda uid: profiles.forget(
        db, uid, words[1:2] == ["yes"], who))


async def cmd_user(mc: MeshCore, msg: dict) -> list[str] | str:
    a = _args(msg, 1)
    if not a:
        return "user NAME: everything about someone"
    return pack_bar(profiles.user_full(db, a[0])) if db.state else "No database."


async def cmd_setinfo(mc: MeshCore, msg: dict) -> str:
    """setinfo NAME FIELD VALUE|-  (owner)"""
    words = (msg.get("text") or "").split()[1:]
    known = profiles.fields(db)
    i = next((i for i, w in enumerate(words) if i and w.lower() in known), None)
    if i is None or i + 1 >= len(words):
        return "setinfo NAME FIELD VALUE (or - to clear). fields lists them."
    p, err = profiles.pick(db, " ".join(words[:i]))
    if err:
        return err
    who = msg.get("_sender_name", "owner")
    value = " ".join(words[i + 1:])
    try:
        if value == "-":
            return f"{p[1]}: " + profiles.clear(db, p[0], words[i], who)
        return f"{p[1]}: " + profiles.set_field(db, p[0], words[i], value, who)
    except Exception as exc:
        log(f"profile error: {exc}")
        return "Couldn't do that (database problem, see listener.log)"


async def _playback(mc: MeshCore, msg: dict, mode: str) -> str:
    """last / days: replay a channel to the sender by DM (spec section 13)."""
    pubkey, name = sender_key(mc, msg)
    if not pubkey or db.state is None:
        return "Can't queue playback for you (unknown contact or no database)."
    words = (msg.get("text") or "").split()[1:]
    if words and find_channel(words[0]) is None and _room(words[0]):
        return await _room_playback(mc, msg, mode, _room(words[0]), words)
    rr = froom.remote(words[0]) if words and find_channel(words[0]) is None else None
    if rr is not None:  # a shared room at another bot: it plays it back through us
        froom.forward(rr, mode, pubkey, name, words=words[1:])
        return []
    uid = engine.user_id(pubkey, name)
    plan = playback.request(db, mode=mode, words=(msg.get("text") or "").split()[1:],
                            find_channel=find_channel, role=msg.get("_role", "user"),
                            user_id=uid, max_bytes=MAX_REPLY)
    if plan.messages:
        rid = playback.record(db, uid, plan)
        if not engine.enqueue_many(pubkey, name, plan.messages, "playback", request_id=rid):
            return "Playback couldn't be queued (database problem, see listener.log)"
        log(f"   playback {mode} {plan.channel} for {name}: {plan.shown} lines in "
            f"{len(plan.messages)} DMs")
    return lxmf_wording(msg, plan.reply)


async def cmd_last(mc: MeshCore, msg: dict) -> str:
    return await _playback(mc, msg, "last")


async def cmd_days(mc: MeshCore, msg: dict) -> str:
    return await _playback(mc, msg, "days")


async def cmd_stop(mc: MeshCore, msg: dict) -> str:
    """stop: cancel the rest of my playback."""
    n = engine.cancel(sender_key(mc, msg)[0], "playback")
    return f"Stopped: {n} playback message(s) cancelled." if n else "No playback to stop."


async def cmd_queue(mc: MeshCore, msg: dict) -> str | list[str]:
    """queue: what's waiting to be sent, per person; who is parked."""
    rows = engine.summary()
    if not rows:
        return "Queue empty: nothing waiting."
    items = []
    for name, queued, inflight, parked_msgs, person_parked in rows:
        n = queued + inflight + parked_msgs
        flag = " (parked)" if person_parked else (" (sending)" if inflight else "")
        items.append(f"{name} {n}{flag}")
    tail = " - unpark NAME to retry now" if any(r[4] for r in rows) else ""
    return pack(items, "Waiting: ", tail)


async def cmd_peers(mc: MeshCore, msg: dict) -> list[str]:
    """peers: other RoboCore bots this one talks to (federation)."""
    return pack_bar(fed.listing()) if db.state else ["No database."]


async def cmd_peer(mc: MeshCore, msg: dict) -> str:
    """peer add TAG <LXMF address> | peer del TAG | peer places TAG [on|off]  (owner)"""
    a = (msg.get("text") or "").split()[1:]
    by = msg.get("_sender_name", "?")
    if db.state is None:
        return "No database."
    if len(a) == 3 and a[0].lower() == "add":
        return fed.add_peer(a[1], a[2], by)
    if len(a) == 2 and a[0].lower() in ("del", "rm", "remove"):
        return fed.del_peer(a[1], by)
    if len(a) == 3 and a[0].lower() == "places" and a[2].lower() in ("on", "off", "yes", "no"):
        return fed.set_share_places(a[1], a[2].lower() in ("on", "yes"), by)
    if len(a) == 2 and a[0].lower() == "places":
        p = fed.peer(a[1])
        return f"Places shared with {p['tag']}: {'on' if fed.share_places(p) else 'off'}" if p else f"No peer '{a[1][:20]}'."
    return "peer add TAG <LXMF address> | peer del TAG | peer places TAG on|off. peers lists them."


async def cmd_group(mc: MeshCore, msg: dict) -> str:
    """group | group set NAME | group leave  (Pi owner): this bot's federation
    group (backlog B1). Joining a group happens by peering with a member.
    group owners | group owner add|del NAME  (owners): owners on every bot
    of the group (F2). group merge [yes]: the one-time merge of the
    bots' people (dry run first)."""
    a = (msg.get("text") or "").split()[1:]
    by = msg.get("_sender_name", "?")
    me = msg.get("_lxmf") and (LXMF_PREFIX + lxmfq.addr(msg["_lxmf"])) or msg.get("pubkey_prefix", "")
    if db.state is None:
        return "No database."
    if not a:
        gos = folk.group_owners()
        return (fed.group_text() + (f" Group owners: {', '.join(n for n, _ in gos)}." if gos else ""))[:MAX_REPLY]
    sub = a[0].lower()
    if sub in ("set", "leave") and not pi_owner(me):
        return "Only this bot's own owners put it in a group or take it out."
    if len(a) == 2 and sub == "set":
        return fed.set_group(a[1], by)
    if len(a) == 1 and sub == "leave":
        return fed.leave_group(by)
    if len(a) == 1 and sub == "owners":
        gos = folk.group_owners()
        return ("Group owners: " + ", ".join(n for n, _ in gos) + "." if gos else
                "No group owners yet. A Pi owner names the first: group owner add NAME")[:MAX_REPLY]
    if len(a) >= 3 and sub == "owner" and a[1].lower() in ("add", "del"):
        hits = find_people(mc, " ".join(a[2:]), known=True)  # anyone this bot knows, radio or not
        if len(hits) != 1:
            return (f"More than one: {', '.join(n + ' ' + k.removeprefix(LXMF_PREFIX)[:8] for k, n in hits[:4])}."
                    f" Use a key prefix." if hits else f"No one called {' '.join(a[2:])[:20]} here.")[:MAX_REPLY]
        key, name = hits[0]
        return folk.set_group_owner(key, name, a[1].lower() == "add", folk.is_group_owner(me),
                                    pi_owner(me), by)[:MAX_REPLY]
    if sub == "merge" and len(a) == 1:
        to = msg.get("_lxmf") and (LXMF_PREFIX + lxmfq.addr(msg["_lxmf"])) or (db.state.execute(
            "SELECT pubkey FROM users WHERE pubkey LIKE ?", ((msg.get("pubkey_prefix") or "-").lower() + "%",)
        ).fetchone() or [None])[0]
        return folk.merge_dry_run((lambda text: engine.enqueue(to, by, text[:MAX_REPLY], "report")) if to else
                                  (lambda text: tell_owners(text)))[:MAX_REPLY]
    if sub == "merge" and len(a) == 2 and a[1].lower() == "yes":
        return folk.merge()[:MAX_REPLY]
    return "group | group owners | group owner add|del NAME | group merge [yes] | group set NAME | group leave"


async def cmd_sync(mc: MeshCore, msg: dict) -> str:
    """sync | sync audit [PEER] | sync full [PEER]  (owner): the group-wide
    change log (what this bot holds, what each peer lacks, the last audit
    with each, the last full sync; backlog B3 F1/F1a/F9); check a peer now;
    bring this bot up from a peer (no PEER: the first in the group by
    origin id; one that hasn't had a full sync itself says so)."""
    a = (msg.get("text") or "").split()[1:]
    if db.state is None:
        return "No database."
    if not a:
        st = fsync.status_text()
        aud = faudit.status()
        return (st + (" Audits: " + "; ".join(aud) + "." if aud else ""))[:MAX_REPLY]
    sub = a[0].lower()
    if sub not in ("audit", "full") or len(a) > 2:
        return "sync | sync audit [PEER] | sync full [PEER]"
    peers = fsync._peers()
    if len(a) == 2:
        p = fed.peer(a[1])
        if not p or not any(x["id"] == p["id"] for x in peers):
            return f"{a[1]}: not a peer in this bot's federation group."
        peers = [p]
    if not peers:
        return "No peers in this bot's federation group."
    if sub == "full" and len(a) == 1:   # one source is enough: the first by origin id
        peers = sorted(peers, key=lambda p: (db.state.execute("SELECT origin_id FROM bots WHERE id = ?",
                                                               (p["id"],)).fetchone() or [""])[0] or "")[:1]
    started, busy = [], []
    for p in peers:
        (started if faudit.start(p["id"], full=(sub == "full")) else busy).append(p["tag"])
    what = "Full sync from" if sub == "full" else "Audit with"
    out = (f"{what} {', '.join(started)} started; `sync` shows the result." if started else "")
    if busy:
        out += (" " if out else "") + f"Already running with {', '.join(busy)}."
    return out[:MAX_REPLY]


def tell_owners(text: str) -> str:
    """A note to every owner (federation group news, clock, ...): LXMF owners
    over Reticulum; MeshCore owners by this radio, or, on a bot without one,
    handed to the bot that heard them (marked "[Two] ..." so they know whose
    it is), or not at all if no bot can reach them (never left queued here
    for a radio this bot doesn't have). Returns how each went, for the log."""
    import webauth
    went = []
    for k in sorted(owner_keys()):  # key prefixes: the full key is in users
        row = db.state.execute("SELECT pubkey, name FROM users WHERE pubkey LIKE ?", (k.lower() + "%",)).fetchone() \
            if db.state is not None else None
        if not row:
            continue
        went.append(f"{row[1]} {webauth.notify(db, fed, engine, row[0], row[1], text, MAX_REPLY)}")
    n = tell_lxmf_owners(text)
    return ", ".join(went + ([f"{n} over Sideband"] if n else []))


async def cmd_unpark(mc: MeshCore, msg: dict) -> str:
    """unpark NAME: resume a parked person's messages now."""
    parts = (msg.get("text") or "").split(maxsplit=1)
    parked = engine.parked_people()
    if len(parts) < 2:
        if not parked:
            return "Nobody is parked."
        return "Parked: " + ", ".join(n for _, n, _ in parked) + ". unpark NAME"
    arg = parts[1].strip().lower()
    hits = [p for p in parked if p[1].lower() == arg or p[2].startswith(arg)] or         [p for p in parked if p[1].lower().startswith(arg)]
    if not hits:
        return f"'{parts[1][:20]}' isn't parked. Try: queue"
    if len(hits) > 1:
        return "More than one: " + ", ".join(f"{n} {k[:8]}" for _, n, k in hits)
    uid, name, _ = hits[0]
    n = engine.resume(uid, name, by=f"unparked by {msg.get('_sender_name', 'owner')}")
    return f"{name} resumed: {n} message(s) to send"


def owner_keys() -> set[str]:
    return {k for k in ALLOWED_SENDERS if k != "*"}


async def cmd_contacts(mc: MeshCore, msg: dict) -> str | list[str]:
    """contacts               -> count, kept, who'd be dropped next
       contacts tidy          -> make room now (keeps [contacts] free empty)
       contacts drop NAME     -> off the radio (still in the DB; put back when needed)
       contacts add NAME      -> back on the radio from the DB
       contacts keep NAME     -> never drop them; keep -NAME to undo; keep = list"""
    parts = (msg.get("text") or "").split(maxsplit=2)
    sub = parts[1].lower() if len(parts) > 1 else ""
    if db.state is None:
        return "Contacts need the database."
    cs = mc.contacts or {}
    limit = await contacts.max_contacts(mc, db)
    if sub == "":
        return contacts.summary(db, cs, limit, owner_keys())
    if sub == "tidy":
        gone = await contacts.tidy(mc, db, owner_keys(), log=log)
        now = f"Now {len(mc.contacts or {})}/{limit}."
        return pack(gone, f"Dropped {len(gone)}: ", ". " + now) if gone else f"Nothing to drop. {now}"
    if sub == "keep":
        pins = contacts.kept_names(db)
        if len(parts) < 3:
            return pack(pins, "Kept by you: ") if pins else "Nobody pinned. contacts keep NAME"
        arg = parts[2].strip()
        if arg.startswith("-"):
            low = arg[1:].lower()
            left = [p for p in pins if p.lower() != low]
            if len(left) == len(pins):
                return f"'{arg[1:][:20]}' isn't pinned."
            db.set("contacts", "keep", ", ".join(left), msg.get("_sender_name", "owner"))
            return f"{arg[1:]} unpinned (can be dropped again)."
        if arg.lower() in (p.lower() for p in pins):
            return f"{arg} is already pinned."
        db.set("contacts", "keep", ", ".join(pins + [arg]), msg.get("_sender_name", "owner"))
        return f"{arg} pinned: never dropped from the radio."
    if sub not in ("drop", "add") or len(parts) < 3:
        return "Usage: contacts [tidy | drop NAME | add NAME | keep NAME | keep -NAME]"
    hits = contacts.find(db, cs, parts[2])
    if sub == "drop":
        hits = [h for h in hits if h[2]]
    if not hits:
        return f"No contact '{parts[2][:20]}'" + (" on the radio." if sub == "drop" else " known.")
    if len(hits) > 1:
        return fit("More than one: " + ", ".join(f"{n} {k[:8]}" for k, n, _ in hits), MAX_REPLY)
    key, name, on = hits[0]
    if sub == "drop":
        kept, _ = contacts.plan(db, {key: cs[key]}, owner_keys())
        ok = await contacts.drop(mc, db, key, name, f"by {msg.get('_sender_name', 'owner')}")
        if not ok:
            return f"Couldn't drop {name} (see listener.log)."
        note = f" Note: {kept[key]}, so it comes back when I message them." if key in kept else ""
        return fit(f"{name} dropped from the radio.{note}", MAX_REPLY)
    if on:
        return f"{name} is already on the radio."
    rec = contacts._record(db, key)
    if rec is None or not await contacts.add(mc, db, rec, owner_keys(),
                                             f"by {msg.get('_sender_name', 'owner')}", log):
        return f"Couldn't add {name} (see listener.log)."
    return f"{name} is back on the radio ({len(mc.contacts or {})}/{limit})."


COMMANDS = {
    "ping": cmd_ping,
    "temp": cmd_temp,
    "status": cmd_status,
    "where": cmd_where,
    "advert": cmd_advert,
    "reboot": cmd_reboot,
    "channels": cmd_channels,
    "join": cmd_join,
    "leave": cmd_leave,
    "verify": cmd_verify,
    "addchan": cmd_addchan,
    "delchan": cmd_delchan,
    "info": cmd_info,
    "describe": cmd_describe,
    "allow": cmd_allow,
    "deny": cmd_deny,
    "block": cmd_block,
    "perms": cmd_perms,
    "airtime": cmd_airtime,
    "users": cmd_users,
    "post": cmd_post,
    "relay": cmd_relay,
    "re": cmd_re,
    "receipts": cmd_receipts,
    "rooms": cmd_rooms,
    "who": cmd_who,
    "use": cmd_use,
    "mute": cmd_mute,
    "radd": cmd_radd,
    "rdel": cmd_rdel,
    "rpw": cmd_rpw,
    "rset": cmd_rset,
    "kick": cmd_kick,
    "members": cmd_members,
    "member": cmd_member,
    "chanpw": cmd_chanpw,
    "ban": cmd_ban,
    "unban": cmd_unban,
    "bans": cmd_bans,
    "me": cmd_me,
    "fields": cmd_fields,
    "set": cmd_set,
    "clear": cmd_clear,
    "vis": cmd_vis,
    "share": cmd_share,
    "whois": cmd_whois,
    "forget": cmd_forget,
    "user": cmd_user,
    "setinfo": cmd_setinfo,
    "queue": cmd_queue,
    "contacts": cmd_contacts,
    "last": cmd_last,
    "days": cmd_days,
    "stop": cmd_stop,
    "unpark": cmd_unpark,
    "peers": cmd_peers,
    "st": cmd_st,
    "ok": cmd_ok,
    "statrep": cmd_statrep,
    "statreps": cmd_statreps,
    "news": cmd_news,
    "tag": cmd_tag,
    "untag": cmd_untag,
    "tags": cmd_tags,
    "web": cmd_web,
    "webinvite": cmd_webinvite,
    "webcode": cmd_webcode,
    "peer": cmd_peer,
    "group": cmd_group,
    "sync": cmd_sync,
    "help": cmd_help,
}


# ---------- LXMF (Reticulum) ----------
# lxmf_bot.py puts messages from LXMF addresses in the lxmf_queue table;
# this loop runs them through the same roles and commands as MeshCore DMs
# and puts the answers back for lxmf_bot to send. It runs whether or not
# the radio is connected; commands that need the radio say so.

# Commands that work over LXMF: all but `where` (needs a MeshCore contact's
# position) and `verify` (the code is posted in a MeshCore channel). What
# they queue (playback, room posts, relays, receipts) goes back over LXMF
# through the delivery engine.
LXMF_COMMANDS = {
    "ping", "temp", "status", "channels", "info", "help", "rooms", "who",
    "whois", "fields", "users", "describe", "advert", "reboot", "queue",
    "contacts", "members", "bans", "ban", "unban", "chanpw", "addchan",
    "delchan", "radd", "rdel", "rpw", "rset", "kick", "user", "setinfo",
    "unpark", "allow", "deny", "block", "perms", "member",
    "last", "days", "stop", "post", "use", "mute", "join", "leave",
    "relay", "re", "receipts", "me", "set", "clear", "vis", "share", "forget",
    "peers", "peer", "st", "ok", "statrep", "statreps", "tag", "untag", "tags", "news",
    "web", "webinvite", "webcode", "where", "group", "sync",
}
# ... and of those, the ones that don't need the radio connected
RADIO_FREE = {"sync", "group", "where", "ping", "temp", "help", "rooms", "who", "whois", "fields",
              "users", "describe", "queue", "members", "bans", "user", "rset",
              "rpw", "radd", "rdel", "chanpw", "setinfo",
              "last", "days", "stop", "post", "use", "mute", "join", "leave",
              "relay", "re", "receipts", "me", "set", "clear", "vis", "share", "forget",
              "allow", "deny", "block", "perms", "unpark", "ban", "unban", "kick", "member",
              "peers", "peer", "st", "ok", "statrep", "statreps", "tag", "untag", "tags", "news",
              "web", "webinvite", "webcode"}
LXMF_PREFIX = "lxmf:"  # msg["pubkey_prefix"] for LXMF senders (roles, own command lists)
_mc: MeshCore | None = None  # the connected radio, None while it's away


def lxmf_owners() -> set[str]:
    """LXMF addresses with owner rights: [lxmf] owner_address and [lxmf] owners."""
    out = {lxmfq.addr(a) for a in db.get_list("lxmf", "owners", [])}
    out.add(lxmfq.addr(db.get("lxmf", "owner_address") or ""))
    return {a for a in out if lxmfq.is_addr(a)}


def lxmf_role(peer: str) -> str:
    if peer in lxmf_owners() or folk.is_group_owner(LXMF_PREFIX + lxmfq.addr(peer)):
        return "owner"
    r = lxmfq.role(db.state, peer)
    if r == "blocked":
        return "blocked"
    return "user" if r in ("user", "admin", "owner") else "guest"


async def handle_lxmf(mc: MeshCore | None, row: dict) -> str | None:
    """One message from an LXMF address; returns the answer (None = ignored)."""
    peer, text = row["peer"], (row["text"] or "").strip()
    lxmfq.heard(db.state, peer, row.get("name"))
    name = row.get("name") or lxmfq.name_of(db.state, peer) or peer[:12]
    prefix = LXMF_PREFIX + peer
    log(f"<- {name} (lxmf {peer[:12]}): {redact(text)!r}")
    engine.heard(LXMF_PREFIX + peer)  # resumes their parked messages, if any
    fed.heard(LXMF_PREFIX + lxmfq.addr(peer), name, "rns-net")  # peers learn their name
    word = text.split()[0].lower() if text else ""
    if text.startswith(">") and len(text) > 1:
        word = "post"
    elif text.startswith("@") and len(text) > 1:
        word = "relay"
    db.count("cmd", "in", "lxmf", cmd_name(text))
    role = lxmf_role(peer)
    can = [c for c in commands_for(role, prefix) if c in LXMF_COMMANDS]
    if role == "blocked":
        log(f"   ignored: {name} is blocked")
        return None
    sr_msg = {"pubkey_prefix": prefix, "text": text, "_lxmf": peer, "_sender_name": name}
    sr_uid = statrep_answering(mc, sr_msg, word)
    if sr_uid is not None:  # an answer in their STATREP conversation
        try:
            reply = statrep.answer(db, sr_uid, text)
        except Exception as exc:
            reply = f"error: {exc}"
        return "\n".join(reply) if isinstance(reply, list) else reply
    if role == "guest":
        if word not in can:
            log(f"   ignored: {name} is a guest ('{word}' not public)")
            return None
        now = time.monotonic()
        if word not in STATREP_COMMANDS | WEB_COMMANDS and now - _public_reply_at.get(prefix, -1e9) < PUBLIC_COOLDOWN_S:
            log(f"   ignored: {word} from {name} again within {PUBLIC_COOLDOWN_S}s")
            return None
        _public_reply_at[prefix] = now
    global _msgs_since_boot, _msgs_since_report
    _msgs_since_boot += 1
    _msgs_since_report += 1
    msg = {"pubkey_prefix": prefix, "text": text, "_lxmf": peer,
           "_sender_name": name, "_role": role}
    if word not in COMMANDS and "post" in can and db.state is not None:
        uid = sender_uid(mc, msg)  # plain text with a current room posts there
        cur = rooms.current(db, uid) if uid else None
        if cur:
            word, msg["_room"] = "post", cur
    if word in can and mc is None and word not in RADIO_FREE:
        return f"'{word}' needs the radio, which isn't connected right now."
    try:
        if word in can:
            reply = await COMMANDS[word](mc, msg)
        elif word in COMMANDS and word not in LXMF_COMMANDS:
            reply = f"'{word}' works over MeshCore only for now. Try: help"
        elif word in COMMANDS:
            reply = (f"'{word}' is for this bot's own owners (its hardware). Try: help" if role == "owner"
                     else f"'{word}' is for the owner. Try: help")
        else:
            reply = f"Unknown '{word[:20]}'. Try: help"
    except Exception as exc:
        reply = f"error: {exc}"
    # LXMF has no 160-byte limit: the parts go out as one message
    reply = "\n".join(reply) if isinstance(reply, list) else reply
    nudge = statrep_reminder(mc, msg, word)
    return (reply + "\n" + nudge) if reply and nudge else reply


# ---------- talk from the web (spec 22.13) ----------
# The web pages queue posts in web_actions; this runs each one as if the
# person had sent it over the mesh and writes back the reply.

def _web_person(uid: int) -> dict | None:
    cur = db.state.execute("SELECT id, name, kind, pubkey, lxmf_hash FROM users WHERE id = ?", (uid,))
    row = cur.fetchone()
    return dict(zip([c[0] for c in cur.description], row)) if row else None


def _chan_slot(name: str) -> tuple[int | None, str]:
    """(radio slot, name as the radio has it) for a channel, or (None, name)."""
    return next(((i, n) for i, n in _channels.items() if n.lower() == (name or "").strip().lower()),
                (None, name))


async def run_web_action(mc: MeshCore | None, a: dict) -> tuple[str, str]:
    """One web request: (state, reply). state: done / refused / failed."""
    p = _web_person(a["user_id"])
    acct = webauth.account(db, a["user_id"]) if p else None
    if p is None or not acct or acct["state"] != "active":
        return "refused", "No web account."
    role = webauth.role(db, p["id"])
    if role not in ("owner", "user"):
        return "refused", "Posting from the web is for users (ask an owner: allow)."
    if a["kind"] == "locate":  # owner: ask someone's radio for its position (web Person page)
        if role != "owner":
            return "refused", "Only owners can ask for someone's position."
        if not places.may_find(db, p["id"], role, uid_of(a["target"])):
            return "refused", "They don't share their location with you."
        if mc is None:
            return "failed", "The radio isn't connected right now; try again later."
        contact = (mc.contacts or {}).get(a["target"])
        if contact is None:
            return "refused", "They aren't on the radio's contacts now, so the bot can't ask."
        if a["target"][:12] in _telemetry_pending:
            return "done", "Already asking their radio."
        _telemetry_pending.add(a["target"][:12])

        async def locate(c=contact, k=a["target"][:12]):
            try:
                await ask_position(mc, c)
            finally:
                _telemetry_pending.discard(k)
        asyncio.get_running_loop().create_task(locate())
        return "done", (f"Asked {contact.get('adv_name') or 'their'} radio. If it allows telemetry for the bot,"
                        " the position shows here in about 20 s (reload).")
    if a["kind"] == "read":  # a channel's lines for the web page, as `last` gives them
        idx, chan = _chan_slot(a["target"])
        if idx is None:
            return "refused", f"The bot isn't in a channel called {a['target'][:20]}."
        why = playback.may_play(db, chan, role, p["id"])
        if why:
            return "refused", why
        rows, _ = playback.fetch(db, chan, None, db.get_int("web", "channel_lines", 50))
        return "done", json.dumps([[ts, who or "?", mask_codes(text or "")] for ts, who, text in rows])
    key = p["pubkey"] if p["kind"] == "meshcore" else (LXMF_PREFIX + (p["lxmf_hash"] or "") if p["lxmf_hash"] else "")
    if not key:
        return "refused", "The bot doesn't know your radio or Sideband yet (send it a message first)."
    author = f"{p['name']} (web)"
    if a["kind"] in ("join", "leave"):  # rooms only; channels are joined over the mesh
        r, rr = _room(a["target"]), None if _room(a["target"]) else froom.remote(a["target"])
        if rr is not None:
            froom.forward(rr, a["kind"], key, p["name"], **({"pw": a["text"] or None} if a["kind"] == "join" else {}))
            if a["kind"] == "leave":
                db.state.execute("UPDATE users SET current_room_id = NULL WHERE id = ? AND current_room_id = ?",
                                 (p["id"], rr["id"]))
            return "done", (f"Asked {rr['tag']} to add you to {rr['label']}; its answer comes to you over the mesh."
                            if a["kind"] == "join" else f"Asked {rr['tag']} to take you out of {rr['label']}.")
        if r is None:
            return "refused", f"No room {a['target'][:20]}."
        if a["kind"] == "leave":
            reply = rooms.leave(db, p["id"], r["name"])
            return ("done" if reply.startswith("You left") else "refused"), reply
        reply, since = rooms.join(db, p["id"], role, r["name"], a["text"] or None)
        ok = reply.startswith("You're in")
        if ok:
            reply = reply.split(" Post:")[0] + "." + queue_catchup(r, p["id"], since)
        return ("done" if ok else "refused"), reply
    if a["kind"] == "room":
        reply, ok = room_post(key, p["id"], author, role, a["target"], a["text"])
        reply = "\n".join(reply) if isinstance(reply, list) else reply
        if ok:
            r = _room(a["target"])
            if r and not reply:
                seq = db.state.execute("SELECT next_seq - 1 FROM rooms WHERE id = ?", (r["id"],)).fetchone()[0]
                reply = f"Posted to {r['name']} #{seq}."
            return "done", reply or f"Sent to {a['target']} (its home bot posts it)."
        return "refused", reply
    # a channel: a radio broadcast, so more guarded than a room
    idx, chan = _chan_slot(a["target"])
    if idx is None:
        return "refused", f"The bot isn't in a channel called {a['target'][:20]}."
    if str(db.chan(chan, "web_post", "no")).strip().lower() not in YES:
        return "refused", f"Posting to {chan} from the web is off (an owner can turn it on)."
    kind = db.state.execute("SELECT kind FROM channels WHERE name = ? COLLATE NOCASE", (chan,)).fetchone()
    if kind and kind[0] == "private" and role != "owner" and not db.state.execute(
            "SELECT 1 FROM channel_members m JOIN channels c ON c.id = m.channel_id"
            " WHERE m.user_id = ? AND c.name = ? COLLATE NOCASE", (p["id"], chan)).fetchone():
        return "refused", f"{chan} is private: only its members post."
    text = f"{author}: {a['text']}"
    if len(text.encode("utf-8")) > CHAN_MAX:
        room = CHAN_MAX - len(f"{author}: ".encode("utf-8"))
        return "refused", f"Too long for a channel: {len(a['text'].encode('utf-8'))} bytes, at most {room}."
    now = int(time.time())
    per_hour = db.get_int("web", "chan_posts_per_hour", 10)
    gap = db.get_int("web", "chan_post_gap_s", 60)
    mine = webtalk.sent_by(db, p["id"], now - 3600)
    if len(mine) >= per_hour:
        return "refused", f"That's {per_hour} channel posts this hour; try again in {(mine[-1] + 3600 - now + 59) // 60} min."
    if mine and now - mine[0] < gap:
        return "refused", f"Wait {gap - (now - mine[0])} s between channel posts."
    last = webtalk.last_on(db, chan)
    cgap = db.chan_int(chan, "web_gap_s", 20)
    if last and now - last < cgap:
        return "refused", f"{chan} had a web post just now; try again in {cgap - (now - last)} s."
    if mc is None:
        return "failed", "The radio isn't connected right now; try again later."
    r = await mc.commands.send_chan_msg(idx, text)
    engine.spend(f"{_self_info.get('name') or 'bot'}: {text}")
    failed = r.type == EventType.ERROR
    log(f"-> [{chan}] {redact(text)!r} (web, {p['name']})" + (f"  (send failed: {r.payload})" if failed else ""))
    logged = db.chan_logged(chan)
    msglog("OUT", "chan", chan, "", text if logged else "",
           f"FAILED {r.payload}" if failed else f"sent (web, by {p['name']})",
           channel=chan, peer_name=p["name"], db_text=text if logged else None)
    if failed:
        return "failed", "The radio couldn't send it; try again."
    return "done", f"Sent to {chan}."


async def web_actions_step(mc: MeshCore | None) -> None:
    for a in webtalk.take(db):
        try:
            state, reply = await run_web_action(mc, a)
        except Exception as exc:
            log(f"web action {a['id']} error: {exc}")
            state, reply = "failed", "Something went wrong (see listener.log)."
        read = a["kind"] == "read" and state == "done"
        webtalk.finish(db, a["id"], state, reply, full=read)
        log(f"   web {a['kind']} {a['target'][:20]} by user {a['user_id']}: {state} "
            + (f"{len(json.loads(reply))} line(s)" if read else repr(reply[:80])))


async def console_step() -> None:
    """The owner's menu on the Pi (robomenu.py) asks for a sync here:
    [console] sync = "<id> audit|full PEER" -> runs `sync audit|full PEER`
    as the owner would over the mesh; the reply goes to [console]
    sync_result = "<id> <reply>". Only someone who can write this bot's
    database can ask (the menu runs as the Pi's user)."""
    req = (db.get("console", "sync") or "").strip()
    if not req:
        return
    db.unset("console", "sync", "listener (console)")
    rid, _, cmd = req.partition(" ")
    try:
        reply = await cmd_sync(None, {"text": "sync " + cmd})
    except Exception as exc:
        reply = f"error: {exc}"
    db.set("console", "sync_result", f"{rid} {reply}", "listener (console)")
    log(f"   console: sync {cmd!r}: {reply[:100]!r}")


async def lxmf_loop() -> None:
    """Answer LXMF messages from the queue (every second; settings every minute)."""
    last_settings = time.monotonic()
    last_web_tidy = 0.0
    if db.state is not None:
        try:
            webtalk.recover(db)  # web posts left half-done by a restart run again
        except Exception as exc:
            log(f"web actions recover error: {exc}")
    while True:
        try:
            clock_watch()
            if time.monotonic() - last_web_tidy > 300 and db.state is not None:
                last_web_tidy = time.monotonic()
                try:
                    webauth.tidy(db)  # old codes, sessions; code DMs blanked after a day
                    webtalk.tidy(db)  # web posts older than a day (they're in the log)
                    places.tidy(db)   # positions older than [places] keep_days
                except Exception as exc:
                    log(f"web tidy error: {exc}")
            if time.monotonic() - last_settings > 60:
                last_settings = time.monotonic()
                if _mc is None:  # advert_loop reloads them while the radio is up
                    load_settings()
            engine.lxmf_step()  # LXMF deliveries: results, then the next ones
            fed.step()          # other RoboCores: inbound, results, heartbeat, outbox
            if db.state is not None:
                await web_actions_step(_mc)  # posts people asked for on the web
                statrep_alerts()             # yellow/red reports filed here -> the statreps room
                await console_step()         # a sync the owner asked for in robomenu.py
            for row in lxmfq.take_in(db.state) if db.state is not None else []:
                try:
                    reply = await handle_lxmf(_mc, row)
                except Exception as exc:
                    reply = f"error: {exc}"
                if reply:
                    lxmfq.put_out(db.state, row["peer"], reply, reply_to=row["id"])
                    log(f"-> lxmf {row['peer'][:12]}: {reply[:120]!r}")
                else:
                    lxmfq.mark(db.state, row["id"], "done")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log(f"lxmf loop error: {exc}")
        await asyncio.sleep(1)


# ---------- Radio ----------

async def set_radio_clock(mc: MeshCore) -> None:
    if not ntp_synced():
        log("Pi clock not NTP-synced; leaving radio clock alone")
        return
    r = await mc.commands.set_time(int(time.time()))
    if r.type == EventType.ERROR:
        log(f"set_time failed: {r.payload}")
    else:
        log("radio clock set from Pi")


_contacts_at = 0.0


async def contacts_tick(mc: MeshCore) -> None:
    """Every [contacts] tidy_min minutes: keep free slots on the radio."""
    global _contacts_at
    every = db.get_int("contacts", "tidy_min", 10) * 60
    if every <= 0 or db.state is None or time.monotonic() - _contacts_at < every:
        return
    _contacts_at = time.monotonic()
    try:
        await contacts.tidy(mc, db, owner_keys(), log=log)
    except Exception as exc:
        log(f"contacts tidy error: {exc}")


async def advert_loop(mc: MeshCore) -> None:
    """Send a flood advert at startup and then every ADVERT_EVERY_S.
    Also re-reads the settings every minute."""
    global _last_advert
    while True:
        before = settings_text()
        load_settings()
        if settings_text() != before:
            log(f"settings changed: {settings_text()}")
        await contacts_tick(mc)
        due = _last_advert is None or time.monotonic() - _last_advert >= ADVERT_EVERY_S
        if due:
            r = await mc.commands.send_advert(flood=True)
            if r.type == EventType.ERROR:
                log(f"flood advert failed: {r.payload}")
                msglog("OUT", "advert", "(flood)", "", "", f"FAILED {r.payload}")
            else:
                msglog("OUT", "advert", "(flood)", "", "", "sent")
                _last_advert = time.monotonic()
                log(f"flood advert sent; next in {ADVERT_EVERY_S // 3600}h")
                await send_report(mc)
        await asyncio.sleep(60)


BOOT_ID_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "logs", "last_boot_id")


def boot_id() -> str:
    with open("/proc/sys/kernel/random/boot_id") as f:
        return f.read().strip()


def boot_time() -> datetime:
    with open("/proc/stat") as f:
        for line in f:
            if line.startswith("btime "):
                return datetime.fromtimestamp(int(line.split()[1]))
    return datetime.now()


async def send_reboot_notice(mc: MeshCore) -> None:
    """DM REPORT_TO once per boot (not when the listener is merely restarted)."""
    current = boot_id()
    try:
        with open(BOOT_ID_FILE) as f:
            if f.read().strip() == current:
                return
    except FileNotFoundError:
        pass

    text = (f"RoboCore-One rebooted: up since {boot_time():%Y-%m-%d %H:%M}, "
            f"CPU {cpu_temp_c():.1f}C")
    if not await send_dm(mc, REPORT_TO, text, "reboot-notice"):
        return  # try again on the next connect
    os.makedirs(os.path.dirname(BOOT_ID_FILE), exist_ok=True)
    with open(BOOT_ID_FILE, "w") as f:
        f.write(current)


async def send_report(mc: MeshCore) -> None:
    """DM the status report (with message counts) to REPORT_TO."""
    global _msgs_since_report
    text = f"Report: {await status_text(mc)}"[:MAX_REPLY]
    if await send_dm(mc, REPORT_TO, text, "report"):
        _msgs_since_report = 0


async def handle_message(mc: MeshCore, event) -> None:
    msg = event.payload
    prefix = msg.get("pubkey_prefix", "")
    text = (msg.get("text") or "").strip()
    contact = mc.get_contact_by_key_prefix(prefix)
    name = contact["adv_name"] if contact else prefix
    shown = redact(text)  # passwords never reach a log
    log(f"<- {name}: {shown!r}")
    info = f"snr={msg.get('SNR')} path_len={msg.get('path_len')} " \
           f"sent_at={msg.get('sender_timestamp')}"

    ev = {"snr": msg.get("SNR"), "path_len": msg.get("path_len"),
          "sender_ts": msg.get("sender_timestamp")}
    if contact:
        db.user_heard(contact.get("public_key", ""), name,
                      owner=prefix in ALLOWED_SENDERS)
    engine.heard(prefix)  # resumes their parked messages, if any
    if contact:
        fed.heard(contact.get("public_key", ""), name)  # peers learn who's near this bot
    word = text.split()[0].lower() if text else ""
    if text.startswith(">") and len(text) > 1:
        word = "post"  # >room text
    elif text.startswith("@") and len(text) > 1:
        word = "relay"  # @name text
    role = sender_role(prefix)
    can = commands_for(role, prefix)
    if role == "blocked":
        log(f"   ignored: {name} is blocked")
        msglog("IN", "ignored", name, prefix, shown, info + " (blocked)", **ev)
        return
    sr_uid = statrep_answering(mc, msg, word)
    if sr_uid is not None:
        word = "(statrep answer)"
    elif role == "guest":
        if word not in can:
            log(f"   ignored: {prefix} is a guest ('{word}' not public)")
            msglog("IN", "ignored", name, prefix, shown, info + " (guest)", **ev)
            return
        now = time.monotonic()
        if word not in STATREP_COMMANDS | WEB_COMMANDS and now - _public_reply_at.get(prefix, -1e9) < PUBLIC_COOLDOWN_S:
            log(f"   ignored: {word} from {prefix} again within {PUBLIC_COOLDOWN_S}s")
            msglog("IN", "ignored", name, prefix, shown, info + " (public cooldown)", **ev)
            return
        _public_reply_at[prefix] = now
    # The sender's app resends a DM when it misses our ACK; the copy has the
    # same sender timestamp and text. Answer only the first one.
    now = time.monotonic()
    for k in [k for k, t in _seen_msgs.items() if now - t > DUP_WINDOW_S]:
        del _seen_msgs[k]
    msg_id = (prefix, msg.get("sender_timestamp"), text)
    if msg_id in _seen_msgs:
        log("   duplicate (sender retry), ignored")
        msglog("IN", "dup", name, prefix, shown, info, **ev)
        return
    _seen_msgs[msg_id] = now
    msglog("IN", "cmd", name, prefix, shown, info,
           cmd=word if word.startswith("(") else cmd_name(text), **ev)

    global _msgs_since_boot, _msgs_since_report
    _msgs_since_boot += 1
    _msgs_since_report += 1

    if sr_uid is None and word not in COMMANDS and "post" in can and db.state is not None:
        uid = sender_uid(mc, msg)  # plain text with a current room posts there
        cur = rooms.current(db, uid) if uid else None
        if cur:
            word, msg["_room"] = "post", cur
    handler = COMMANDS.get(word) if word in can else None
    msg["_sender_name"] = name
    msg["_role"] = role
    try:
        if sr_uid is not None:
            reply = statrep.answer(db, sr_uid, text)
        elif handler:
            reply = await handler(mc, msg)
        elif word in COMMANDS:
            reply = (f"'{word}' is for this bot's own owners (its hardware). Try: help" if role == "owner"
                     else f"'{word}' is for the owner. Try: help")
        else:
            reply = f"Unknown '{word[:20]}'. Try: help"
    except Exception as exc:
        reply = f"error: {exc}"
    replies = reply if isinstance(reply, list) else [reply]
    if sr_uid is None:
        nudge = statrep_reminder(mc, msg, word)
        if nudge:
            replies = list(replies) + [nudge]
    # queued: sent in order, each after the previous one is ACKed
    for reply in replies:
        await send_dm(mc, prefix, reply, "reply", contact)


async def load_channels(mc: MeshCore) -> None:
    """Read the radio's channel names (never the secrets) into _channels."""
    global _channel_slots
    found: dict[int, str] = {}
    slots = 0
    for idx in range(MAX_CHANNELS):
        r = await mc.commands.get_channel(idx)
        if r.type == EventType.ERROR:
            break  # past the radio's last channel slot
        slots = idx + 1
        name = (r.payload.get("channel_name") or "").strip()
        if name:
            found[idx] = name
    changed = found != _channels or slots != _channel_slots
    _channels.clear()
    _channels.update(found)
    _channel_slots = slots
    for name in db.sync_channels(_channels):
        log(f"new channel {name}: logged={'yes' if db.chan_logged(name) else 'no'}")
    if changed:
        log(f"channels ({slots} slots): " +
            (", ".join(f"{i}={n}" for i, n in _channels.items()) or "none"))


async def run_once() -> None:
    """Connect, listen until the radio disconnects, then return."""
    mc = await MeshCore.create_serial(PORT, BAUD)
    if mc is None:
        raise ConnectionError(f"no radio on {PORT}")

    disconnected = asyncio.Event()

    async def on_msg(event):
        try:
            await handle_message(mc, event)
        except Exception as exc:
            log(f"handler error: {exc}")

    async def on_disconnect(event):
        disconnected.set()

    async def on_advert(event):
        """Log adverts the radio hears from known contacts (with location)."""
        try:
            key = event.payload.get("public_key", "")
            c = await fresh_contact(mc, key[:12]) if key else None
            name = c.get("adv_name", key[:12]) if c else key[:12]
            loc = ""
            if c and has_loc(c.get("adv_lat"), c.get("adv_lon")):
                loc = f"loc={c['adv_lat']:.5f},{c['adv_lon']:.5f}"
            if c:
                db.contact_heard(c)
                if (c.get("type") or 1) == contacts.CHAT:
                    places.record(db, key, c.get("adv_lat"), c.get("adv_lon"), "advert")
            if key:
                engine.heard(key)
                if c and (c.get("type") or 1) == contacts.CHAT:
                    fed.heard(key, name)
            log(f"advert heard from {name} {loc or 'no loc'}")
            msglog("IN", "advert", name, key[:12], "", loc or "no loc")
        except Exception as exc:
            log(f"advert handler error: {exc}")

    async def on_new_contact(event):
        """An advert the radio heard but didn't store: it's full (or set to
        add contacts manually). When full, make room and add the person."""
        try:
            c = dict(event.payload or {})
            key, name = c.get("public_key", ""), c.get("adv_name") or "?"
            if len(key) != 64:
                return
            db.contact_heard(c, on_radio=0)
            if (c.get("type") or 1) == contacts.CHAT:
                places.record(db, key, c.get("adv_lat"), c.get("adv_lon"), "advert")
            limit = await contacts.max_contacts(mc, db)
            full = len(mc.contacts or {}) >= limit
            want = str(db.get("contacts", "add_new", "yes")).strip().lower() in YES
            log(f"advert heard from {name} (not stored by the radio{', full' if full else ''})")
            if full and want and (c.get("type") or 1) == contacts.CHAT:
                await contacts.add(mc, db, c, owner_keys(), "new, radio was full", log)
            engine.heard(key)
            if (c.get("type") or 1) == contacts.CHAT:
                fed.heard(key, name)
        except Exception as exc:
            log(f"new contact handler error: {exc}")

    async def on_channel_msg(event):
        """Log channel (group) messages. They never run commands."""
        try:
            p = event.payload
            idx = p.get("channel_idx")
            chan = _channels.get(idx, f"ch{idx}")
            text = (p.get("text") or "").strip()
            info = f"snr={p.get('SNR')} path_len={p.get('path_len')} " \
                   f"sent_at={p.get('sender_timestamp')}"
            sender, body = split_sender(text)
            ev = {"channel": chan, "peer_name": sender, "snr": p.get("SNR"),
                  "path_len": p.get("path_len"),
                  "sender_ts": p.get("sender_timestamp")}
            db.channel_heard(chan)
            if db.chan_logged(chan):
                log(f"<- [{chan}] {text!r}")
                msglog("IN", "chan", chan, "", text, info, db_text=body, **ev)
            else:  # text stays in RAM only
                db.remember(chan, sender, body)
                log(f"<- [{chan}] {sender or '?'}: (not logged)")
                if db.get("logging", "unlogged", "meta") != "skip":
                    msglog("IN", "chan", chan, "", "", f"{info} not-logged",
                           db_text=None, **ev)
                else:  # nothing logged, but still counted (stats_daily, no text)
                    db.count("chan", "in", "meshcore", chan)
            word = body.split()[0].lower() if body.split() else ""
            if word == "!verify" and idx in _channels:
                asyncio.create_task(on_channel_verify(mc, chan, body))
            if word in CHAN_COMMANDS and idx in _channels:
                asyncio.create_task(chan_command(mc, idx, chan, sender, word))
        except Exception as exc:
            log(f"channel handler error: {exc}")

    async def on_ack(event):
        try:
            p = event.payload or {}
            code = p.get("code") or (event.attributes or {}).get("code")
            if code:
                engine.on_ack(code, p.get("trip_time"))
        except Exception as exc:
            log(f"ack handler error: {exc}")

    mc.subscribe(EventType.ACK, on_ack)
    mc.subscribe(EventType.CONTACT_MSG_RECV, on_msg)
    mc.subscribe(EventType.CHANNEL_MSG_RECV, on_channel_msg)
    mc.subscribe(EventType.ADVERTISEMENT, on_advert)
    mc.subscribe(EventType.NEW_CONTACT, on_new_contact)

    async def on_contacts_full(event):
        log("radio says its contact list is full")
        try:
            await contacts.tidy(mc, db, owner_keys(), need=1, log=log)
        except Exception as exc:
            log(f"contacts tidy error: {exc}")

    async def on_contact_deleted(event):
        k = (event.payload or {}).get("pubkey", "")
        if len(k) == 64:
            contacts.removed(mc, db, k)
            log(f"radio overwrote contact {k[:12]}")

    for name, fn in (("CONTACTS_FULL", on_contacts_full), ("CONTACT_DELETED", on_contact_deleted)):
        if hasattr(EventType, name):  # meshcore_py 2.3+
            mc.subscribe(getattr(EventType, name), fn)
    mc.subscribe(EventType.DISCONNECTED, on_disconnect)

    global _self_info
    _self_info = mc.self_info or {}
    radio_up()
    db.sync_radio(_self_info.get("name") or "radio", PORT, _self_info)
    try:  # the bot's own position: only for `where bot` (spec 26.8), shared with the group
        places.record(db, _self_info.get("public_key", ""), _self_info.get("adv_lat"),
                      _self_info.get("adv_lon"), "self")
        places.note_bot(db, fed.tag(), _self_info.get("adv_lat"), _self_info.get("adv_lon"))
    except Exception as exc:
        log(f"places: {exc}")

    adverts = sender = None
    global _mc
    try:
        await mc.ensure_contacts()
        contacts.sync(db, mc.contacts or {})
        engine.ensure_contact = lambda k: contacts.ensure(mc, db, k, owner_keys(), log)
        log(f"contacts on radio: {len(mc.contacts or {})}/{await contacts.max_contacts(mc, db)}")
        await set_radio_clock(mc)
        await load_channels(mc)
        await mc.start_auto_message_fetching()
        log(f"listening on {PORT} as {mc.self_info.get('name', '?')}")
        engine.on_room_done = on_room_done  # tell authors how their room posts went
        engine.on_relay = on_relay          # tell senders when a relay is held / delivered
        sender = asyncio.create_task(engine.run(mc))
        _mc = mc  # LXMF commands may use the radio now
        await send_reboot_notice(mc)
        adverts = asyncio.create_task(advert_loop(mc))
        await disconnected.wait()
        log("radio disconnected")
    finally:
        _mc = None
        engine.mc = None  # LXMF deliveries carry on; housekeeping moves to lxmf_step
        for task in (adverts, sender):
            if task is not None:
                task.cancel()
        await mc.disconnect()


# ---------- radio gone: tell the owners over Sideband (owner's ask 2026-12-10) ----------

_clock_bad_since: float | None = None    # monotonic time the clock was first seen unsynced
_clock_alerted = False
_clock_last: bool | None = None


def clock_watch(now: float | None = None) -> None:
    """Every second from lxmf_loop (clock.status() is cached for a minute):
    log when the clock becomes synced or not; if it stays unsynced for
    [bot] clock_alert_min (10; 0 = never), tell the owners once, and again
    when it's back. Group-wide changes (spec 23.3) wait for a synced clock."""
    global _clock_bad_since, _clock_alerted, _clock_last
    ok, why = clock.status()
    now = now if now is not None else time.monotonic()
    if ok != _clock_last:
        log(f"clock: {why}" + ("" if ok else "; shared (group-wide) changes wait for it"))
        _clock_last = ok
    if ok:
        if _clock_alerted:
            tell_owners(f"Clock synced again ({why}).")
        _clock_bad_since, _clock_alerted = None, False
        return
    if _clock_bad_since is None:
        _clock_bad_since = now
    wait = db.get_int("bot", "clock_alert_min", 10) if db.state is not None else 10
    if not _clock_alerted and wait > 0 and now - _clock_bad_since >= wait * 60:
        _clock_alerted = True
        me = _self_info.get("name") or db.get("lxmf", "display_name") or "the bot"
        tell_owners(f"{me}: clock not synced for {wait} min ({why}). Check its internet connection.")


_radio_down_since: float | None = None   # wall time the radio went away (None: up, or never had one)
_radio_alerted = False


def had_radio() -> bool:
    """This bot has had a radio (RoboCore-Two before its radio: no alerts)."""
    try:
        return bool(db.state.execute("SELECT count(*) FROM radios").fetchone()[0])
    except Exception:
        return False


def tell_lxmf_owners(text: str) -> int:
    """Queue a note to each LXMF owner ([lxmf] owner_address / owners);
    those go out over Reticulum, radio or not. Returns how many."""
    n = 0
    for a in sorted(lxmf_owners()):
        if engine.enqueue(LXMF_PREFIX + a, "owner", text[:MAX_REPLY], "report"):
            n += 1
    return n


def radio_down_check(now: float | None = None) -> None:
    """Called while the radio is away: after [bot] radio_down_alert_min
    (10; 0 = never) tell the owners once."""
    global _radio_down_since, _radio_alerted
    now = now or time.time()
    if _radio_down_since is None:
        _radio_down_since = now
    wait = db.get_int("bot", "radio_down_alert_min", 10)
    if _radio_alerted or wait <= 0 or now - _radio_down_since < wait * 60 or not had_radio():
        return
    me = _self_info.get("name") or db.get("lxmf", "display_name") or "the bot"
    text = (f"{me}: the radio has been gone {int((now - _radio_down_since) // 60)} min"
            f" (since {datetime.fromtimestamp(_radio_down_since):%m-%d %H:%M}). Still trying;"
            " check its USB cable. Sideband still works.")
    n = tell_lxmf_owners(text)
    _radio_alerted = True
    log(f"radio down alert: {n} owner(s) told over LXMF")
    db.event("system", "sys", text=f"radio gone since {_radio_down_since:.0f}: {n} owner(s) told", transport=None)


def radio_up() -> None:
    """The radio is back: if the owners were told it was gone, say so."""
    global _radio_down_since, _radio_alerted
    if _radio_alerted and _radio_down_since:
        mins = int((time.time() - _radio_down_since) // 60)
        me = _self_info.get("name") or "the bot"
        tell_lxmf_owners(f"{me}: the radio is back after {mins} min.")
        log(f"radio back after {mins} min: owners told")
    _radio_down_since, _radio_alerted = None, False


async def main() -> None:
    db.open()
    load_settings()
    log(f"settings: {settings_text()}")
    db.event("system", "sys", text="listener started", transport=None)
    log("waiting for Pi clock to sync (NTP)...")
    if not await wait_for_ntp():
        log("NTP not synced; continuing, but radio clock will not be trusted")

    engine.on_room_done = on_room_done  # tell authors how their room posts went
    engine.on_relay = on_relay          # tell senders when a relay is held / delivered
    lxmf_task = asyncio.create_task(lxmf_loop())  # LXMF commands, radio or not (kept referenced)
    # A missing radio (RoboCore-Two before it has one, or unplugged) is
    # retried every RECONNECT_DELAY_S but logged only when the problem
    # changes, and then once an hour.
    last_problem, last_logged = None, 0.0
    while True:
        try:
            await run_once()
            last_problem = None  # it was connected; a new problem is news
            radio_down_check()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            radio_down_check()
            problem = str(exc) or type(exc).__name__
            now = time.monotonic()
            if problem != last_problem or now - last_logged >= 3600:
                again = " (still)" if problem == last_problem else ""
                log(f"connection problem{again}: {problem}; retrying every {RECONNECT_DELAY_S}s, "
                    "logged again hourly")
                last_problem, last_logged = problem, now
        await asyncio.sleep(RECONNECT_DELAY_S)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
