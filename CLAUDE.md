# RoboCore — notes for an AI assistant

Read this first, then **[HANDOFF.md](HANDOFF.md) §0 "Start here"** (where everything is, what to read in what order, current state, what's open, how the owner works), then the rest of HANDOFF as a reference (code map, settings, how things work). [SESSION_NOTES.md](SESSION_NOTES.md)
is the full history (timeline, learnings, commits) — search it as needed.
[README.md](README.md) is usage; [docs/user-guide.md](docs/user-guide.md)
is for the people using the bot ([docs/rooms-quick-guide.md](docs/rooms-quick-guide.md) is the one-page rooms version; `docs/RoboCore-rooms-card.pdf` the printable card, `python docs/make_rooms_card.py`); [docs/robocore-spec.md](docs/robocore-spec.md)
is the design for what's not built yet.
[docs/testing-guide.md](docs/testing-guide.md) is how the owner runs all
the tests and health checks themselves (PC and Pis).
[docs/backlog.md](docs/backlog.md) is the **backlog**: everything asked for and not built yet, in detail (add new asks there so they aren't lost; move done items to its Done list).
[docs/owner-tests.md](docs/owner-tests.md) is the **master list of what
still needs trying in the real world** (on air, Sideband, browser): add a
row when something new is only covered by the suites; tick rows the
owner confirms.
Spec §29 is **Meshtastic as a third way in** (designed 2026-12-13, **not built**; owner: design only, no code yet): a `robocore-mesht` service and `mt_queue` like LXMF, owner's answers in §29.23 (Zero, never answer on a public channel, CLIENT_BASE), §29.25 low-traffic mode; people `mt:!id` pinned by public key, schema v29 rebuilds `users`/`deliveries`; reference code (Meshtastic library, protobufs, firmware, other bots) is on the PC in `C:\Users\ka0pi\Documents\Dev\reference\`, outside the repo.
Spec §28 is the **morning health report** (built 2026-12-13: `health_report.py`; every bot checks itself at 07:05 into the group setting `[health] <tag>`, Zero sends the report to Sideband at 07:20; `[report] to`).
Spec §27 is **STATREP alerts to the `statreps` room** (built 2026-12-12: Y/R reports posted once by the bot that got them, a coloured ball by radio; the room always there; `tell_lxmf.py NAME "text"` sends a Sideband note through the running bot).
Spec §26 is **`where` from you to them** (no distances from a bot; `where bot`; km/mi; built 2026-12-12) and §26.11 **location sharing** (private by default; `share location everyone|searchteam|off`; `searchteam` tag, owners always); [docs/location-sharing.md](docs/location-sharing.md) is how to set it (tags on the person).
Spec §25 is the **landing page and news** (built 2026-12-12: `news.py`, schema v28; `/` is the landing page, the old home is `/bot`).
Spec §24 is the design for **linked identities** (one person with a radio and Sideband; sending to the device heard last; not built, owner: don't build yet, and "may never be built").
Spec §23 is **one system per federation group** (people, profiles, STATREPs, rooms, web logins shared by every bot; built as backlog B3 F0-F9, v1.0.0).
Spec §22 is the design for the web screens, profiles and STATREP (mostly
built as W1-W7 and T1-T4; see HANDOFF §4 `web/`).
[docs/cloudflare-setup.md](docs/cloudflare-setup.md) is how the owner opens One's web pages to the internet (Cloudflare Tunnel; only One; the domain stays out of git).
[docs/federation-overview.md](docs/federation-overview.md) is **how the bots work as one system** (peers, groups, what's shared and what stays per bot, who delivers to whom).
[docs/locations.md](docs/locations.md) is **locations**: where positions come from, the `positions` table, the history on the web person page, how `where` and STATREPs use them.
[docs/backups-and-sync.md](docs/backups-and-sync.md) is **how backups and the group sync work** (schedule per Pi, copies, Mega, checks; how a change travels, audits, full syncs, what to look at when they disagree).
[docs/cloud-backup-plan.md](docs/cloud-backup-plan.md) is the Mega backup in detail (live since 2026-12-11).
[docs/video-style.md](docs/video-style.md) is the look of the hand-drawn explainer videos and [docs/video-pipeline.md](docs/video-pipeline.md) how the code becomes an MP4 (`video/make_video.py`).
[docs/system-overview.md](docs/system-overview.md) is the big picture:
MeshCore + LXMF + several bots, who waits where, with diagrams; its printable version is `docs/RoboCore-overview.pdf` (rebuild with `python docs/make_overview_pdf.py` when federation, rooms or relays change). [docs/new-pi-setup.md](docs/new-pi-setup.md)
is how to set up another Pi the same way; [docs/rebuild-a-bot.md](docs/rebuild-a-bot.md) is how to bring a wiped, replaced or restored bot back into its group; `python3 ~/robomenu.py` on a Pi is the owner's menu of routine jobs (updates, backups, restarts, sync per peer; a new bot goes into its `NODES`, see `robomenu.md`); `bash check_setup.sh` on a Pi
checks it (read-only); `group_digest.py` on every bot shows whether the group's copies agree.

## What this is

A Raspberry Pi Zero 2 W (`RoboCore-One`, Raspberry Pi OS 64-bit / Debian 13,
Python 3.13) with a MeshCore **companion** LoRa radio on USB `/dev/ttyACM0`
(node name **RoboCore-One**). `listener.py` runs on the Pi as the systemd
service `robocore-listener` and answers commands sent as MeshCore direct
messages (owner **RadioManAlpha**, plus people the owner `allow`s), logs
everything to SQLite (`~/RoboCore/data/`), and takes its settings from the
database's `config` table.

## Where things are

| | |
|---|---|
| Dev machine | Windows 11 PC, repo at `C:\Users\ka0pi\Documents\Dev\RoboCore-1` |
| GitHub | https://github.com/KenSamson/RoboCore — **public**, branch `main` |
| Pi checkout | `~/RoboCore` on the Pi (user `radiomanalpha`), venv `~/RoboCore/.venv` |
| Second Pi; **on the internet since 2026-12-11** through its own tunnel `robocore-two` (docs/cloudflare-setup.md, inventory at the end) | **RoboCore-Two** (`ssh radiomanalpha@RoboCore-Two.local`, LAN 192.168.216.84), Pi Zero 2 W, same OS/user/key. Set up 2026-12-09 per [docs/new-pi-setup.md](docs/new-pi-setup.md) but **no radio yet**: code, venv, DBs (tag `R2`), backup cron, Reticulum (`rnsd` running, own identity), sudo rules, logrotate and persistent journal all done; listener running **without a radio** (answers LXMF commands; logs the missing radio hourly) and `robocore-lxmf` running; `check_setup.sh`: only the radio missing. When the radio arrives: plug it in (the listener connects by itself), `setup_radio.py --name RoboCore-Two ...` (stop the listener first), then channels. Everything else in this file is about RoboCore-One unless it says otherwise |
| Third Pi | **RoboCore-Zero** (`ssh -o BatchMode=yes radiomanalpha@192.168.216.82`; `RoboCore-Zero.local` resolved only over IPv6 on 2026-12-11, so prefer the IP). Raspberry Pi 5, 16 GB, 1 TB NVMe, desktop install, Trixie / Python 3.13, user `radiomanalpha`. **Set up 2026-12-11** (assistant, owner's go-ahead) per docs/new-pi-setup.md: code, venv, DBs, rnsd, listener **without a radio** (LXMF only, like Two), robocore-lxmf, robocore-web, backups, in group RoboCore-Fed0 (peer of One and Two, tag `Zero`). **On the internet** through its own Cloudflare tunnel `robocore-zero` (docs/cloudflare-setup.md "Another Pi"; `/etc/cloudflared/`, cert in `~/.cloudflared/`: never print either). Full passwordless sudo (`/etc/sudoers.d/020-radiomanalpha-nopasswd`); still say before installing, changing system settings or rebooting; the owner decides when to remove it |
| Databases on Pi | `~/RoboCore/data/robocore.db` (settings, channels, users/roles), `robocore-log.db` (every event, kept forever) — view with `./show_config.py`, `./show_history.py`, `./watch_channel.py`; change settings with `./set_config.py` |
| Logs on Pi | `~/RoboCore/logs/listener.log` (runtime), `logs/messages.log` (old TSV log, still written), `logs/backup.log` (nightly backup). System journal: `journalctl -b -1` = the previous boot (persistent since 2026-12-09, capped 200 MB) |
| Backups | On RoboCore-One: `~/RoboCore/backups/<date-time>/`, nightly 03:30 (`backup_db.py --keep 30`). Copied at 03:35 to **RoboCore-Two** `~/RoboCore-One-backups/` (`copy_backups.sh`, key `~/.ssh/robocore_backup`, write-only via `rrsync`: it can't read, delete or overwrite there); Two keeps 60. **RoboCore-Zero** backs up the same way and copies to Two's `~/RoboCore-Zero-backups/`; **Two** copies to Zero's `~/RoboCore-Two-backups/` (own keys, since 2026-12-11; each receiver keeps 60). All log to `logs/backup.log`. Never print or move the backup key either. **Off-site:** Zero uploads all three bots' newest backups to Mega at 04:00, encrypted (`cloud_backup.sh`, rclone remotes `mega:`/`mega-crypt:` in Zero's `~/.config/rclone/rclone.conf`: **never print, copy or move it**; the owner types the Mega and crypt passwords). Since 2026-12-11 every backup folder also holds that bot's `secrets/`: never print what's in a backup either |
| Secrets on Pi | `~/RoboCore/secrets/` — private channel keys + QR codes (Geeks). Never print them |

## How to access the Pi

From the Windows PC, passwordless SSH with the PC's ed25519 key
(`%USERPROFILE%\.ssh\id_ed25519`, already in the Pi's `authorized_keys`):

```
ssh radiomanalpha@RoboCore-One.local
```

- Always pass `-o BatchMode=yes` from tools so a missing key fails instead of
  prompting.
- Run one-off commands as `ssh -n -o BatchMode=yes radiomanalpha@RoboCore-One.local '<cmd>'`.
  For Python heredocs use `ssh ... '.venv/bin/python -' <<'EOF' ... EOF`.
- If `RoboCore-One.local` doesn't resolve: the Pi may still be booting
  (SSH/mDNS take 1–2 min after a reboot). Its LAN IP was 192.168.216.59;
  to use the IP without a host-key prompt, verify against the stored entry:
  `ssh -o HostKeyAlias=RoboCore-One.local radiomanalpha@192.168.216.59`.
- If neither the name nor the IP answers for more than a few minutes, the
  Pi is off, hung or off Wi-Fi (on 2026-12-09 it dropped off at ~18:20
  while RoboCore-Two next to it stayed up). Ask the owner to look at its
  monitor / power-cycle it; it comes back by itself and DMs "rebooted".
  Then check `journalctl -b -1 -n 50` (the journal is persistent) and
  `vcgencmd get_throttled`. Keep building on the PC meanwhile: meshcore_py
  (older, 2.2.9) is installed there for reading the API.
- The owner also has a browser shell via Raspberry Pi Connect; the assistant
  can't use that, so SSH is the way in.
- Never print, copy or move the private key.

## What needs the owner

- **sudo with a password:** you can't type it. Only these are passwordless:
  - `sudo systemctl start|stop|restart robocore-listener`
  - `sudo systemctl start|stop|restart rnsd` (Reticulum)
  - `sudo systemctl start|stop|restart robocore-lxmf` (the LXMF bot)
  - `sudo systemctl start|stop|restart robocore-web` (the web pages),
    once the owner has run `sudo bash systemd/install_web.sh` on that Pi
  - `sudo /usr/sbin/reboot` (used by the mesh `reboot` command)

  Anything else (installing packages, editing `/etc`, `sudo reboot` by
  other paths) — give the owner the exact command to run in their Pi shell.
- **Anything on RadioManAlpha** (sending mesh messages, app settings): ask the
  owner to do it and report back. To test a new command, ask them to send it,
  then read the logs.

## Normal workflow for a code change

1. Edit in the Windows repo; `python -m py_compile <file>`. For listener
   changes, test against a fake radio on the PC first (see HANDOFF.md §3;
   set `ROBOCORE_DATA` to a scratch folder so no real DB is touched).
   While building, run only the suites for what you touched:
   `python tests/run_tests.py --changed` (picks them from git, says why). Run `python tests/run_tests.py` (regression tier) before a
   deploy that touches shared code (listener, robodb, delivery, schema); `--full` before a schema or federation change, a bigger
   release, or when the owner asks. New slow edge cases go in full
   (`tests/tier.py`); a bug found on the air gets a regression case.
2. Commit and push to `main` (the Pi pulls from GitHub). End commit messages
   with the Co-Authored-By line used in the history.
3. On the Pi: `cd ~/RoboCore && git pull -q && sudo -n systemctl restart robocore-listener`
4. Check: `systemctl is-active robocore-listener; tail ~/RoboCore/logs/listener.log`
5. Ask the owner to test over the mesh; confirm in the logs.
6. Update SESSION_NOTES.md (timeline, commit list) and HANDOFF.md (state,
   verified/untested, next) — and the user guide if users see the change.
7. **Keep [docs/testing-guide.md](docs/testing-guide.md) up to date** (owner's
   request, 2026-12-10) whenever tests are added, removed or changed: the
   total case count, the per-suite table (cases and what each covers),
   new suites or runner options, times, and `check_live.sh` items. Its
   commands must keep working as written; try any you change.
8. **When a mesh command is added or changed**, update its entry in
   `docs/make_command_reference.py` and rebuild the PDF
   (`python docs/make_command_reference.py`, on the PC; needs
   `pip install reportlab`). The script stops if a command has no entry.

## Rules / gotchas (each of these bit us once)

- **Each listener restart sends a flood advert + report to the mesh.**
  Batch changes; don't restart casually.
- **Only one program can use `/dev/ttyACM0`.** To run `radio_info.py`,
  `sync_radio_time.py`, `grant_telemetry.py` or any ad-hoc meshcore script,
  `sudo -n systemctl stop robocore-listener` first and start it after.
- **Don't use `pkill -f listener.py`** in an SSH command — it matches and
  kills the SSH command itself. Use systemctl.
- **The repo is public.** No secrets, Wi-Fi details or the owner's exact
  coordinates in commits.
- **`gh` works in PowerShell, not Git Bash** (not on Bash's PATH).
- **LXMF bot** (`robocore-lxmf`, both Pis, log `logs/lxmf.log`): talks to
  the listener through the `lxmf_queue` table (HANDOFF §14); commands over
  LXMF are the listener's, limited by `LXMF_COMMANDS`. Reticulum callbacks
  run on other threads: no DB calls there. Stop it before running
  `lxmf_send.py` (one router per identity). The phone's
  address and the propagation node live in `[lxmf]` on each Pi, never in git.
- **Federation** (`federation.py`, `fedrooms.py`; One and Two are
  peers): read [docs/federation-build.md](docs/federation-build.md)
  first and add to its log as you go. After a schema change restart the
  listener first (it migrates), then robocore-lxmf. The bots' LXMF
  addresses stay out of git too.
- **`logrotate`** is `/usr/sbin/logrotate` (not on the user PATH).
- **Web pages** (`robocore-web`, `web/`, `webauth.py`, log `logs/web.log`,
  spec §22.8): home network only. One-time codes ("code 123456") must
  never reach a log: anything new that logs message text goes through
  `robodb.mask_codes()`. Never print `secrets/web_secret`. The web
  process never migrates the DB: after a schema change restart the
  listener first, then robocore-web. Owner actions on the web
  (`webadmin.py`) must keep the mesh commands' rules (owners unchanged,
  roles told to peers, everything logged with who did it).
- Use the meshcore_py version on the Pi (`meshcore` 2.3.24) as the API
  reference: read its source under `~/RoboCore/.venv/lib/python3.13/site-packages/meshcore/`
  rather than guessing. Firmware behaviour (telemetry permissions etc.) is in
  the MeshCore repo, `examples/companion_radio/MyMesh.cpp`.
- Message length limit is ~160 **bytes**; DM replies are cut at 150
  (`[messages] max_reply`), channel posts at 130 (the radio prepends the
  node name). Use ASCII `...`, not `…` (3 bytes).
- **Owners** are `[bot] allowed_senders` in the config table (RadioManAlpha,
  `0ef56ae89e98`). Don't add owners or widen `public_commands` /
  `user_commands` unless the owner asks; other people get access with
  `allow` / `perms` over the mesh.
- **`add_channel.py create/add` prints a QR code of the secret**: filter its
  output (keep only status lines) so the key never lands in a transcript.
- **Settings**: change with `./set_config.py` or `robodb.RoboDB().set()`
  (logged), not raw SQL; the bot re-reads them every minute.
  Group settings (spec 23.1b, `groupsettings.GROUP`) go to every bot of
  the federation group, however they're changed (sqlite triggers).
- Tools that open the DB must honour `ROBOCORE_DATA` when testing — a test
  run once created a stray `data/` in the PC repo (gitignored).
- **Changing people data from a script** (tags, roles, profile, alias,
  share) outside the listener: call `people.share_from(db)` first, or the
  change stays on that one bot (tags didn't reach Two/Zero once). The
  group-wide field lists (`profile_fields`, `statrep_fields`) and group
  settings need nothing: change them on one bot and triggers spread them.
- **Sideband shows no tabs and no coloured emoji, in a proportional
  font** (owner, 2026-12-11): LXMF replies are plain text, the same lines
  as over MeshCore (columns padded with spaces don't line up there).
- **Tests on the Windows console (cp1252)**: `ok()` labels must be ASCII;
  wrap anything with emoji in `ascii()`, or the suite crashes printing.
  `messages.id` is a random id: order test queries by `deliveries.id`.
- **Owner notices** (`tell_owners` -> `webauth.notify`) go to the owner's
  radio by this bot's radio or the bot that heard them (`[Two] ...`),
  and always to Sideband. A sync tells owners only when it fails or
  repairs more than `[federation] audit_tell` (20) records, so "run a
  sync to see a notice" shows nothing when the bots agree.
- **A federation change can sit for up to 10 min** (it's pulled: a peer
  gets it when its heartbeat SYNC shows it lacks it). Restarting
  robocore-lxmf just as it picked up messages left them 'sending' and
  stalled that bot's federation for up to an hour (fixed 2026-12-12:
  lxmf_bot sends them again at start). After a deploy, check
  `lxmf_queue` for old 'sending' rows if changes don't arrive.
- **A new group setting topic** (added to `groupsettings.GROUP`): restart
  every bot's listener *before* writing the first value. A bot still on
  the old code drops the change and marks it received, so it only
  arrives with the 04:00 audit (the first `[health]` check from One,
  2026-12-13).
- **Waiting in tools**: a foreground `sleep` is blocked; use Monitor with
  an `until ...; do sleep N; done` loop (e.g. waiting for a change to
  reach the other bots, usually under a minute).
