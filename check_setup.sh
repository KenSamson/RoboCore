#!/bin/bash
# Check that a Pi is set up like RoboCore-One (read-only; no sudo needed).
#     bash ~/RoboCore/check_setup.sh
# Prints one line per item: ok / MISSING / WARN, then a count. Each MISSING
# line says how to fix it; the full list is docs/new-pi-setup.md.
cd "$HOME/RoboCore" 2>/dev/null || { echo "MISSING ~/RoboCore (git clone first)"; exit 1; }
miss=0; warn=0
ok()   { printf '  ok      %s\n' "$1"; }
bad()  { printf '  MISSING %s  -> %s\n' "$1" "$2"; miss=$((miss+1)); }
note() { printf '  WARN    %s  -> %s\n' "$1" "$2"; warn=$((warn+1)); }
chk()  { if eval "$2" >/dev/null 2>&1; then ok "$1"; else bad "$1" "$3"; fi; }

echo "== System"
. /etc/os-release; [ "${VERSION_CODENAME:-}" = trixie ] && ok "OS $PRETTY_NAME" || note "OS $PRETTY_NAME" "built on Debian 13 (trixie); others untested"
chk "user is radiomanalpha (unit files expect it)" '[ "$(id -un)" = radiomanalpha ]' "create user radiomanalpha or edit systemd/*.service + logrotate/robocore"
chk "in group dialout (serial port)" 'id -nG | grep -qw dialout' "sudo usermod -aG dialout $USER, then log in again"
chk "packages git python3-venv sqlite3" 'dpkg -s git python3-venv sqlite3' "sudo apt install -y git python3-venv sqlite3"
chk "timezone America/Chicago" '[ "$(cat /etc/timezone)" = America/Chicago ]' "sudo timedatectl set-timezone America/Chicago"
chk "clock NTP-synced" 'timedatectl show -p NTPSynchronized --value | grep -q yes' "check network / systemd-timesyncd"
chk "ssh enabled" 'systemctl is-enabled ssh' "sudo systemctl enable --now ssh"
chk "an SSH key in authorized_keys" '[ -s ~/.ssh/authorized_keys ]' "add the PC's id_ed25519.pub to ~/.ssh/authorized_keys"
t=$(vcgencmd get_throttled 2>/dev/null | cut -d= -f2)
[ "$t" = 0x0 ] && ok "never throttled since boot" || note "throttled=$t" "check the power supply"

echo "== Code"
chk "git checkout from GitHub" 'git remote get-url origin | grep -q KenSamson/RoboCore' "git clone https://github.com/KenSamson/RoboCore.git ~/RoboCore"
chk "venv" '[ -x .venv/bin/python ]' "python3 -m venv .venv"
for p in meshcore rns lxmf qrcode pypng flask gunicorn; do
    chk "venv has $p" ".venv/bin/pip show $p" ".venv/bin/pip install -r requirements.txt"
done
chk "radio on /dev/ttyACM0" '[ -c /dev/ttyACM0 ]' "plug in the companion radio (USB firmware)"

echo "== Services and permissions (sudo bash systemd/install_service.sh, install_rnsd.sh, install_lxmf.sh, install_web.sh)"
for u in robocore-listener rnsd robocore-lxmf robocore-web; do
    inst=install_service.sh; [ "$u" = rnsd ] && inst=install_rnsd.sh; [ "$u" = robocore-lxmf ] && inst=install_lxmf.sh
    [ "$u" = robocore-web ] && inst=install_web.sh
    chk "$u unit matches the repo" "cmp -s systemd/$u.service /etc/systemd/system/$u.service" "sudo bash systemd/$inst"
    chk "$u enabled at boot" "systemctl is-enabled $u" "sudo systemctl enable $u"
    chk "$u running" "systemctl is-active $u" "sudo systemctl start $u"
done
rules=$(sudo -n -l 2>/dev/null)
chk "passwordless restart of the listener" 'grep -q "restart robocore-listener" <<<"$rules"' "sudo bash systemd/install_service.sh"
chk "passwordless restart of rnsd" 'grep -q "restart rnsd" <<<"$rules"' "sudo bash systemd/install_rnsd.sh"
chk "passwordless restart of the LXMF bot" 'grep -q "restart robocore-lxmf" <<<"$rules"' "sudo bash systemd/install_lxmf.sh"
chk "passwordless restart of the web pages" 'grep -q "restart robocore-web" <<<"$rules"' "sudo bash systemd/install_web.sh"
chk "passwordless /usr/sbin/reboot" 'grep -q "/usr/sbin/reboot" <<<"$rules"' "sudo bash systemd/install_service.sh"
chk "logrotate config matches the repo" 'cmp -s logrotate/robocore /etc/logrotate.d/robocore' "sudo bash systemd/install_service.sh"
chk "journal persistent (override present)" 'grep -qs "^Storage=persistent" /etc/systemd/journald.conf.d/*.conf' "sudo bash systemd/install_service.sh"
chk "journal written to the SD card" 'journalctl --header 2>/dev/null | grep -q "File path: /var/log/journal"' "sudo systemctl restart systemd-journald"
chk "nightly backup in crontab" 'crontab -l | grep -q "# robocore-backup$"' "bash systemd/install_cron.sh"
if crontab -l 2>/dev/null | grep -q "# robocore-backup-copy$"; then
    chk "off-Pi copy: key ~/.ssh/robocore_backup" '[ -f ~/.ssh/robocore_backup ]' "see docs/new-pi-setup.md, Off-Pi backups"
    last=$(grep "copy to " logs/backup.log 2>/dev/null | tail -1)
    case "$last" in *": ok"*) ok "off-Pi copy: last run ok (${last:0:16})";; "") note "off-Pi copy: hasn't run yet" "runs 03:35";; *) bad "off-Pi copy: last run failed" "$last";; esac
