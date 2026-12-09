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

## Handy Pi commands

- `vcgencmd get_throttled` — `0x0` means never throttled
- `vcgencmd measure_temp` — CPU temperature
