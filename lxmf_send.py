#!/usr/bin/env python3
"""Send one LXMF message from this Pi's bot identity (Reticulum test / tool).

    .venv/bin/python lxmf_send.py "text"                   # to [lxmf] owner_address
    .venv/bin/python lxmf_send.py --to <hash> "text"
    .venv/bin/python lxmf_send.py --show                   # this bot's LXMF address
    .venv/bin/python lxmf_send.py --announce               # announce it (so others can reply)

Uses the shared rnsd (it must be running). The bot's identity is made on
first use in secrets/lxmf_identity (600; it IS the address: never print,
copy or commit it). LXMF state goes in data/lxmf/.

Delivery: direct if a path to the recipient is known within --wait seconds,
else (or if direct fails) through the propagation node ([lxmf]
propagation_node), where the phone collects it on its next sync. The
recipient must have announced at some point (Sideband does on start and
when you press Announce), or the bot can't learn their key.

Settings (state DB, `./set_config.py lxmf FIELD VALUE --new`):
    [lxmf] owner_address      the owner's LXMF address (Sideband on the phone)
    [lxmf] propagation_node   the propagation node to use
    [lxmf] display_name       the name shown in Sideband (default: radio name / hostname)
"""
import argparse
import functools
import os
import signal
import socket
import sys
import time

import RNS
import LXMF

import robodb

print = functools.partial(print, flush=True)  # lines show as they happen over SSH

HERE = os.path.dirname(os.path.abspath(__file__))
SECRETS = os.path.join(HERE, "secrets")
DATA = os.environ.get("ROBOCORE_DATA") or os.path.join(HERE, "data")
ID_FILE = os.path.join(SECRETS, "lxmf_identity")
STATE = {LXMF.LXMessage.OUTBOUND: "outbound", LXMF.LXMessage.SENDING: "sending",
         LXMF.LXMessage.SENT: "sent", LXMF.LXMessage.DELIVERED: "delivered",
         LXMF.LXMessage.FAILED: "failed"}


def identity() -> RNS.Identity:
    if os.path.isfile(ID_FILE):
        return RNS.Identity.from_file(ID_FILE)
    os.makedirs(SECRETS, mode=0o700, exist_ok=True)
    os.chmod(SECRETS, 0o700)
    ident = RNS.Identity()
    ident.to_file(ID_FILE)
    os.chmod(ID_FILE, 0o600)
    print("made a new bot identity in secrets/lxmf_identity")
    return ident


def wait_path(h: bytes, secs: float) -> bool:
    if RNS.Transport.has_path(h):
        return True
    RNS.Transport.request_path(h)
    end = time.time() + secs
    while time.time() < end:
        if RNS.Transport.has_path(h):
            return True
        time.sleep(0.5)
    return False


def hexhash(s: str, what: str) -> bytes:
    s = (s or "").strip().strip("<>").lower()
    if len(s) != 32 or any(c not in "0123456789abcdef" for c in s):
        sys.exit(f"{what}: need 32 hex characters, got {s[:40]!r}")
    return bytes.fromhex(s)


