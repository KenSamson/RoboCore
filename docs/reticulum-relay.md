# Reticulum ⇄ MeshCore relay — research and design (not built yet)

Goal: RadioManAlpha DMs RoboCore-One over MeshCore, naming a Reticulum
person; the bot sends the text to them over Reticulum. Replies from
Reticulum that carry the right information come back to the MeshCore
contact as a DM.

## What is in place (2026-12-09)

- `rns` 1.6.2 and `lxmf` 1.3.2 in `~/RoboCore/.venv` on the Pi.
- `~/.reticulum/config` started as a copy of the Windows PC's config (not
  in git; shared instance on 37428/37429, AutoInterface off, RNode off).
  On the Pi, **transport is off** (plain client, no routing for others),
  the two dead testnet hosts are disabled, and 8 public nodes were added
  (4 US, 4 abroad); with pi.kcmo.net, 9 TCP interfaces are up. Details
  in SESSION_NOTES.md, "Reticulum".
- `rnsd -s` runs as the shared instance (log: `~/.reticulum/logfile`).
- With transport off the bot can still send and receive its own LXMF
  messages through any connected node; it just doesn't carry others'.
- `systemd/rnsd.service` + `systemd/install_rnsd.sh` make rnsd a boot
  service (installed 2026-12-09; enabled at boot).
- Memory: rnsd ≈ 43 MB RSS, listener ≈ 27 MB, ~210 MB still available.

## The Reticulum side: LXMF

"Send a private message to a person" on Reticulum means **LXMF** (the
message format used by Sideband, NomadNet, MeshChat, Columba…).

- A person's address is the **LXMF delivery destination hash**: 16 bytes,
  32 hex chars (what Sideband shows as "your address").
- To send, the bot needs that person's public identity:
  `RNS.Identity.recall(hash)`, known once their announce was heard. If
  unknown: `RNS.Transport.request_path(hash)` and wait, or fail with
  "unknown, ask them to announce".
- Delivery methods: `OPPORTUNISTIC` (single packet, ≤ 287 bytes content),
  `DIRECT` (over a link, larger), `PROPAGATED` (stored on a propagation
  node until the recipient syncs — for people who are offline).
  Message state callbacks give `DELIVERED` / `FAILED`.
- Announces from LXMF peers carry a display name
  (`LXMF.display_name_from_app_data`), so the bot can learn "name → hash"
  by listening for `lxmf.delivery` announces.
- Some clients set an **inbound stamp cost** (proof-of-work the sender must
  compute). A Pi Zero is slow at this; keep costs low or expect delays.
- The bot needs its **own RNS identity** and LXMF delivery destination
  (`LXMRouter.register_delivery_identity(identity, display_name=...)`),
  announced periodically so others can reach it. One delivery identity per
  router.

## Proposed architecture

- **rnsd stays the shared instance** (systemd). The bridge attaches with
  `RNS.Reticulum()`, which connects to the running shared instance instead
  of opening interfaces itself, so restarting the listener doesn't drop
  the Reticulum links.
- **Bridge runs inside `listener.py`** (new module `rns_bridge.py`): the
  listener already owns the MeshCore serial port, so one process sees both
  sides. RNS/LXMF call back on their own threads; hand events to asyncio
  with `loop.call_soon_threadsafe` / `asyncio.run_coroutine_threadsafe`.
  If RNS fails to start, the MeshCore side must keep working.
- Files (all gitignored, owner-only):
  - `secrets/rns_identity` — the bot's Reticulum identity (private key).
  - `lxmf/` — LXMRouter storage (queues, ratchets).
  - `rns_book.json` — address book: alias → LXMF hash (+ who may send in).
- Make `robocore-listener` start `After=rnsd.service` (`Wants=`).

## Proposed commands (MeshCore DM → bot), ≤ ~150 bytes each

| Send | Does |
|---|---|
| `rmsg <alias> <text>` | LXMF message to the alias; replies `queued` then `delivered to X` / `failed: …` |
| `rmsg <32-hex> <text>` | same, to a raw address (eats 33 bytes of the message) |
| `rbook` / `rbook add <alias> <hash>` / `rbook del <alias>` | address book |
| `rheard` | recent LXMF announces heard (name + short hash), to find people |
| `rinfo` | bot's own LXMF address, rnsd status, interfaces up |

Aliases matter: a 32-hex address leaves only ~110 bytes for text.

## Inbound (Reticulum → MeshCore)

- Messages to the bot's LXMF address from **allowed** senders (book entries
  marked allowed) are forwarded as a DM: `[R:alias] text`.
- Which MeshCore contact gets it:
  1. a leading `@Name ` in the LXMF text (MeshCore contact name), else
  2. the MeshCore contact that last `rmsg`'d this Reticulum sender (reply
     tracking), else
  3. `REPORT_TO` (RadioManAlpha).
- Messages from unknown senders: log, don't relay (or relay to the owner
  only, as a summary), never to other contacts.
- Long LXMF text: split into ≤ 150-byte parts `(1/3)`, capped (e.g. 3
  parts) — LoRa airtime is the scarce resource; drop attachments/fields.

## Rules to carry over

- Only `ALLOWED_SENDERS` may use `rmsg`; channel messages never relay.
- Rate-limit relays both ways (per sender and global) to protect airtime.
- Log every relay in `messages.log` (`OUT rns` / `IN rns` kinds) with the
  LXMF hash and delivery state.
- Deduplicate (LXMF message hash) — Reticulum retries just like MeshCore.
- No identities, addresses of private people or config in the public repo.

## Open questions for the owner

- Which Reticulum people/addresses go in the book first, and which may send
  back into MeshCore?
- Should the bot use a propagation node for offline recipients (which one)?
- Bot's LXMF display name (e.g. `RoboCore-One`)?
- Keep `enable_transport = true` on the Pi (it routes for others) or turn
  it off and be a plain client?
- Should unknown Reticulum senders be relayed to RadioManAlpha at all?
