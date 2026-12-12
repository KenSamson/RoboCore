#!/bin/bash
# Basic hardening for a RoboCore Pi (2026-12-11). Safe to re-run.
#
#     sudo bash ~/RoboCore/systemd/install_security.sh
#
# 1. Automatic security updates: unattended-upgrades with Debian's default
#    origins (Debian stable + security), daily. Raspberry Pi's own
#    packages (kernel, firmware) still update only by hand (apt full-upgrade).
# 2. SSH with keys only: no passwords over SSH. Checked before it takes
#    effect; refuses if this user has no authorized key (no lock-out).
#    Raspberry Pi Connect is not affected (it doesn't use SSH logins).
# Undo 2: sudo rm /etc/ssh/sshd_config.d/10-robocore-keys-only.conf && sudo systemctl reload ssh
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }
USER_NAME=${SUDO_USER:-radiomanalpha}
export DEBIAN_FRONTEND=noninteractive

echo "== automatic security updates"
apt-get install -y -q unattended-upgrades >/dev/null
printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' > /etc/apt/apt.conf.d/20auto-upgrades
echo "   unattended-upgrades on (daily, Debian security and stable updates)"

echo "== SSH with keys only"
keys="/home/$USER_NAME/.ssh/authorized_keys"
if ! grep -qE '^(ssh-|ecdsa-)' "$keys" 2>/dev/null; then
    echo "   SKIPPED: $keys has no key; passwords stay on so nobody is locked out"
else
    conf=/etc/ssh/sshd_config.d/10-robocore-keys-only.conf
    printf '# RoboCore: SSH with keys only (install_security.sh)\nPasswordAuthentication no\nKbdInteractiveAuthentication no\n' > "$conf"
    if sshd -t; then
        systemctl reload ssh
        echo "   $(sshd -T | grep -E '^passwordauthentication ')  (keys still work: $(grep -cE '^(ssh-|ecdsa-)' "$keys") in authorized_keys)"
    else
        rm -f "$conf"; echo "   FAILED: sshd config check; nothing changed"; exit 1
    fi
fi
echo "done"
