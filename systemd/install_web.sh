#!/bin/bash
# Install the RoboCore web pages (web/app.py under Gunicorn) as a systemd
# service. Run once with sudo, after the listener has started on the new
# code (it updates the database to v12):
#     sudo bash ~/RoboCore/systemd/install_web.sh
# - needs flask and gunicorn in the venv (no sudo):
#     ~/RoboCore/.venv/bin/pip install -r ~/RoboCore/requirements.txt
# - installs /etc/systemd/system/robocore-web.service (Restart=always)
# - adds a sudo rule so radiomanalpha can start/stop/restart only this
#   service without a password (used when updating code over SSH)
# - installs the logrotate config (it rotates logs/web.log too)
# - enables it at boot and starts it now
# Safe to re-run. The pages answer on the home network only.
set -euo pipefail

USER_NAME=radiomanalpha
HERE="$(cd "$(dirname "$0")" && pwd)"
UNIT=robocore-web

if [[ $EUID -ne 0 ]]; then
    echo "Run with sudo: sudo bash $0" >&2
    exit 1
fi

if [[ ! -x "/home/$USER_NAME/RoboCore/.venv/bin/gunicorn" ]]; then
    echo "gunicorn isn't in the venv: ~/RoboCore/.venv/bin/pip install -r ~/RoboCore/requirements.txt" >&2
    exit 1
fi

install -m 644 "$HERE/$UNIT.service" "/etc/systemd/system/$UNIT.service"

SUDOERS=/etc/sudoers.d/robocore-web
TMP="$(mktemp)"
echo "$USER_NAME ALL=(root) NOPASSWD: /usr/bin/systemctl start $UNIT, /usr/bin/systemctl stop $UNIT, /usr/bin/systemctl restart $UNIT" > "$TMP"
if visudo -cf "$TMP"; then
    install -m 440 "$TMP" "$SUDOERS"
else
    echo "sudo rule failed validation; not installed" >&2
fi
rm -f "$TMP"

install -m 644 "$HERE/../logrotate/robocore" /etc/logrotate.d/robocore

systemctl daemon-reload
systemctl enable --now "$UNIT"
sleep 4
systemctl --no-pager --lines=0 status "$UNIT"
tail -n 3 "/home/$USER_NAME/RoboCore/logs/web.log" 2>/dev/null || true
