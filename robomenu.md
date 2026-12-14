# robomenu: the routine jobs on a RoboCore Pi

`~/robomenu.py` is a numbered menu for the jobs that come up again and
again on a Pi: updates, backups, restarts, health checks, the group sync,
logs. Start it in a terminal on the Pi (SSH or Raspberry Pi Connect):

    python3 ~/robomenu.py
    python3 ~/robomenu.py --last    # only: when was each job last done

Pick a number, Enter. Jobs that change something (install updates,
reboot, restart a service, full sync, send the report) ask `[y/N]` first.
`sudo` jobs ask for your password on One and Two (Zero has passwordless
sudo). Ctrl-C stops a running job and goes back to the menu.

`~/robomenu.py` and this file are **links** to the copies in
`~/RoboCore/` (in git). Don't edit the ones in `~`: change the repo copy
on the PC, push, and `git pull` on each Pi (menu: "Update the RoboCore
code") brings the new menu to every bot.

## What's on it

| Section | Jobs |
|---|---|
| System | apt update; list waiting updates; apt full-upgrade; apt autoremove; disk/memory/temperature/"reboot needed?"; services running?; reboot |
| RoboCore | git pull; restart the listener / robocore-lxmf / robocore-web; health check now; show the group's morning report; send it to Sideband now; `check_setup.sh`; `group_digest.py`; `show_queue.py` |
| Backups | back up the databases now; list the backups; copy to the other Pi now; upload to Mega now (the last two run this Pi's own cron line, so they do nothing on a Pi without that job) |
| Group sync | sync status; then **per other bot**: "Compare with X" (`sync audit X`: check every area, repair differences) and "Full sync from X" (`sync full X`: copy all of the group's data from X) |
| Logs | when was each job last done; the end of a log (listener, backup, health, lxmf, web, robomenu) |

Order after `git pull` with new code: restart the listener first (it
migrates the database), then robocore-lxmf and robocore-web. Each listener
restart sends a flood advert and a report to the mesh: don't do it for
nothing.

## Logging: "When was each job last done"

Every job run from the menu adds one line to `~/RoboCore/logs/robomenu.log`
(time, job key, ok/failed/stopped, what it was and how long it took).
Backups and the health check also write to `backup.log` / `health.log`,
as the nightly cron jobs do.

"When was each job last done" shows, per job, the last run **from the
menu**, and next to it what the Pi itself knows however the job was done
(cron, over the mesh, by hand):

| Job | "Known on the Pi" comes from |
|---|---|
| apt update | `/var/lib/apt/lists` (automatic updates count too) |
| apt full-upgrade / autoremove | the last entry in `/var/log/apt/history.log` |
| reboot | when the Pi booted |
| git pull | `.git/FETCH_HEAD` |
| health check | this bot's `[health]` check (07:05 cron) |
| back up now | the newest folder in `~/RoboCore/backups/` (03:30 cron) |
| Mega upload | `logs/cloud_backup.last` (Zero, 04:00) |
| Compare with X | the last audit with X (`sync_audits`, nightly at 04:00) |
| Full sync from X | the last full sync from any peer (`[federation] last_full_sync`) |

The morning health report reads this log too: a reboot chosen here is
reported as a note ("rebooted 14h09m ago, from the menu") instead of a
problem to look at. Any other reboot (a crash, a power cut, the mesh
`reboot` command) is still a problem in the report.

## How "Compare" and "Full sync" reach the bot

The menu doesn't talk to the other bots itself. It writes the request
into this bot's settings (`[console] sync`); the running listener picks it
up within a second, runs `sync audit X` / `sync full X` exactly as if the
owner had sent it over the mesh, and writes the reply to
`[console] sync_result`, which the menu prints. So the listener must be
running (the menu says so if it isn't). The result itself shows a few
minutes later under "Sync status" (or `sync` over the mesh).

## A new node

When a bot joins the group (docs/new-pi-setup.md, docs/rebuild-a-bot.md):

1. **On the PC**, in `robomenu.py`, add its tag to `NODES`, e.g.
   `NODES = ["One", "Two", "Zero", "Three"]`. Every other bot then gets
   "Compare with Three" and "Full sync from Three", and the new bot gets
   lines for each of the others. The tag is its `[federation] tag` (the
   end of its hostname, as `group_digest.py` prints it). Commit and push.
2. **On every Pi**: `cd ~/RoboCore && git pull` (or the menu's "Update the
   RoboCore code").
3. **On the new Pi**: make the links in `~` (below).
4. If the new bot copies backups to another Pi or uploads to Mega, its
   cron jobs make the "copy" and "Mega" lines work by themselves
   (`systemd/install_cron.sh`); nothing to add in the menu.
5. Add the new bot to the table "Where it's installed" below.

Until step 1 is done, the menu on a bot that already has the new peer
says at the top: `!! Three in the group but not in this menu: add to NODES`.

A bot that leaves the group: take its tag out of `NODES` the same way.

## Installing on a Pi

    cd ~/RoboCore && git pull
    ln -sf ~/RoboCore/robomenu.py ~/robomenu.py
    ln -sf ~/RoboCore/robomenu.md ~/robomenu.md
    chmod +x ~/RoboCore/robomenu.py

## Where it's installed

| Bot | Host | Since |
|---|---|---|
| One | RoboCore-One.local | 2026-12-13 |
| Two | RoboCore-Two.local | 2026-12-13 |
| Zero | 192.168.216.82 (RoboCore-Zero) | 2026-12-13 |
