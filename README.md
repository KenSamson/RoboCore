# RoboCore

A Raspberry Pi bot on a **MeshCore** LoRa mesh. The Pi (`RoboCore-One`)
drives a MeshCore companion radio over USB, answers commands sent as
direct messages, logs its channels to SQLite, and is growing into a
store-and-forward relay with rooms and Reticulum links between bots.

| Read | For |
|---|---|
| [docs/RoboCore-overview.pdf](docs/RoboCore-overview.pdf) | **the big picture** on 5 pages: two bots, MeshCore and LXMF, and how to message someone, use a shared room or a channel (built by `docs/make_overview_pdf.py`) |
| [docs/RoboCore-commands.pdf](docs/RoboCore-commands.pdf) | **every mesh command** with who may use it and examples (printable; built by `docs/make_command_reference.py`) |
| [docs/rooms-quick-guide.md](docs/rooms-quick-guide.md) | rooms on one page: `rooms`, `join`, `use`, shared rooms (`NAME@Bot`) |
| [docs/user-guide.md](docs/user-guide.md) | **using the bot**: private channels (Geeks), adding a new person, **permissions with examples**, commands, what's logged |
| [HANDOFF.md](HANDOFF.md) | **picking the project up**: current state, code map, settings, verified/untested, what's next |
| [docs/robocore-spec.md](docs/robocore-spec.md) | the design: config, channels, playback, users, rooms, relay, federation, databases |
| [SESSION_NOTES.md](SESSION_NOTES.md) | full history, learnings, commit list |
| [CLAUDE.md](CLAUDE.md) | notes for AI assistants: access, workflow, rules |
| [docs/new-pi-setup.md](docs/new-pi-setup.md) | **setting up another Pi** (e.g. RoboCore-Two) exactly like RoboCore-One, step by step; `bash check_setup.sh` checks a Pi |

## Hardware

- Raspberry Pi Zero 2 W, Raspberry Pi OS 64-bit (Debian 13), Python 3.13
- LoRa radio with MeshCore **companion** firmware (US band), node name
  **RoboCore-One**, on USB as `/dev/ttyACM0`

## Setup on the Pi

```bash
git clone https://github.com/KenSamson/RoboCore.git ~/RoboCore
cd ~/RoboCore
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
sudo bash systemd/install_service.sh     # robocore-listener service, sudo rules, logrotate
sudo bash systemd/install_rnsd.sh        # optional: Reticulum (rnsd) service
sudo bash systemd/install_lxmf.sh        # optional: LXMF bot service (after rnsd)
```

The listener creates its databases in `data/` on first start
(`db_init.py`). For `reboot` over the mesh, allow just that command
without a password:

```bash
echo 'radiomanalpha ALL=(root) NOPASSWD: /usr/sbin/reboot' | sudo tee /etc/sudoers.d/robocore-reboot
sudo chmod 440 /etc/sudoers.d/robocore-reboot && sudo visudo -cf /etc/sudoers.d/robocore-reboot
```

## The bot (`listener.py`)

Runs as the systemd service `robocore-listener` (starts at boot,
restarted 10 s after any crash). On start it waits for NTP, sets the
radio's clock, reads the radio's channels, sends a flood advert and DMs
a status report to the owner; it adverts again every 12 hours and sends
a "rebooted" notice after each Pi boot.

