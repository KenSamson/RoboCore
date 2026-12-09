# RoboCore — Session Notes (2026-12-08)

What was built, what works, what's in place on the Pi, and what we learned
along the way. See [README.md](README.md) for day-to-day usage.

## Current status at a glance

| Area | State |
|---|---|
| GitHub repo | **Public**: https://github.com/KenSamson/RoboCore (branch `main`) |
| Pi | Raspberry Pi Zero 2 W, Debian 13 "trixie" (Raspberry Pi OS 64-bit), Python 3.13.5, hostname `RoboCore-One` |
| Radio | MeshCore companion on USB `/dev/ttyACM0` (CH340, `usb-1a86_USB_Single_Serial…`), node name **RoboCore-One** |
| Radio settings | 910.525 MHz, BW 62.5 kHz, SF7, CR 4/5, 20 dBm; location set and advertised |
| Mesh link | Two-way DMs with **RadioManAlpha** confirmed (ack received, replies read) |
| Listener | `listener.py` running as systemd service `robocore-listener` (starts at boot, auto-restarts 10 s after a crash) |
| Crash restart | Tested ✅: `kill -9` at 23:52:02 → systemd restarted it, back listening 23:52:13 (`NRestarts=1`) |
| Commands over mesh | `ping`, `temp`, `status`, `where`, `advert`, `reboot`, `help` — all tested from RadioManAlpha ✅ |
| RadioManAlpha location | Known from its advert ✅ and from live telemetry ✅ (≈0.5 km from RoboCore-One; telemetry permission granted on RadioManAlpha) |
| RoboCore-One telemetry | Radio telemetry modes base/loc/env = 1 (per-contact); RadioManAlpha flags `0x0e` (base + location + environment) — set by `grant_telemetry.py`, read back ✅. Tested from the app ✅: battery and temperature, **no location** (the radio has no GPS; telemetry location comes only from a GPS sensor, not the advert position). Answered by the radio firmware, so it doesn't appear in the Pi's logs |
| Remote reboot | `reboot` over the mesh tested ✅ (23:36:56 request → back up and reporting 23:38:08) |
| Boot behaviour | Tested ✅ (3 reboots under cron, 1 under systemd at 23:53): listener starts, waits for NTP (~40 s), sets radio clock, sends reboot notice + flood advert + report |
| Message log | `logs/messages.log` verified ✅ for IN (`cmd`) and OUT (`reply`, `reboot-notice`, `advert`, `report`) |
| Log rotation | `/etc/logrotate.d/robocore` installed ✅; forced rotation at 23:58 produced dated copies, and new lines (ping at 23:59:38) landed cleanly in the emptied logs |

## What's in the repo

| File | Purpose |
|---|---|
| `listener.py` | The long-running service: answers commands, periodic adverts/reports, reboot notice, radio clock, logging |
| `radio_info.py` | One-shot: print radio settings, battery, contacts (stop the listener first) |
| `sync_radio_time.py` | One-shot: wait for NTP, set radio clock (stop the listener first). Its `wait_for_ntp`/`ntp_synced` are reused by the listener |
| `systemd/robocore-listener.service` | systemd unit: runs the listener as `radiomanalpha`, `Restart=always`, `RestartSec=10`, logs appended to `logs/listener.log` |
| `systemd/install_service.sh` | `sudo` installer (safe to re-run): removes cron entry, stops a non-systemd listener, installs unit + sudo rule + logrotate config, enables and starts |
| `logrotate/robocore` | logrotate rules: `listener.log` weekly ×8, `messages.log` monthly ×24, both early at 5 MB; `copytruncate`, gzip, dated names |
| `.gitattributes` | Forces LF line endings for `.sh`, `.service`, `.py` (repo is edited on Windows) |
| `grant_telemetry.py` | `NAME [--revoke]`: set radio telemetry modes to per-contact and grant/revoke a contact's base/location/environment flags (stop the listener first) |
| `requirements.txt` | `meshcore` (2.3.24 installed on the Pi) |
| `README.md` | Setup, commands, boot entry, sudo rule, message log format |
| `pi.txt` | Original notes (`vcgencmd` commands) |

## What the listener does

1. **At start:** waits for the Pi's clock to be NTP-synced (≈40 s after boot),
   connects to the radio, sets the radio's clock from the Pi.
2. **Reboot notice:** if this is a new boot (boot ID differs from
   `logs/last_boot_id`), DMs RadioManAlpha
   `RoboCore-One rebooted: up since <time>, CPU <temp>`. Restarting only the
   listener does *not* send one.
