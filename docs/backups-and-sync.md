# Backups and group sync: how they work (as built)

One page on two things that run by themselves every day: the **backups**
(nightly, three copies of every bot) and the **group sync** (the three
bots keeping one shared copy of people, rooms, STATREPs and so on). How
to *restore* is in [rebuild-a-bot.md](rebuild-a-bot.md); how to *set up*
a new Pi's backups is in [new-pi-setup.md](new-pi-setup.md); the Mega
part in detail is in [cloud-backup-plan.md](cloud-backup-plan.md); the
sync design is spec §23 and [federation-build.md](federation-build.md).
State as of 2026-12-12.

---

## Backups

### What a backup is

`backup_db.py` copies both databases (`data/robocore.db` and
`data/robocore-log.db`) with SQLite's online backup (safe while the bot
runs), checks each copy (`PRAGMA integrity_check`, logged as
"integrity ok"), and copies the bot's `secrets/` folder too (its LXMF
identity, private channel keys, web secret) so a restored bot keeps its
address. One folder per run: `~/RoboCore/backups/<YYYY-MM-DD_HHMMSS>/`,
mode 700/600. **Never print what's in a backup's `secrets/`.**

### The nightly schedule (user crontab on each Pi, `crontab -l`)

| Time | One | Two | Zero |
|---|---|---|---|
| 03:30 | `backup_db.py --keep 30` | same | same |
| 03:35 | `copy_backups.sh` to **Two** and to **Zero** | `copy_backups.sh` to **Zero** | `copy_backups.sh` to **Two** |
| 03:50 | | prune `~/RoboCore-One-backups` and `~/RoboCore-Zero-backups` to 60 | prune `~/RoboCore-One-backups` and `~/RoboCore-Two-backups` to 60 |
| 04:00 | | | `cloud_backup.sh --keep 30`: every bot's newest backup to Mega |

So every bot's backup exists in three or four places: on itself (30
kept), on one or two other Pis (60 kept), and on Mega (30 kept per bot).

| Backup of | On itself | On another Pi | Mega |
|---|---|---|---|
| One | `~/RoboCore/backups/` | Two and Zero: `~/RoboCore-One-backups/` | `mega-crypt:RoboCore-One/` |
| Two | `~/RoboCore/backups/` | Zero: `~/RoboCore-Two-backups/` | `mega-crypt:RoboCore-Two/` |
| Zero | `~/RoboCore/backups/` | Two: `~/RoboCore-Zero-backups/` | `mega-crypt:RoboCore-Zero/` |

### The Pi-to-Pi copies (`copy_backups.sh`)

- The sender uses its own backup-only key `~/.ssh/robocore_backup` and
  copies new folders with rsync.
- On the receiver, that key is locked in `~/.ssh/authorized_keys` to
  `rrsync -wo -no-del -no-overwrite <folder>`: the sender can only
  **add** files to that one folder. It can't read, delete or overwrite
  anything there, and gets no shell. So a broken or hacked bot can't
  destroy the other Pi's copies.
- Pruning (keeping the newest 60) is the receiver's own job, at 03:50.
- **Never print, copy or move the backup keys.**

### Off-site: Mega (`cloud_backup.sh`, on Zero only)

- Only Zero holds the Mega login (rclone remotes `mega:` and
  `mega-crypt:` in Zero's `~/.config/rclone/rclone.conf`: **never print,
  copy or move it**; the owner typed the Mega and encryption passwords).
- At 04:00 it uploads, for Zero and for every bot whose backups are
  copied to Zero, the newest folder not yet in the cloud, **encrypted on
  the Pi first** (rclone crypt; Mega only sees scrambled names and
  contents).
- Mega keeps no checksums, so after each upload it **downloads the
  backup again, decrypts it and compares every byte**.
- Then it keeps the newest 30 per bot in the cloud.
- One line per bot in `logs/backup.log`:
  `cloud RoboCore-One: ok, uploaded <folder>, checked, N kept (max 30), 0 removed`,
  or `CLOUD BACKUP FAILED`. The time of the last fully good run goes to
  `logs/cloud_backup.last`.
