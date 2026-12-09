#!/usr/bin/env python3
"""Connect to the MeshCore companion radio and print its info and contacts.

Usage (on the Pi, inside the venv):
    python radio_info.py                 # uses /dev/ttyACM0
    python radio_info.py /dev/ttyACM1    # other port
"""

import asyncio
import sys

from meshcore import EventType, MeshCore

PORT = sys.argv[1] if len(sys.argv) > 1 else "/dev/ttyACM0"
BAUD = 115200


async def main() -> None:
    print(f"Connecting to {PORT} @ {BAUD}...")
    mc = await MeshCore.create_serial(PORT, BAUD)
    if mc is None:
        print("Could not connect to the radio.")
        return

    try:
        info = mc.self_info or {}
        print("\n== Radio ==")
        for key in ("name", "public_key", "radio_freq", "radio_bw", "radio_sf",
                    "radio_cr", "tx_power", "adv_lat", "adv_lon"):
            if key in info:
                print(f"  {key:12} {info[key]}")

        bat = await mc.commands.get_bat()
        if bat.type != EventType.ERROR:
            print(f"  {'battery':12} {bat.payload}")

        result = await mc.commands.get_contacts()
        print("\n== Contacts ==")
        if result.type == EventType.ERROR:
            print(f"  error: {result.payload}")
        elif not result.payload:
            print("  (none yet)")
        else:
            for contact in result.payload.values():
                print(f"  {contact.get('adv_name', '?'):24} "
                      f"{contact.get('public_key', '')[:12]}")
    finally:
        await mc.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