3. **Flood advert + report:** sends a flood advert at start and every 12 h
   (`ADVERT_EVERY_S`), each followed by a DM to RadioManAlpha:
   `Report: <status line>`. The "new" message counter resets after each report.
4. **Commands** (DMs from `ALLOWED_SENDERS` only — currently RadioManAlpha,
   key prefix `0ef56ae89e98`; others are logged and ignored):

   | Send | Reply |
   |---|---|
   | `ping` | `pong` (+ SNR / hops when the radio reports them) |
   | `temp` | `CPU 38.1C` |
   | `status` | `up 0h1m \| load 0.91 \| mem 232M \| disk 4% \| CPU 39.2C \| thr 0x0 \| radio 4.34V \| msgs 4 new/4 boot` |
   | `where` | At once: `You (advert 12-09 00:07): 38.7xxxx,-94.5xxxx, 0.49km from me \| asking telemetry...`; ~3 s later: `Telemetry: 38.7xxxx,-94.5xxxx alt 258m, 0.50km from me \| batt 4.13V \| temp 26.2C` (or `no reply` after ~15 s without permission) |
   | `advert` | `Flood advert sent` (restarts the 12-hour timer), or `Advert skipped: last one 44s ago. Try again in 4m15s` within 5 min of any advert |
   | `reboot` | `Rebooting in 10s`, then reboots the Pi |
   | `help` | `Commands: ping, temp, status, where, advert, reboot, help` |
   | anything else | `Unknown '<word>'. Try: help` |

   `msgs N new/M boot` = messages handled since the last 12-hour report /
   since the listener started.
5. **Adverts heard** from other nodes are logged (`advert heard from X loc=…`
   and an `IN advert` line in `messages.log`).
6. **Reconnects** every 10 s if the radio disconnects; if the process itself
   dies, systemd restarts it after 10 s.

## What's set up on the Pi

| Item | Where / what |
|---|---|
| Project checkout | `~/RoboCore` (git clone of the GitHub repo), venv in `~/RoboCore/.venv` |
| Service | `/etc/systemd/system/robocore-listener.service`, enabled (`multi-user.target`). The old cron `@reboot` entry was removed; crontab is empty |
| Reboot permission | `/etc/sudoers.d/robocore-reboot`: `radiomanalpha ALL=(root) NOPASSWD: /usr/sbin/reboot` (only reboot, nothing else) |
| Service permission | `/etc/sudoers.d/robocore-listener`: passwordless `systemctl start/stop/restart robocore-listener` only |
| SSH | Enabled at boot; this Windows PC's ed25519 key is in `~/.ssh/authorized_keys` (passwordless from the PC) |
| Logs | `~/RoboCore/logs/listener.log` (everything), `~/RoboCore/logs/messages.log` (messages only, TSV), `~/RoboCore/logs/last_boot_id`; rotated copies alongside as `*.log-YYYYMMDD[.gz]` |
| Log rotation | `/etc/logrotate.d/robocore`, run daily by Debian's `logrotate.timer` |
| User groups | `radiomanalpha` already in `dialout` (serial access) |

Pi health at last check: never throttled (`0x0`), ~36–42 °C, ~230 MB RAM free
of 415 MB, 4% of 117 GB SD used.

## Learnings / gotchas

- **Python was already there.** Raspberry Pi OS ships Python 3.13; packages must
  go in a venv (system pip is "externally managed").
- **The radio forgets its clock** (companion firmware has no RTC). It showed
  2026-02-28 before we set it. The listener now sets it at every start, but
  only after the Pi is NTP-synced (the Pi Zero has no RTC either, so its time
  is wrong for ~40 s after boot).
- **Trust the Pi's clock, not the PC's.** The Pi syncs via NTP; Windows
  reported its clock as "Free-running System Clock".
- **Only one program can own `/dev/ttyACM0`.** Stop the listener before
  running `radio_info.py` or `sync_radio_time.py`, or close the phone app if it
  is connected by Bluetooth.
- **The radio's name is `RoboCore-One`**, not `RoboCore-1`.
- **`path_len = 255`** on a received DM means direct / no flood path.
- **Restarting the listener** resets the message counters and sends an
  extra advert + report (the 12-hour timer restarts).
- **`pkill -f listener.py` inside an SSH command kills the SSH command
  itself** (its own command line matches). This caused two short outages
  before we moved to systemd. Now: `sudo systemctl restart robocore-listener`.
