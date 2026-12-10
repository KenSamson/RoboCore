#!/bin/bash
# Off-Pi copies of the nightly database backups.
#
# On the Pi that makes backups (cron, after backup_db.py):
#     bash copy_backups.sh RoboCore-Two.local
#   copies new folders from ~/RoboCore/backups/ to the other Pi with the
#   backup-only key ~/.ssh/robocore_backup.
#
# On the Pi that receives them (cron, once a night):
#     bash copy_backups.sh --prune ~/RoboCore-One-backups 60
#   keeps the newest 60 folders there, deletes older ones.
#
# On the receiving Pi the key is locked down in ~/.ssh/authorized_keys:
#   restrict,command="/usr/bin/rrsync -wo -no-del -no-overwrite DIR" ssh-ed25519 ...
# so the sender can only ADD new files in DIR: no shell, no reading, no
# deleting or overwriting what's already there. Pruning is the receiver's
# own job. Setup: docs/new-pi-setup.md, "Off-Pi backups".
set -uo pipefail
stamp() { date '+%Y-%m-%d %H:%M:%S'; }

if [ "${1:-}" = "--prune" ]; then
    dir="${2:?usage: copy_backups.sh --prune DIR KEEP}"; keep="${3:?usage: copy_backups.sh --prune DIR KEEP}"
    [ -d "$dir" ] || { echo "$(stamp) prune: no $dir"; exit 1; }
    mapfile -t old < <(find "$dir" -mindepth 1 -maxdepth 1 -type d -name '20*' | sort | head -n -"$keep")
    for d in "${old[@]}"; do rm -rf -- "$d"; done
    n=$(find "$dir" -mindepth 1 -maxdepth 1 -type d -name '20*' | wc -l)
    echo "$(stamp) prune $dir: removed ${#old[@]}, $n kept (max $keep)"
    exit 0
fi

host="${1:?usage: copy_backups.sh HOST | --prune DIR KEEP}"
src="$HOME/RoboCore/backups/"
key="$HOME/.ssh/robocore_backup"
[ -f "$key" ] || { echo "$(stamp) copy to $host: FAILED no key $key"; exit 1; }
out=$(rsync -a --stats -e "ssh -i $key -o BatchMode=yes -o ConnectTimeout=20 -o IdentitiesOnly=yes" \
      "$src" "radiomanalpha@$host:" 2>&1)
rc=$?
files=$(sed -n 's/^Number of regular files transferred: *//p' <<<"$out")
if [ $rc -eq 0 ]; then
    echo "$(stamp) copy to $host: ok, ${files:-0} new file(s)"
else
    echo "$(stamp) copy to $host: FAILED (rsync $rc): $(tail -n 2 <<<"$out" | tr '\n' ' ')"
fi
exit $rc
