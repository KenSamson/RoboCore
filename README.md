# RoboCore

**Using the bot or adding someone new:** see [docs/user-guide.md](docs/user-guide.md).

Raspberry Pi robotics project driven over a MeshCore LoRa mesh.

## Hardware

- Raspberry Pi Zero 2 W, Raspberry Pi OS 64-bit
- LoRa radio running MeshCore **companion** firmware (US band), node name `RoboCore-1`
- Radio connected by USB, shows up as `/dev/ttyACM0`

## Setup on the Pi

```bash
git clone https://github.com/KenSamson/RoboCore.git
cd RoboCore
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Scripts

- `radio_info.py` — connect to the radio and print its settings, battery and contacts.

```bash
source .venv/bin/activate
python radio_info.py
```

- `sync_radio_time.py` — wait for the Pi's clock to sync (NTP), then set the
  radio's clock from it. The radio loses its time when it loses power.
- `grant_telemetry.py NAME [--revoke]` — let a contact request telemetry
  (battery, location, environment) from RoboCore-One: sets the radio's
  telemetry modes to per-contact and the contact's permission flags. Stop the
  listener first.
- `db_init.py [--check]` — create or check the SQLite databases in
  `data/` (`robocore.db` state + settings, `robocore-log.db` log kept
  forever). Safe to re-run; owner-only files, gitignored. Design in
  [docs/robocore-spec.md](docs/robocore-spec.md). The listener reads its
  settings from the `config` table (re-read every minute; defaults in
  `db/seed_config.sql`) and logs every event to `robocore-log.db`.
  Channel messages follow `[channel:<name>] logged` (default `yes`);
  unlogged channels keep text only in RAM.
- **Viewers (no SQL needed, read-only, safe while the listener runs):**
  - `./show_config.py [TOPIC…] [--changed] [--no-notes]` — all settings,
    INI style with what each means and who changed it, then the radio's
    channels with their effective settings (logged, keep, playback…).
  - `./show_history.py [N] [-d DAYS] [-c CHANNEL] [-p NAME] [-k KINDS] [-m] [-s WORDS] [-i]`
    — the last N events (default 50), oldest first; filter by channel,
    person, kind (`-m` = messages only), full-text search, `-i` for
    route/ACK/SNR notes. Pipe to `less -R` for long output.
  - `./watch_channel.py [CHANNEL] [-n 10] [--every 10] [--everything]` —
    the last few messages, then new ones as they arrive (checked every
    10 s). Ctrl-C to stop.
- `import_msglog.py [--write]` — one-time import of the old
  `logs/messages.log*` into the log DB (dry run without `--write`).
- `add_channel.py list | create NAME | add NAME | remove NAME` — manage the
  radio's channels, mainly **private** ones. `create` makes a new private
  channel with a random secret; `add` joins an existing one (asks for the
  32-hex secret or share link with hidden input; never pass it on the
  command line or commit it). Both show a QR code to scan in the MeshCore
  app and save `secrets/NAME.txt` + `secrets/NAME.png` (owner-only,
  gitignored). Copy them to the PC with
  `scp -r radiomanalpha@RoboCore-One.local:RoboCore/secrets $HOME\RoboCore-secrets`.
  Stops and restarts the listener itself. Full instructions are at the top
  of the script.
- `listener.py` — stays connected to the radio and answers direct messages
  from allowed senders (`ALLOWED_SENDERS`, by public-key prefix):

  | Send     | Reply                                                     |
  |----------|-----------------------------------------------------------|
  | `ping`   | `pong` (with SNR / hops when known)                       |
  | `temp`   | Pi CPU temperature                                        |
  | `status` | uptime, load, free memory, disk, CPU temp, throttling, radio battery, `msgs N new/M boot` (handled since the last 12-hour report / since boot) |
  | `where`  | at once: your location from your last advert + distance; then a second message with your live telemetry: GPS, altitude, distance, battery, temperature and any other sensors (your node must allow telemetry/location for RoboCore-One) |
  | `advert` | sends a flood advert now (next scheduled one is 12 h later); refused with a wait time if any advert went out in the last 5 min |
  | `reboot` | `Rebooting in 10s`, then reboots the Pi (needs the sudo rule below) |
  | `channels` | the radio's channel slots and names |
  | `join #name` | adds a hashtag channel (key comes from the name) so its messages get logged |
  | `leave #name` | removes a hashtag channel |
  | `allow`/`deny`/`block NAME`, `perms NAME cmd,cmd`, `users` | who may use the bot (owner). Guests: `info`, `help`; allowed users: `[bot] user_commands`; `perms` gives one person their own list; blocked people are ignored. See [docs/user-guide.md](docs/user-guide.md) §3 |
  | `info`   | every channel and whether it's logged; `info #test` for one (description, logging). **Anyone** may send this (`[bot] public_commands`, one answer per sender per 30 s) |
  | `help`   | list of commands                                          |

  In a channel, anyone can post **`!info`** (this channel's description and
  whether it's logged) or **`!help`**; the bot answers in the channel, at
  most once per channel per 5 minutes (`[channel:*] info_cooldown_s`).
  Set a channel's description over the mesh with
  **`describe #name <text>`** (owner only); `describe #name` shows it,
  `describe #name -` clears it so the default applies. Each change is
  logged (kind `config`, with the old value).

  On startup it also sets the radio's clock from the Pi, so it replaces the
  separate `sync_radio_time.py` boot job. It sends a flood advert at startup
  and every 12 hours after that (`ADVERT_EVERY_S`). With each advert it DMs a
  report to `REPORT_TO` (RadioManAlpha): the `status` line plus messages
  handled since the last report and since boot (i.e. since the listener started).
  After each Pi reboot it also DMs `REPORT_TO` a "rebooted" notice with the
  boot time. It remembers the boot in `logs/last_boot_id`, so restarting just
  the listener doesn't send one.

### Allowing the `reboot` command

The listener runs as your normal user, so it needs permission to run
`reboot` (and only `reboot`) through sudo without a password. One-time setup
on the Pi:

```bash
echo 'radiomanalpha ALL=(root) NOPASSWD: /usr/sbin/reboot' | sudo tee /etc/sudoers.d/robocore-reboot
sudo chmod 440 /etc/sudoers.d/robocore-reboot
sudo visudo -cf /etc/sudoers.d/robocore-reboot
```

### Running the listener at boot

The listener runs as the systemd service `robocore-listener`
([systemd/robocore-listener.service](systemd/robocore-listener.service)):
it starts at boot and is restarted 10 s after any crash, forever.
One-time install (replaces the old cron `@reboot` entry):

```bash
sudo bash ~/RoboCore/systemd/install_service.sh
```

The install also adds `/etc/sudoers.d/robocore-listener`, so start / stop /
restart of this one service works without a password:

```bash
sudo systemctl restart robocore-listener    # after git pull
sudo systemctl stop robocore-listener       # before radio_info.py etc.
sudo systemctl start robocore-listener
systemctl status robocore-listener          # no sudo needed
```

Only one program can use the radio's serial port at a time, so stop the
service before running `radio_info.py` or `sync_radio_time.py` by hand.

Watch it live with `tail -f ~/RoboCore/logs/listener.log`.

### Log rotation

[logrotate/robocore](logrotate/robocore) is installed to
`/etc/logrotate.d/robocore` (by `install_service.sh`, or by hand with
`sudo install -m 644 ~/RoboCore/logrotate/robocore /etc/logrotate.d/robocore`).
Debian's daily `logrotate.timer` applies it:

| Log | Rotated | Kept |
|---|---|---|
| `listener.log`, `sync_radio_time.log` | weekly, or sooner at 5 MB | 8 (≈2 months) |
| `messages.log` | monthly, or sooner at 5 MB | 24 (≈2 years) |

Old logs are gzipped and dated, e.g. `messages.log-20270101.gz`
(read with `zcat`). `copytruncate` is used because systemd keeps
`listener.log` open, so the listener never needs restarting for rotation.

### Message log

Every message in and out (commands, replies, reports, reboot notices,
ignored senders, flood adverts) is appended to `~/RoboCore/logs/messages.log`,
one tab-separated line each:

```
time  IN/OUT  kind  peer  key-prefix  text  info
```

`kind` is `cmd`, `reply`, `report`, `reboot-notice`, `advert`, `ignored`,
`chan` (a message heard on one of the radio's channels; `peer` is the channel
name and the text starts with the sender's name; channel messages never run
commands) or
`dup` (a resend of a message already answered: same sender, sender timestamp
and text; the sender's app resends when it misses the ACK, and the listener
doesn't run it again).
`IN advert` lines are adverts the radio heard, with the location if any.
For incoming messages `info` has SNR, path length and the sender's own
timestamp; for outgoing DMs it says `sent direct|flood ack=<code>` or
`FAILED …`. "sent" only means the radio accepted it; a second line follows
for every DM:

- `IN ack` — the recipient's radio acknowledged it; `info` has the
  round-trip time, e.g. `delivered report rtt=2182ms (direct)`.
- `OUT retry` — resent because no ACK came back (same timestamp, higher
  attempt number, as the MeshCore app does):
  - at 30 s: attempt 2 on the same (usually direct) route;
  - at 60 s: attempt 3 **flood-routed** — the stored path to the contact is
    reset first (`path reset; sent flood …`), so the radio floods it and
    learns a fresh path from the ACK.

  An ACK to any attempt gives `IN ack … after retry N`.
- `OUT noack` — still no ACK at 90 s. No further resends.

Channel messages and adverts are never acknowledged (they have no single
recipient), so they get no ack line. View it with
`column -t -s $'\t' ~/RoboCore/logs/messages.log | less -S`.

## Handy Pi commands

- `vcgencmd get_throttled` — `0x0` means never throttled
- `vcgencmd measure_temp` — CPU temperature
