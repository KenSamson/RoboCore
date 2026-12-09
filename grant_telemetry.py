#!/usr/bin/env python3
"""Let a contact request telemetry from this radio (RoboCore-One).

MeshCore companion firmware rules (examples/companion_radio/MyMesh.cpp):
- The radio has three telemetry modes, base (battery etc.), location and
  environment: 0 = deny, 1 = per-contact flags, 2 = allow everyone.
- In per-contact mode each contact's flags grant it: 0x02 base,
  0x04 location, 0x08 environment (0x01 is "favourite", 0x10 remote CLI).
- No reply at all unless base is granted.

This script sets all three modes to per-contact (1) unless a mode already
allows everyone, then sets base + location + environment on the contact.
The listener holds the serial port, so stop it first:

    sudo systemctl stop robocore-listener
    .venv/bin/python grant_telemetry.py RadioManAlpha
    sudo systemctl start robocore-listener

    .venv/bin/python grant_telemetry.py RadioManAlpha --revoke
"""

import asyncio
import sys

from meshcore import EventType, MeshCore

PORT = "/dev/ttyACM0"
PERM_FLAGS = 0x02 | 0x04 | 0x08  # base, location, environment
ALLOW_FLAGS = 1


async def main(name: str, revoke: bool) -> int:
    mc = await MeshCore.create_serial(PORT, 115200)
    if mc is None:
        print(f"Could not connect to {PORT} (is the listener still running?)")
        return 1
    try:
        info = mc.self_info or {}
        modes = {k: info.get(f"telemetry_mode_{k}") for k in ("base", "loc", "env")}
        print(f"radio telemetry modes before: {modes}  (0 deny, 1 per-contact, 2 all)")

        if not revoke:
            for k, v in modes.items():
                if v not in (ALLOW_FLAGS, 2):
                    setter = getattr(mc.commands, f"set_telemetry_mode_{k}")
                    r = await setter(ALLOW_FLAGS)
                    print(f"  set telemetry_mode_{k} = 1: {r.type.name}")

        r = await mc.commands.get_contacts()
        if r.type == EventType.ERROR:
            print(f"get_contacts failed: {r.payload}")
            return 1
        contact = next((c for c in r.payload.values()
                        if c.get("adv_name", "").lower() == name.lower()), None)
        if contact is None:
            print(f"No contact named {name!r}. Known: "
                  + ", ".join(c.get("adv_name", "?") for c in r.payload.values()))
            return 1

        old = contact.get("flags", 0)
        new = (old & ~PERM_FLAGS) if revoke else (old | PERM_FLAGS)
        r = await mc.commands.change_contact_flags(contact, new)
        print(f"{contact['adv_name']} flags 0x{old:02x} -> 0x{new:02x}: {r.type.name}")

        # read back
        r = await mc.commands.get_contacts()
        for c in r.payload.values():
            if c.get("public_key") == contact.get("public_key"):
                print(f"read back: {c['adv_name']} flags 0x{c.get('flags', 0):02x}")
        await mc.commands.send_appstart()
        info = mc.self_info or {}
        print("radio telemetry modes after:",
              {k: info.get(f"telemetry_mode_{k}") for k in ("base", "loc", "env")})
        return 0
    finally:
        await mc.disconnect()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(asyncio.run(main(sys.argv[1], "--revoke" in sys.argv[2:])))
