#!/usr/bin/env python3
"""RoboCore's LXMF (Reticulum) side: receive messages, pass them to the
listener as commands, send the answers, collect from the propagation node,
announce regularly. Service robocore-lxmf, next to the MeshCore listener;
needs the shared rnsd.

    sudo bash systemd/install_lxmf.sh       # once: install the service
    sudo -n systemctl restart robocore-lxmf # after a code update

What it does:
  * receives LXMF messages sent straight to this bot's address, and every
    [lxmf] sync_min minutes (5) asks [lxmf] propagation_node for messages
    that waited there;
  * puts each one in the lxmf_queue table; the listener runs it as a
    command (same roles and commands as MeshCore DMs, see LXMF_COMMANDS in
    listener.py) and queues the answer, which this sends **direct only**
    (owner's rule, spec §10.1: nothing is left at the propagation node; a
    failed delivery parks the person in the listener's queue until they're
    heard again);
  * notes announces from LXMF people the bot knows (users.last_heard), so
    a parked person's messages go when their app announces;
  * if the listener doesn't take a message within [lxmf] answer_s (20 s),
    answers "commands are offline" itself (e.g. RoboCore-Two before its
    listener runs);
  * announces at start, after 3, 6 and 10 minutes, then every
    [lxmf] announce_min minutes (30; at most 1440 = once a day);
  * logs to logs/lxmf.log and the log DB (kind 'lxmf', transport lxmf).

Reticulum calls back on its own threads; SQLite connections belong to the
thread that made them, so callbacks only put work on a queue and the main
loop does all database work.

Identity: secrets/lxmf_identity (same one lxmf_send.py uses). Don't run
lxmf_send.py while this runs: one LXMF router per identity at a time.
"""
import functools
import os
import queue
import signal
import socket
import sys
import threading
import time
from datetime import datetime

import RNS
import LXMF

import lxmfq
import places
import robodb

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("ROBOCORE_DATA") or os.path.join(HERE, "data")
ID_FILE = os.path.join(HERE, "secrets", "lxmf_identity")
LOG_FILE = os.path.join(HERE, "logs", "lxmf.log")
print = functools.partial(print, flush=True)
PR_NAMES = {v: k[3:].lower() for k, v in vars(LXMF.LXMRouter).items()
            if k.startswith("PR_") and isinstance(v, int) and k not in ("PR_ALL_MESSAGES", "PR_PATH_TIMEOUT")}
METHOD = {LXMF.LXMessage.DIRECT: "direct", LXMF.LXMessage.PROPAGATED: "via node",
          LXMF.LXMessage.OPPORTUNISTIC: "opportunistic"}

_log_lock = threading.Lock()


def log(text: str) -> None:
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {robodb.mask_codes(text)}"
    with _log_lock:
        print(line)
        try:
            with open(LOG_FILE, "a") as f:
                f.write(line + "\n")
        except OSError:
            pass


db = robodb.RoboDB(log=log)


def setting(field: str, default=None):
    v = db.get("lxmf", field)
    return default if v in (None, "") else v


def setting_int(field: str, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(setting(field, default))))
    except (TypeError, ValueError):
        return default


def hexhash(s):
    s = lxmfq.addr(s)
    return bytes.fromhex(s) if lxmfq.is_addr(s) else None


