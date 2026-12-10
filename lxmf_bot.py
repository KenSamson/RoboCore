#!/usr/bin/env python3
"""RoboCore's LXMF (Reticulum) side: receive messages, collect them from the
propagation node, announce regularly. Runs on its own (service
robocore-lxmf), next to the MeshCore listener; needs the shared rnsd.

    sudo bash systemd/install_lxmf.sh       # once: install the service
    sudo -n systemctl restart robocore-lxmf # after a code update

What it does:
  * receives LXMF messages sent straight to this bot's address;
  * every [lxmf] sync_min minutes (5) asks [lxmf] propagation_node for
    messages that waited there while the bot was away;
  * announces at start, again after 3, 6 and 10 minutes (so phones and
    nodes pick it up quickly), then every [lxmf] announce_min (30);
  * logs every message to logs/lxmf.log and the log DB (kind 'lxmf');
  * answers every sender with a short "got it" ([lxmf] ack = yes; set
    `owner` to answer only [lxmf] owner_address, `no` for none): direct
    first, via the propagation node only if direct fails. Commands over LXMF are the
    next step (HANDOFF §8 C1), not built yet.

Identity: secrets/lxmf_identity (same one lxmf_send.py uses). Don't run
lxmf_send.py while this runs: one LXMF router per identity at a time.
"""
import functools
import os
import signal
import socket
import sys
import threading
import time
from datetime import datetime

import RNS
import LXMF

import robodb

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("ROBOCORE_DATA") or os.path.join(HERE, "data")
ID_FILE = os.path.join(HERE, "secrets", "lxmf_identity")
LOG_FILE = os.path.join(HERE, "logs", "lxmf.log")
print = functools.partial(print, flush=True)
PR_NAMES = {v: k[3:].lower() for k, v in vars(LXMF.LXMRouter).items()
            if k.startswith("PR_") and isinstance(v, int) and k not in ("PR_ALL_MESSAGES", "PR_PATH_TIMEOUT")}

db = robodb.RoboDB()


def log(text: str) -> None:
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {text}"
    print(line)
    try:
        with open(LOG_FILE, "a") as f:
            f.write(line + "\n")
    except OSError:
        pass


def setting(field: str, default=None):
    v = db.get("lxmf", field)
    return default if v in (None, "") else v


def hexhash(s):
    s = (s or "").strip().strip("<>").lower()
    return bytes.fromhex(s) if len(s) == 32 and all(c in "0123456789abcdef" for c in s) else None


