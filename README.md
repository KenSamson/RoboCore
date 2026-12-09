# RoboCore

Raspberry Pi robotics project driven over a MeshCore LoRa mesh.

## Hardware

- Raspberry Pi Zero 2 W, Raspberry Pi OS 64-bit
- LoRa radio running MeshCore **companion** firmware (US band), node name `RoboCore-1`
- Radio connected by USB, shows up as `/dev/ttyACM0`

## Setup on the Pi

```bash
git clone https://github.com/KenSamson/RoboCore.git
cd RoboCore
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Scripts

- `radio_info.py` — connect to the radio and print its settings, battery and contacts.

```bash
source .venv/bin/activate
python radio_info.py
```

- `sync_radio_time.py` — wait for the Pi's clock to sync (NTP), then set the
  radio's clock from it. The radio loses its time when it loses power.
- `listener.py` — stays connected to the radio and answers direct messages
  from allowed senders (`ALLOWED_SENDERS`, by public-key prefix):

  | Send     | Reply                                                     |
  |----------|-----------------------------------------------------------|
  | `ping`   | `pong` (with SNR / hops when known)                       |
  | `temp`   | Pi CPU temperature                                        |
  | `status` | uptime, load, free memory, disk, CPU temp, throttling, radio battery, `msgs N new/M boot` (handled since the last 12-hour report / since boot) |
  | `reboot` | `Rebooting in 10s`, then reboots the Pi (needs the sudo rule below) |
  | `help`   | list of commands                                          |

  On startup it also sets the radio's clock from the Pi, so it replaces the
  separate `sync_radio_time.py` boot job. It sends a flood advert at startup
  and every 12 hours after that (`ADVERT_EVERY_S`). With each advert it DMs a
  report to `REPORT_TO` (RadioManAlpha): the `status` line plus messages
  handled since the last report and since boot (i.e. since the listener started).
  After each Pi reboot it also DMs `REPORT_TO` a "rebooted" notice with the
  boot time. It remembers the boot in `logs/last_boot_id`, so restarting just
  the listener doesn't send one.

### Allowing the `reboot` command

The listener runs as your normal user, so it needs permission to run
`reboot` (and only `reboot`) through sudo without a password. One-time setup
on the Pi:

```bash
echo 'radiomanalpha ALL=(root) NOPASSWD: /usr/sbin/reboot' | sudo tee /etc/sudoers.d/robocore-reboot
sudo chmod 440 /etc/sudoers.d/robocore-reboot
sudo visudo -cf /etc/sudoers.d/robocore-reboot
```

### Running the listener at boot

Installed in the Pi user's crontab (`crontab -l`):

```
@reboot cd ~/RoboCore && .venv/bin/python listener.py >> ~/RoboCore/logs/listener.log 2>&1
```

Only one program can use the radio's serial port at a time. To run
`radio_info.py` or `sync_radio_time.py` by hand, stop the listener first and
start it again afterwards:

```bash
pkill -f listener.py
cd ~/RoboCore && nohup .venv/bin/python listener.py >> logs/listener.log 2>&1 &
```

Watch it live with `tail -f ~/RoboCore/logs/listener.log`.

### Message log

Every message in and out (commands, replies, reports, reboot notices,
ignored senders, flood adverts) is appended to `~/RoboCore/logs/messages.log`,
one tab-separated line each:

```
time  IN/OUT  kind  peer  key-prefix  text  info
```

`kind` is `cmd`, `reply`, `report`, `reboot-notice`, `advert` or `ignored`.
For incoming messages `info` has SNR, path length and the sender's own
timestamp; for outgoing it says `sent` or `FAILED …` ("sent" means the radio
accepted it, not that it was acknowledged). View it with
`column -t -s $'\t' ~/RoboCore/logs/messages.log | less -S`.

## Handy Pi commands

- `vcgencmd get_throttled` — `0x0` means never throttled
- `vcgencmd measure_temp` — CPU temperature
