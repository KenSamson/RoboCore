#!/bin/bash
# Install the RoboCore listener as a systemd service.
# Run once on the Pi:   sudo bash ~/RoboCore/systemd/install_service.sh
#   --no-start   install everything but don't enable or start the bot (a Pi
#                with no radio yet); later: sudo systemctl enable --now robocore-listener
#
# - removes the old cron @reboot entry and stops a cron-started listener
# - installs /etc/systemd/system/robocore-listener.service (Restart=always)
# - adds a narrow sudo rule so radiomanalpha can start/stop/restart only
#   this service without a password (used when updating code over SSH)
# - adds a sudo rule for /usr/sbin/reboot only (the mesh `reboot` command)
# - installs /etc/logrotate.d/robocore (log rotation)
# - makes the system journal persistent (journald-robocore.conf)
# - enables the service at boot and starts it now
# Safe to re-run.
set -euo pipefail
NO_START=no
[ "${1:-}" = "--no-start" ] && NO_START=yes

if [ "$(id -u)" -ne 0 ]; then
    echo "Run with sudo: sudo bash $0" >&2
    exit 1
fi

USER_NAME=radiomanalpha
DIR="$(cd "$(dirname "$0")" && pwd)"
UNIT=robocore-listener
SUDOERS=/etc/sudoers.d/robocore-listener

echo "== removing cron @reboot entry"
( crontab -u "$USER_NAME" -l 2>/dev/null | grep -v '[l]istener[.]py' || true ) \
    | crontab -u "$USER_NAME" -
crontab -u "$USER_NAME" -l 2>/dev/null || echo "(crontab now empty)"

if systemctl is-active --quiet "$UNIT"; then
    echo "== $UNIT already running under systemd; leaving it alone"
else
    echo "== stopping any listener started outside systemd"
    pkill -u "$USER_NAME" -f '[l]istener[.]py' || true
    sleep 2
fi

echo "== installing unit"
mkdir -p "/home/$USER_NAME/RoboCore/logs"
chown "$USER_NAME:$USER_NAME" "/home/$USER_NAME/RoboCore/logs"
install -m 644 "$DIR/$UNIT.service" "/etc/systemd/system/$UNIT.service"

echo "== installing sudo rule"
TMP="$(mktemp)"
cat > "$TMP" <<EOF
$USER_NAME ALL=(root) NOPASSWD: /usr/bin/systemctl start $UNIT, /usr/bin/systemctl stop $UNIT, /usr/bin/systemctl restart $UNIT
EOF
if visudo -cf "$TMP"; then
    install -m 440 "$TMP" "$SUDOERS"
else
    echo "sudo rule failed validation; not installed" >&2
fi
rm -f "$TMP"

echo "== installing reboot rule"
TMP="$(mktemp)"
echo "$USER_NAME ALL=(root) NOPASSWD: /usr/sbin/reboot" > "$TMP"
if visudo -cf "$TMP"; then
    install -m 440 "$TMP" /etc/sudoers.d/robocore-reboot
else
    echo "reboot rule failed validation; not installed" >&2
fi
rm -f "$TMP"

echo "== making the system journal persistent"
mkdir -p /etc/systemd/journald.conf.d /var/log/journal
install -m 644 "$DIR/journald-robocore.conf" /etc/systemd/journald.conf.d/50-robocore-persistent.conf
systemctl restart systemd-journald
journalctl --flush || true

echo "== installing logrotate config"
install -m 644 "$DIR/../logrotate/robocore" /etc/logrotate.d/robocore
/usr/sbin/logrotate -d /etc/logrotate.d/robocore 2>&1 | grep -iE "error|warning" || echo "logrotate config OK"

systemctl daemon-reload
if [ "$NO_START" = yes ]; then
    echo "== --no-start: $UNIT installed but not enabled or started"
    echo "   when the radio is plugged in: sudo systemctl enable --now $UNIT"
    exit 0
fi
echo "== enabling and starting"
systemctl enable --now "$UNIT"
sleep 3
systemctl --no-pager status "$UNIT" | head -n 12
