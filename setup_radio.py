#!/usr/bin/env python3
"""Show or set the companion radio's name, position and LoRa settings.

Stop the listener first (only one program can use the radio):
    sudo -n systemctl stop robocore-listener

    .venv/bin/python setup_radio.py                       # show only
    .venv/bin/python setup_radio.py --name RoboCore-Two
    .venv/bin/python setup_radio.py --lat 39.1 --lon -94.6   # advertised position
    .venv/bin/python setup_radio.py --radio 910.525,62.5,7,5 --power 20
    .venv/bin/python setup_radio.py --port /dev/ttyACM1 ...

The LoRa settings (frequency MHz, bandwidth kHz, spreading factor, coding
rate) must match the local mesh: RoboCore-One uses 910.525,62.5,7,5 at
20 dBm. The position is what adverts carry; it's printed here but never put
in git (the repo is public). Sends one flood advert at the end if anything
changed, so the mesh learns the new name/position.

    sudo -n systemctl start robocore-listener
"""
import argparse
import asyncio

from meshcore import EventType, MeshCore

FIELDS = ("name", "public_key", "radio_freq", "radio_bw", "radio_sf", "radio_cr",
          "tx_power", "max_tx_power", "adv_lat", "adv_lon", "manual_add_contacts")


def show(info: dict, title: str) -> None:
    print(f"== {title}")
    for k in FIELDS:
        if k in info:
            v = info[k][:16] + "..." if k == "public_key" else info[k]
            print(f"  {k:20} {v}")


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--port", default="/dev/ttyACM0")
    ap.add_argument("--name")
    ap.add_argument("--lat", type=float)
    ap.add_argument("--lon", type=float)
    ap.add_argument("--radio", help="freq,bw,sf,cr e.g. 910.525,62.5,7,5")
    ap.add_argument("--power", type=int, help="TX power dBm")
    a = ap.parse_args()
    if (a.lat is None) != (a.lon is None):
        ap.error("give --lat and --lon together")

    mc = await MeshCore.create_serial(a.port, 115200)
    if mc is None:
        print(f"Could not connect to the radio on {a.port} (is the listener stopped?)")
        return 1
    try:
        show(mc.self_info or {}, "radio now")
        try:
            dq = await mc.commands.send_device_query()
            if dq.type != EventType.ERROR:
                print(f"  {'max_contacts':20} {dq.payload.get('max_contacts')}")
                print(f"  {'firmware':20} {dq.payload.get('fw_build')} (ver {dq.payload.get('fw ver')})")
        except Exception:
            pass
        steps = []
        if a.name:
            steps.append(("name", mc.commands.set_name(a.name)))
        if a.lat is not None:
            steps.append(("position", mc.commands.set_coords(a.lat, a.lon)))
        if a.radio:
            f, bw, sf, cr = a.radio.split(",")
            steps.append(("radio", mc.commands.set_radio(float(f), float(bw), int(sf), int(cr))))
        if a.power is not None:
            steps.append(("tx power", mc.commands.set_tx_power(a.power)))
        if not steps:
            return 0
        failed = False
        for what, coro in steps:
            r = await coro
            ok = r is not None and r.type != EventType.ERROR
            failed |= not ok
            detail = "ok" if ok else "FAILED " + str(getattr(r, "payload", r))
            print(f"set {what}: {detail}")
        r = await mc.commands.send_appstart()
        show(r.payload if r and r.type != EventType.ERROR else {}, "radio after")
        r = await mc.commands.send_advert(flood=True)
        print("flood advert:", "sent" if r.type != EventType.ERROR else f"FAILED {r.payload}")
        if a.radio:
            print("Note: a radio settings change may need the radio rebooted to take effect.")
        return 1 if failed else 0
    finally:
        await mc.disconnect()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