def send(router, src, dest, text: str, method: int, wait: float) -> int:
    msg = LXMF.LXMessage(dest, src, text, title="", desired_method=method)
    router.handle_outbound(msg)
    end = time.time() + wait
    last = None
    while time.time() < end:
        if msg.state != last:
            last = msg.state
            print(f"  state: {STATE.get(msg.state, msg.state)}")
        if msg.state in (LXMF.LXMessage.DELIVERED, LXMF.LXMessage.FAILED):
            break
        if method == LXMF.LXMessage.PROPAGATED and msg.state == LXMF.LXMessage.SENT:
            break  # the propagation node has it
        time.sleep(0.5)
    return msg.state


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("text", nargs="?")
    ap.add_argument("--to")
    ap.add_argument("--via", help="propagation node (default [lxmf] propagation_node)")
    ap.add_argument("--name")
    ap.add_argument("--wait", type=float, default=60, help="seconds to wait for a path / delivery")
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--announce", action="store_true")
    ap.add_argument("--propagated", action="store_true", help="skip direct, go via the node")
    ap.add_argument("--stamp-wait", type=float, default=1200, help="seconds to wait for the one-time announce stamp")
    a = ap.parse_args()

    db = robodb.RoboDB(); db.open()
    name = a.name or db.get("lxmf", "display_name") or socket.gethostname()
    RNS.Reticulum(loglevel=RNS.LOG_ERROR)  # attaches to the shared rnsd
    ident = identity()
    os.makedirs(os.path.join(DATA, "lxmf"), mode=0o700, exist_ok=True)
    router = LXMF.LXMRouter(identity=ident, storagepath=os.path.join(DATA, "lxmf"))
    src = router.register_delivery_identity(ident, display_name=name)
    print(f"{name}: LXMF address {RNS.prettyhexrep(src.hash)}")
    if a.show:
        return 0
    router.announce(src.hash)
    # Reticulum 1.6 puts a proof-of-work stamp on announces. It's made once
    # per destination and saved; the first time takes a while on a Pi Zero.
    # Wait for it, or the worker processes outlive this program.
    t0 = time.time()
    if getattr(src, "stamp", 1) is None:
        print("making this node's announce stamp (one-time proof-of-work) ...")
        while getattr(src, "stamp", 1) is None and time.time() - t0 < a.stamp_wait:
            time.sleep(1)
    if getattr(src, "stamp", 1) is None:
        print(f"announce stamp not ready after {a.stamp_wait:.0f}s; run again with a longer --stamp-wait")
        return 4
    print(f"announced{f' (stamp took {time.time() - t0:.0f}s)' if time.time() - t0 > 2 else ''}")
    if a.announce and not a.text:
        time.sleep(2)
        return 0
    if not a.text:
        ap.error("give the text to send (or --show / --announce)")

    to = hexhash(a.to or db.get("lxmf", "owner_address") or "", "recipient")
    via_s = a.via or db.get("lxmf", "propagation_node")
    via = hexhash(via_s, "propagation node") if via_s else None
    if via:
        router.set_outbound_propagation_node(via)

    print(f"looking for {RNS.prettyhexrep(to)} ...")
    direct = wait_path(to, min(a.wait, 30))
    rid = RNS.Identity.recall(to)
    if rid is None:
        print("their key isn't known yet: they need to announce (Sideband: Announce)")
        return 2
    dest = RNS.Destination(rid, RNS.Destination.OUT, RNS.Destination.SINGLE, "lxmf", "delivery")

    if direct and not a.propagated:
        print(f"path known ({RNS.Transport.hops_to(to)} hops): sending direct")
        st = send(router, src, dest, a.text, LXMF.LXMessage.DIRECT, a.wait)
        if st == LXMF.LXMessage.DELIVERED:
            print("DELIVERED to the phone")
            return 0
        print(f"direct: {STATE.get(st, st)}; trying the propagation node")
    if not via:
        print("no propagation node set ([lxmf] propagation_node)")
        return 1
    wait_path(via, 30)
    st = send(router, src, dest, a.text, LXMF.LXMessage.PROPAGATED, max(a.wait, 90))
    if st in (LXMF.LXMessage.SENT, LXMF.LXMessage.DELIVERED):
        print("SENT to the propagation node: the phone gets it on its next sync")
        return 0
    print(f"propagated: {STATE.get(st, st)}")
    return 1


def _deadline(signum, frame):
    print("gave up: overall time limit reached")
    os._exit(3)


if __name__ == "__main__":
    # Reticulum's threads keep Python alive after main() returns and can
    # ignore SIGTERM, so always leave with os._exit, and never run longer
    # than --wait plus a margin.
    signal.signal(signal.SIGALRM, _deadline)
    signal.signal(signal.SIGTERM, _deadline)
    arg = lambda flag, d: float(next((sys.argv[i + 1] for i, x in enumerate(sys.argv[:-1]) if x == flag), d))
    signal.alarm(int(arg("--wait", 60) * 2 + arg("--stamp-wait", 1200) + 90))
    try:
        code = main()
    except SystemExit as e:
        if e.code is not None and not isinstance(e.code, int):
            print(e.code)
        code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    except Exception as exc:
        print(f"error: {exc}")
        code = 1
    sys.stdout.flush()
    os._exit(code or 0)
