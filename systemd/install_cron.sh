#!/bin/bash
# Nightly database backup at 03:30 from the user's crontab (no sudo).
#     bash ~/RoboCore/systemd/install_cron.sh
# Replaces any earlier line tagged "# robocore-backup"; other crontab lines
# are kept. Safe to re-run.
set -euo pipefail
LINE='30 3 * * * cd $HOME/RoboCore && .venv/bin/python backup_db.py --keep 30 >> logs/backup.log 2>&1  # robocore-backup'
( crontab -l 2>/dev/null | grep -v 'robocore-backup' || true; echo "$LINE" ) | crontab -
crontab -l