class Bot:
    def __init__(self):
        RNS.Reticulum(loglevel=RNS.LOG_ERROR)
        if not os.path.isfile(ID_FILE):
            sys.exit("no secrets/lxmf_identity: run lxmf_send.py --show once to make it")
        self.ident = RNS.Identity.from_file(ID_FILE)
        os.makedirs(os.path.join(DATA, "lxmf"), mode=0o700, exist_ok=True)
        self.router = LXMF.LXMRouter(identity=self.ident, storagepath=os.path.join(DATA, "lxmf"))
        self.name = setting("display_name", socket.gethostname())
        self.dest = self.router.register_delivery_identity(self.ident, display_name=self.name)
        self.router.register_delivery_callback(self.on_message)
        self.node = hexhash(setting("propagation_node"))
        if self.node:
            self.router.set_outbound_propagation_node(self.node)
        self.owner = hexhash(setting("owner_address"))
        self.verbose = True
        log(f"{self.name}: LXMF address {RNS.prettyhexrep(self.dest.hash)}; "
            f"propagation node {RNS.prettyhexrep(self.node) if self.node else '(none)'}")

    # ---------- inbound ----------

    def on_message(self, m: LXMF.LXMessage) -> None:
        try:
            src = m.source_hash
            text = m.content_as_string() if hasattr(m, "content_as_string") else m.content.decode("utf-8", "replace")
            title = m.title_as_string() if hasattr(m, "title_as_string") else ""
            how = {LXMF.LXMessage.DIRECT: "direct", LXMF.LXMessage.PROPAGATED: "via node",
                   LXMF.LXMessage.OPPORTUNISTIC: "opportunistic"}.get(m.method, str(m.method))
            sent = datetime.fromtimestamp(m.timestamp).strftime("%m-%d %H:%M") if m.timestamp else "?"
            sender = RNS.prettyhexrep(src)
            log(f"<- {sender} ({how}, sent {sent}): {(title + ': ') if title else ''}{text!r}")
            db.event("lxmf", "in", text=text, peer_key=src.hex(), transport="lxmf",
                     sender_ts=int(m.timestamp) if m.timestamp else None,
                     info={"method": how, "title": title or None, "to": self.dest.hash.hex()})
            ack = str(setting("ack", "yes")).lower()
            if ack in robodb.YES or (ack == "owner" and src == self.owner):
                self.send(src, f"{self.name} got your message ({how}, sent {sent}): {text[:60]}")
        except Exception as exc:
            log(f"message handler error: {exc}")

    # ---------- outbound ----------

    def send(self, to: bytes, text: str) -> None:
        rid = RNS.Identity.recall(to)
        if rid is None:
            RNS.Transport.request_path(to)
            log(f"   can't answer {RNS.prettyhexrep(to)} yet: key unknown (path requested)")
            return
        d = RNS.Destination(rid, RNS.Destination.OUT, RNS.Destination.SINGLE, "lxmf", "delivery")
        # Always try direct first (LXMF finds the path itself): a reply that
        # only goes to the propagation node waits there until the phone
        # syncs with that node, which Sideband may never do.
        if not RNS.Transport.has_path(to):
            RNS.Transport.request_path(to)
        self._out(d, text, LXMF.LXMessage.DIRECT)

    def _out(self, d, text, method):
        who = RNS.prettyhexrep(d.hash)
        direct = method == LXMF.LXMessage.DIRECT
        m = LXMF.LXMessage(d, self.dest, text, title="", desired_method=method)
        m.register_delivery_callback(lambda x: log(
            f"   reply to {who} " + ("delivered to the phone" if direct else "left at the propagation node")))
        m.register_failed_callback(lambda x: self._fallback(d, text, direct))
        self.router.handle_outbound(m)
        log(f"-> {who} ({'direct' if direct else 'via node'}): {text!r}")

    def _fallback(self, d, text, was_direct):
        if was_direct and self.node:
            log("   direct reply failed; leaving it at the propagation node")
            self._out(d, text, LXMF.LXMessage.PROPAGATED)
        else:
            log("   reply failed")

    # ---------- periodic ----------

    def announce(self) -> None:
        self.router.announce(self.dest.hash)
        log("announced")

    def sync(self) -> None:
        if not self.node:
            return
        st = self.router.propagation_transfer_state
        if st not in (LXMF.LXMRouter.PR_IDLE, LXMF.LXMRouter.PR_COMPLETE) and st < 0xf0:
            return  # one already running
        if not RNS.Transport.has_path(self.node):
            RNS.Transport.request_path(self.node)
            log("propagation node: no path yet, requested")
        self.router.request_messages_from_propagation_node(self.ident)
        threading.Thread(target=self._sync_result, daemon=True).start()

    def _sync_result(self):
        end = time.time() + 120
        seen = None
        while time.time() < end:
            st = self.router.propagation_transfer_state
            if st != seen and self.verbose:
                log(f"   sync: {PR_NAMES.get(st, st)}")
            seen = st
            if st == LXMF.LXMRouter.PR_COMPLETE or st >= 0xf0:
                break
            time.sleep(1)
        st = self.router.propagation_transfer_state
        got = self.router.propagation_transfer_last_result
        if st == LXMF.LXMRouter.PR_COMPLETE:
            if got or self.verbose:
                log(f"propagation node: {got or 0} message(s) collected")
        else:
            log(f"propagation node sync: {PR_NAMES.get(st, st)}")
        self.verbose = False  # step-by-step only for the first sync

    def run(self) -> None:
        sync_s = max(60, int(setting("sync_min", 5)) * 60)
        every_s = max(300, int(setting("announce_min", 30)) * 60)
        start = time.time()
        early = [0, 180, 360, 600]  # quick announces after a start
        last_ann = last_sync = -1e9
        time.sleep(2)
        while True:
            now = time.time()
            if early and now - start >= early[0]:
                early.pop(0)
                self.announce(); last_ann = now
            elif now - last_ann >= every_s:
                self.announce(); last_ann = now
            if now - last_sync >= sync_s:
                last_sync = now
                self.sync()
            time.sleep(5)


def _stop(signum, frame):
    log("stopping")
    os._exit(0)  # Reticulum's threads would keep Python alive


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    db.open()
    os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
    try:
        Bot().run()
    except SystemExit as e:
        log(str(e.code)); os._exit(1)
    except Exception as exc:
        log(f"fatal: {exc}"); os._exit(1)