- rclone is v1.76.1 from rclone.org (Debian's is too old for Mega).

### Checking that backups ran

- `tail -n 15 ~/RoboCore/logs/backup.log` on each Pi: look for
  "integrity ok", "copy to ...: ok", "prune ...", and on Zero
  "cloud ...: ok".
- `bash check_live.sh` flags a newest backup older than 26 h and a
  missing "integrity ok".
- `bash check_setup.sh` checks the cron lines and keys are in place.
- Restore test done 2026-12-11: One's backup from Mega came back
  identical (same sha256) and passed the integrity check.

### Restoring

[rebuild-a-bot.md](rebuild-a-bot.md), path A (from a backup, including
getting one from Mega). The rule there matters: a restored bot rejoins
its group and catches up from its peers, so the group's newer data wins
over the old backup.

---

## Group sync (federation inside group RoboCore-Fed0)

### What is shared and what isn't

Shared by every bot of the group (change it on any bot, the others
follow): people (roles, tags, names, aliases), profiles and the profile
field list, STATREPs and the STATREP questions, rooms (rooms, members,
bans, posts, read positions), web accounts, who heard whom (and places,
with `share_places`), news, and the group settings (`groupsettings.GROUP`,
e.g. all of `[places]`, `[statrep]`, `[room:*]`, web policy, command
lists).

Per bot: its radio and **channels**, its Pi owners, its delivery queue,
its web address and internet settings, its logs.

### How a change travels

1. **Something changes** on a bot: a command, a web page, `set_config.py`
   or SQL. SQLite triggers mark it dirty (`setting_dirty`), or the code
   records it (`fedsync.record(kind, key, body)`).
2. It goes into that bot's **change log** (`changes` table) with its
   origin (a random id per bot) and time. Refused while the bot's clock
   isn't synced (`clock.py`): a wrong clock would make "last change wins"
   pick wrongly.
3. **Pulled, not pushed:** every `[federation] heartbeat_min` (10) each
   bot sends its peers a SYNC saying how far it holds each origin's log.
   A peer that sees it is behind gets a CHANGES batch of what it lacks
   (oldest first, at most `sync_bytes_per_min` 20000 bytes a minute).
   In practice a change reaches the others in under a minute, at worst
   about 10.
4. The receiver **applies** it: for each record, the **last change wins**
   (by the time it was made); a delete travels as a value of nothing.
5. Everything bot-to-bot travels as LXMF messages (title `robocore/1`,
   JSON) through `lxmf_queue` and `robocore-lxmf`; over Reticulum, never
   through Cloudflare. At home One and Two talk directly over a TCP link
   on the LAN; the public Reticulum nodes are the fallback.

Kinds on the group layer (each a `groupsettings.Kind`): `setting`,
`user_info` (profiles), `statrep`, `statrep_expect`, `room`,
`room_member`, `room_ban`, `room_post`, `room_read`, `web_account`,
`heard`, `news`; people go through `people.py`'s `person.set`.

### The nightly audit and the full sync (`fedaudit.py`)

- Each night at `[federation] audit_hour` (4) every pair of peers
  compares what it holds, area by area (people, profiles, statreps,
  rooms, room posts, room reads, web accounts, heard, news, settings):
  one digest per area, then 256 bucket digests, then the differing
  records, and repairs them (newest version wins both ways).
- Records younger than `audit_settle_s` (300 s) are left out (they may
  still be on their way).
- Owners get a notice only when an audit **fails** or repairs more than
  `audit_tell` (20) records. A quiet group sends nothing.
- A **full sync** (everything, not just the log) runs once a month, and
  whenever a bot's log is too old to catch up from (the log keeps
  `log_keep_days`, 30). A bot that hasn't had a full sync within
  `full_sync_days` (30) asks a peer for one before it audits.

### Checking that sync is healthy

- `.venv/bin/python group_digest.py` on each bot: one line per area with
  a count and a digest. **The same on all three = in agreement.** Right
  after a change they may differ for about 5 minutes (the settle time);
  run it again.
- `grep -E "sync|audit" logs/listener.log | tail`: "SYNC from Two",
  "sync: N change(s) from One (...)", audit results.
- Stuck bot-to-bot messages: rows in `lxmf_queue` with state `sending`
  for more than 10 minutes. Since 2026-12-12 `robocore-lxmf` resends
  them at start and every 10 minutes; before that, restarting it right
  after the listener queued messages stalled that bot for up to an hour.
- Mesh commands (owners): `sync` (status), `sync audit [PEER]`,
  `sync full PEER`, `peers`.
- `bash check_live.sh`: services, peers up, queues, errors.

### When something looks wrong

- Digests differ for more than 10 minutes: check `peers` (is the peer
  up?), `lxmf_queue` for stuck rows, `logs/lxmf.log` and
  `logs/listener.log` on both sides; `sync audit PEER` repairs and says
  what it fixed.
- A bot was off for days: nothing to do; it catches up from its peers'
  logs, or a full sync if it was gone longer than 30 days.
- A wiped or replaced bot: [rebuild-a-bot.md](rebuild-a-bot.md).
- After a schema change, restart order on each bot: listener (it
  migrates), then robocore-lxmf, then robocore-web.
