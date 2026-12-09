#!/bin/bash
# Install rnsd (Reticulum) as a systemd service. Run once with sudo:
#     sudo bash ~/RoboCore/systemd/install_rnsd.sh
# Safe to re-run. Needs ~/.reticulum/config and rns in ~/RoboCore/.venv.
set -euo pipefail

USER_NAME=radiomanalpha
HERE="$(cd "$(dirname "$0")" && pwd)"

if [[ $EUID -ne 0 ]]; then
    echo "Run with sudo: sudo bash $0" >&2
    exit 1
fi

# Stop an rnsd started by hand (not by systemd), so the service can bind
# the shared-instance ports.
if ! systemctl is-active --quiet rnsd; then
    pkill -u "$USER_NAME" -f '[r]nsd -s' && sleep 2 || true
fi

install -m 644 "$HERE/rnsd.service" /etc/systemd/system/rnsd.service

# Passwordless start/stop/restart of this one service.
SUDOERS=/etc/sudoers.d/robocore-rnsd
cat > "$SUDOERS" <<EOF
$USER_NAME ALL=(root) NOPASSWD: /usr/bin/systemctl start rnsd, /usr/bin/systemctl stop rnsd, /usr/bin/systemctl restart rnsd
EOF
chmod 440 "$SUDOERS"
visudo -cf "$SUDOERS"

systemctl daemon-reload
systemctl enable --now rnsd
sleep 3
systemctl --no-pager --lines=0 status rnsd
