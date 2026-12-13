#!/bin/bash
# Cron jobs for backups, in the user's crontab (no sudo). Safe to re-run;
# each job is one line with its own tag, replaced on re-run, other crontab
# lines are kept.
#
#     bash ~/RoboCore/systemd/install_cron.sh
#         03:30 nightly backup_db.py --keep 30           (# robocore-backup)
#     bash ~/RoboCore/systemd/install_cron.sh --copy-to RoboCore-Two.local
#         + 03:35 copy new backups to that Pi             (# robocore-backup-copy)
#     bash ~/RoboCore/systemd/install_cron.sh --receive ~/RoboCore-One-backups 60
#         + 03:50 keep the newest 60 received backups     (# robocore-backup-prune)
#     bash ~/RoboCore/systemd/install_cron.sh --cloud 30
#         + 04:00 newest backups of every bot here to Mega, keep 30 (# robocore-backup-cloud)
#     bash ~/RoboCore/systemd/install_cron.sh --health
#         + 07:05 the morning health check of this bot     (# robocore-health; every bot)
#     bash ~/RoboCore/systemd/install_cron.sh --report
#         + 07:20 send the group's morning report on Sideband (# robocore-health-report; one bot)
#
# Options can be combined and repeated (--copy-to A --copy-to B,
# --receive D1 60 --receive D2 60): give ALL of a Pi's jobs in one call,
# since a call replaces every job of the tags it names.
#
# Off-Pi backups need a key set up first: docs/new-pi-setup.md, "Off-Pi backups".
set -euo pipefail
add=()
while [ $# -gt 0 ]; do
    case "$1" in
        --copy-to) add+=("35 3 * * * cd \$HOME/RoboCore && bash copy_backups.sh $2 >> logs/backup.log 2>&1  # robocore-backup-copy"); shift 2 ;;
        --receive) add+=("50 3 * * * cd \$HOME/RoboCore && bash copy_backups.sh --prune $2 ${3:-60} >> logs/backup.log 2>&1  # robocore-backup-prune"); shift 3 ;;
        --cloud) add+=("0 4 * * * cd \$HOME/RoboCore && bash cloud_backup.sh --keep ${2:-30} >> logs/backup.log 2>&1  # robocore-backup-cloud"); shift 2 ;;
        --health) add+=("5 7 * * * cd \$HOME/RoboCore && .venv/bin/python health_report.py --collect >> logs/health.log 2>&1  # robocore-health"); shift ;;
        --report) add+=("20 7 * * * cd \$HOME/RoboCore && .venv/bin/python health_report.py --send >> logs/health.log 2>&1  # robocore-health-report"); shift ;;
        *) echo "unknown option $1" >&2; exit 1 ;;
    esac
done
LINE='30 3 * * * cd $HOME/RoboCore && .venv/bin/python backup_db.py --keep 30 >> logs/backup.log 2>&1  # robocore-backup'
tags='# robocore-backup$'
for l in "${add[@]}"; do tags="$tags|# ${l##*# }\$"; done
( crontab -l 2>/dev/null | grep -Ev "$tags" || true; echo "$LINE"; for l in "${add[@]}"; do echo "$l"; done ) | crontab -
crontab -l
