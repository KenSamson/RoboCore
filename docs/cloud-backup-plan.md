# Cloud backups to Mega

**Status 2026-12-11: live.** The owner set up the Mega login on Zero; first upload of all three bots ok (40 s); restore test ok (One's backup came back with the same sha256 as One's local copy, `integrity_check` ok).
`cloud_backup.sh` is in the repo and its 04:00 job is on **RoboCore-Zero
only** (one Pi holds the Mega login). Zero holds the newest backups of all
three bots: its own, Two's (copied from Two at 03:35) and One's (copied
from One at 03:35). It uploads the newest of each, encrypted, to
`mega-crypt:RoboCore-<Bot>/<date-time>/` and keeps 30 per bot. The
Pi-to-Pi copies (One to Two and Zero, Zero to Two, Two to Zero) stay as
they are; Mega is the extra copy off the premises. Tried against a local
encrypted fake cloud (upload, skip, prune, tampering caught). Mega keeps
no file checksums, so the check after each upload downloads the backup
again, decrypts it and compares every byte (`rclone check --download`). rclone is
v1.76.1 from rclone.org on Zero (Debian's 1.60 is too old for Mega).

### The owner's part: `rclone config` on Zero

From the PC: `ssh -t radiomanalpha@192.168.216.82 rclone config`. Use an
account **without two-factor login**: rclone signs in afresh every
night and can't type a 2FA code. A separate free Mega account just for
these backups is best. Answers:

| rclone asks | answer |
|---|---|
| `n/s/q>` | `n` (new remote) |
| name | `mega` |
| Storage | `mega` |
| user | the Mega account's email |
| password | `y`, then type it twice (hidden) |
| 2fa | Enter (empty) |
| advanced config | `n` |
| keep this remote | `y` |
| `n/s/q>` | `n` |
| name | `mega-crypt` |
| Storage | `crypt` |
| remote | `mega:RoboCore` |
| filename_encryption | `1` (standard) |
| directory_name_encryption | `1` (true) |
| password | `y`, type a new one twice, **save it in your password manager** |
| password2 (salt) | `y`, type another twice, **save it too** |
| advanced config | `n` |
| keep this remote | `y` |
| `e/n/d/r/c/s/q>` | `q` |

Without the two crypt passwords the cloud copy can't be read by anyone,
including you after losing all three Pis. Then tell the assistant: it
runs `bash cloud_backup.sh` once, looks at the names in Mega (encrypted),
and does a restore test into a scratch folder.

---

Original plan (2026-12-09), kept for the reasoning:

Decided 2026-12-09 22:40 by the owner: **off-site backups go to Mega**
("it's future work, but I don't want it to get lost"). Nothing here is
built yet. This file is the concept and design so it can be picked up
any time.

## Why

Today each Pi backs up its own databases nightly, and RoboCore-One's
backups are also copied to RoboCore-Two:

| Time | Pi | Job (user crontab) |
|---|---|---|
| 03:30 | both | `backup_db.py --keep 30` → `~/RoboCore/backups/<date-time>/` (`# robocore-backup`) |
| 03:35 | One | `copy_backups.sh RoboCore-Two.local` → Two `~/RoboCore-One-backups/` (write-only key, `# robocore-backup-copy`) |
| 03:50 | Two | prunes `~/RoboCore-One-backups/` to 60 (`# robocore-backup-prune`) |

Both Pis sit side by side on the same power and Wi-Fi, so a fire, theft,
power surge or SD-card wear-out could take both. **RoboCore-Two's own
backups aren't copied anywhere** (an open item in HANDOFF). A cloud copy
covers both.

Size: one night's backup is ~0.8 MB today (both DBs, compressed by
nothing). 30 nights per Pi ≈ 25 MB; years of growth stay far below Mega's
free 20 GB.

## Design

```
03:30 backup_db.py ──> backups/<date-time>/ ──> 03:45 cloud_backup.sh ──> rclone crypt ──> Mega
                                                     (newest only, then prune to 30)    RoboCore/<Pi name>/<date-time>/
```

