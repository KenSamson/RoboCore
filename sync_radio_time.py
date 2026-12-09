#!/usr/bin/env python3
"""Set the MeshCore radio's clock from the Pi's clock.

The Pi Zero 2 W has no battery-backed clock, so at boot its time is only
correct once NTP has synced. This script waits for that, then sets the
radio's time. Run at boot from cron (see README).

Usage:
    python sync_radio_time.py                 # uses /dev/ttyACM0
    python sync_radio_time.py /dev/ttyACM1
"""

import asyncio
import subprocess
import sys
import time
from datetime import datetime

from meshcore import EventType, MeshCore

PORT = sys.argv[1] if len(sys.argv) > 1 else "/dev/ttyACM0"
BAUD = 115200
NTP_WAIT_S = 600      # give up waiting for NTP after 10 minutes
CONNECT_TRIES = 10    # radio may still be enumerating right after boot


def log(msg: str) -> None:
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}", flush=True)


def ntp_synced() -> bool:
    out = subprocess.run(
        ["timedatectl", "show", "-p", "NTPSynchronized", "--value"],
        capture_output=True, text=True,
    )
    return out.stdout.strip() == "yes"


async def wait_for_ntp() -> bool:
    deadline = time.monotonic() + NTP_WAIT_S
    while time.monotonic() < deadline:
        if ntp_synced():
            return True
        await asyncio.sleep(5)
    return False


async def connect() -> MeshCore | None:
    for attempt in range(1, CONNECT_TRIES + 1):
        try:
            mc = await MeshCore.create_serial(PORT, BAUD)
            if mc is not None:
                return mc
        except Exception as exc:  # port missing or busy
            log(f"connect attempt {attempt} failed: {exc}")
        await asyncio.sleep(5)
    return None


async def main() -> int:
    if not await wait_for_ntp():
        log("Pi clock not NTP-synced; not touching the radio clock.")
        return 1

    mc = await connect()
    if mc is None:
        log(f"Could not connect to radio on {PORT}.")
        return 1

    try:
        before = await mc.commands.get_time()
        r = await mc.commands.set_time(int(time.time()))
        if r.type == EventType.ERROR:
            log(f"set_time failed: {r.payload}")
            return 1
        after = await mc.commands.get_time()
        old = before.payload.get("time", 0) if before.type != EventType.ERROR else 0
        new = after.payload.get("time", 0)
        log(f"radio clock {datetime.fromtimestamp(old):%Y-%m-%d %H:%M:%S} -> "
            f"{datetime.fromtimestamp(new):%Y-%m-%d %H:%M:%S} "
            f"(offset now {new - int(time.time())} s)")
        return 0
    finally:
        await mc.disconnect()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
