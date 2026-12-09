#!/usr/bin/env python3
"""Add, remove or list channels on RoboCore-One's radio.

Once a channel is on the radio, the listener logs its messages
(logs/messages.log, kind `chan`). Channel messages never run commands.

WHAT TO RUN (on the Pi, in ~/RoboCore):

    .venv/bin/python add_channel.py list
    .venv/bin/python add_channel.py add "Family"      # private channel
    .venv/bin/python add_channel.py add "#test"       # hashtag channel
    .venv/bin/python add_channel.py remove "Family"

The script stops the listener while it uses the radio (only one program can
use /dev/ttyACM0) and starts it again afterwards. That restart sends a flood
advert, like any listener restart.

HASHTAG CHANNELS (#name)
    Only the name is needed: the key is calculated from it. The easier way
    is a mesh DM from RadioManAlpha: `join #name`, `leave #name`, `channels`.

PRIVATE CHANNELS - what you need
    1. The channel NAME exactly as the other members have it.
       (The name is only a label on this radio; the secret is what matters,
       but use the same name so the logs make sense.)
    2. The channel SECRET: 16 bytes, shown as 32 hex characters
       (0-9, a-f). Get it from a member's MeshCore app: open the channel,
       "Share" / channel settings, and copy the secret key or the share
       link. You can paste either:
         - the 32 hex characters, or
         - the whole share link, e.g. meshcore://channel/add?name=...&secret=...
    The script ASKS for the secret with hidden input. Don't put it on the
    command line (it would land in shell history), don't send it over the
    mesh, and never commit it: this repo is public. The radio stores it;
    nothing is written to disk here.

    Anyone with the secret can read the channel, and RoboCore-One logs every
    message it hears in plain text in logs/messages.log.

OTHER OPTIONS
    --slot N    put the channel in slot N instead of the first free slot
                (replaces whatever is in that slot)
"""

import asyncio
import getpass
import re
import subprocess
import sys
from urllib.parse import parse_qs, urlparse

from meshcore import EventType, MeshCore

PORT = "/dev/ttyACM0"
SERVICE = "robocore-listener"
MAX_CHANNELS = 40


def service_active() -> bool:
    return subprocess.run(["systemctl", "is-active", "--quiet", SERVICE]).returncode == 0


def service(action: str) -> None:
    r = subprocess.run(["sudo", "-n", "systemctl", action, SERVICE])
    if r.returncode != 0:
        sys.exit(f"could not {action} {SERVICE}")


def ask_secret() -> tuple[bytes, str | None]:
    """Prompt (hidden) for a 32-hex secret or a meshcore:// share link.
    Returns (secret, name from the link or None)."""
    raw = getpass.getpass("Channel secret (32 hex chars or share link, hidden): ").strip()
    name = None
    if raw.lower().startswith("meshcore:"):
        q = parse_qs(urlparse(raw).query)
        name = (q.get("name") or [None])[0]
        raw = (q.get("secret") or [""])[0]
    raw = raw.replace(" ", "").replace(":", "")
    if not re.fullmatch(r"[0-9a-fA-F]{32}", raw):
        sys.exit("That isn't a 32-character hex secret (or a link with secret=).")
    return bytes.fromhex(raw), name


async def read_channels(mc: MeshCore) -> tuple[dict[int, str], int]:
    found, slots = {}, 0
    for idx in range(MAX_CHANNELS):
        r = await mc.commands.get_channel(idx)
        if r.type == EventType.ERROR:
            break
        slots = idx + 1
        name = (r.payload.get("channel_name") or "").strip()
        if name:
            found[idx] = name
    return found, slots


def show(chans: dict[int, str], slots: int) -> None:
    print(f"{len(chans)} of {slots} slots used:")
    for i, n in chans.items():
        print(f"  {i}: {n}")


async def run(action: str, name: str | None, slot: int | None,
              secret: bytes | None) -> int:
    mc = await MeshCore.create_serial(PORT, 115200)
    if mc is None:
        print(f"Could not connect to {PORT}")
        return 1
    try:
        chans, slots = await read_channels(mc)
        if action == "list":
            show(chans, slots)
            return 0

        existing = next((i for i, n in chans.items()
                         if n.lower() == name.lower()), None)
        if action == "remove":
            if existing is None:
                print(f"No channel named {name!r}.")
                show(chans, slots)
                return 1
            r = await mc.commands.set_channel(existing, "", bytes(16))
            print(f"removed {name} from slot {existing}: {r.type.name}")
        else:  # add
            if slot is None:
                slot = existing if existing is not None else next(
                    (i for i in range(slots) if i not in chans), None)
            if slot is None or slot >= slots:
                print("No free slot; remove one first or pass --slot N.")
                show(chans, slots)
                return 1
            if slot in chans and chans[slot].lower() != name.lower():
                print(f"slot {slot} had {chans[slot]!r}; replacing it")
            # hashtag: meshcore derives the key from the name (secret=None)
            r = await mc.commands.set_channel(slot, name, secret)
            print(f"set slot {slot} = {name}: {r.type.name}")
        chans, slots = await read_channels(mc)
        show(chans, slots)
        return 0 if r.type != EventType.ERROR else 1
    finally:
        await mc.disconnect()


def main() -> int:
    args = sys.argv[1:]
    slot = None
    if "--slot" in args:
        i = args.index("--slot")
        try:
            slot = int(args[i + 1])
        except (IndexError, ValueError):
            sys.exit("--slot needs a number")
        del args[i:i + 2]
    if not args or args[0] not in ("list", "add", "remove") or \
            (args[0] != "list" and len(args) != 2):
        print(__doc__)
        return 2
    action = args[0]
    name = args[1] if len(args) > 1 else None

    secret = None
    if action == "add":
        if name.startswith("#"):
            name = name.lower()
        else:
            secret, link_name = ask_secret()
            if link_name and link_name != name:
                print(f"note: the link names the channel {link_name!r}; "
                      f"using {name!r} as given")
        if len(name.encode()) > 31:
            sys.exit("Channel name must be 31 bytes or fewer.")

    was_running = service_active()
    if was_running:
        print(f"stopping {SERVICE} ...")
        service("stop")
    try:
        return asyncio.run(run(action, name, slot, secret))
    finally:
        if was_running:
            print(f"starting {SERVICE} (sends a flood advert) ...")
            service("start")


if __name__ == "__main__":
    sys.exit(main())