- **Tool: `rclone`** (Debian package `rclone`; owner installs it with
  `sudo apt install rclone`). Two remotes in `~/.config/rclone/rclone.conf`
  (mode 600, never in git):
  - `mega:` — the Mega account (rclone's `mega` backend: user + password).
  - `mega-crypt:` — rclone `crypt` over `mega:RoboCore`, file names and
    contents encrypted **on the Pi** before upload, so Mega can't read the
    private DMs, room posts and settings inside the backups.
- **Script `cloud_backup.sh`** (new, in the repo), run nightly at **03:45**
  on **both Pis** (after the local backup and One's copy to Two):
  1. Find the newest `backups/<date-time>/` and `rclone copy` it to
     `mega-crypt:<hostname>/<date-time>/` (`--retries 3`, a timeout so a
     hang doesn't stack up night after night).
  2. Check: `rclone check` (or `cryptcheck`) of that folder; on failure
     log `CLOUD BACKUP FAILED` loudly.
  3. Prune: list `mega-crypt:<hostname>/`, delete all but the newest
     `--keep N` (30), `rclone purge` per old folder.
  4. Everything to `logs/backup.log`, like the other two jobs (one
     summary line per night: uploaded / checked / kept).
  5. Exit codes that a later "status"/report line can read (last good
     cloud backup time in a small state file, e.g. `logs/cloud_backup.last`).
- **Cron line** (user crontab, marked `# robocore-backup-cloud`):
  `45 3 * * * cd $HOME/RoboCore && bash cloud_backup.sh --keep 30 >> logs/backup.log 2>&1  # robocore-backup-cloud`
- **`check_setup.sh`**: add checks — rclone installed, both remotes exist
  (`rclone listremotes`), the cron line present, the last cloud backup
  younger than 2 days. Warn (not fail) while not set up.
- **The status report** (12-hourly DM to the owner) could later add
  `cloud ok 03:46` / `cloud FAILED`.
- **Restore** (documented in `docs/new-pi-setup.md` and tested once):
  `rclone copy mega-crypt:<hostname>/<date-time>/ restore/` then the same
  steps as restoring a local backup (stop the listener, copy the two DB
  files into `data/`, start it).

## Credentials and safety

- **Use a separate Mega account just for these backups**, without
  two-factor login: rclone's Mega backend logs in with user + password
  only. A dedicated account limits the damage if a Pi is stolen (the
  password in `rclone.conf` is only obscured, not encrypted), and keeps
  the owner's main account (with 2FA) out of it.
- **The owner types the Mega password and picks the two crypt passwords
  themselves** (`rclone config` on each Pi, or once and copy the conf file
  over SSH). The assistant never sees or types them.
- **Keep the crypt passwords off the Pi** too (a password manager): if
  both Pis are lost, the cloud copy is useless without them.
- Same conf on both Pis (same Mega account, folders by hostname), so
  either Pi can restore the other's backups.
- Never print `rclone.conf` in a transcript or commit it (add it to the
  CLAUDE.md "never print" list when built).

## Risks / things to check when building

- rclone's Mega backend is less maintained than its Google Drive one and
  Mega rate-limits logins (errors like `EAGAIN` / temporarily blocked).
  One login per night should be fine; if it isn't, the fallback is
  Mega's own **MEGAcmd** (`mega-login`, `mega-put`, `mega-rm`), which has
  Raspberry Pi OS builds (check arm64 / Debian 13 availability first),
  with the files encrypted before upload by other means (e.g.
  `age`/`gpg` on a tar of the backup folder).
- Mega's free accounts have a transfer quota; at < 1 MB a night it's not
  a concern.
- A Pi Zero 2 W has 512 MB RAM: rclone is a single Go binary and copes,
  but run it with `--transfers 1 --checkers 2`.

## Steps when we build it

1. Owner: make the Mega account (no 2FA); `sudo apt install rclone` on
   both Pis; `rclone config` → remotes `mega` and `mega-crypt` (assistant
   gives the exact answers to rclone's questions); save the crypt
   passwords in a password manager.
2. Assistant: `cloud_backup.sh`, cron lines on both Pis, `check_setup.sh`
   checks, docs (HANDOFF §2 backups row, new-pi-setup, README, user guide
   §9 "what gets logged"), CLAUDE.md never-print entry.
3. Run it once by hand on each Pi; look in Mega (only encrypted names);
   **restore test** into a scratch folder and open the DBs
   (`PRAGMA integrity_check`).
4. Watch the first two nights in `logs/backup.log`.