- **Background processes started over SSH** need `setsid … < /dev/null &`
  inside `( … )` or SSH hangs / the process dies with the session — another
  reason to let systemd own the process.
- **cron `@reboot` only starts once**; a crash would leave the listener down
  until the next boot. systemd `Restart=always` fixes that.
- **Rebooting needs sudo** (password) unless a sudoers rule allows it — hence
  the narrow `robocore-reboot` rule.
- **After a reboot, SSH/mDNS takes 1–2 min** before `RoboCore-One.local`
  resolves and port 22 answers.
- **Raspberry Pi Connect's shell** is browser-based; for Claude to work on the
  Pi we use SSH with a key from this PC instead.
- **`gh` (GitHub CLI)** was installed during the session; it is on the
  PowerShell PATH but not Git Bash's.
- **Telemetry ≠ location in the contact.** A contact's stored location only
  changes when an *advert with location* is heard. Telemetry is a separate
  request/response, and the other node must grant telemetry/location
  permission to the requester in its contact settings.
- **Slow replies invite repeats.** `where` first waited ~15 s for telemetry,
  so commands got re-sent and three flood adverts went out within 12 s.
  Fixed: `where` answers at once and follows up; `advert` is limited to one
  per 5 minutes.
- **Telemetry permissions (MeshCore firmware, `examples/companion_radio/MyMesh.cpp`):**
  the node has three modes — base (battery), location, environment — each
  0 = deny (default), 1 = per-contact flags, 2 = allow everyone. Contact flag
  bits: `0x01` favourite, `0x02` base, `0x04` location, `0x08` environment,
  `0x10` remote CLI. No reply at all unless base is granted. Set with
  `set_telemetry_mode_*` and `change_contact_flags` in meshcore_py.
- **With permission granted, telemetry answers in ~3 s** over a direct
  (zero-hop) path.
- **logrotate lives in `/usr/sbin`**, which isn't on the normal user's PATH
  (`logrotate: command not found` doesn't mean it's missing).
- **Rotate with `copytruncate`** because systemd holds `listener.log` open in
  append mode; a rename-style rotation would keep writing to the old file.
- **The repo is public** — don't commit secrets, Wi-Fi details, or exact
  home coordinates.

## Open items / ideas

- **Power-loss test of the radio clock:** the reboots kept the radio powered,
  so we haven't seen the listener fix a fully reset radio clock.
- **No SNR on incoming DMs:** the radio reports `snr=None` for direct
  messages, so `ping` only says `pong`. Signal info would need another source
  (e.g. the radio's RX log / stats).
- **Acks:** "sent" in the message log means the radio accepted it, not that
  RadioManAlpha acknowledged it.
- **Counters across restarts:** could persist the counters to disk.
- **This PC's clock** isn't syncing (Windows Time "free-running").

## Quick reference

From this PC (PowerShell):

```powershell
ssh radiomanalpha@RoboCore-One.local
```

On the Pi:

```bash
tail -f ~/RoboCore/logs/listener.log                                # live log
column -t -s $'\t' ~/RoboCore/logs/messages.log | less -S           # message log
systemctl status robocore-listener                                  # is it running?
sudo systemctl stop robocore-listener                               # stop it (no password)
sudo systemctl start robocore-listener                              # start it
cd ~/RoboCore && git pull && sudo systemctl restart robocore-listener   # update code
vcgencmd get_throttled; vcgencmd measure_temp                       # health
```

## Commit history (this session)

| Commit | Change |
|---|---|
| `c7660a1` | Initial commit (README, pi.txt) |
| `0f92b12` | `radio_info.py`, requirements, .gitignore |
| `5ac6d64` | `sync_radio_time.py`, boot-time clock sync |
| `4dcceb0` | `listener.py`: ping / temp / status / help |
| `d7fa405` | Flood advert at start + every 12 h |
| `a6004b0` | Status report DM with each advert |
| `49e9807` | Reboot notice DM |
| `905f84c` | `reboot` command; message counters in `status` |
| `3ae2d0e` | `logs/messages.log` for every message in/out |
| `205cddc` | This file |
| `b9b59d7` | systemd service + installer (replaces cron) |
| `f3b1d28` | logrotate config |
| `fbf99c5` | Installer leaves a running service alone; README log rotation |
| `8af4cbc` | `where` and `advert` commands; log adverts heard |
| `beaa7c8` | `advert` rate limit (5 min); `where` answers at once, telemetry follows |
| `ec5322a` | `where` shows all telemetry readings; `grant_telemetry.py` |
