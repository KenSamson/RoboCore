# RoboCore — specification for store-and-forward, rooms and bot federation

Status: **draft spec, no code** (2026-12-09). Builds on what runs today
(`listener.py`: commands, ACK tracking with 30/60/90 s retries, duplicate
filter, channel logging; `rnsd` + LXMF installed) and on
[room-server-research.md](room-server-research.md) and
[reticulum-relay.md](reticulum-relay.md).

## 1. Goals

1. **Reliable person-to-person relay** on one mesh: Alice DMs the bot, the
   bot delivers to Bob with an ACK, holds it if Bob is away, and tells Alice
   when Bob got it.
2. **Bot-hosted rooms** (room-server features, done by the bot): members,
   ordered per-member delivery with ACKs, catch-up for members who were away,
   delivery reports to the author.
3. **Store and forward**: messages wait (on disk) until the recipient is
   reachable; recipients can also ask for them.
4. **Federation**: two or more RoboCore bots exchange DMs, room posts and
   linked private-channel traffic **over Reticulum** (internet or any other
   RNS path). Each bot delivers to its own local people.
5. **Everything persisted in SQLite**; **everything logged** in a separate,
   compressed log database.
6. Later: **a second radio** on another frequency for capacity.

## 2. The rule: extend through the bot, never the protocol

RoboCore **never bridges MeshCore packets**. No MeshCore packet, path, ACK,
advert or key crosses from one mesh to another. A bot *terminates* a
message on its mesh (receives it, ACKs it, stores it) and *re-originates* a
new message on the other side under its own identity, with attribution
(`[Alice@KC] text`).

Why this matters:
- Each mesh's airtime stays under its own bot's control (rate limits,
  priorities, quiet hours). A busy mesh can't flood a remote one.
- No routing loops or path confusion between meshes; MeshCore's flood and
  path logic only ever sees local traffic.
- Policy lives at one boundary: who may relay, to whom, how much, and what
  gets logged.
- Remote people never get a MeshCore identity on the other mesh; they are
  addresses in the bot's database.

## 3. Architecture

```
   MeshCore radio 1 ─┐                                   ┌─ Reticulum (rnsd)
   (/dev/ttyACM0)    │                                   │  LXMF: peer bots,
   MeshCore radio 2 ─┤  Transports ─ Delivery engine ─ Transports  Reticulum people
   (later)           │       │            │                 │
                     │   Command / chat   Router        Federation
                     │       parser       (addresses)    protocol
                     │                     │
                     └──────── state DB (robocore.db) ───────┘
                                   │
                              log DB (logs/YYYY-MM.db → compressed)
```

- **One process** (the listener grows into it), asyncio, owning every radio
  and the LXMF router. Pi Zero 2 W has 415 MB RAM; one process is the
  cheapest and keeps the serial ports single-owner.
- **Transports** behind one interface (`send(address, text) → tracking id`,
  callbacks for received / acked / failed):
  - `MeshCoreTransport(radio)` — one per radio; DMs with ACK + retry ladder;
    channel posts (no ACK).
  - `LxmfTransport` — LXMF to peer bots and to Reticulum people; delivery
    confirmation from LXMF.
- **Router**: resolves an address to a transport + destination.
- **Delivery engine**: the only thing that sends user traffic; owns queues,
  ordering, retries, parking, expiry and the airtime budget.
- **State DB** is the source of truth; in-memory state is a cache. A
  restart loses nothing: queued deliveries resume.
- RNS/LXMF callbacks run on their own threads → handed to asyncio with
  `call_soon_threadsafe`. SQLite is used from one writer (a dedicated
  thread or `run_in_executor` with a single connection), WAL mode.

## 4. Identities and addresses

| Thing | Identified by | Notes |
|---|---|---|
| Local MeshCore person | full 32-byte public key (hex) | Name from advert is a label only (not unique, not authenticated). Store the full key, not the 6-byte prefix. |
| Reticulum person | LXMF delivery hash (16 bytes) | Display name from their announce. |
| Bot | its LXMF delivery hash + its MeshCore node key(s) + a short **bot tag** (e.g. `KC`) | Tag set by the owner, unique among peers. |
| User address (what people type) | `name` (local), `name@TAG` (other bot), alias | Resolved through the directory; ambiguous names → the bot asks. |
| Room | `room` (local) or `room@TAG` (hosted on another bot) | |

**Directory.** Each bot knows its local people (contacts heard + opted in)
and, from each peer bot, a roster of that bot's **opted-in** people
(name + stable id, never their MeshCore key). Nobody is reachable from
another bot unless they opted in (`share on`).

