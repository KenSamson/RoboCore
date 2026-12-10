#!/bin/bash
# Install the RoboCore LXMF bot (lxmf_bot.py) as a systemd service.
# Run once with sudo (after install_rnsd.sh):
#     sudo bash ~/RoboCore/systemd/install_lxmf.sh
# - stops a bot started by hand (not by systemd)
# - installs /etc/systemd/system/robocore-lxmf.service (Restart=always,
#   starts after rnsd and restarts with it)
# - adds a sudo rule so radiomanalpha can start/stop/restart only this
#   service without a password (used when updating code over SSH)
# - installs the logrotate config (it rotates logs/lxmf.log too)
# - enables it at boot and starts it now
# Safe to re-run. Needs secrets/lxmf_identity (lxmf_send.py --show makes it).
set -euo pipefail

USER_NAME=radiomanalpha
HERE="$(cd "$(dirname "$0")" && pwd)"
UNIT=robocore-lxmf

if [[ $EUID -ne 0 ]]; then
    echo "Run with sudo: sudo bash $0" >&2
    exit 1
fi

if ! systemctl is-enabled --quiet rnsd 2>/dev/null; then
    echo "rnsd isn't a service yet: run install_rnsd.sh first" >&2
    exit 1
fi

if ! systemctl is-active --quiet "$UNIT"; then
    pkill -u "$USER_NAME" -f '^[.]venv/bin/python lxmf_bot[.]py' && sleep 2 || true
fi

install -m 644 "$HERE/$UNIT.service" "/etc/systemd/system/$UNIT.service"

SUDOERS=/etc/sudoers.d/robocore-lxmf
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
sleep 8
systemctl --no-pager --lines=0 status "$UNIT"
tail -n 3 "/home/$USER_NAME/RoboCore/logs/lxmf.log" 2>/dev/null || true