def peer_name(h: bytes) -> str | None:
    """Display name from their last announce, if we've heard one."""
    try:
        return LXMF.display_name_from_app_data(RNS.Identity.recall_app_data(h))
    except Exception:
        return None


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
        self.aspect_filter = "lxmf.delivery"  # announce handler: people's LXMF addresses
        RNS.Transport.register_announce_handler(self)
        self.node = hexhash(setting("propagation_node"))
        if self.node:
            self.router.set_outbound_propagation_node(self.node)
        self.work: queue.Queue = queue.Queue()  # from Reticulum's threads to the main loop
        self.verbose = True
        log(f"{self.name}: LXMF address {RNS.prettyhexrep(self.dest.hash)}; "
            f"propagation node {RNS.prettyhexrep(self.node) if self.node else '(none)'}")

    # ---------- inbound (Reticulum thread: no DB here) ----------

    def on_message(self, m: LXMF.LXMessage) -> None:
        try:
            text = m.content_as_string()
            title = m.title_as_string() or ""
            loc = lxmfq.sideband_location((m.fields or {}).get(lxmfq.FIELD_TELEMETRY))
            self.work.put(("in", m.source_hash, text or "", title, METHOD.get(m.method, str(m.method)),
                           m.timestamp, (m.hash or b"").hex(), loc))
        except Exception as exc:
            log(f"message handler error: {exc}")

    def received_announce(self, destination_hash, announced_identity, app_data):
        try:
            self.work.put(("announce", destination_hash))
        except Exception:
            pass

    def announced(self, h: bytes) -> None:
        """Main loop: an announce from someone we know counts as heard."""
        if db.state is None or h == self.dest.hash:
            return
        now = int(time.time())
        if db.state.execute("UPDATE bots SET last_seen = ? WHERE lxmf_hash = ? AND is_self = 0",
                            (now, h.hex())).rowcount:
            return  # a peer bot: federation.py resends anything queued for it
        n = db.state.execute("UPDATE users SET last_heard = ? WHERE kind = 'lxmf' AND lxmf_hash = ?",
                             (now, h.hex())).rowcount
        if n:
            parked = db.state.execute("SELECT name FROM users WHERE lxmf_hash = ? AND parked = 1",
                                      (h.hex(),)).fetchone()
            if parked:
                log(f"announce from {parked[0]} {RNS.prettyhexrep(h)}: parked, their messages resume")

    def got(self, src: bytes, text: str, title: str, how: str, ts, mid: str, loc=None) -> None:
        """Main loop: log it and queue it for the listener. A position in
        Sideband's telemetry is kept in places (owners only; never logged)."""
        peer = src.hex()
        if loc and db.state is not None:
            try:
                places.record(db, places.LXMF + peer, loc[0], loc[1], "sideband", loc[2],
                              at=int(ts) if ts else None)
                log(f"   position from {peer_name(src) or RNS.prettyhexrep(src)}'s Sideband kept")
            except Exception as exc:
                log(f"places: {exc}")
            if not (text or "").strip() and not title:
                return  # telemetry only: nothing to answer
        if title == lxmfq.FED_TITLE:  # another RoboCore: federation.py reads it
            kind = (text.split('"t":"', 1)[1].split('"', 1)[0] if '"t":"' in text else "?")
            log(f"<- bot {RNS.prettyhexrep(src)}: {kind}")
            if db.state is not None:
                lxmfq.put_in(db.state, peer, text, mid or f"{peer}:{ts}:{hash(text)}",
                             peer_name(src), kind="fed")
            return
        name = peer_name(src)
        sent = datetime.fromtimestamp(ts).strftime("%m-%d %H:%M") if ts else "?"
        body = f"{title}: {text}" if title and text else (text or title)
        shown = lxmfq.redact(body)  # passwords never reach a log
        log(f"<- {name or ''} {RNS.prettyhexrep(src)} ({how}, sent {sent}): {shown!r}")
        db.event("lxmf", "in", text=shown, peer_key=peer, peer_name=name, transport="lxmf",
                 sender_ts=int(ts) if ts else None, msg_id=mid or None,
                 info={"method": how, "to": self.dest.hash.hex()})
        if db.state is None:
            self.send(src, f"{self.name}: can't take commands right now (no database).")
        elif lxmfq.put_in(db.state, peer, body, mid or f"{peer}:{ts}:{hash(body)}", name) is None:
            log("   duplicate, ignored")

    # ---------- outbound ----------

    def send(self, to: bytes, text: str, row_id: int | None = None, title: str = "") -> None:
        rid = RNS.Identity.recall(to)
        if rid is None:
            RNS.Transport.request_path(to)
            log(f"   can't answer {RNS.prettyhexrep(to)} yet: key unknown (path requested)")
            if row_id:
                lxmfq.mark(db.state, row_id, "failed")
            return
        d = RNS.Destination(rid, RNS.Destination.OUT, RNS.Destination.SINGLE, "lxmf", "delivery")
        # Direct only (LXMF finds the path itself). Nothing is left at the
        # propagation node: if this fails the listener parks the person.
        if not RNS.Transport.has_path(to):
            RNS.Transport.request_path(to)
        self._out(d, text, LXMF.LXMessage.DIRECT, row_id, title)

    def _out(self, d, text, method, row_id, title=""):
        direct = method == LXMF.LXMessage.DIRECT
        m = LXMF.LXMessage(d, self.dest, text, title=title, desired_method=method)
        m.register_delivery_callback(lambda x: self.work.put(("ok", d, row_id, direct)))
        m.register_failed_callback(lambda x: self.work.put(("fail", d, row_id)))
        self.router.handle_outbound(m)
        if title == lxmfq.FED_TITLE:  # bot <-> bot: federation.py logs these itself
            kind = (text.split('"t":"', 1)[1].split('"', 1)[0] if '"t":"' in text else "?")
            log(f"-> bot {RNS.prettyhexrep(d.hash)}: {kind}")
            return
        log(f"-> {RNS.prettyhexrep(d.hash)} ({'direct' if direct else 'via node'}): {text[:200]!r}")
        db.event("lxmf", "out", text=text, peer_key=d.hash.hex(), transport="lxmf",
                 info={"method": "direct" if direct else "via node", "row": row_id})

    def sent_ok(self, d, row_id, direct):
        log(f"   to {RNS.prettyhexrep(d.hash)}: "
            + ("delivered" if direct else "left at the propagation node"))
        if row_id:
            lxmfq.mark(db.state, row_id, "delivered" if direct else "node")

    def sent_fail(self, d, row_id):
        log(f"   NOT delivered to {RNS.prettyhexrep(d.hash)} (direct failed; not left at the node)")
        if row_id:
            lxmfq.mark(db.state, row_id, "failed")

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
        self.router.request_messages_from_propagation_node(self.ident)
        threading.Thread(target=self._sync_result, daemon=True).start()

    def _sync_result(self):
        end = time.time() + 120
        while time.time() < end:
            st = self.router.propagation_transfer_state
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
        self.verbose = False

    def tick(self) -> None:
        """Main loop work: callbacks, answers to send, timeouts."""
        while True:
            try:
                item = self.work.get_nowait()
            except queue.Empty:
                break
            try:
                if item[0] == "in":
                    self.got(*item[1:])
                elif item[0] == "ok":
                    self.sent_ok(*item[1:])
                elif item[0] == "fail":
                    self.sent_fail(*item[1:])
                elif item[0] == "announce":
                    self.announced(item[1])
            except Exception as exc:
                log(f"error: {exc}")
        if db.state is None:
            return
        for row in lxmfq.take_out(db.state):
            to = hexhash(row["peer"])
            if to:
                self.send(to, row["text"], row["id"],
                          lxmfq.FED_TITLE if row.get("kind") == "fed" else "")
            else:
                lxmfq.mark(db.state, row["id"], "failed")
        for row in lxmfq.time_out(db.state, setting_int("answer_s", 20, 5, 3600)):
            log(f"   nobody took message {row['id']} (listener not running?)")
            to = hexhash(row["peer"])
            if to:
                self.send(to, f"{self.name} got your message, but can't run commands right now "
                              "(its main program isn't running). Try again later.")

    def run(self) -> None:
        start = time.time()
        early = [0, 180, 360, 600]  # quick announces after a start
        last_ann = last_sync = last_prune = last_db = last_stuck = -1e9
        time.sleep(2)
        while True:
            now = time.time()
            # settings re-read each pass; announces at least once a day
            every_s = setting_int("announce_min", 30, 5, 1440) * 60
            sync_s = setting_int("sync_min", 5, 1, 1440) * 60
            if early and now - start >= early[0]:
                early.pop(0)
                self.announce(); last_ann = now
            elif now - last_ann >= every_s:
                self.announce(); last_ann = now
            if now - last_sync >= sync_s:
                last_sync = now
                self.sync()
            if db.state is None and now - last_db >= 60:  # e.g. busy migrating at start
                last_db = now
                log("database not open: trying again" + (" - ok" if db.open() and db.state else ""))
            if now - last_stuck >= 600 and db.state is not None:
                # left 'sending' by a stopped lxmf_bot (e.g. restarted just as it took them):
                # at start every one (nothing of ours is in flight yet), then any over 10 min
                n_stuck = lxmfq.resend_stuck(db.state, 0 if last_stuck < 0 else 600)
                if n_stuck:
                    log(f"{n_stuck} message(s) left 'sending' go out again")
                last_stuck = now
            if now - last_prune >= 3600 and db.state is not None:
                last_prune = now
                lxmfq.prune(db.state)
            self.tick()
            time.sleep(0.5)


def _stop(signum, frame):
    log("stopping")
    os._exit(0)  # Reticulum's threads would keep Python alive


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
    db.open()
    if db.state is None:
        log("database didn't open at start; retrying every minute")
    try:
        Bot().run()
    except SystemExit as e:
        log(str(e.code)); os._exit(1)
    except Exception as exc:
        log(f"fatal: {exc}"); os._exit(1)