**Contacts limit.** The companion firmware (default build) holds
**100 contacts** (`MAX_CONTACTS`), and the bot must have someone as a
contact to DM them. That caps local users per radio. The bot should
manage contacts: keep members/opted-in people, drop stale strangers, and
re-add from the DB when needed.

## 5. What people send (MeshCore DM to the bot)

Plain words stay commands (as today). Relayed text needs a marker, so a
typo is never sent to someone by mistake:

| Send | Meaning |
|---|---|
| `@bob hello` | DM relay to Bob (local or remote `@bob@KC`) |
| `>lobby hello` | post to room `lobby` (or `>lobby@KC`) |
| `inbox` / `get` | list / fetch messages held for me |
| `rooms`, `join lobby [pw]`, `leave lobby`, `who lobby` | rooms |
| `share on/off`, `whois bob`, `where bob` | directory / opt-in |
| `mute lobby 2h`, `receipts on/off` | personal settings |
| owner only: `radd`, `rdel`, `kick`, `peer add/del/list`, `link …`, `queue`, `stats` | admin |

Text budget: MeshCore DM ≈ 150 bytes. A relayed DM arrives as
`[alice@KC] hello` (prefix ≈ 6–14 bytes), so relayed text is capped at
~135 bytes; longer input is refused with the limit, not split (splitting
multiplies airtime and breaks ordering). Reticulum people can send long
LXMF messages; toward MeshCore they're cut to the cap with `…`.

Receipts to the sender (`delivered to bob 10:42`, `bob: held, away`) are
optional per user (`receipts on/off`), because each one costs airtime.

## 6. Delivery engine

One **delivery** = one message to one recipient over one transport.

- **Per-recipient queue, one in flight, in order** (as the room server
  does): the next message to Bob goes only after the current one is ACKed
  or given up. Order is by message sequence.
