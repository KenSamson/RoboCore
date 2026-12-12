# Bringing a bot back (wiped, replaced or restored)

What to do when one bot of a federation group loses its SD card or
NVMe, is replaced by new hardware, or is set up again from nothing.
The other bots keep running the whole time, and the group carries on
without it.

The load test (`tests/test_load.py`, backlog B3 F9) runs path B below
on every full test run. In that test, three bots run a busy week with
100 people, then Two is wiped and rebuilt, and the test checks that it
ends up holding exactly what the others hold.

## The rule that keeps this safe (owner, 2026-12-11)

A bot takes part in audits only if it has had a **full sync** from a
good peer within `[federation] full_sync_days` (30). The time of that
sync is kept in `[federation] last_full_sync`; `sync` shows it as
"full sync MM-DD", or "no audits: waiting for a full sync".

- **A bot starting from nothing:** it tells its peers to **hold the
  change log**, then asks a ready peer for a full sync. A full sync
  copies everything, including the last few minutes, and ends by moving
  the change-log marks to the peer's. Only then does the change log
  carry on, sending just what changed afterwards. Nothing arrives twice,
  and there are no audits before the full sync.
- **Monthly:** every bot does a full sync each month, at `audit_hour`, a
  few days before its last one is 30 days old. If a bot is off long
  enough that its last full sync runs out, it does no audits until it
  has had a new one.
- **If every bot ran out** (all of them off for over a month): the bot
  with the lowest origin id that still holds the group's data counts as
  the good copy. The others full-sync from it, and the owners are told.
- **What owners start always runs:** `sync audit`, `sync full` and
  `group merge` don't wait for these rules.

## Before you start: which case is it?

| You have | Path |
|---|---|
| A recent backup (`backups/<date>/` on the Pi; on another Pi in `~/RoboCore-<Bot>-backups/`; encrypted on Mega, see "Getting a backup from Mega" below). Since 2026-12-11 every backup carries the bot's `secrets/` too | **A. Restore** (best: keeps everything, its address and the log of messages too) |
| No backup, but the bot's `secrets/` folder (its LXMF identity) | **B. Rebuild, same address** |
| Nothing at all | **C. Rebuild, new address** |

In every case, first **get the Pi fully working on its own**: flash the
card and follow [new-pi-setup.md](new-pi-setup.md) steps 1–8. That
covers packages, code, the venv, the radio, the services and Reticulum.
Use the **same hostname and tag** as before. Check it with
`bash check_setup.sh`. Don't peer it with the others until that's done:
peering is the moment it joins the group.

## A. Restore from a backup

1. Stop the listener and copy the newest backup's two `.db` files into
   `~/RoboCore/data/` (mode 600). If the backup has a `secrets/` folder
   (all since 2026-12-11), copy its contents into `~/RoboCore/secrets/`
   (700, files 600) **before** starting `robocore-lxmf`: the bot keeps
   its LXMF address, so the other bots and Sideband know it at once.
   (`~/.reticulum/storage` isn't backed up; a new one is fine.)
2. Start the listener. The other bots notice that they hold more of
   this bot's own changes than it does ("restored from a backup?" in
   the log). It carries on numbering after them, and the change log
   brings it what it missed.
3. Send `sync full` to that bot. It picks a peer and copies everything
   changed since the backup. If the backup is older than
   `full_sync_days`, it does this by itself anyway.
4. Check it (below).

## Getting a backup from Mega

Zero uploads the newest backup of every bot to Mega each night at 04:00,
encrypted (`cloud_backup.sh`, [cloud-backup-plan.md](cloud-backup-plan.md)).
Folders are `RoboCore-<Bot>/<date-time>/`; Mega shows only scrambled
names.

**If Zero is working** (it has the keys): in Zero's shell

```bash
cd ~/RoboCore && bash cloud_backup.sh --list        # bots, how many, newest
rclone lsf mega-crypt:RoboCore-One/                 # that bot's backups
rclone copy mega-crypt:RoboCore-One/<date-time> ~/restore-One
```

then copy `~/restore-One` to the Pi being restored (from the PC, `scp
-r`, or `rsync`), and carry on with path A. Delete `~/restore-One`
afterwards: it holds that bot's secrets.

**If Zero is gone too** (any computer with internet: the PC, a new Pi):

1. Install rclone: on a Pi the `.deb` from https://rclone.org/downloads/
   (Debian's own package is too old for Mega); on Windows
   `winget install Rclone.Rclone`.
2. `rclone config`: make **the same two remotes with the same answers**
   as in cloud-backup-plan.md: `mega` (your Mega email and password) and
   `mega-crypt` (crypt over `mega:RoboCore`, standard names, encrypted
   folder names, and **the same two crypt passwords from your password
   manager**). With different crypt passwords the names stay scrambled
   and nothing can be read: rclone shows no error, just no folders.
3. `rclone lsf mega-crypt:` lists `RoboCore-One/`, `RoboCore-Two/`,
   `RoboCore-Zero/`. Then `rclone copy mega-crypt:RoboCore-<Bot>/<date-time> restore-<Bot>`.
4. Check before using it: `sqlite3 restore-<Bot>/robocore.db "pragma integrity_check"`
   says `ok`. Then path A on the rebuilt Pi; on Zero also set up
   `cloud_backup.sh` again (cloud-backup-plan.md, "The owner's part").

Tried 2026-12-11: One's backup from Mega came back identical (same
sha256) to One's own copy.

## B. Rebuild with the same address (secrets kept)

1. New databases, as in new-pi-setup.md step 6. Copy `secrets/` back
   (from the old Pi, or from any backup's `secrets/`), so the bot keeps
   its LXMF address.
2. The other bots still know it, so on **the rebuilt bot only**:
   `peer add One <One's address>` and `peer add Zero <Zero's address>`
   (the addresses are in each bot's `[lxmf]` settings, never in git).
3. It joins the group by itself, holds the change log and asks a
   ready peer for a full sync. Watch `sync` on it: "full sync from One
   started", then "full sync MM-DD". With 100 people this is a few
   hundred messages, a matter of minutes.
4. Check it (below).

## C. Rebuild with a new address (nothing kept)

As B, but the others knew its old address:

1. On **each other bot**: `peer del TAG`, then `peer add TAG <new address>`.
2. On the rebuilt bot: `peer add` each of the others.
3. Then as B from step 3.

Its origin id is new in every path except A. The other bots learn the
new id when it says hello, and the old id's changes stay valid.

## Check it

- `sync` on the rebuilt bot shows "full sync MM-DD" (today), every peer
  "has all", and no "waiting".
- `group` shows the same group and peers as the other bots.
- Spot checks: `rooms`, `last ROOM 3`, `user NAME` and `statrep NAME`
  give the same answers on the rebuilt bot as on another bot. Owners can
  sign in on its web pages with their usual password; a new browser asks
  for a code.
- **The next morning:** `sync` shows every peer "ok" after the nightly
  audit, with nothing repaired.

## What doesn't come back without a backup

These stay on each bot and aren't shared by the group, so paths B and C
start without them:

- the log of every message (`robocore-log.db`) and its own delivery
  queue;
- settings that are this bot's own: `[lxmf]` phone address and
  propagation node, radio name, channels, and the keys in `secrets/`
  (set them up again as in new-pi-setup.md);
- web sessions and trusted browsers: people sign in again, and a new
  browser asks for a code;
- positions it heard itself. The places other bots share do come back,
  as "via TAG".