else
    note "no off-Pi copy of backups" "docs/new-pi-setup.md, Off-Pi backups"
fi
for rdir in $(crontab -l 2>/dev/null | sed -n 's/.*--prune \([^ ]*\) .*# robocore-backup-prune$/\1/p'); do
    rdir=${rdir/#\$HOME/$HOME}; rdir=${rdir/#\~/$HOME}
    newest=$(ls -1d "$rdir"/20* 2>/dev/null | tail -1)
    if [ -n "$newest" ] && [ $(( $(date +%s) - $(stat -c %Y "$newest") )) -lt 172800 ]; then ok "receiving backups in $(basename "$rdir"): newest $(basename "$newest")"
    else bad "receiving backups: nothing in $rdir from the last 2 days" "check the sending Pi's logs/backup.log"; fi
done
if crontab -l 2>/dev/null | grep -q "# robocore-backup-cloud$"; then
    chk "cloud backup: rclone installed" 'command -v rclone' "docs/cloud-backup-plan.md"
    chk "cloud backup: remote mega-crypt: set up" 'rclone listremotes | grep -qx "mega-crypt:"' "rclone config (you): docs/cloud-backup-plan.md"
    if [ -f logs/cloud_backup.last ] && [ $(( $(date +%s) - $(date -d "$(cat logs/cloud_backup.last)" +%s) )) -lt 172800 ]; then ok "cloud backup: last good run $(cat logs/cloud_backup.last)"
    elif [ -f logs/cloud_backup.last ]; then bad "cloud backup: last good run $(cat logs/cloud_backup.last), over 2 days ago" "grep cloud logs/backup.log | tail"
    else note "cloud backup: no good run yet" "runs 04:00; or bash cloud_backup.sh now"; fi
fi

echo "== Data"
chk "data/ is mode 700" '[ "$(stat -c %a data)" = 700 ]' "chmod 700 data"
for f in robocore.db robocore-log.db; do
    chk "data/$f exists, mode 600" "[ \"\$(stat -c %a data/$f)\" = 600 ]" ".venv/bin/python db_init.py (the listener also does it at start)"
done
[ -d secrets ] && { [ "$(stat -c %a secrets)" = 700 ] && ok "secrets/ is mode 700" || bad "secrets/ mode" "chmod 700 secrets; chmod 600 secrets/*"; } || note "no secrets/ (no private channels yet)" "copy secrets/ from the other Pi only if this bot should join the same private channels"
if [ -f data/robocore.db ]; then
    .venv/bin/python - <<'PY' 2>/dev/null | grep -v "^db:"
import robodb
db = robodb.RoboDB(); db.open()
v = db.state.execute("PRAGMA user_version").fetchone()[0]
print(f"  info    state DB schema v{v}")
for t, f in (("bot", "allowed_senders"), ("bot", "report_to"), ("bot", "tag"), ("radio", "port")):
    val = db.get(t, f) or ""
    print(f"  {'ok     ' if val else 'info   '} [{t}] {f} = {val or '(not set; set one per bot once there are two)'}")
print("  info    channels:", ", ".join(n for (n,) in db.state.execute("SELECT name FROM channels ORDER BY slot")) or "(none yet)")
PY
fi

echo "== Reticulum"
chk "~/.reticulum/config" '[ -f ~/.reticulum/config ]' "copy and edit a config (see docs/new-pi-setup.md step 8)"
chk "transport off (plain client)" 'grep -Eq "^\s*enable_transport\s*=\s*(false|False|no|No)" ~/.reticulum/config' "set enable_transport = false"
n=$(.venv/bin/rnstatus 2>/dev/null | grep -cE "Status +: +Up")
[ "${n:-0}" -gt 0 ] && ok "rnstatus: $n interface(s) up" || note "rnstatus shows no interface up" "check ~/.reticulum/config and rnsd"

echo
echo "$miss missing, $warn warnings"
[ "$miss" -eq 0 ]
