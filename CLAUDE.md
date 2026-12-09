# RoboCore — notes for an AI assistant

Read this first, then [SESSION_NOTES.md](SESSION_NOTES.md) (history, status,
learnings, open items) and [README.md](README.md) (usage).

## What this is

A Raspberry Pi Zero 2 W (`RoboCore-One`, Raspberry Pi OS 64-bit / Debian 13,
Python 3.13) with a MeshCore **companion** LoRa radio on USB `/dev/ttyACM0`
(node name **RoboCore-One**). `listener.py` runs on the Pi as the systemd
service `robocore-listener` and answers commands sent as MeshCore direct
messages from the owner's other node, **RadioManAlpha**.

## Where things are

| | |
|---|---|
| Dev machine | Windows 11 PC, repo at `C:\Users\ka0pi\Documents\Dev\RoboCore-1` |
| GitHub | https://github.com/KenSamson/RoboCore — **public**, branch `main` |
| Pi checkout | `~/RoboCore` on the Pi (user `radiomanalpha`), venv `~/RoboCore/.venv` |
| Logs on Pi | `~/RoboCore/logs/listener.log`, `~/RoboCore/logs/messages.log` (TSV, one line per message) |

## How to access the Pi

From the Windows PC, passwordless SSH with the PC's ed25519 key
(`%USERPROFILE%\.ssh\id_ed25519`, already in the Pi's `authorized_keys`):

```
ssh radiomanalpha@RoboCore-One.local
```

- Always pass `-o BatchMode=yes` from tools so a missing key fails instead of
  prompting.
- Run one-off commands as `ssh -n -o BatchMode=yes radiomanalpha@RoboCore-One.local '<cmd>'`.
  For Python heredocs use `ssh ... '.venv/bin/python -' <<'EOF' ... EOF`.
- If `RoboCore-One.local` doesn't resolve: the Pi may still be booting
  (SSH/mDNS take 1–2 min after a reboot). Its LAN IP was 192.168.216.59, but
  `known_hosts` only has the hostname, so prefer waiting over using the IP.
- The owner also has a browser shell via Raspberry Pi Connect; the assistant
  can't use that, so SSH is the way in.
- Never print, copy or move the private key.

## What needs the owner

- **sudo with a password:** you can't type it. Only these are passwordless:
  - `sudo systemctl start|stop|restart robocore-listener`
  - `sudo systemctl start|stop|restart rnsd` (Reticulum)
  - `sudo /usr/sbin/reboot` (used by the mesh `reboot` command)

  Anything else (installing packages, editing `/etc`, `sudo reboot` by
  other paths) — give the owner the exact command to run in their Pi shell.
- **Anything on RadioManAlpha** (sending mesh messages, app settings): ask the
  owner to do it and report back. To test a new command, ask them to send it,
  then read the logs.

## Normal workflow for a code change

1. Edit in the Windows repo; `python -m py_compile <file>`.
2. Commit and push to `main` (the Pi pulls from GitHub). End commit messages
   with the Co-Authored-By line used in the history.
3. On the Pi: `cd ~/RoboCore && git pull -q && sudo -n systemctl restart robocore-listener`
4. Check: `systemctl is-active robocore-listener; tail ~/RoboCore/logs/listener.log`
5. Ask the owner to test over the mesh; confirm in the logs.
6. Update SESSION_NOTES.md (status, learnings, commit list).

## Rules / gotchas (each of these bit us once)

- **Each listener restart sends a flood advert + report to the mesh.**
  Batch changes; don't restart casually.
- **Only one program can use `/dev/ttyACM0`.** To run `radio_info.py`,
  `sync_radio_time.py`, `grant_telemetry.py` or any ad-hoc meshcore script,
  `sudo -n systemctl stop robocore-listener` first and start it after.
- **Don't use `pkill -f listener.py`** in an SSH command — it matches and
  kills the SSH command itself. Use systemctl.
- **The repo is public.** No secrets, Wi-Fi details or the owner's exact
  coordinates in commits.
- **`gh` works in PowerShell, not Git Bash** (not on Bash's PATH).
- **`logrotate`** is `/usr/sbin/logrotate` (not on the user PATH).
- Use the meshcore_py version on the Pi (`meshcore` 2.3.24) as the API
  reference: read its source under `~/RoboCore/.venv/lib/python3.13/site-packages/meshcore/`
  rather than guessing. Firmware behaviour (telemetry permissions etc.) is in
  the MeshCore repo, `examples/companion_radio/MyMesh.cpp`.
- Message length limit is ~160 bytes; replies are cut at 150 (`MAX_REPLY`).
- Only `ALLOWED_SENDERS` (RadioManAlpha, key prefix `0ef56ae89e98`) may send
  commands. Keep it that way unless the owner asks.
