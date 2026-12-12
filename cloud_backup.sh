#!/bin/bash
# Off-site copies of the nightly database backups, to Mega, encrypted on
# the Pi first (rclone "crypt" over the Mega remote). Plan and setup:
# docs/cloud-backup-plan.md.
#
#     bash cloud_backup.sh                 # upload the newest backups, keep 30 per bot
#     bash cloud_backup.sh --keep 30 --remote mega-crypt:
#     bash cloud_backup.sh --list          # what's in the cloud (decrypted names)
#
# Uploads, for this Pi and for every bot whose backups were copied here
# (~/RoboCore-<Bot>-backups/, see copy_backups.sh), the newest backup
# folder that isn't in the cloud yet, to REMOTE<bot>/<date-time>/; checks
# it against the local copy (downloads and compares every byte); then keeps the newest KEEP
# folders per bot in the cloud and deletes older ones.
#
# One summary line per bot to stdout (cron appends it to logs/backup.log);
# "CLOUD BACKUP FAILED" on any failure. The time of the last fully good
# run goes to logs/cloud_backup.last (check_setup.sh reads it).
# Never prints rclone.conf or any password.
set -uo pipefail
cd "$(dirname "$0")"
stamp() { date '+%Y-%m-%d %H:%M:%S'; }

keep=30; remote="mega-crypt:"; list=0
while [ $# -gt 0 ]; do
    case "$1" in
        --keep) keep="$2"; shift 2 ;;
        --remote) remote="$2"; shift 2 ;;
        --list) list=1; shift ;;
        *) echo "usage: cloud_backup.sh [--keep N] [--remote REMOTE:] [--list]" >&2; exit 2 ;;
    esac
done
case "$keep" in ''|*[!0-9]*) echo "--keep needs a number" >&2; exit 2 ;; esac
[ "$keep" -ge 1 ] || { echo "--keep must be 1 or more" >&2; exit 2; }

command -v rclone >/dev/null || { echo "$(stamp) cloud: CLOUD BACKUP FAILED: rclone not installed"; exit 1; }
rclone listremotes 2>/dev/null | grep -qx "${remote%%:*}:" \
    || { echo "$(stamp) cloud: CLOUD BACKUP FAILED: no rclone remote ${remote%%:*} (rclone config)"; exit 1; }

RC=(rclone --transfers 1 --checkers 2 --retries 3 --low-level-retries 5 --contimeout 30s --timeout 5m)

if [ $list -eq 1 ]; then
    for b in $(timeout 10m "${RC[@]}" lsf --dirs-only "$remote" 2>/dev/null); do
        n=$(timeout 10m "${RC[@]}" lsf --dirs-only "$remote$b" 2>/dev/null | wc -l)
        last=$(timeout 10m "${RC[@]}" lsf --dirs-only "$remote$b" 2>/dev/null | sort | tail -1)
        echo "${b%/}: $n backup(s), newest ${last%/}"
    done
    exit 0
fi

# bot name -> local folder holding its date-time backup folders
declare -A src
me=$(hostname)
src[$me]="$HOME/RoboCore/backups"
for d in "$HOME"/RoboCore-*-backups; do
    [ -d "$d" ] || continue
    b=$(basename "$d"); b=${b%-backups}
    [ "$b" = "$me" ] || src[$b]="$d"
done

fail=0
for bot in $(printf '%s\n' "${!src[@]}" | sort); do
    dir=${src[$bot]}
    newest=$(find "$dir" -mindepth 1 -maxdepth 1 -type d -name '20*' 2>/dev/null | sort | tail -1)
    if [ -z "$newest" ]; then echo "$(stamp) cloud $bot: nothing to upload in $dir"; continue; fi
    name=$(basename "$newest")
    dest="$remote$bot/$name"
    have=$(timeout 10m "${RC[@]}" lsf --dirs-only "$remote$bot" 2>/dev/null | grep -cx "$name/")
    if [ "$have" = 0 ]; then
        out=$(timeout 30m "${RC[@]}" copy "$newest" "$dest" 2>&1) \
            || { echo "$(stamp) cloud $bot: CLOUD BACKUP FAILED upload $name: $(tail -n 2 <<<"$out" | tr '\n' ' ')"; fail=1; continue; }
        up="uploaded $name"
    else
        up="$name already there"
    fi
    # Mega keeps no checksums, so read it back: download, decrypt, compare bytes
    out=$(timeout 30m "${RC[@]}" check --download "$newest" "$dest" 2>&1) \
        || { echo "$(stamp) cloud $bot: CLOUD BACKUP FAILED check $name: $(tail -n 2 <<<"$out" | tr '\n' ' ')"; fail=1; continue; }
    mapfile -t all < <(timeout 10m "${RC[@]}" lsf --dirs-only "$remote$bot" 2>/dev/null | sort)
    removed=0
    if [ ${#all[@]} -gt "$keep" ]; then
        for old in "${all[@]:0:${#all[@]}-$keep}"; do
            if timeout 10m "${RC[@]}" purge "$remote$bot/${old%/}" >/dev/null 2>&1; then removed=$((removed+1))
            else echo "$(stamp) cloud $bot: could not delete old ${old%/} (tries again tomorrow)"; fi
        done
    fi
    echo "$(stamp) cloud $bot: ok, $up, checked, $(( ${#all[@]} - removed )) kept (max $keep), $removed removed"
done

if [ $fail -eq 0 ]; then
    date '+%Y-%m-%d %H:%M:%S' > logs/cloud_backup.last
    exit 0
fi
exit 1