- **MeshCore ladder** (today's): send → 30 s → resend same route → 60 s →
  path reset + flood → 90 s → **park**.
- **Parked** recipients get nothing until they are heard again (a DM from
  them, their advert, a path update, a channel post), then resume where
  they left off. Owner command can un-park.
- **Expiry**: undelivered messages expire after a TTL (default 7 days, per
  room/message type), then the sender is told if receipts are on.
- **LXMF**: hand to the LXMF router (direct, falling back to a propagation
  node if the peer is offline); LXMF delivery confirmation = delivered to
  that bot (not yet to the person).
- **Idempotent**: every message has a UUID; every delivery is keyed
  (message, recipient). A resend after a crash or a duplicate from a peer
  never delivers twice to a person.
- **Priority** when the radio is busy: command replies and receipts >
  DMs > room fan-out > system notices.
- **Airtime budget**: a token bucket per radio (e.g. max N seconds of TX
  per 10 minutes, owner-set), estimated from packet size and radio
  settings. When over budget, lower priorities wait.

### Airtime, roughly (SF7, 62.5 kHz, CR 4/5 — RoboCore-One's settings)

| Packet | Size | ≈ airtime |
|---|---|---|
| Full DM (150 chars text) | ~170 bytes | ~0.55 s |
| ACK | ~10 bytes | ~0.08 s |

So one full message to one person ≈ **0.65 s per hop**; each repeater hop
repeats it. A room post to 10 members ≈ 7 s of airtime on one hop, more
with repeaters and retries. Estimates — measure on air once built.

## 7. Rooms (bot-hosted)

- Room: name, home bot, description, **password (salted hash)** or
  invite-only, read-only flag, max members, TTL, owner(s).
- Roles: owner, member (post + read), reader (read only).
- **Membership with a cursor**: each member has `last_delivered_seq`
  (like the room server's `sync_since`, but on disk, so it survives
  reboots).
- Post flow: member → `>lobby text` → bot ACKs (MeshCore) → stored with the
  room's next `seq` → delivery engine pushes to each other member in order,
  ACKed → author gets a summary when done or at a timeout:
  `lobby #42: 5/6 delivered (carol held)`.
- Catch-up: a member who comes back gets everything after their cursor,
  oldest first (capped, e.g. last 50, then "N older posts skipped, `get`").
- **Federated rooms**: a room lives on its *home* bot, which assigns the
  sequence numbers. Members on another bot join through their own bot.
  The home bot sends **one copy per peer bot** (not per member); each peer
  fans out to its local members and reports back counts. Posts from a
  remote member go member → their bot → home bot → everyone.

## 8. DM relay

- Local → local: `@bob text` from Alice → stored → delivered to Bob as
  `[alice] text` → receipt to Alice (optional).
- Local → remote: Alice@A `@bob@B text` → A stores → LXMF to bot B →
  B ACKs at protocol level (`RECEIVED`), stores, delivers to Bob over B's
  mesh → B sends `DELIVERED` (or `HELD`, `EXPIRED`) back → A tells Alice.
- Replies: Bob can answer `@alice@A text`, or `re text` (reply to the last
  person who messaged him).
- Reticulum people are just another address type (`@lxmf:9ab3…` or an
  alias), delivered by `LxmfTransport`.

## 9. Private channel links

- A **link** connects a channel on one bot's radio to a channel on another
  bot (or another radio of the same bot): `link fam@KC <-> fam@STL`.
- Text heard on one side is re-posted on the other as `[alice@KC] text`.
- **No ACKs** exist on channels (either side) — links are best effort; the
  log records what was relayed.
- **Loop prevention**: never relay a message whose text starts with a bot
  attribution tag; keep a short hash window of (channel, text) seen and
  relayed; links are only allowed between bots that **aren't on the same
  RF mesh** (otherwise both bots hear the channel and double it).
- The channel secret stays on each bot (`secrets/`); peers learn only the
  link name.

## 10. Federation protocol (bot ↔ bot over Reticulum)

- **Transport: LXMF** between bot identities. It gives sender
  authentication (signed), encryption, delivery confirmation, and
  store-and-forward via propagation nodes when a peer is offline. Payload in
  LXMF `fields` (msgpack) under a RoboCore field id; LXMF title
  `robocore/1`; content empty or human-readable.
- **Peering is explicit**: the owner adds a peer by its LXMF hash and tag
  (`peer add KC 9ab3…`). Messages from non-peers are dropped and logged.
- Message types (all carry `v`, `id` UUID, `ts`, `from_bot`):
  `HELLO` (tag, version, capabilities), `ROSTER` (opted-in people,
  incremental), `DM`, `DM_STATUS` (received/delivered/held/expired),
  `ROOM_POST`, `ROOM_STATUS`, `ROOM_JOIN` / `ROOM_LEAVE`, `CHAN_RELAY`,
  `PING`/`PONG`.
- **Idempotency** by UUID; peers keep a seen-ids table. **Hop limit**: a
  message carries the list of bots it passed through; never forward to a
  bot already on it; start with **direct peers only** (no bot-to-bot
  multi-hop — Reticulum already routes across the internet).
- **Rate limits per peer** (messages/minute, bytes/hour) so a remote bot
  can't fill the local radio's budget.
- `rnsd` stays transport-off (plain client), as configured now.

## 11. Data: the state database (`~/RoboCore/data/robocore.db`)

SQLite 3.46 (on the Pi), WAL, `foreign_keys=ON`, schema version in
`PRAGMA user_version` with numbered migrations. Mode 600, gitignored.

| Table | Key columns |
|---|---|
| `radios` | id, port (by-id path), node key, name, freq/bw/sf/cr |
| `people` | id, kind (meshcore/lxmf/remote), pubkey or lxmf hash, home bot, display name, alias, opt-in share, receipts on, role, last_heard, parked |
| `contacts_seen` | radio, pubkey, name, last advert, lat/lon, path len, on-radio flag |
| `bots` | id, tag, lxmf hash, trust, version, last_seen, rate limits |
| `rooms` | id, name, home bot, pw hash + salt, flags, ttl, next_seq |
| `room_members` | room, person, role, last_delivered_seq, muted_until, joined |
| `messages` | id (UUID), kind (dm/room/chan/system), origin bot, author, room + seq, text, created, expires |
| `deliveries` | message, recipient, transport, state (queued/inflight/acked/held/parked/failed/expired), attempts, ack codes, next_try, last_error, delivered_at |
| `receipts` | message, to whom, state, sent |
| `chan_links` | local radio + channel, peer bot, peer link name, direction |
| `seen_ids` | id, source, first_seen (dedupe: MeshCore sender+timestamp+text hash, LXMF ids, protocol UUIDs) |
| `kv` | settings (budgets, TTLs, tag) |

Only **live** data lives here: delivered/expired messages are deleted from
`messages`/`deliveries` after a short grace period (e.g. 7 days) — their
permanent record is the log DB.

## 12. Data: the log database (everything, compressed)

Every room post, every DM (in and out, relayed or not), every channel
message heard or relayed, every ACK/retry/park/expiry, every federation
message, every advert heard and every command goes to the **log DB**, a
separate SQLite file so logging can never lock or bloat the state DB.

- **One file per month**: `~/RoboCore/logs/db/2026-12.db`. Append-only
  table `events` (ts, kind, direction, transport, radio, peer/person,
  room, message id, text, info JSON) + indexes on ts, person, room,
  message id.
- **Compression**: at the start of each month the previous file is
  `VACUUM`ed, checked (`PRAGMA integrity_check`), and compressed with
  **zstd** (`.db.zst`, typically 5–10× smaller for text), then the
  uncompressed copy is removed. The current month stays plain for fast
  writes and queries. (Per-row compression is not worth it: messages are
  ~150 bytes and compress poorly one at a time.)
- **Reading old months**: a small tool decompresses to a temp file and
  queries it (`robolog search bob --from 2026-10`), or the owner copies the
  `.zst` to the PC.
- The current TSV `messages.log` can stay as a human-readable tail, or be
  retired once the log DB has a viewer — owner's choice.
- **Retention**: keep forever by default (SD card has ~108 GB free; even
  10 000 messages/month is a few MB). Owner can set a retention period.
- **Privacy**: the log holds plain text of private DMs, private rooms and
  private channels. Files are owner-only (dir 700, files 600), never in
  git, and `secrets/` stays separate. Worth deciding whether some rooms
  are "no-log" (log metadata only).
- **Backups**: nightly `sqlite3 .backup` of the state DB (keep 7);
  compressed monthly log files are already backup-friendly (copy to the
  PC with `scp`).

## 13. Second radio (later)

- A second companion radio on another frequency/preset (the Pi already
  has a USB hub). Use `/dev/serial/by-id/...` names, not `ttyACMn`.
- It is a second `MeshCoreTransport` with its own contacts, budget and
  ACK tracking. The bot relays between the two meshes by the same rule:
  re-originate, never bridge.
- Uses: a separate "backhaul"/room frequency for heavy users, splitting
  load, or reaching a second local mesh. People are per radio; the
  directory knows which radio reaches whom.
- Needs: a second companion radio (USB), power budget check on the Pi Zero
  (two radios at 20 dBm TX), and per-radio rate limits.

## 14. Security and abuse

- Senders are authenticated by key (a MeshCore DM only decrypts with the
  sender's key; LXMF is signed). Trust keys, never names.
- Who may do what: owner (RadioManAlpha) is admin; others need to be
  allowed (open sign-up via `join`, invite, or owner add — owner's choice).
- Per-person limits: messages/hour, recipients per message, room posts per
  minute. Unknown people get only `help`.
- Room passwords stored salted+hashed; channel secrets only in `secrets/`.
- Public repo: no DB files, secrets, peer hashes or coordinates in git.
- Remote bots are trusted only for what they relay; a remote bot can't run
  commands on another bot (except protocol messages from peers).

## 15. Build phases (each testable on its own)

| Phase | Delivers | Test |
|---|---|---|
| 0 | State DB + log DB; ACK/retry state moved into `deliveries`; current logging mirrored into the log DB; monthly compression job | restart mid-retry resumes; month roll-over compresses |
| 1 | Local DM relay `@name`, mailbox (`inbox`/`get`), parking, receipts | RadioManAlpha ↔ a second local node |
| 2 | Local rooms (create/join/post/catch-up/reports) | 2–3 local members |
| 3 | Reticulum people as addresses (LXMF in/out) | Sideband/MeshChat user ↔ RadioManAlpha |
| 4 | Federation: peers, roster, cross-bot DMs, federated rooms | **needs a second RoboCore** (second Pi + radio, or a test bot on the PC with fake/real radio) |
| 5 | Private channel links | two bots on different meshes |
| 6 | Second radio | second companion radio on the hub |

A **fake transport** (in-memory radio and LXMF) is built in phase 0 so every
phase can be tested without airtime, the way the retry ladder was tested.

## 16. Open questions for the owner

1. Who may use relays/rooms: only allowed people (owner adds), anyone who
   joins, or anyone on the mesh with limits?
2. Receipts: on by default (more airtime) or off?
3. Message TTL default (7 days?) and per-room overrides?
4. Log everything forever, or a retention period? Any "no-log" rooms?
5. Bot tag for RoboCore-One (e.g. `KC`)? Who runs the second bot, and
   where?
6. Message syntax OK (`@name`, `>room`), or prefer words (`dm`, `post`)?
7. Long Reticulum messages toward MeshCore: cut with `…`, or split into
   numbered parts (more airtime)?
8. Keep the TSV `messages.log` alongside the log DB?