**Commands** (DM to RoboCore-One; who may use which is set per person —
see [user guide §4](docs/user-guide.md#4-permissions-owner)):

| Send | Reply | Who |
|---|---|---|
| `info` / `info <channel>` | channels and whether they're logged / one channel's description | everyone |
| `help` | the commands *you* can use | everyone |
| `ping` | `pong` | users |
| `temp` | Pi CPU temperature | users |
| `status` | uptime, load, memory, disk, temp, throttling, radio battery, message counts | users |
| `where` | your distance from the bot (advert position, then live telemetry if you allow it) | users |
| `channels` | the radio's channel slots | users |
| `advert` | flood advert now (not within 5 min of the last) | owner |
| `join <channel> [password]` / `leave <channel>` / `verify <channel>` | become a member of a channel (what lets the bot replay a private one to you) / stop / prove you hold a private channel's key by posting a code in it | users |
| `@NAME text`, `re text`, `receipts on\|off` | send someone a message through the bot (held while they're away, sent when they're heard; [user guide §7](docs/user-guide.md#7-messaging-someone-through-the-bot-relay)) | users |
| `rooms`, `join ROOM [pw]`, `>ROOM text`, `use ROOM\|-`, `who ROOM`, `mute ROOM 2h\|off`, `last/days ROOM`, `leave ROOM` | bot-hosted rooms: every post goes to each member by ACKed DM, held for people who are away | users (see the [user guide §6](docs/user-guide.md#6-rooms)) |
| `radd ROOM`, `rdel ROOM`, `rpw ROOM pw\|-`, `rset ROOM invite\|readonly on\|off`, `kick NAME ROOM`, `member add ROOM NAME [reader\|owner]` | room admin | owner |
| `addchan #name` / `delchan #name` | put a hashtag channel on the radio / remove it (an owner's `join #new` also adds it) | owner |
| `members <ch>`, `member add\|del <ch> <name>`, `chanpw <ch> <pw>\|-`, `ban <name> <ch>\|all [7d] [why]`, `unban <name> [<ch>]`, `bans` | membership admin | owner |
| `describe <channel> <text>` | set a channel's description (`-` clears it) | owner |
| `allow` / `deny` / `block <name>`, `perms <name> [cmd,cmd \| default]`, `users` | who may use what | owner |
| `last <channel> [N\|all]` / `days <channel> D [all]` / `stop` | replay a channel to you by DM, oldest first, `12/9 2:25p Alice: hi` per line, short lines packed per DM; 100 max unless you ask for more (up to 500); `stop` cancels the rest | users |
| `me`, `fields`, `set <field> <value>`, `clear <field>`/`all`, `vis <field> private`/`local`/`shared`, `share on`/`off`, `whois <name>`, `forget me` | your profile: optional info you choose to give (name, call, loc, gear, note); `whois` shows what others chose to make visible | users |
| `user <name>`, `setinfo <name> <field> <value>` | everything about someone (private fields too) / set or clear (`-`) a field for them | owner |
| `queue` / `unpark <name>` | DMs waiting to go out / resume a parked person now | owner |
| `contacts` (`tidy`, `drop NAME`, `add NAME`, `keep NAME`, `keep -NAME`) | the radio's contact list: how full, who's kept, who'd go next; the bot keeps 10 slots free by itself | owner |
| `reboot` | reboot the Pi after 10 s | owner |

In a channel, anyone can post **`!info`** (the channel's description and
whether it's logged) or **`!help`**; the bot answers in the channel, at
most once per channel per 5 minutes.

**Delivery engine** ([delivery.py](delivery.py)): every DM the bot sends
is queued in the state DB and sent **round-robin**: at most one packet per
1.5 s tick, one unacknowledged message per person (the next goes after
the ACK), up to 3 people waiting on an ACK at once, command replies
first. No ACK in 30 s → resend on the same route; 30 s more → reset the
path and resend flood-routed; 30 s more → `noack`, and the person is
**parked**: their messages wait until they're heard again (DM, advert,
late ACK). The queue survives restarts; undelivered messages expire after
7 days. A message that goes out more than 5 minutes after it was queued
carries its queue time (the app shows it) and `12/9 2:25p ` in front. Resent DMs from others (same sender, timestamp, text within
15 min) are answered only once.

**Settings** live in the database's `config` table, INI-style
(`[topic] field = value`), and are re-read every minute — no restart
needed. Defaults: [db/seed_config.sql](db/seed_config.sql).

## Logs and databases

| Where | What |
|---|---|
| `data/robocore-log.db` | **every event**: DMs in/out, ACKs, retries, adverts, channel messages (text kept forever for channels with `logged = yes`, the default), role and settings changes. Full-text searchable |
| `data/robocore.db` | settings, radios, channels, users and roles, contacts heard, the **DM queue** (`messages`/`deliveries`); tables for rooms/bans (spec) |
| `logs/listener.log` | the runtime log (startup, every message, errors) |
| `logs/messages.log` | the older tab-separated message log, still written while `[logging] tsv = yes` |

Logs are rotated by [logrotate/robocore](logrotate/robocore)
(`listener.log` weekly ×8, `messages.log` monthly ×24, gzipped).
The databases aren't rotated (kept forever by design).

## Scripts (on the Pi, in `~/RoboCore`)

Viewers — read-only, no SQL, safe while the bot runs:

| Script | Does |
|---|---|
| `./show_config.py [TOPIC…] [--changed] [--no-notes]` | all settings with explanations and who changed them, then the channel table |
| `./set_config.py TOPIC FIELD VALUE` (`--unset`, `--new`) | change one setting (logged; the bot picks it up within a minute) |
| `./show_history.py [N] [-d DAYS] [-c CH] [-p NAME] [-k KINDS] [-m] [-s WORDS] [-i]` | message history: last N, last days, one channel or person, kinds, messages only, full-text search, technical notes |
| `./watch_channel.py [CH] [-n 10] [--every 10] [--everything]` | follow a channel live (new messages every 10 s); Ctrl-C to stop |
| `./show_queue.py [--done N]` | DMs waiting to go out, in flight or parked, per person; `--done` adds the last N finished |
| `./backup_db.py` (`--list`, `--keep N`, `--dir PATH`) | copy both databases to `backups/<date-time>/` (safe while the bot runs; integrity-checked; keeps the newest 10). Runs nightly at 03:30 from the Pi's crontab with `--keep 30`, log in `logs/backup.log` |

Tools (stop the listener first for anything that opens the radio, except
`add_channel.py`, which does it itself):

| Script | Does |
|---|---|
| `add_channel.py list \| create NAME \| add NAME \| remove NAME` | manage the radio's channels; `create` makes a private channel with a random key and saves `secrets/NAME.txt` + a QR `secrets/NAME.png` (owner-only, gitignored) |
| `db_init.py [--check]` | create/upgrade/check the databases (runs automatically at listener start) |
| `radio_info.py` | print the radio's settings, battery and contacts |
| `setup_radio.py` (`--name`, `--lat/--lon`, `--radio f,bw,sf,cr`, `--power`) | show or set the radio's name, advertised position and LoRa settings (listener stopped) |
| `check_setup.sh` | read-only check that a Pi has everything (services, sudo rules, journal, cron, off-Pi backups, venv, DB perms, Reticulum) |
| `copy_backups.sh HOST` / `--prune DIR N` | copy new backups to another Pi with a write-only key / keep the newest N received ones (both run from cron) |
| `sync_radio_time.py` | set the radio's clock from the Pi once NTP has synced (the listener does this too) |
| `grant_telemetry.py NAME [--revoke]` | let a contact request telemetry from RoboCore-One |
| `import_msglog.py [--write]` | one-time import of the old `messages.log` into the log DB (done) |

Copy the private-channel secrets to the PC (PowerShell):

```powershell
scp -r radiomanalpha@RoboCore-One.local:RoboCore/secrets $HOME\RoboCore-secrets
```

## Tests

```bash
python tests/run_tests.py          # regression tier (1175 cases, ~2 min), fake radio, throwaway data
python tests/run_tests.py --full   # everything (1196 cases): schema/federation changes, releases How to run every test and health check yourself: [docs/testing-guide.md](docs/testing-guide.md).
python tests/run_tests.py --changed  # only the suites covering what changed (git)
python tests/run_tests.py rooms -v # one suite, every line
```

No radio, no real databases, no airtime: safe on the PC or on the Pi while
the bot runs.

What still needs trying over the real mesh, step by step:
[docs/owner-tests.md](docs/owner-tests.md).

## Service control

```bash
systemctl status robocore-listener
sudo systemctl restart robocore-listener   # after git pull — sends a flood advert + report
sudo systemctl stop robocore-listener      # before radio_info.py etc.
sudo systemctl start robocore-listener
tail -f ~/RoboCore/logs/listener.log
```

Only one program can use the radio's serial port at a time.

## Reticulum

`rnsd` runs as a service (shared instance, transport **off**) with a
config based on the PC's plus tested public nodes in and outside the US;
`~/RoboCore/.venv/bin/rnstatus` shows them.

`lxmf_bot.py` (service `robocore-lxmf`, installed with
`sudo bash systemd/install_lxmf.sh`) gives the bot its own LXMF address:
it receives messages (direct and from the propagation node in `[lxmf]`),
passes them to the listener as commands (same roles and commands as
MeshCore; the delivery engine sends playback, room posts and relays over
LXMF too, so rooms and `@name` work across both networks), sends them, and
announces regularly; it sends direct only (someone it can't reach is
parked until they message the bot or their app announces); log
`logs/lxmf.log`. `lxmf_send.py` sends one
message (stop the service first).

## Federation (several RoboCores)

The big picture, with diagrams: [docs/system-overview.md](docs/system-overview.md), or printable: [docs/RoboCore-overview.pdf](docs/RoboCore-overview.pdf).

Bots that `peer add` each other (owner command, both sides) talk over
LXMF (`federation.py`): a heartbeat every 10 minutes (`peers` shows up or
DOWN), roles that follow people, who each radio heard, `@name` delivered
by whichever bot heard that person last, and rooms shared with
`rset ROOM federate yes` (`fedrooms.py`; local by default). Settings in
`[federation]`. Design and build log:
[docs/federation-build.md](docs/federation-build.md).

## Handy Pi commands

- `vcgencmd get_throttled` — `0x0` means never throttled
- `vcgencmd measure_temp` — CPU temperature
