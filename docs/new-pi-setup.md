# Setting up another RoboCore Pi

Everything RoboCore-One has, in the order to do it, so a second bot (e.g.
**RoboCore-Two**) comes out the same. When you're done,
`bash ~/RoboCore/check_setup.sh` checks it all (read-only, no sudo) and
says how to fix anything missing.

Steps marked **(you)** need your sudo password, your phone app or physical
access; the rest the assistant can do over SSH once step 3 is done.

**Tried in full on RoboCore-Zero (2026-12-11)**, a Pi 5 with an NVMe disk
and the desktop OS, done by the assistant over SSH with passwordless sudo
while the owner was out: OS check to bot on the internet in about 25
minutes. The notes marked *Zero:* are what that run learned.

Write-up of RoboCore-One's own setup: [SESSION_NOTES.md](../SESSION_NOTES.md)
("One-time setup" and "What's set up on the Pi").

## What you need

- Raspberry Pi Zero 2 W (RoboCore-One's model; any 64-bit Pi should do),
  a good 5 V power supply, a microSD card (RoboCore-One: 128 GB, 4% used).
- Or a **Raspberry Pi 5** with an NVMe disk (RoboCore-Zero: 16 GB, 1 TB):
  much faster (pip install, the LXMF stamp, tests), and an NVMe disk
  doesn't wear out from logging the way a microSD card can. The desktop
  OS is fine; the steps are the same.
- A MeshCore **companion radio with USB firmware** (not BLE, not a
  repeater/room-server build), on a USB data cable.
- This Windows PC (repo, SSH key) and the MeshCore app on RadioManAlpha.

## 1. Flash the SD card (you)

Raspberry Pi Imager → **Raspberry Pi OS Lite (64-bit)**, Debian 13 "trixie"
(what RoboCore-One runs; Python 3.13 comes with it). In the Imager's
settings (OS customisation):

| Setting | Value |
|---|---|
| Hostname | `RoboCore-Two` (unique per Pi; it's also how SSH finds it: `RoboCore-Two.local`) |
| Username | **`radiomanalpha`** (the service files and installers expect this name) |
| Password | yours (needed for sudo) |
| Wi-Fi | your network, country **US** |
| Locale | time zone **America/Chicago** |
| SSH | enabled: either **public-key only** (paste the PC's `%USERPROFILE%\.ssh\id_ed25519.pub`), or **password**, then add the key in step 3 |

Boot it; give it 1–2 minutes (SSH and `.local` names come up last).

## 2. First boot: packages (you, in the Pi shell)

```bash
sudo apt update && sudo apt full-upgrade -y
sudo apt install -y git python3-venv sqlite3
sudo usermod -aG dialout radiomanalpha     # serial port access; a user made by Imager already has it
```

Optional: Raspberry Pi Connect for a browser shell (RoboCore-One has it).
On a **Lite** install (no desktop) turn off its screen sharing, or its
WayVNC part fails and retries every 5 s forever, writing to the journal
all day (RoboCore-One and Two did this until 2026-12-11, when it was
turned off on both; One logged ~34,000 failures a boot): `rpi-connect vnc off` and
`systemctl --user disable --now rpi-connect-wayvnc` (no sudo; undo with
`enable`). The remote shell keeps working.

*Zero:* a fresh desktop image was already fully up to date and its user
already in `dialout`; the commands are harmless to run anyway. With
passwordless sudo the assistant runs them as `sudo -n env
DEBIAN_FRONTEND=noninteractive apt-get ...`.

## 3. SSH from the PC

The first connection records the Pi's host key. Run once in PowerShell:

```powershell
ssh -o StrictHostKeyChecking=accept-new radiomanalpha@RoboCore-Two.local hostname
```

If the key wasn't put in by Imager (it asks for a password), add it. Either
from the PC, in one go (asks for the Pi's password once):

```powershell
Get-Content $env:USERPROFILE\.ssh\id_ed25519.pub | ssh radiomanalpha@RoboCore-Two.local "mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
```

or show it on the PC (`Get-Content $env:USERPROFILE\.ssh\id_ed25519.pub`; it's
the public half, safe to copy) and on the Pi run
`mkdir -p ~/.ssh && chmod 700 ~/.ssh && echo '<the line>' >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys`.
Test: `ssh -o BatchMode=yes radiomanalpha@RoboCore-Two.local hostname`
prints the name without asking for a password.

After that the assistant uses `ssh -o BatchMode=yes radiomanalpha@RoboCore-Two.local`.
Add the new Pi to the "Where things are" table in [CLAUDE.md](../CLAUDE.md)
(hostname, LAN IP).

## 4. Code and Python packages

```bash
git clone https://github.com/KenSamson/RoboCore.git ~/RoboCore
cd ~/RoboCore
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt   # meshcore, qrcode[png], lxmf (brings rns)
mkdir -p logs
```

RoboCore-One has `meshcore` 2.3.24, `rns` 1.6.2, `lxmf` 1.3.2. A newer
meshcore_py is usually fine; if something breaks, pin those versions.

## 5. The radio

1. Flash the companion **USB** firmware with the MeshCore web flasher (you).
   RoboCore-One's radio reports 160 max contacts.
2. Plug it in; it appears as `/dev/ttyACM0`.
3. Name, position and LoRa settings (the settings **must match the local
   mesh**; these are RoboCore-One's):

```bash
.venv/bin/python setup_radio.py                                  # show what it has
.venv/bin/python setup_radio.py --name RoboCore-Two --radio 910.525,62.5,7,5 --power 20
.venv/bin/python setup_radio.py --lat <lat> --lon <lon>           # where it sits (not in git)
```

`setup_radio.py` sends a flood advert at the end. The radio's clock is set
from the Pi by the listener at every start (the radio has no RTC).

## 6. Databases and this bot's settings

```bash
.venv/bin/python db_init.py          # creates data/ (700) and both DBs (600), seeds settings
```

The seed already carries RoboCore-One's choices (`public_commands` =
`info, help`, the full `user_commands` list, relay `per_hour` 100, rooms
`ttl_days` 15, `[contacts]` defaults, owner `0ef56ae89e98` in
`allowed_senders` and `report_to`). Then set what must differ per bot:

*Zero:* the federation tag defaults to the hostname's last part
(`RoboCore-Zero` -> `Zero`), so nothing to set for federation.

```bash
./set_config.py bot tag R2                        # short and unique per bot (federation, later)
./show_config.py                                  # look it over
```

**Two bots on one mesh.** Both would answer `!info` / `!help` in shared
channels. Pick one to answer: on the other,
`./set_config.py channel:* commands no`. Each bot has its own users,
rooms and queue; DMs go only to the bot they're sent to.

## 7. Services, permissions, log rotation, journal (you)

```bash
sudo bash ~/RoboCore/systemd/install_service.sh             # radio plugged in
sudo bash ~/RoboCore/systemd/install_service.sh --no-start  # no radio yet
```

With `--no-start` everything is installed but the bot isn't enabled or
started. Without a radio it can still run: it retries the radio every
10 s (logging that once an hour) and answers LXMF commands. To run it
before the radio arrives: `sudo systemctl enable --now robocore-listener`;
it connects to the radio by itself when it's plugged in.

This one script (safe to re-run) installs and starts `robocore-listener`
(`Restart=always`), the passwordless start/stop/restart rule for it, the
passwordless `/usr/sbin/reboot` rule (mesh `reboot` command),
`/etc/logrotate.d/robocore`, and the **persistent journal** override
(`/etc/systemd/journald.conf.d/50-robocore-persistent.conf`; Pi OS keeps
the journal in RAM otherwise).

The listener's first start sends a flood advert and a DM report to the
owner.

## 8. Reticulum (rnsd)

1. Copy RoboCore-One's `~/.reticulum/config` (public TCP nodes, no
   secrets) via the PC, **not** `~/.reticulum/storage` (that's the node's
   own identity; each node makes its own):

```powershell
scp radiomanalpha@RoboCore-One.local:.reticulum/config $env:TEMP\rns-config
ssh radiomanalpha@RoboCore-Two.local "mkdir -p ~/.reticulum"
scp $env:TEMP\rns-config radiomanalpha@RoboCore-Two.local:.reticulum/config
```

   *Zero:* simpler to copy **Two's** config instead: it already has no
   LAN server block and has the link to One. Over SSH, PC in the middle:
   `ssh Two 'cat ~/.reticulum/config' | ssh NEW 'mkdir -p ~/.reticulum && cat > ~/.reticulum/config'`.

2. Check it has `enable_transport = false` (a plain client) and the dead
   testnet hosts disabled. **Remove the `[[LAN server for RoboCore peers]]`
   block** from the copy (only RoboCore-One listens) and, if the new Pi is
   on the home network, add a direct link to One instead (X5; the home
   Wi-Fi drops the multicast `AutoInterface` needs, so leave that off):

```
  [[LAN link to RoboCore-One]]
    type = TCPClientInterface
    interface_enabled = true
    target_host = RoboCore-One.local
    target_port = 4242
```

   Check after step 3: `.venv/bin/rnstatus` shows it Up, and on One the
   LAN server shows one more client.
3. **(you)** `sudo bash ~/RoboCore/systemd/install_rnsd.sh` (service +
   passwordless restart rule). Check: `.venv/bin/rnstatus`. rnsd doesn't
   need the radio, so this can be done before it arrives; its first start
   creates the node's own identity in `~/.reticulum/storage`.
4. LXMF bot: settings, identity, service. The addresses are the owner's
   (not in git). *Zero:* the assistant copied One's two values straight
   from One's database into the new Pi's `set_config.py` over SSH,
   without printing them; the display name is the Pi's name:

```bash
./set_config.py lxmf propagation_node <node hash> --new
./set_config.py lxmf owner_address <owner's Sideband address> --new
./set_config.py lxmf display_name RoboCore-Two --new
.venv/bin/python lxmf_send.py --show      # makes secrets/lxmf_identity, prints the bot's address
.venv/bin/python lxmf_send.py --announce  # first time: one-time proof-of-work stamp (~2 min on a Zero 2 W, 29 s on a Pi 5)
```

5. **(you)** `sudo bash ~/RoboCore/systemd/install_lxmf.sh` (service
   `robocore-lxmf`, starts after rnsd; passwordless restart rule;
   logrotate). Check: `tail logs/lxmf.log`; message the bot from Sideband,
   it answers "got it".

## 9. Nightly backup

```bash
bash ~/RoboCore/systemd/install_cron.sh    # 03:30 every night, keeps 30, log in logs/backup.log
bash ~/RoboCore/systemd/install_cron.sh --health   # + 07:05 the morning health check (spec 28; give the other options again too)
.venv/bin/python backup_db.py --keep 30 >> logs/backup.log 2>&1   # the first one now
```

Without that first run `check_live.sh` reports "no backups" until 03:30.

### Off-Pi backups (optional, needs a second Pi)

RoboCore-One copies its backups to RoboCore-Two every night. To set the
same up between any two Pis (here: SENDER copies to RECEIVER), no sudo:

1. On SENDER, a key used only for this:
   `ssh-keygen -t ed25519 -N "" -C "robocore-backup@SENDER" -f ~/.ssh/robocore_backup`
2. On RECEIVER, a folder and the key, locked down so it can only *add*
   files there (no shell, no reading, no delete, no overwrite):

```bash
mkdir -p ~/SENDER-backups && chmod 700 ~/SENDER-backups
echo 'restrict,command="/usr/bin/rrsync -wo -no-del -no-overwrite /home/radiomanalpha/SENDER-backups" <contents of SENDER's robocore_backup.pub>' >> ~/.ssh/authorized_keys
```

3. On SENDER, trust RECEIVER's host key (compare `ssh-keyscan -t ed25519
   RECEIVER.local | ssh-keygen -lf -` with what the PC recorded, then
   append it to `~/.ssh/known_hosts`).
4. Cron: on SENDER `bash ~/RoboCore/systemd/install_cron.sh --copy-to RECEIVER.local`
   (03:35), on RECEIVER `bash ~/RoboCore/systemd/install_cron.sh --receive ~/SENDER-backups 60`
   (prunes at 03:50). Test now: `bash ~/RoboCore/copy_backups.sh RECEIVER.local`.

`check_setup.sh` then checks the key, the last copy, and (on the receiver)
that a backup arrived in the last 2 days.

**A receiver for two senders** (Two receives from One and from Zero since
2026-12-11): each sender gets its own folder and key line, and the prune
jobs share one tag, so give **all** of them in one call or the second
replaces the first:
`bash ~/RoboCore/systemd/install_cron.sh --receive ~/RoboCore-One-backups 60 --receive ~/RoboCore-Zero-backups 60`.
*Zero:* the assistant trusted Two's host key only after checking it
matched the PC's record (`ssh-keyscan` on Zero vs `ssh-keygen -F` on the PC).

## 10. Channels

- `Public` is on every radio. Hashtag channels by DM from RadioManAlpha:
  `addchan #test` (or `add_channel.py add "#test"`).
- Private channels: only if this bot should be in them. `add_channel.py add
  "Geeks"` asks for the secret with hidden input; get it from your app or
  from RoboCore-One's `secrets/Geeks.txt` (copy via the PC, never print it,
  never commit it). It writes this Pi's own `secrets/` (700/600).
- Descriptions: `describe #test A really cool test channel` by DM (RoboCore-One
  has `#test`: "A really cool test channel", `Geeks`: "Conversations for geeks").

## 11. In the MeshCore app on RadioManAlpha (you)

- Add the new bot as a contact (after its advert), DM it `ping`.
- Telemetry: grant it location/telemetry in the app if you want `where` to
  work both ways; on the bot side `grant_telemetry.py RadioManAlpha` (stop
  the listener first).

## A Pi with no radio yet

Do steps 1–4, 6–9 (`--no-start` in step 7), skip 5, 10, 11; 12 and 13
work without a radio. `check_setup.sh`
then reports only the radio and the bot service as missing. To have it
answer LXMF commands meanwhile, enable the listener anyway
(`sudo systemctl enable --now robocore-listener`; RoboCore-Two runs like
this). When the radio arrives: plug it in (a running listener connects by
itself), step 5 with the listener stopped, then 10, 11 and 14. (RoboCore-Two was
set up this way on 2026-12-09.)

## 12. Join the federation group

Any time after step 8 (the bot needs `robocore-lxmf` running; no radio
needed). Each pair of bots adds the other once, both ways. By DM from an
owner: on every bot already in the group `peer add NEW <new bot's LXMF
address>`, and on the new bot `peer add TAG <address>` for each of them.
(The assistant can do the same over SSH with `Federation.add_peer`, logged
"via Claude"; the addresses come from each bot's `bots` table and
`logs/lxmf.log`, and stay out of git.)

Then, by itself:

1. The new bot hears HELLO, **joins the group** ("joined group ... from One").
2. It sees it has never had a full sync, so it **asks one bot for a full
   sync first**, and its peers hold back the change log meanwhile
   ([rebuild-a-bot.md](rebuild-a-bot.md), the rule).
3. *Zero:* the full sync from One took about a minute (people, profiles,
   rooms and posts, STATREPs, settings, web accounts, heard).

Check it: run `.venv/bin/python group_digest.py` on **every** bot. The
lines must be identical (count and digest per area); the last line says
"audits on". If one area differs, `sync audit PEER` repairs it, or the
nightly audit will.

## 13. Web pages

```bash
sudo bash ~/RoboCore/systemd/install_web.sh   # (you) robocore-web on :8080, makes secrets/web_secret
```

Check from the PC: `http://<Pi's LAN address>:8080/` shows Home. Web
accounts come from the group, so owners sign in with their usual
password (a new browser asks for a code, sent over the mesh or LXMF).
To open it to the internet: [cloudflare-setup.md](cloudflare-setup.md),
"Another Pi".

## 13b. Security basics

```bash
sudo bash ~/RoboCore/systemd/install_security.sh   # (you) automatic security updates, SSH keys only
```

Safe to re-run; it won't switch off SSH passwords unless this user has
a key in `~/.ssh/authorized_keys` (no lock-out). Raspberry Pi Connect
isn't affected. Done on all three Pis 2026-12-11.

## 13c. The owner's menu (robomenu)

```bash
ln -sf ~/RoboCore/robomenu.py ~/robomenu.py
ln -sf ~/RoboCore/robomenu.md ~/robomenu.md
```

Then, **on the PC**, add the new bot's tag to `NODES` in `robomenu.py`,
push, and `git pull` on every Pi, so each bot gets "Compare with" and
"Full sync from" lines for it (`robomenu.md`, "A new node").

## 14. Check

```bash
bash ~/RoboCore/check_setup.sh          # expect "0 missing"
```

Then by DM: `ping`, `status`, `help`, `contacts`. Update CLAUDE.md,
HANDOFF.md §2 and SESSION_NOTES.md with the new Pi.

*Zero:* `check_setup.sh` then says only the radio is missing, plus "no
off-Pi copy of backups" (only One copies to Two so far; off-site backups
are backlog). `check_live.sh`: 0 problems, the radio warning.

## Lessons from RoboCore-Zero (2026-12-11)

- The whole run needed no fixes to the installers: `install_rnsd.sh`,
  `install_service.sh --no-start` + `systemctl enable --now`,
  `install_lxmf.sh`, `install_web.sh` and `install_cron.sh` worked as-is on
  a Pi 5 with the desktop OS.
- `pip install` once hit "connection broken" on PyPI and retried by
  itself; check the versions at the end (`pip list | grep -E
  "meshcore|rns|lxmf"`).
- Joining the group showed a bug that two bots had carried for a day
  without anyone noticing: a room member's "joined" time was never
  overwritten by an incoming copy, so One and Two disagreed for ever
  (each audit "repaired" it, neither changed). Fixed; and
  `group_digest.py` now makes such differences easy to see.
- Logging and the SD card: on the Zero 2 W bots (microSD) the persistent
  journal and the logs are the main writes; see the backlog item on
  keeping logs in RAM. An NVMe Pi 5 doesn't need it.

## What's deliberately *not* copied from RoboCore-One

| Thing | Why |
|---|---|
| `data/*.db` | each bot has its own users, rooms, queue and log (copy only to *replace* a Pi: stop the listener, copy both files from a backup, start) |
| `~/.reticulum/storage` | the node's identity |
| `secrets/lxmf_identity` | the bot's LXMF identity (= its address) |
| the radio's private key | each radio is its own node |
| `secrets/` | only for private channels this bot should join |
| owner coordinates, Wi-Fi details | never in git (the repo is public) |

## Replacing RoboCore-One (same bot, new hardware)

Do steps 1–5 with the **same** hostname and radio (or the radio's key
exported/imported), then instead of a fresh database copy the latest
`backups/<date>/` from the old Pi into `data/` (listener stopped), copy
`secrets/` and `~/.reticulum/` (storage included this time), and carry on
from step 7.
