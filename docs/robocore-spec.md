# RoboCore — specification for store-and-forward, rooms and bot federation

Status: **draft spec** (2026-12-09). Databases built (schema v1) and in
use: the listener reads its settings from `config` and logs everything to
the log DB (phase 0b, first part). The rest is not built yet. Builds on what runs today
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
5. **Everything persisted in SQLite**, settings in an **INI-style config
   table**; traffic logged in a **separate log database, kept forever**
   (per channel/room `logged` setting), ready for weekly recaps.
6. **Channel info and playback**: anyone can see what a channel/room is
   and whether it's logged (`info`); people can replay the last *n*
   messages or *n* days (`last`, `days`), up to 500 held per channel/room.
7. **Users** with optional profile info they choose to give (`set`, `me`).
8. **Feels like a room server** to people who know MeshCore rooms (§15).
9. Later: **a second radio** on another frequency for capacity.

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
                        log DB (data/robocore-log.db, kept forever)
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
re-add from the DB when needed. *(Built 2026-12-09: `contacts.py`, see
HANDOFF §13. RoboCore-One's firmware reports 160, not 100.)*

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
| `info #test`, `info lobby`, `info` | what a channel/room is, logged or not (§12) |
| `last #test 10`, `days #test 2`, `stop` | playback (§13) |
| `me`, `fields`, `set call KA0XXX`, `clear call`, `vis call private`, `forget me` | my profile (§14) |
| owner: `ver`, `clock`, `get`/`set`, `neighbors`, `setperm` … | room-server-style CLI (§15) |
| owner only: `radd`, `rdel`, `kick`, `peer add/del/list`, `link …`, `queue`, `stats` | admin |

Text budget: MeshCore DM ≈ 150 bytes. A relayed DM arrives as
`[alice@KC] hello` (prefix ≈ 6–14 bytes), so relayed text is capped at
~135 bytes; longer input is refused with the limit, not split (splitting
multiplies airtime and breaks ordering). Reticulum people can send long
LXMF messages; toward MeshCore they're cut to the cap with `…`.

Receipts to the sender (`delivered to bob 10:42`, `bob: held, away`) are
optional per user (`receipts on/off`), because each one costs airtime.

## 6. Delivery engine

**Built 2026-12-09 for MeshCore DMs** ([delivery.py](../delivery.py)): queue,
round-robin with priority, one in flight per person, the ladder, parking
and resume, expiry, restart-safe ACK matching, owner `queue` / `unpark`.
Not yet: receipts, LXMF. (The airtime budget was built 2026-12-10.) Parked command replies older
than `[delivery] stale_reply_s` (15 min) are dropped rather than sent late.

One **delivery** = one message to one recipient over one transport.

- **Per-recipient queue, one in flight, in order** (as the room server
  does): the next message to Bob goes only after the current one is ACKed
  or given up. Order is by priority, then queue order.
- **Round-robin across recipients** (as the room server does): every
  `[delivery] tick_ms` (1.5 s) the scheduler takes the **next** recipient
  in the ring that has something queued and nothing in flight, and sends
  one message. At most `[delivery] max_inflight` (3) recipients wait on an
  ACK at once. So a 100-message playback to Bob, a room post to 6 members
  and a DM to Carol interleave: nobody waits behind someone else's
  backlog, and the radio sends at most one packet per tick.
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
- **Airtime budget** (**built 2026-12-10**, `delivery.py`): a rolling
  10-minute window per radio (`[delivery] airtime_s_per_10min`, 60 s),
  estimated from packet size and the radio's SF/BW/CR with Semtech's
  formula; DMs and the bot's channel posts count, each try. Per person
  too (owner's ask): what's sent to each person
  (`airtime_person_s_per_10min`, 20 s; one person's own with
  `airtime NAME <s>` = `[user:<key>] airtime_s`, 0 = none). Over a
  budget only priority 0 goes (replies, receipts, web codes); the rest
  wait. Estimates — measure on air.

### Airtime, roughly (SF7, 62.5 kHz, CR 4/5 — RoboCore-One's settings)

| Packet | Size | ≈ airtime |
|---|---|---|
| Full DM (150 chars text) | ~170 bytes | ~0.55 s |
| ACK | ~10 bytes | ~0.08 s |

So one full message to one person ≈ **0.65 s per hop**; each repeater hop
repeats it. A room post to 10 members ≈ 7 s of airtime on one hop, more
with repeaters and retries. Estimates — measure on air once built.

## 7. Rooms (bot-hosted)

**Built 2026-12-09** ([rooms.py](../rooms.py)), local rooms only (no
federation yet). Differences from below: posts are stored in `room_posts`
(state v6) so catch-up works for unlogged rooms; the author summary is
sent only when someone was held (`[room:*] summary held`, or all/no);
`ttl_days` default 15; owner commands `radd`, `rdel` (close, reopenable),
`rpw`, `rset invite|readonly`, `kick`, and `member add ROOM NAME
[reader|owner]`.

- Room: name, home bot, **password (salted hash)** or invite-only,
  read-only flag, owner(s). Description, `logged`, `keep`, `playback`,
  TTL, max members are settings in `config` (`[room:lobby]`, defaults
  `[room:*]`).
- Roles: owner, member (post + read), reader (read only).
- **Membership with a cursor**: each member has `last_delivered_seq`
  (like the room server's `sync_since`, but on disk, so it survives
  reboots).
- Post flow: member → `>lobby text` → bot ACKs (MeshCore) → stored with the
  room's next `seq` → delivery engine pushes to each other member in order,
  ACKed → author gets a summary when done or at a timeout:
  `lobby #42: 5/6 delivered (carol held)`.
- Catch-up: a member who comes back gets everything after their cursor,
  oldest first, through the round-robin engine, up to
  `[room:*] catchup_max` (100), then "N older posts skipped — `last lobby
  300`". Unlike the room server (32 posts in RAM, lost on power cycle),
  the last `keep` (500) posts are on disk.
- **Federated rooms**: a room lives on its *home* bot, which assigns the
  sequence numbers. Members on another bot join through their own bot.
  The home bot sends **one copy per peer bot** (not per member); each peer
  fans out to its local members and reports back counts. Posts from a
  remote member go member → their bot → home bot → everyone.

## 8. DM relay

**Local part built 2026-12-09** ([relay.py](../relay.py)): `@name text`,
`re text`, `receipts on|off`, held while away, sender told when held and
when it then gets through (receipts on = every delivery). `[relay]
per_hour` 100. Remote addresses (`@bob@B`, `@lxmf:`) wait for §10.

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

**Built 2026-12-09** (`federation.py`, `fedrooms.py`): see
[federation-build.md](federation-build.md) for what was built and how it
differs from this design (no `ROSTER`/`share` filter yet: roles and
`HEARD` are shared instead; no `@bob@KC` syntax: `@bob` is routed to
whichever bot heard Bob last; `ROOM_CMD`/`ROOM_DELIVER` instead of
`ROOM_POST`/`ROOM_JOIN`).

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

### 10.1 Who is federated, and who sends over radio (owner decisions 2026-12-09)

The main rule: **identity is shared, reachability is local.** A Pi only
ever sends to someone over a radio when it has heard them over that radio
itself. No Pi spends airtime on someone who isn't near it.

- **Shared between peer bots:** people (name, MeshCore key / LXMF
  address, profile) and their **role**: `allow`, `block`, `deny` etc.
  follow a person to every peer bot (owner decision 2). Owners stay per
  bot. Federated rooms: membership and posts.
- **Local to each bot: where it heard someone.** A `heard` record per
  (person, bot, how), with `how` one of:
  - `meshcore` (this bot's MeshCore radio: adverts and DMs),
  - `rns-radio` (a Reticulum radio interface, when one is added),
  - `rns-net` (Reticulum over the internet).
  Adverts and **LXMF announces count as heard**, not just messages.
  Reticulum tells which interface a path uses (`RNS.Transport` path
  table); check the exact call when building. Peers tell each other
  "heard Ann over radio at 12:05" so the network knows who is near whom,
  but that is information, never an order to send.
- **Sending rule:**
  - Over radio (`meshcore`, `rns-radio`): only from a bot that heard the
    person over that radio within **24 hours** (`[federation] near_h`,
    owner decision 3). Otherwise nothing goes on air: the message is
    **parked** (as today) until some bot hears them, and that bot
    delivers. Within one bot too: no flood send to someone this bot has
    never heard.
  - Over `rns-net`: location doesn't matter; the room's home bot (or the
    bot the person last talked to) sends.
  - **LXMF: no propagation node for deliveries.** Send direct; if that
    fails, park and send when the person is heard again (message or
    announce). Today `lxmf_bot` falls back to the propagation node and the
    engine counts `node` as delivered: that changes with this.
  - **One copy per person:** a federated room post reaches each member
    once, through the bot that reaches them best (radio heard most
    recently, else internet), not once per bot.
- **Rooms are local by default** (owner decision 1). A room attribute
  `federate` (`no` default / `yes`), set by its owner with
  `rset ROOM federate yes|no`, and easy to switch either way later:
  - `no → yes`: the room is offered to peers (`ROOM_OFFER`); its posts so
    far stay on its home bot (`last` still works from there).
  - `yes → no`: peers are told (`ROOM_CLOSE` for them); remote members
    get one notice and stop getting posts; local members are untouched.
  - The home bot keeps sequence numbers either way, so nothing renumbers.
- **Channels** are local always unless linked (§9): a link is the
  explicit, per-channel opt-in, off by default.

## 11. Configuration: an INI-style `config` table

All settings live in one table in the state DB, organized like an INI file:
**topic** (the `[section]`), **field** (the key), **value** (text), plus a
note saying what it means, and who changed it and when. Topic and field are
case-insensitive.

```
[delivery]        tick_ms = 1500
[playback]        max_messages = 100
[channel:*]       logged = yes          ; default for every channel
[channel:#test]   description = Test channel
[channel:#test]   logged = no           ; overrides the default
[room:lobby]      keep = 500
[user-fields]     call = Amateur radio callsign
```

- **Lookup rule** for a channel or room: its own topic (`channel:#test`)
  first, then the `*` topic (`channel:*`). So a new channel works at once
  with the defaults, and only differences are written down.
- Topics in use: `bot`, `logging`, `delivery`, `playback`, `users`,
  `user-fields`, `channel:*`, `channel:<name>`, `room:*`, `room:<name>`.
  New features add topics instead of new tables.
- Values are text; the code reads them as yes/no, numbers or durations.
  Unknown fields are kept but ignored.
- Changing settings: channel descriptions over the mesh with
  `describe #name <text>` (owner, built 2026-12-09); others on the Pi
  with `./set_config.py TOPIC FIELD VALUE` (no SQL), and later with
  owner commands over the mesh, `get <topic>.<field>` /
  `set <topic>.<field> <value>`, the same `get`/`set` shape the room
  server's CLI uses (§15). Every change is also written to the log DB
  (`kind = config`).
- The view `v_config_ini` prints the table as INI lines;
  `v_channel_info` / `v_room_info` show each channel's/room's effective
  settings with the defaults filled in.
- Seeded defaults: [db/seed_config.sql](../db/seed_config.sql). Re-running
  `db_init.py` never overwrites a value the owner changed.

## 12. Channels: description, logging, keep, `info`

Settings per channel (topic `channel:<name>`, defaults in `channel:*`):

| Field | Default | Meaning |
|---|---|---|
| `description` | `(no description yet)` | One line: what the channel is for. Shown by `info`. |
| `logged` | `yes` | `yes` = every message's text goes to the log DB and is **kept forever** (no trimming until the owner writes trim functions). `no` = text is never written to disk; see `[logging] unlogged`. |
| `keep` | `500` | How many recent messages the bot holds for playback (§13). |
| `playback` | `auto` | Who may replay it: `auto` (anyone for public/hashtag channels, members only for private), `anyone`, `members`, `no`. |
| `commands` | `yes` | Answer `!info` / `!help` posted in the channel. |
| `info_cooldown_s` | `300` | At most one in-channel reply per channel per 5 minutes (airtime). |

**Where messages are held**:
- **Logged channel**: everything in the log DB, forever. Playback reaches
  back the last `keep` messages (the owner and recap tools can see all).
- **Unlogged channel**: the last `keep` messages in a **RAM ring** inside
  the bot, like the room server's post buffer. Never written to disk, gone
  on restart. RAM is plentiful: 500 messages × ~200 bytes ≈ 100 KB per
  channel, ~4 MB for 40 channels. The log DB gets either a metadata row
  (who, when, no text — `[logging] unlogged = meta`, the default, so
  recaps can still count activity) or nothing (`skip`).
- The TSV `messages.log` follows the same rule: no text for unlogged
  channels.

**`info` — so people can see what's logged.**
- Posted **in a channel**: `!info` → the bot answers in that channel (one
  message, everyone sees it, cooldown applies):
  `#test: Test channel · logged: yes (kept) · playback: DM me "last #test 10"`
- **By DM**: `info #test` (any channel the bot is in) or `info lobby`
  (a room); `info` alone lists every channel and room with logged yes/no,
  e.g. `Public:log #test:nolog lobby:log` (split over messages if long).
- `!help` in a channel → one line: `!info · DM me: last #ch N, days #ch N`.
- In-channel commands are only `!info` and `!help`: a channel post carries
  only the sender's *name*, not their key, so anything that sends to a
  person (playback) must come by DM, where the sender is known by key.

**Built 2026-12-09** ([members.py](../members.py)): everything below.
One rename: the owner's radio commands that `join`/`leave` used to be are
now `addchan`/`delchan`, so `join`/`leave` mean membership (an owner's
`join #new` for a channel the radio lacks still adds it first).
`[channel:*] join` also accepts `verify`. Verify codes are 4 digits,
10 minutes, single use.

**Membership** is the bot's own idea, separate from the channel key.
The key already decides who can read and post on air; nothing the bot
does changes that. Membership decides what the **bot** will do for
someone: replaying a private channel, relays, later linked channels. A
DM proves who someone is, not that they have the channel's key, so the
bot needs one of these (config `[channel:*] join`, default `auto`):
- **Password** (optional, schema v2): the owner sets a simple password
  on a channel (`chanpw #fam <pw>`; stored salted+hashed in
  `channels.pw_hash`). Anyone who DMs `join #fam <pw>` becomes a member
  (`via = password`). Not strong security, but better than wide open. No
  password set → this way is closed.
- Owner adds them (`member add #fam bob`), or
- **Verify**: DM `verify #fam` → the bot DMs a one-time code → post
  `!verify 4821` in `#fam` within 10 min → the bot sees it on the channel
  (proof of the secret) and records the member (`channel_members`,
  `via = verified`).
- `join` policy: `auto` = open for public/hashtag channels (their key is
  derived from the name anyway), password if one is set, otherwise owner
  or verify; or force `open` / `password` / `owner`.

**Bans** (table `bans`, schema v2): the owner can bar someone from one
channel, one room, or everything on the bot (`ban bob #fam spam`,
`ban bob lobby 7d`, `ban bob all`, `unban bob #fam`, `bans`). A ban
removes the membership and refuses `join`, playback and relays; it has
a reason, who banned, an optional expiry, and is kept after it's lifted
(`lifted_at`), so there's a history. A ban **can't** stop someone who
has a channel's key from reading it on air; only a new key does that
(`add_channel.py create` + share with everyone else). `role = blocked`
on the user is stronger: the bot ignores them completely.

## 13. Playback: `last` and `days`

**Built 2026-12-09** ([playback.py](../playback.py)) as below, with two
changes the owner chose: times read `12/9 2:25p`, and short lines are
**packed** several to a DM (newline-separated, ≤150 bytes) to save
airtime, so the per-message cost below is an upper bound. Playback DMs get
a fresh timestamp; other late DMs get their queue time and a
`12/9 2:25p ` prefix ([delivery] late_after_s).

By DM to the bot:

| Command | Sends |
|---|---|
| `last #test 10` | the last 10 messages from `#test` |
| `days #test 2` | messages from the last 2 days (48 h) |
| `last lobby 20` / `days lobby 1` | same for a room |
| `last #test` | `[playback] default_n` (10) |
| `last #test 300` / `last #test all` | explicitly further back, up to `keep` (500) |
| `days #test 7 all` | all of the last 7 days, up to 500 instead of 100 |
| `stop` | cancels the rest of my playback |

- **How many**: `[playback] max_messages` = **100** is the normal
  ceiling. Going further back has to be **asked for explicitly** in the
  command, up to the channel's/room's `keep` (**500**):
  - `last #test 300` — an explicit number above 100 is honoured, up to
    500 (`last #test 900` → 500, with a note).
  - `last #test all` — everything held, up to 500.
  - `days #test 7` — capped at the newest 100, with a header saying how
    many older ones were left out and how to get them:
    `days #test 7 all` → up to 500.
  - `days` ≤ `max_days` (14); `per_user_per_hour` (4) requests.
- **Always a full replay**: playback sends every message in the range
  **whether or not the person has seen it before** — it ignores room
  cursors, earlier playbacks and what was delivered live, and it doesn't
  move any cursor. The requester's own posts are included. (Each
  playback message is a new DM from the bot with a fresh timestamp, so
  neither the bot's duplicate filter nor the app treats it as a repeat.)
- Messages come **oldest first**, each one an ordinary DM through the
  **round-robin delivery engine** (§6), ACKed and retried, interleaved
  with everyone else's traffic. Header first, footer last:
  `#test: last 10 of 37, oldest first` … `end of #test (10)`.
- Each line: `12/08 14:02 Alice: hello` (the channel name is in the
  header, so it isn't repeated). If the original was near the 150-byte
  limit, the line is cut with `…`.
- Rights: channel `playback` setting (§12); rooms: members only.
  Unlogged channels replay from the RAM ring (nothing after a restart:
  "#x is not logged; nothing held since 10:02").
- Cost, so people know: 100 messages ≈ 100 × 0.65 s ≈ **65 s of airtime**
  per hop and several minutes to arrive; 500 ≈ **5½ min of airtime** and
  roughly 15–25 min to arrive. A request over 100 gets a confirmation
  line first (`500 messages ≈ 20 min, send "stop" to cancel`). The airtime
  budget (§6) still applies; playback is low priority.
- Recorded in `playback_requests` (rate limits, `stop`) and in the log.

## 14. Users and their info

Every person the bot deals with is a row in **`users`**, identified by key
(MeshCore public key, LXMF hash, or remote bot + id) — names are labels.
The bot fills it from DMs, adverts and peer rosters. Role:
`owner`, `admin`, `user`, `guest`, `blocked`.

**Profile info is optional and only what the user chooses to give**, in
`user_info` (one row per field). The fields allowed are listed in
`[user-fields]` (seeded: `name`, `call`, `loc`, `gear`, `note`; the owner
can add more). Each value ≤ `[users] info_max_len` (60), and has a
visibility:

| Visibility | Who sees it |
|---|---|
| `private` | the user and the owner |
| `local` (default) | anyone on this bot (`whois`) |
| `shared` | also users of peer bots (only if the user has `share on`) |

Commands (DM) — **built 2026-12-09** ([profiles.py](../profiles.py)) except
`role`, `ban`/`unban`/`bans` and `chanpw` (role is `allow`/`deny`/`block`;
the rest comes with channel membership). `forget me` asks for
`forget me yes` and keeps the person's role. `share` is stored but has no
effect until federation.

| Command | Does |
|---|---|
| `me` | my info, role, rooms, verified channels |
| `fields` | the fields I can set, with descriptions |
| `set call KA0XXX` | set a field (also `set loc Lawrence KS`) |
| `clear call` / `clear all` | remove a field / all my info |
| `vis call private` | change a field's visibility |
| `share on` / `share off` | list me to peer bots |
| `whois bob` | Bob's visible info |
| `forget me` | delete my info, memberships and directory entry |
| owner: `user bob`, `role bob admin`, `setinfo bob call …`, `block bob`, `ban`/`unban`/`bans`, `chanpw #ch <pw>` | admin |

`forget me` can't reach into the log DB (kept forever); the reply says so.
Whether to also blank the name in old log rows is an open question.

## 15. Room-server-style commands (feel at home)

People who know MeshCore room servers should find the same things work. A
room server has no member commands (the app does login and sync); its
CLI is for admins. RoboCore keeps that split:

**Members (what the room server does automatically, the bot does too):**
- Join with a password → `join lobby <password>` (DM) — like the app's
  room login. Wrong password → read-only if the room allows it, like
  `allow.read.only`.
- Automatic catch-up when they come back (cursor per member, §7), up to
  `[room:*] catchup_max` (100); older with `last lobby N` (up to `keep`).
- Posting → `>lobby text` (or just `text` when the user has a *current
  room* set with `use lobby`, so it feels like typing in a room).
- ACKed delivery of each post to each member, in order, round-robin.

**Owner/admin CLI** — same names as the room server/repeater CLI where
they mean the same thing:

| Room server CLI | RoboCore |
|---|---|
| `ver` | version, uptime, DB versions |
| `clock`, `clock sync` | show bot/radio time; sync radio clock from the Pi |
| `advert` | flood advert (exists today) |
| `reboot` | reboot the Pi (exists today) |
| `neighbors` | contacts heard recently (from `contacts_seen`) |
| `stats-core`, `stats-radio`, `stats-packets` | uptime/queues; radio stats; message counts |
| `get <param>` / `set <param> <value>` | read/write `config`: `get playback.max_messages`, `set channel:#test.logged no` |
| `get name`, `get owner.info`, `set owner.info …` | mapped to `[bot]` fields |
| `password <pw>` | room admin password (`set room:lobby.password …` stores a salted hash) |
| `guest.password` | room member password |
| `allow.read.only on/off` | room `read_only` guests |
| `setperm <name> <role>` | `role` / room membership role |

Radio-config commands (`set freq`, `tx`, `prv.key`, `erase`, OTA …) are
**not** exposed over the mesh.

## 16. Data: the state database (`~/RoboCore/data/robocore.db`)

**Built (2026-12-09), schema v1**, by `db_init.py` from
[db/state_schema.sql](../db/state_schema.sql). SQLite 3.46, WAL,
`foreign_keys=ON`, schema version in `PRAGMA user_version`, file marked
with `application_id`. Folder 700, file 600, gitignored. Times are unix
seconds; keys are hex.

| Table | Holds |
|---|---|
| `config` | INI-style settings (§11) |
| `radios` | each companion radio: name, port, node key, radio settings |
| `bots` | this bot (`is_self`) and peer bots: tag, LXMF hash, trust, limits |
| `users` | everyone (§14): kind, key/hash, name, alias, role, share, receipts, parked, first/last heard |
| `user_info` | optional profile fields with visibility |
| `contacts_seen` | what each radio heard: key, name, type, last advert, path len, on-radio |
| `channels` | channels per radio: name, kind, slot, secret fingerprint (not the secret); v2: optional join password (salted hash) |
| `channel_members` | members, `via` owner / password / verified / seen (for playback, relays) |
| `bans` (v2) | who is barred from a channel, a room or everything: reason, by whom, expiry, lifted |
| `verify_codes` | one-time membership codes |
| `rooms` | bot-hosted rooms: home bot, password hash, flags, `next_seq` |
| `room_members` | role and per-member cursor `last_delivered_seq` |
| `playback_requests` | `last`/`days` requests: rate limits, `stop` |
| `messages` | queued/retained messages (UUID): dm, room post, playback, receipt… |
| `deliveries` | one per message × recipient: state, attempts, route, ACK code, timings |
| `chan_links` | private channel links to peer bots |
| `seen_ids` | de-duplication ids |

Views: `v_config_ini`, `v_channel_info` (v2: join policy, has password,
members, bans), `v_room_info`, `v_queue`, `v_bans` (active bans).

**Schema v2** (`db/state_v2.sql`, 2026-12-09): channel password columns,
`bans`, `via = password` for members. `db_init.py` upgrades in place.

**Indexes on nearly every column used to find, filter or sort** (66 in
total): every foreign key, every state/role/kind flag, every timestamp,
names (case-insensitive), and composite indexes for the hot paths — e.g.
`deliveries(recipient_id, state, priority, id)` for "Bob's next message",
`deliveries(state, next_try_at)` for "what's due", `room_members(room_id,
last_delivered_seq)` for catch-up. Free-text columns aren't indexed
(full-text search lives in the log DB). Unique indexes enforce the rules:
one delivery per message × recipient, room names unique per home bot, one
`is_self` bot.

Room posts stay in `messages` up to the room's `keep` (for catch-up and
playback, surviving reboots even for unlogged rooms); other delivered or
expired messages are removed after a grace period, the log DB holding the
record.

### Index audit (2026-12-09)

Measured with 1M events / 100k deliveries / 2k users (details and the
query rules in [HANDOFF.md](../HANDOFF.md) §9). Added in state v4:
`deliveries(state, recipient_id, priority)` for the engine's tick,
`users(last_radio_id)`, `bans(lifted_by)`; log v2 made
`events_channel_ts` case-insensitive. Weekly recaps should read `events`
by `channel`, `kind`, `ts` rather than filtering the views.

## 17. Data: the log database (`~/RoboCore/data/robocore-log.db`)

**Built (2026-12-09), schema v1**, from
[db/log_schema.sql](../db/log_schema.sql). A separate file so logging can
never lock or bloat the state DB, and self-contained (names stored as
text) so a copy of it alone is enough for searches and recaps.

- **`events`**: one row per thing that happened — channel/room/DM
  messages in and out, commands and replies, ACKs, retries, no-ACKs,
  adverts, playback, relays, federation, config changes. Columns: ts,
  sender_ts, kind, direction, transport, radio, channel, room, room_seq,
  peer key and name, bot tag, msg_id, path_len, SNR, text, info (JSON).
  Text is NULL for unlogged channels/rooms (metadata rows).
- **Kept forever.** One file (not monthly files as first drafted), so
  "last 10 in #test", "this week in Public" and multi-month searches are
  one indexed query. Trim functions come later, written by the owner.
- **Indexes** on ts and on (kind|direction|channel|room|peer_key|peer_name|
  bot|radio|transport, ts), msg_id and sender_ts (16 in total). Playback
  "last N in #test" is a backwards walk of `events(channel, ts)`.
- **Full-text search**: FTS5 table `events_fts` over the text, kept in step
  by triggers: `WHERE events_fts MATCH 'antenna'`.
- **`recaps`**: summaries produced from the log (scope channel/room/all,
  name, period, event count, who made it — script or AI model, text).
- Views for people and for recap prompts: `v_events` (local times),
  `v_messages` (logged channel/room messages: time, place, author, text),
  `v_daily_counts` (messages and distinct people per place per day).
- **Weekly recap** = `SELECT time, place, author, text FROM v_messages
  WHERE ts >= <a week ago> AND place = 'Public' ORDER BY ts`, handed to a
  summarizer, stored in `recaps`.
- **Size**: ~0.5 KB per message with indexes and FTS → 10 000
  messages/month ≈ 5 MB/month; the SD card has ~108 GB free.
- **Compression** (from the first draft) is deferred: it goes with the
  trim functions — e.g. export closed months to `zstd` archive files and
  trim them from the live DB. Not needed for years at this size.
- **Privacy**: holds plain text of private DMs, rooms and channels. Owner
  only (700/600), never in git; `info` tells everyone what's logged.
- **Backups**: nightly `.backup` of both files (keep 7); copy to the PC
  with `scp` when wanted.

## 18. Second radio (later)

- A second companion radio on another frequency/preset (the Pi already
  has a USB hub). Use `/dev/serial/by-id/...` names, not `ttyACMn`.
- It is a second `MeshCoreTransport` with its own contacts, budget and
  ACK tracking (a second row in `radios`). The bot relays between the two
  meshes by the same rule: re-originate, never bridge.
- Uses: a separate "backhaul"/room frequency for heavy users, splitting
  load, or reaching a second local mesh. People are per radio; the
  directory knows which radio reaches whom.
- Channel topics become `channel:<name>@<radio>` if both radios have a
  channel of the same name.
- Needs: a second companion radio (USB), power budget check on the Pi Zero
  (two radios at 20 dBm TX), and per-radio rate limits.
- A **Meshtastic** radio as the second radio: §29 (design, 2026-12-13).

## 19. Security and abuse

- Senders are authenticated by key (a MeshCore DM only decrypts with the
  sender's key; LXMF is signed). Trust keys, never names — which is why
  in-channel commands are limited to `!info`/`!help`/`!verify`.
- Who may do what (built 2026-12-09): owner = `[bot] allowed_senders`,
  every command; `allow NAME` → user (`[bot] user_commands`), `perms NAME
  cmd,cmd` → own list (`[user:<key prefix>] commands`), guests get
  `[bot] public_commands`, `block` → ignored. Identity by key.
- Per-person limits: messages/hour, recipients per message, room posts per
  minute, playback requests per hour. Unknown people get only `help`,
  `info`, `me`.
- Private channels replay only to owner-added or verified members.
- Room passwords stored salted+hashed; channel secrets only in `secrets/`
  (the DB holds an 8-hex fingerprint).
- Public repo: no DB files, secrets, peer hashes or coordinates in git
  (`data/` is gitignored; only the schema is in git).
- Remote bots are trusted only for what they relay; a remote bot can't run
  commands on another bot (except protocol messages from peers).

## 20. Build phases (each testable on its own)

| Phase | Delivers | Test |
|---|---|---|
| 0a | **Done:** both databases created on the Pi (`db_init.py`, schema v1, config seeded) | `db_init.py --check` |
| 0b | **Done (2026-12-09):** listener settings from `config` (re-read every minute); every event to the log DB (channel `logged`, RAM ring for unlogged); fills `radios`, `channels`, `users`, `contacts_seen`; old `messages.log` imported. `info`, `!info`, `!help` (13:34). Round-robin **delivery engine** (14:11, state DB v3) | restart mid-retry resumes; `!info` on #test |
| 1 | Playback `last`/`days`/`stop`; profile commands (`me`, `set`, …); `get`/`set` config; local DM relay `@name`, mailbox, parking, receipts | RadioManAlpha ↔ a second local node |
| 2 | Local rooms (join/post/catch-up/reports), room-server-style CLI | 2–3 local members |
| 3 | Reticulum people as addresses (LXMF in/out) | Sideband/MeshChat user ↔ RadioManAlpha |
| 4 | Federation: peers, roster, cross-bot DMs, federated rooms | **built 2026-12-09** (M1–M4, [federation-build.md](federation-build.md)); peering and heartbeats verified on air; relay and room tests pending |
| 5 | Private channel links | two bots on different meshes |
| 6 | Second radio | second companion radio on the hub |
| 7 | Web screens, bigger profiles, STATREP — **W1 + W2 built 2026-12-10** (v10, `st`/`statrep` over the mesh, views, tags, STATREP call, `show_statreps.py`); web pages designed (§22.9), not built | W1–W7 in §22.11 |

A **fake transport** (in-memory radio and LXMF) is built in phase 0b so
every phase can be tested without airtime, the way the retry ladder was
tested.

## 21. Open questions for the owner

Answered 2026-12-09: logging is kept forever with a per-channel/room
`logged` setting and a `keep` count (500), unlogged channels in RAM like
the room server, playback shows at most 100, round-robin delivery,
settings in an INI-style config table, users table with opt-in info,
room-server-style commands. New channels are logged by default.

Still open:
1. Who may use relays/rooms: only people the owner adds, anyone who
   joins, or anyone on the mesh with limits? (`[users] open_signup`)
2. Receipts: on by default (more airtime) or off?
3. Message TTL default (7 days?) and per-room overrides?
4. For unlogged channels, keep metadata rows (`meta`, current) or nothing?
   (New channels are logged by default — decided 2026-12-09.)
5. `forget me`: also blank the person's name/key in old log rows?
6. Bot tag for RoboCore-One (e.g. `KC`)? Who runs the second bot, and
   where?
7. Message syntax OK (`@name`, `>room`, `use lobby`), or prefer words
   (`dm`, `post`)?
8. Long Reticulum messages toward MeshCore: cut with `…`, or split into
   numbered parts (more airtime)?
9. Keep the TSV `messages.log` alongside the log DB?

## 22. Web screens, profiles and STATREP (design, not built)

Owner's brief (2026-12-10): a light web server on RoboCore-One with admin
screens and user screens (profile), a bigger profile, and a **STATREP**
(status report from home) that people fill in on the web **or over the
mesh, one question at a time**, with every old report kept as history.
Home network only. Username + password, plus a one-time code sent by
mesh DM (two-factor, mesh style). Stay on the Pi Zero 2 W; a Pi 5 is the
fallback if it gets too heavy.

**Status, later 2026-12-10: W3 built and verified live on RoboCore-One** (13:11–13:15: invite, setup, sign-in with a mesh code) (the web skeleton: state DB v12
`web_accounts` / `web_codes` / `web_sessions` / `web_trusted`, `webauth.py`,
`web/app.py` under Gunicorn as `robocore-web`; mesh commands `webinvite`,
`web`, `web reset`, `webcode`). Differences from 22.7/22.8 as built:
trusted browsers have their own table (`web_trusted`) instead of a column
on `web_sessions`; codes are kept as an HMAC with a server secret
(`secrets/web_secret`) rather than a plain SHA-256, since six digits are
too few to hide behind a plain hash; the copy of a code DM waiting in the
delivery queue is blanked once the code is used, or after a day.

**Status: W1 and W2 built 2026-12-10 10:52 (`fdee1b5`, `f9c47e1`): state
DB v10, profile field definitions, STATREP over the mesh (`st`, `ok`,
`statrep`, views, tags, the owner's STATREP call), `show_statreps.py`.
The web (W3 on) is designed (22.9), not built.** It was held until the owner had gone over
the field lists in 22.4 and 22.5 (getting them right first saves
rework and re-testing). Mark fields to drop, add your own, and answer
22.10.

### 22.1 Why it fits on the Zero 2 W

Measured 2026-12-10: 415 MB usable, ~170 MB available; rnsd 49 MB,
listener 36 MB, lxmf_bot 27 MB. A Flask app in its own process needs
~30–40 MB, which leaves ~130 MB. Light traffic (a few people on forms) is
far below what it can serve. SQLite in WAL mode handles the web app and
the listener writing at once if every write is short and both wait a
little when it's busy (`busy_timeout`, already used).

Moving to a Pi 5 later means copying `~/RoboCore` (databases included) and
the radio; nothing in this design depends on the Zero. On a Pi 5 the
databases could also live in RAM-backed caches; not needed on the Zero.

### 22.2 Pieces

| Piece | Choice | Why |
|---|---|---|
| Web framework | **Flask** + its Jinja2 templates | small, well known, Python like the rest; plain HTML forms, no JavaScript framework |
| Server | **Gunicorn**, 1 worker, 4 threads (`gthread`) | pure Python, runs fine on the Pi, and can serve **HTTPS itself** (`--certfile`), so no nginx. (Waitress is the alternative if HTTPS isn't wanted; it can't do TLS) |
| Service | `robocore-web` (systemd), its own process | a web bug or restart never touches the radio listener; restarting it sends nothing on air |
| Code | `web/` package: `web/app.py`, `web/auth.py`, `web/templates/`, `web/static/` (one small CSS file, no CDN) | works offline on the LAN |
| Data | the same `robocore.db` through `robodb` | settings changes logged as now; profile code shared with `profiles.py` |
| Address | `http://RoboCore-One.local:8080` (HTTPS later, 22.3) | home network only (22.3) |

### 22.3 Home network only

- Gunicorn binds to the LAN; the router forwards nothing to it. If remote
  access is ever wanted: Tailscale (or similar), never a port forward.
  **Update (2026-12-10):** the owner's plan is a Cloudflare Tunnel; see 22.12.
- **Plain HTTP for now** (owner, 2026-12-10): `http://RoboCore-One.local:8080`.
  Passwords then cross the home Wi-Fi unencrypted (the Wi-Fi's own WPA2
  encryption still covers the air), which is acceptable on a home network.
  **HTTPS later is small:** making the certificate is one `openssl`
  command on the Pi (self-signed, 10 years, name `RoboCore-One.local`,
  key in `~/RoboCore/secrets/`), plus two Gunicorn options and the
  cookie's `Secure` flag (`[web] https yes`). The only nuisance is that
  each browser warns once per device. The design keeps everything else
  the same either way.
- A second check in the app: requests from outside private address ranges
  (`192.168/16`, `10/8`, `172.16/12`, `fe80::/10`, localhost) are refused,
  so a mistaken router setting still doesn't expose it.

### 22.4 People profile fields (owner: review and add to)

Profiles stay **one row per field** in `user_info` (as today), so adding a
field later is data, not a schema change. What's new is a table that
describes each field, so the web form, the mesh `set` command and the
STATREP can all use it:

`profile_fields`: `field` (key), `label`, `help`, `type` (text / choice /
multi / number / phone / email / grid / yesno / date), `choices`
(for choice/multi), `max_len`, `default_vis` (private / local / shared),
`required` (yes/no), `grp` (screen section), `sort`, `mesh` (settable with
`set` over the mesh: yes/no), `active`. Replaces the `[user-fields]`
config topic (its five fields move over unchanged).

**Proposed fields.** *Vis* = default visibility (the person can change
it): **P** private (them + bot owners/admins), **L** local (anyone on this
bot, `whois`), **S** shared (peer bots too, if they `share on`).

| # | Field | Label | Type | Vis | Mesh `set` | Notes |
|---|---|---|---|---|---|---|
| **Identity** |
| 1 | `name` | Name or handle | text 40 | L | yes | exists today |
| 2 | `call` | Callsign | text 10 | L | yes | exists; upper-cased, checked loosely |
| 3 | `first` | First name | text 30 | L | yes | |
| 4 | `last` | Last name | text 30 | P | yes | |
| 5 | `tactical` | Tactical call (e.g. "Shelter 2") | text 20 | L | yes | |
| 6 | `license` | License class | choice: none, Tech, General, Advanced, Extra, GMRS, other (Advanced added 2026-12-11: no longer issued, still held) | L | yes | |
| **Contact** |
| 7 | `phone` | Phone | phone | P | no | |
| 8 | `email` | Email | email | P | no | |
| 9 | `alt_contact` | Other way to reach me | text 60 | P | yes | e.g. "Winlink KA0XXX" |
| **Location** |
| 10 | `loc` | Town or area | text 60 | L | yes | exists; not an exact location |
| 11 | `county` | County | text 30 | L | yes | |
| 12 | `grid` | Grid square | grid (4–6 chars) | P | yes | e.g. EM28; private by default since v11 (location is sensitive) |
| 13 | `address` | Street address | text 80 | P | no | for welfare checks; optional |
| 14 | `w3w` | what3words address (e.g. `///filled.count.soap`) | text 60 | P | yes | optional; exact spot, so private by default |
| 15 | `latlon` | Latitude, longitude (e.g. `39.0, -95.2`) | text 40 | P | yes | optional; kept as text as given; exact spot, so private by default |
| **Radio and power** |
| 16 | `gear` | Radio / node / antenna | text 60 | L | yes | exists |
| 17 | `bands` | Bands and modes I can use | multi: HF, 6m, 2m, 70cm, GMRS, FRS, MeshCore, Meshtastic, Reticulum, Winlink, APRS | L | yes | |
| 18 | `backup_power` | Backup power | multi: none, battery, solar, generator, vehicle | L | yes | |
| 19 | `power_hours` | Hours I can run without grid power | number | L | yes | |
| **Skills and groups** |
| 20 | `groups` | Groups | multi: ARES, RACES, CERT, Skywarn, club, other | L | yes | |
| 21 | `skills` | Skills | multi: first aid, CPR, EMT/medic, nurse/doctor, net control, digital modes, mechanic, electrician, chainsaw, languages, other | L | yes | |
| 22 | `languages` | Languages | text 40 | L | yes | |
| **Household (for STATREP context)** |
| 23 | `household` | People in household | number | P | yes | |
| 24 | `pets` | Pets | text 40 | P | yes | |
| 25 | `medical_needs` | Medical or mobility needs (power-dependent equipment etc.) | text 80 | P | no | sensitive: web only |
| 26 | `emerg_contact` | Emergency contact (name, phone) | text 80 | P | no | sensitive: web only |
| **Other** |
| 27 | `note` | Anything else | text 60 | L | yes | exists |

Fields marked *Mesh `set` = no* are set on the web only, so personal
details don't travel over the air. Every profile field is optional.
**Approved by the owner 2026-12-10** ("looks good for now"), with
what3words and lat/long added (14, 15).

### 22.5a One STATREP: two required fields, the rest optional (owner, 2026-12-10)

There is **one kind of report**, kept in one table. Only two fields are
required; everything else in 22.5 is optional and can be left out:

| | Fields | Required |
|---|---|---|
| **Required** | `overall` (G/Y/R) and `status_text` (a few words, ≤ 60 bytes, e.g. "power out, on generator, all fine") | yes |
| **Optional details** | `people`, `power`, `water`, `food`, `shelter`, `phone`, `internet`, `roads`, `fuel`, `medical`, `needs`, `can_help`, `note` | no; any, all or none |

So every report has a colour and a short line, and the summary always has
something to show. A quick report is just the required part; a fuller one
is the same report with more of the optional fields filled in. (This
replaces the earlier "short status vs detailed STATREP" split.)

Ways to send one:

- **`st g power out, on generator`**: the two required fields in one DM,
  saved at once. `st` alone shows your current one. (`status` is already
  the bot's own status command, so the name is `st`.) `ok` as a shortcut
  for `st g` is still a proposal.
- **`statrep`**: the step-by-step conversation (22.6). The two required
  questions come first; after them the bot says you can **`stop`** to
  save, or carry on through the optional ones (each can be skipped).
- **The web form** (22.9): one page, the two required fields at the top,
  the optional ones below.

A person's **current status** is their newest report. The views show
each optional category from the newest report that answered it, with its
age, so a later quick `st` doesn't hide yesterday's "power R".

**Summary and status views** (the owner's "who is red, yellow, green"):

- **On the Pi** (a shell tool like `show_history.py`, read-only):
  `./show_statreps.py` prints everyone's current status grouped **RED,
  YELLOW, GREEN, no report**, each line: name, call, colour, age of the
  report, short text, and the optional categories currently Y/R (from
  each category's newest answer):

  ```
  RED (1)
    Bob KA0BBB    R  25m  "tree on house, need help"    shelter R, power R
  YELLOW (2)
    Ann KA0AAA    Y  2h   "power out, on generator"     power Y, fuel Y (detail 5h)
    Carol         Y  40m  "no water"                    -
  GREEN (5)
    Dan KA0DDD    G  1h   "all fine"
    ...
  NO REPORT (3)  Eve, Frank, Gina (allowed users who haven't reported)
  ```

  Options: `./show_statreps.py NAME` (that person's current status, every
  category's newest answer and their history), `--since 6h` (only reports
  in the last 6 hours count as current), `--area Lawrence` (by profile
  `loc`/`county`), `--csv` (everything, for a spreadsheet).
- **Over the mesh** (anyone, short form only; 22.5b): `statreps` → the counts and the reds and yellows, packed
  into as few DMs as possible, e.g. `R1 Y2 G5 none3 | R Bob: tree on
  house, need help | Y Ann: power out, on generator | Y Carol: no water`;
  `statreps all` adds the greens; `statrep NAME` → that person's status,
  plus the optional details for owners and the `statrep` tag.
- **On the web:** the status board (22.9) shows the same thing, with
  colours.

### 22.5b Who may send and see STATREPs; reminders (owner, 2026-12-10)

- **Anyone may send** a STATREP, guests
  included (useful in an emergency). Guests' reports are marked as
  guests in the views.
- **Anyone may see the short form**: each person's colour, the report's
  age and their short line (the two required fields). Over the mesh: `statreps` for
  everyone. On the web: the board without details.
- **The details** (the optional answers, history, the private
  profile fields beside them) are for bot owners and people with a new
  **tag**, `statrep` ("can see full STATREPs", e.g. net control).
  - Tags are a new, general way to put people in groups: a `user_tags`
    table (`user_id`, `tag`, `set_by`, `set_at`); owner commands
    `tag NAME statrep`, `untag NAME statrep`, `tags` (who has which) and
    the same on the web Person screen. Later tags can mean other things
    (a CERT team, a neighbourhood), and `statreps` could filter by tag.
  - Tags travel to peer bots like roles do (later, with STATREP
    federation).
- **Location is sensitive in an emergency** (owner, 2026-12-10). Each
  report keeps where it was sent from (the person's profile `loc`, `grid`
  and `latlon` at the time; never the street address). Who sees it:

  | | Town/county, grid | Exact lat/long | Street address, what3words |
  |---|---|---|---|
  | the person themself | yes | web | web (their profile) |
  | owners, `statrep` tag | yes (`statrep NAME`, "Where:") | **web only**, signed in | owners only, web, Person page |
  | everyone else | no | no | no |

  Over the mesh the exact spot is never sent, even to owners. The grid
  square is private by default (state DB v11), like address, what3words
  and lat/long; town and county stay local. Profile location fields are
  never shared to peer bots without the person's `share on` and `shared`
  visibility (and STATREP federation, later, will follow the same table).
- **Old reports drop out of the summary after 7 days** (`[statrep]
  current_days 7`): after that, the person shows under NO REPORT (their
  history keeps everything).
- **Reminders only during a STATREP call** (owner, 2026-12-10): an owner
  opens a call with `statrep call` (`statrep call new` restarts it,
  `statrep call off` ends it). It lasts `[statrep] remind_h` (24) hours,
  then lapses for everyone, reported or not. While it's open:
  - **Mesh:** when someone (owners too) with no report since the call DMs the bot anything,
    the bot answers as usual and then adds **one** reminder DM: `No STATREP
    from you today: st g|y|r <a few words>, or statrep for the full one.`
    At most once per person per call (`last_reminded_at`), so it costs one
    DM per active person per call, never to people who aren't talking to the
    bot. Not sent while a STATREP conversation is going on.
  - **Web:** a banner on the home page with a "send a STATREP" button.
  - Nothing is ever broadcast: reminders only answer people who already
    reached the bot.
- **Who has and hasn't reported** (owner's request): the owner web screen
  **"Reports in"** lists the people *expected* to report, split into
  *reported in the last 24 h*, *1–7 days ago*, *not in 7 days* and *never*,
  with name, call, area, last heard (and by which bot), and a button to
  enter a report for them (taken by voice on a net). *Expected* = allowed
  users (role user and up) plus anyone who has ever sent a report; an
  owner can untick someone ("not expected"). The same on the Pi:
  `./show_statreps.py --missing`, and over the mesh for owners:
  `statreps missing`.

### 22.5 STATREP fields (owner: review and add to)

A STATREP is one report from one person at one time. The categories use
the usual **Green / Yellow / Red** scale (G = normal, Y = degraded, R =
out / urgent; `-` = skip / don't know), so each mesh answer is one letter
and the reports are easy to scan and count.

The answers are columns of `statreps` (22.7); the wording and order of
the questions are rows in `statrep_fields`, so rewording or reordering is
data. Adding a question later is one new column (`ALTER TABLE statreps
ADD COLUMN`, a one-line migration) plus its `statrep_fields` row.
`statrep_fields` columns: `field`, `label`, `ask` (the
mesh question, ≤ 110 bytes so the step counter and choices fit in one
DM), `type` (gyr / choice / number / text / yesno), `choices` with their
meanings, `required`, `sort`, `mesh` (asked over the mesh), `web`,
`active`.

**The questions**, in the order the mesh walks through them. **Req** =
required (only the first two, 22.5a); everything else is optional.

| # | Field | Req | Mesh question (short) | Answers | G / Y / R meaning |
|---|---|---|---|---|---|
| 1 | `overall` | **yes** | Overall, how are you? | G Y R | G all OK · Y managing, some problems · R need help |
| 2 | `status_text` | **yes** | In a few words? (≤ 60 bytes) | text 60 | the short line shown in summaries |
| 3 | `people` | no | Everyone in the household OK? | G Y R | G all OK · Y minor injuries/illness · R someone hurt or missing |
| 4 | `power` | no | Grid power? | G Y R | G on · Y out, on backup · R out, no backup |
| 5 | `water` | no | Water? | G Y R | G normal · Y boil order / stored water · R none |
| 6 | `food` | no | Food and supplies? | G Y R | G 7+ days · Y 2–7 days · R under 2 days |
| 7 | `shelter` | no | Your home? | G Y R | G no damage · Y damaged, livable · R not livable |
| 8 | `phone` | no | Phone / cell service? | G Y R | G working · Y patchy · R down |
| 9 | `internet` | no | Internet? | G Y R | G working · Y patchy · R down |
| 10 | `roads` | no | Roads near you? | G Y R | G passable · Y slow / some blocked · R impassable |
| 11 | `fuel` | no | Fuel (vehicle, generator)? | G Y R | G enough · Y low · R none |
| 12 | `medical` | no | Medical needs met? | G Y R | G yes · Y concern soon (meds, power for equipment) · R urgent |
| 13 | `needs` | no | Anything you need? (short text, or `none`) | text 100 | |
| 14 | `can_help` | no | Can you help others? | choice: no, local (neighbors), area (can travel), radio relay | |
| 15 | `note` | no | Anything else? (short text, or `none`) | text 100 | |

Also stored with each report (not asked): who, when, how (mesh / LXMF /
web / entered by an owner for someone), the location (their profile
`loc`/`grid`/`latlon` at that time, or a one-off override on the web).
There is no "partial" state: once the two required fields are in, the
report is complete, however many optional ones were answered.

Each mesh question is two DMs of airtime (question + answer); the
`stop` after the required two keeps a quick report to ~4 DMs.
**Field list approved by the owner 2026-12-10** ("looks good for now").

### 22.6 STATREP over the mesh: a step-by-step conversation

```
you:  statrep
bot:  STATREP 1/2 (required). Overall, how are you? G=all OK Y=problems
      R=need help
you:  y
bot:  2/2 (required). In a few words?
you:  power out, on generator
bot:  Saved STATREP #57: Y "power out, on generator". More detail? Next:
      3/15 Household OK? G=all OK Y=minor R=hurt/missing. stop to finish
you:  g
bot:  4/15. Grid power? G=on Y=out, on backup R=out, no backup
you:  y
...
you:  stop
bot:  Done: STATREP #57 with 4 of 15 answered. statrep me to see it.
```

- **The two required questions come first.** As soon as both are
  answered the report is **saved** (it already counts in the summary);
  the bot then offers the optional questions, and **`stop`** (or `done`)
  at any point finishes. Nothing answered is lost.
- `stop` during the two required questions cancels without saving
  (nothing to save yet).
- **One question per DM**; the answer is one letter (or short text for
  the text questions). `-` skips one, `back` goes back one.
- **Shortcuts:** `st y power out, on generator` (the required two in one
  DM, no questions), `statrep same` (repeat your last report with a new
  time, after a one-line confirm), `statrep 1y 3g 4y` (answer by number
  in one go, for people who know the list; text fields still need
  `statrep 2 a few words` or the conversation).
- **Timeouts:** an unanswered optional question waits 30 minutes, then
  the conversation ends (the report is already saved). An unanswered
  required question ends it without saving. The conversation lives in a
  `statrep_sessions` table, so a listener restart doesn't lose it.
- While a STATREP is in progress, other commands still work; anything
  that isn't an answer is treated as a normal command (and the next
  answer continues the STATREP).
- Works over LXMF too; over LXMF the bot may send all questions in one
  message and accept answers as `1y 3g 4y ...`.
- Delivery: the questions are replies, so the 24 h radio rule and parking
  apply as usual.
- **Views over the mesh** (22.5a, 22.5b): `statreps`, `statrep NAME`,
  `statrep NAME 3` (their last three), `statreps missing` (owners).

### 22.7 Tables (new, state DB)

| Table | What | Key columns |
|---|---|---|
| `profile_fields` | field definitions (22.4) | `field` PK, `label`, `help`, `type`, `choices`, `max_len`, `default_vis`, `required`, `grp`, `sort`, `mesh`, `active` |
| `user_info` | profile values (exists) | unchanged |
| `statrep_fields` | question wording and order (22.5): what the mesh asks and the web shows | `field` PK, `label`, `ask`, `type`, `choices`, `required`, `sort`, `mesh`, `web`, `active` |
| `statreps` | **one table for every report** (owner, 2026-12-10): one row per report, one column per field. `overall` and `status_text` are `NOT NULL` (required); every optional field is a nullable column (NULL = not answered). **A row is never changed after the conversation or form that made it ends; a correction is a new report** | `id`, `user_id`, `created_at`, `via` (mesh/lxmf/web/owner), `entered_by`, `loc`, `grid`, `latlon`, **`overall`**, **`status_text`**, `people`, `power`, `water`, `food`, `shelter`, `phone`, `internet`, `roads`, `fuel`, `medical`, `needs`, `can_help`, `note`; indexes on (`user_id`, `created_at`) and (`created_at`) |
| `statrep_sessions` | mesh conversations in progress | `user_id` PK, `statrep_id` (the draft), `step`, `started_at`, `last_at` |
| `user_tags` | groups of people (22.5b; first tag `statrep`) | `user_id`, `tag`, `set_by`, `set_at`; PK (`user_id`, `tag`) |
| `statrep_expect` | owner's "not expected to report" ticks, and reminder times | `user_id` PK, `expected` (yes/no), `last_reminded_at` |
| `web_accounts` | web logins | `user_id` PK (the person's radio/LXMF identity in `users`), `username` UNIQUE, `pw_hash`, `pw_set_at`, `created_at`, `last_login`, `fails`, `locked_until`, `state` (active/disabled) |
| `web_codes` | one-time codes | `id`, `user_id`, `purpose` (setup / login / reset), `code_hash`, `created_at`, `expires_at`, `used_at`, `tries` |
| `web_sessions` | signed-in browsers | `token_hash` PK, `user_id`, `created_at`, `last_seen`, `expires_at`, `csrf`, `remember_until`, `ip`, `agent` |

History is simply all `statreps` rows; "current status" is each person's
newest complete one. Old reports are kept forever, like the log DB
(`[statrep] keep_days`, default 0 = forever). Web logins, code use and
admin changes are events in the log DB.

### 22.8 Sign-in: username, password and a code by mesh DM

**Account setup: owners make the accounts** (owner, 2026-12-10). Nobody
can sign themselves up. A bot owner invites someone the bot already knows
(they've DMed it from a radio or Sideband): `webinvite NAME` over the
mesh, or "Invite" on the web Person screen. Owners invite themselves the
same way. (`[web] signup owners`; `users` or `known` could open it up
later without other changes.)

1. The bot DMs that person a setup code (6 digits, valid 24 hours):
   `Web account: code 482913 (24 h). Open http://RoboCore-One.local:8080/setup`.
   (Or they DM the bot `web` once invited, for a fresh code.)
2. On the setup page, enter your mesh name and the code, then choose a
   username and password (at least 10 characters; no other rules).
   Without an invite, `web` answers "Ask an owner for a web account".
3. The account is tied to the radio (or Sideband address) that asked
   for the code: that's who you are on the web.

**Signing in:**

1. Username and password.
2. The bot DMs a **login code** (6 digits, 10 minutes) to that radio or
   Sideband; type it in. Five wrong codes and the code is void.
3. **"Trust this browser for 30 days"** (owner: yes, for now): skips the
   code (not the password) on that browser for 30 days. A setting can make
   owners always need the code later (`[web] admin_always_code`, default
   no).

If the code can't arrive (radio not heard for 24 h, so the bot won't
spend airtime, or no radio at hand), the page says so. A bot owner can
then give a one-off code from the owner screen or with
`webcode NAME` over the mesh.

**Forgot password:** DM `web reset`; the bot sends a reset code; the reset
page takes the username, the code and a new password. All of that
person's web sessions end.

**How the password is kept secure:**

- Only a **hash** is stored, never the password: `scrypt` (Python's
  built-in `hashlib.scrypt`, no extra package), a random 16-byte salt per
  password, settings tuned to ~0.25 s and ≤ 32 MB on the Zero
  (N=2^14, r=8, p=1), stored with its settings so they can be raised later
  without breaking old hashes.
- Codes and session tokens are stored hashed too (SHA-256); a stolen
  database or backup gives no way in.
- Nobody, owners included, can see a password; owners can only disable an
  account or force a reset.
- Lockout: 5 wrong passwords → 15 minutes locked; every failure is
  logged.
- Sessions: a random token in a cookie (`HttpOnly`, `Secure`,
  `SameSite=Strict`), 12 h idle timeout; every form carries a CSRF token.
- Passwords and codes are never written to logs; the repo is public, so
  no keys or secrets in git (the TLS key and a server secret live in
  `~/RoboCore/secrets/`).
- The backups already copy `robocore.db` (so the hashes) to RoboCore-Two;
  the future Mega copy is encrypted (cloud-backup-plan.md).

### 22.9 Pages (owner's layout, 2026-12-10; design, not built)

**Look and feel** (owner: "keep the web simple, but make the pages look
really nice, not plain text on white"):

- One hand-made stylesheet (no CDN, works offline on the LAN), a calm
  dark-blue header with the bot's name and a small radio-tower logo
  (inline SVG), cards with soft shadows and rounded corners, readable on a
  phone first. Light and dark themes follow the device setting.
- **Colour balls** for G/Y/R everywhere: 🟢 🟡 🔴 (CSS circles with the
  emoji as a fallback; ⚪ = no answer, ⚫ = no report). Each category has
  an emoji: 👪 household · ⚡ power · 💧 water · 🍞 food · 🏠 home ·
  📱 phone · 🌐 internet · 🛣️ roads · ⛽ fuel · 🩺 medical.
- Transports get badges: 📻 MeshCore, 🌐 Sideband/LXMF, 🔗 via another bot.
- Small charts drawn as inline SVG on the Pi (bars and sparklines, no
  JavaScript libraries). A few lines of plain JavaScript at most (e.g.
  refresh the board every minute).
- Pages are plain server-made HTML forms; everything works without
  JavaScript.

**For everyone (no sign-in):**

| Page | What's on it |
|---|---|
| 🏠 **Home** | the bot's name and what it is, 🟢🟡🔴 counts of current STATREPs, whether a STATREP call is open (and since when), big buttons: *Send a STATREP*, *Sign in* |
| 📝 **Send a STATREP** (anyone, guests too) | the form: the two required fields on top (three big 🟢🟡🔴 buttons + "a few words"), the optional ones folded below, with their emojis. Without signing in you give your name or callsign (and optionally your mesh name); the report is marked *🌐 web, not verified* until an owner links it to a person. Signed in, it's simply yours |
| 🟢 **Status board (short form)** | the **matrix**: one row per person, a ball for overall and their few words, newest first; red at the top. Everyone may see this (22.5b) |

**For signed-in people:**

| Page | What's on it |
|---|---|
| 👤 **Me** | my current status (balls), my STATREP history (with where each was sent from), my profile by section (22.4) with each field's visibility, my rooms and channels, change password, signed-in browsers |

**For owners and the `statrep` tag:**

| Page | What's on it |
|---|---|
| 🧮 **STATREP matrix (full)** | (exact locations per the table in 22.5b) people × categories: a 🟢🟡🔴⚪ ball per cell, the overall ball and few words first, the age of each answer on hover (and small text on phones). Filters: area (loc/county), tag, red/yellow only, "since the call". Click a person for their page. CSV export and a **printable** version (for handing to an EOC) |
| 📋 **STATREP review** | every report as a card, newest first, all fields; filter by person, colour, category, time; "not verified" web reports with a button to link them to a person |
| 📣 **Reports in** (the current call) | during a STATREP call: a progress bar (*14 of 22 reported*), then **who has NOT reported** first, with name, call, area, last heard and by which bot/transport, and a button *Enter for them* (a report taken by voice on a net, marked `via owner`); then who has. Buttons: open a call, extend, end. With no call open: the same against the last 24 h |
| ✍️ **Enter a STATREP for someone** | the same form, for a chosen person, marked `via owner` and `entered_by` |

**For owners:**

| Page | What's on it |
|---|---|
| 📡 **Seen** | everyone the bot knows of, in one list with badges: 📻 heard on MeshCore (adverts: from `contacts_seen`, with type chat/repeater/room/sensor, hops, last advert), 🌐 came over LXMF (`lxmf` people, last announce/message), 🔗 heard by another bot (`fed_heard`), and who has DMed the bot. Columns: name, call, role, tags, first seen, last heard, how. Filters: transport, role, "heard in the last 24 h / 7 days", "never DMed". Repeaters and room servers in their own section |
| 👥 **People** | the directory: search; role, tags, perms as buttons (allow, deny, block, tag); web account (invite, disable, force reset) |
| 👤 **Person** | everything about one person: profile (private fields too), role, tags, rooms, channels, STATREP history, where they were last heard (which radio/bot, SNR, hops), their traffic (below), web account |
| 📊 **Traffic and usage** | messages per day (in/out, by transport) as small bar charts; **LXMF ↔ MeshCore**: relays from Sideband to radio people and back, per day and per person; commands used (top 10); channel traffic per channel; room posts per room and delivery (delivered / held / parked); ACK rate and retries; busiest hours |
| 💬 **Channels and rooms** | each channel: members, logged or not, traffic; each room: members, posts, federated or local, last posts, summary setting |
| 🛰️ **System** | the `check_live.sh` items as coloured tiles (services, radio, peers up/down, queue, errors, backups, disk, power), the delivery queue and parked people, federation peers |
| ⚙️ **Settings** | the `config` table by topic with each note; changes logged as with `set_config.py` |
| 🧾 **Audit** | who changed what: settings, roles, tags, perms, web logins and failures, STATREP calls |
| 🗂️ **Fields** | the profile fields and STATREP questions (add, reword, reorder, retire) |

**Other pages suggested** (later, if wanted): ❓ *Help* (the mesh
commands, with examples, for people learning the bot; anyone);
🗺️ *Area board* (STATREPs grouped by town/county; a real map needs map
tiles from the internet, so it's later and optional); 📤 *Exports* (CSV of
STATREPs, people, traffic, for a spreadsheet).

### 22.9a What the pages need from the data (and what to add)

**W6a built 2026-12-10 (log DB v3):** `stats_daily` counters (day, kind,
direction, transport, name: channel/room/command/delivery result; counts
only, no text, backfilled from every older event), `info.cmd` on command
events (new and old: the command word, `post`, `relay`, `(text)` for
anything else, `(empty)`; `listener.cmd_name()`), `delivery` events when
a delivery is acked/parked/failed/expired (kind, attempts, route, wait,
round trip, room), unlogged channels counted with `[logging] unlogged
skip`, LXMF commands counted. Gaps left: LXMF announces heard one by one,
web events (W3).

Most of it is already recorded; a few things need more capture before
the pages can show them well.

| Page / number | Source today | Enough? |
|---|---|---|
| Seen: MeshCore nodes heard | `contacts_seen` (adverts: name, type, last advert, hops, position) | yes |
| Seen: people who DMed | `users` (`first_seen`, `last_heard`, kind meshcore/lxmf) | yes |
| Seen: LXMF people | `users` kind lxmf, `lxmf_queue` in rows, log events `lxmf in` | yes; *announces heard* aren't logged one by one, only the latest (`last_heard`) |
| Seen: heard by another bot | `fed_heard` | yes |
| Messages per day, by transport | log `events` (kind, direction, transport, ts; kept forever) | yes |
| Commands used | log `events` kind `cmd` / `lxmf in`: the command is the first word of `text` | yes, but **add** `info.cmd` so it doesn't depend on parsing text (passwords are already redacted) |
| LXMF ↔ MeshCore relays | log `events` kind `relay` | **added 2026-12-10:** `info.from_t` / `to_t` (meshcore/lxmf) and `parts`. Older relay events don't have them |
| Room posts and delivery | `room_posts`, log `events` room in/out; deliveries | posts yes; **delivery results** are in `deliveries`, which are tidied after 48 h (`keep_done_h`), so long-term delivery stats need a log event when a delivery settles (acked / held / parked / expired), with its transport and attempts |
| Channel traffic | log `events` kind `chan`, **only for logged channels**; unlogged channels are in RAM only | **add** a small `stats_daily` table (day, what, name, count): counts only, no text, for every channel (logged or not), room, transport and command, so the charts are cheap and unlogged channels still get counted |
| ACK rate, retries | log `events` ack / retry / noack | yes |
| STATREPs | `statreps` | yes |
| Web activity | — | **add** log events for web sign-ins, failures, invites, page errors (W3) |

### 22.9b Web STATREPs from people without an account

`statreps.user_id` must point at a person. A web report from someone not
signed in gets a person row of its own, `users` kind `remote` with
`remote_id 'web:<n>'` and the name/call they typed (fits the current
table; no rebuild), marked not verified. An owner can **link** it to the
real person later (the report moves to them; the web row is dropped).
Optional: the form can ask for a one-time code DMed to their mesh name,
which links it at once.

**Built 2026-12-10** (owner: "if they type in a user that exists, we
should tell them to log in"): a name the bot already knows (a mesh name,
alias, callsign or web username) isn't saved; the page asks them to sign
in or use the mesh, without saying whose name it is. Any other name gets
a web-only person (`users` kind `remote`, `remote_id 'web:<n>'`, role
guest; the same name again reuses it), shown as *(web, not verified)*,
left out of Reports in and of mesh name lookups. At most 6 from one
device an hour. Owners and the `statrep` tag link a web name to a person
on Review (the reports move, the web row goes, logged). No mesh code step.

### 22.10 Owner's answers (2026-12-10) and what's still open

| Question | Answer |
|---|---|
| Short status command | **`st`** (22.5a) |
| Who may make a web account | **owners invite people** (confirmed): `webinvite NAME` sends them a setup code; nobody signs themselves up (22.8) |
| STATREPs from guests | **yes**, anyone may send (22.5b) |
| Who sees STATREPs | **anyone sees the short form**; full details for owners and the new `statrep` **tag** (22.5b) |
| HTTPS | **plain HTTP for now**; HTTPS later is a small switch (22.3) |
| Trust this browser 30 days | **yes**, skips the mesh code for now (22.8) |
| Summary drop-off | **7 days** (22.5b) |
| Asking for STATREPs | a **reminder** on the mesh and web when someone has none in 24 h, and an owner screen of who has and hasn't reported (22.5b) |

**Still open:**

1. **Fields:** edit the 22.4 profile and 22.5 STATREP tables (drop / add /
   reword). This is the main thing before coding.
2. Federation of STATREPs (keep them on the bot they were sent to, or
   later collect them on one bot): not in the first build.
3. `ok` as a shortcut for `st g`: keep or drop?

Owner, 2026-12-10, later: **one combined STATREP** (one table, two
required fields, the rest optional, `stop` on the mesh after the required
ones; 22.5a, 22.6) and two new optional profile fields, what3words and
lat/long (22.4). Field lists: "looks good for now".

### 22.11 Build order (after the owner signs off the fields)

Each step is tested on the PC with fake radios before going on the Pi,
like the rest (and added to [testing-guide.md](testing-guide.md)).

| Step | Delivers | Needs the web? |
|---|---|---|
| W1 | schema: `profile_fields` (seeded from 22.4; `[user-fields]` moved over), `statrep_*` tables; `fields` / `set` use the new definitions | no |
| W2 | `st` (the required two in one DM, 22.5a), **the STATREP conversation** with `stop` after the required two (22.6), `statreps` / `statrep NAME` / `statreps missing`, tags (`tag`, `untag`, `tags`), the 24 h reminder, and **`show_statreps.py` on the Pi** | no |
| W3 | web skeleton: `robocore-web` service (HTTP), LAN-only check, accounts by owner invite (`webinvite`), `web` / `web reset` / mesh login codes, trusted browsers, sessions — **built 2026-12-10** (state DB v12; `webauth.py`, `web/`; pages Home, Sign in, Code, Setup, Reset, Me) | yes |
| W4 | My profile, Account — **built 2026-12-10**: Me shows the profile by section (each field's visibility), rooms, channels, current STATREP and the account; Profile edits every field (web-only ones too), who sees each, and sharing. Private values aren't written to the log | yes |
| W5 | STATREP form (required two on top, optional below) and my history — **built 2026-12-10**: big G/Y/R buttons and the few words on top, the optional questions folded below, start from the last one, same as last time; My STATREPs shows every report (how it came, answers, where from, exact spot on the web only); an open STATREP call shows on Me, the form and history. Without signing in: see 22.9b (built later the same day) | yes |
| W5a | public pages: Home, **Send a STATREP** (anyone, 22.9b), status board (short form) | yes |
| W6 | owners/`statrep` tag: **STATREP matrix**, **STATREP review**, **Reports in**, enter for someone; Person, People (tags, invite), Fields — **built 2026-12-10**: plus the short-form Board for anyone and counts on Home. Linking unverified web reports: built with 22.9b; Fields rewords/reorders/retires but doesn't add fields or choices (a STATREP question is a column) | yes |
| W6a | data capture for stats (22.9a): `info.cmd`, delivery-settled events, `stats_daily` counters — **built 2026-12-10** (log DB v3) | no |
| W7 | owners: **Seen**, **Traffic and usage**, Channels and rooms, System, Settings, Audit; `check_live.sh` and `check_setup.sh` learn about `robocore-web` — **built 2026-12-10** (with an Owner hub page; System shows `check_live.sh` as tiles; Settings can't change the owners) | yes |

W1 and W2 are useful on their own (STATREPs over the mesh, no web at
all), so they come first.

### 22.12 From outside the home: Cloudflare Tunnel, and peers on the internet (design, not built)

The owner's ask (2026-12-10): reach the web pages from anywhere with a
real domain and certificate on Cloudflare's free plan, federate with
RoboCore Pis both on the home network and out on the internet, and
perhaps move RoboCore-One to a Pi 5. This replaces 22.3's "Tailscale,
never a port forward" for the web: a tunnel isn't a port forward
(nothing on the router opens), so 22.3's spirit holds.

#### 22.12.1 Two separate paths

| | Web pages | Federation (bot to bot) |
|---|---|---|
| Carried by | HTTPS → Cloudflare → `cloudflared` on the Pi → Gunicorn | LXMF over Reticulum (`rnsd`) |
| Needs Cloudflare? | yes (domain, certificate, tunnel) | **no** |
| Works today | home network only | **already over the internet**: One and Two reach each other through public Reticulum TCP nodes, not the LAN |

Federation never goes through Cloudflare: a Reticulum link is end-to-end
encrypted between the bots' identities, needs no domain, and Cloudflare's
free tunnel carries HTTP, not Reticulum. So "peers on the internet" is
mostly already built (22.12.6 says what's missing).

#### 22.12.2 How the web gets out

- **Domain** on Cloudflare (Cloudflare Registrar sells at cost). A `.us`
  name can't hide the owner's contact details (the registry forbids
  WHOIS privacy) and needs a US nexus; `.net` / `.org` / `.com` can be
  hidden for free. The owner's choice.
- **Only RoboCore-One is on the domain** (owner, 2026-12-10): `one.DOMAIN`
  and, for owner pages, `one-admin.DOMAIN` (22.12.4). Other Pis stay
  home-network only. (Should that change, another Pi would get its own
  subdomain and tunnel under the same domain.)
- **`cloudflared`** (official arm64 package), as a systemd service with a
  token, installed by the owner (sudo) with the dashboard's commands
  (`cloudflared service install TOKEN` keeps the token in the service
  file). Never in git, never printed. Steps: [cloudflare-setup.md](cloudflare-setup.md). It forwards to `http://127.0.0.1:8080`. Memory: ~30–50 MB
  expected; One had ~157 MB available (2026-12-10); measure after install.
- **TLS** ends at Cloudflare. The tunnel to the Pi is encrypted, but
  Cloudflare sees what crosses it (passwords, codes, STATREPs) in the
  clear. Accepted, and said in the user guide.
- **Cloudflare Access** (free up to 50 users) protects `one-admin.DOMAIN`:
  an email one-time PIN, allowed emails = the owners'. Optional later: the
  whole public hostname too (then only listed emails can open anything).

#### 22.12.3 Telling home from outside (the code change that matters)

Today `lan_ok()` lets private addresses **and loopback** in. `cloudflared`
on the Pi connects from 127.0.0.1, so without a change **every internet
visitor would look like home**. New rule, decided per request in
`before_request` and kept in `g.where`:

| Comes from | `g.where` | Visitor's address (`g.ip`) |
|---|---|---|
| a private / link-local address, not loopback | `home` | `remote_addr`; any `CF-Connecting-IP` it sends is **ignored** |
| loopback, `[web] tunnel` = yes | `outside` | `CF-Connecting-IP` (Cloudflare sets it; only `cloudflared` can be loopback) |
| loopback, `[web] tunnel` = no (default) | `home` | 127.0.0.1 (as today) |
| anything else (a public address) | refused 403 "Home network only." (as today) | — |

- Only someone on the Pi itself can connect from loopback, so the header
  can't be forged from the LAN or the internet. Tools on the Pi
  (`check_live.sh`) count as outside once the tunnel is on; they only
  open public pages.
- Gunicorn keeps one bind. (Its `SERVER_PORT` follows the `Host` header,
  so a second port can't be trusted to mark tunnel traffic.)
- Everything that uses the address uses `g.ip`: the anonymous STATREP
  limit, sign-in events, `web.log` lines, the sessions list on Me. Without
  this, the whole internet would share one "127.0.0.1" limit.
- `g.secure` is true for `outside` (the browser is on HTTPS), so cookies
  get `Secure`; responses to `outside` also send
  `Strict-Transport-Security`.

#### 22.12.4 What may be opened from outside

Every page gets an audience (one table in `app.py`, tested so no route is
missed):

| Audience | Pages | From outside |
|---|---|---|
| public | Home, Board, Sign in, Code, Setup, Reset, Send a STATREP (signed out) | yes, if `[web] outside` is `public` or `members` |
| members | Me, Profile, STATREP, Same, History, sign out | yes, if `[web] outside` = `members` |
| detail | STATREPs: Matrix, Reports in, Review, Enter, Link | only on the admin hostname |
| owner | Owner hub, People, Person, Fields, Seen, Traffic, Channels and rooms, history, System, Settings, Audit, delete | only on the admin hostname |

- `[web] outside` = `off` (default: the tunnel answers "Home network
  only."), `public`, or `members`.
- **Admin hostname**: `[web] admin_host` (e.g. `one-admin.DOMAIN`).
  Detail/owner pages from outside are served only when the `Host` is
  that name. Cloudflare routes by host name and Access guards that host,
  so reaching it means passing Access *and* our password + mesh code.
  Later hardening: check Access's signed `Cf-Access-Jwt-Assertion` header
  against the team's public keys (`[web] access_team`, `access_aud`).
- **Signed-out STATREPs from outside**: `[web] outside_anonymous` (default
  **no**: outside visitors must sign in). With yes, the 6-an-hour limit
  per visitor address applies, plus a total of `[web]
  outside_anonymous_per_day` (default 30), and owners delete spam on Review.
- **Sign-in from outside**: as at home (password, then a code by DM). New:
  a per-address limit on wrong passwords (`[web] outside_fails_per_hour`,
  default 10), so a stranger can't keep locking an owner's account (the
  15-minute lock per account stays). A trusted browser from outside lasts
  `[web] outside_trust_days` (default 7) instead of 30.
- Sign-in events and `web.log` say `outside` and the visitor's address,
  so the Audit page shows who came from where.

#### 22.12.5 Settings (all new, `[web]`)

| Field | Default | Meaning |
|---|---|---|
| `tunnel` | no | loopback traffic is the tunnel (22.12.3) |
| `outside` | off | off / public / members (22.12.4) |
| `admin_host` | (empty) | hostname that may serve detail and owner pages from outside |
| `outside_detail` | yes | with `members`: the detail pages (matrix, Reports in, review, enter for) also open on the public address, for signed-in owners and the `statrep` tag (owner's choice 2026-12-11) |
| `outside_anonymous` | no | signed-out STATREPs from outside |
| `outside_anonymous_per_day` | 30 | cap on them |
| `outside_fails_per_hour` | 10 | wrong passwords per visitor address |
| `outside_trust_days` | 7 | trusted-browser days from outside |
| `access_team`, `access_aud` | (empty) | later: verify the Access token |

Settings shows them read-only except `outside_anonymous` and the
numbers; `tunnel`, `outside`, `admin_host` and `outside_detail` change with
`set_config.py` on the Pi, so a web session can't open the bot to the
internet.

#### 22.12.6 Peers on the home network and on the internet

- **Internet peers work now**: on the new Pi, follow
  [new-pi-setup.md](new-pi-setup.md) (Reticulum with the public TCP
  nodes), then `peer add` on both sides. Nothing from Cloudflare.
- **Home-network peers** (built 2026-12-10 as a direct TCP link instead,
  see the X5 row; the router drops AutoInterface's multicast): add Reticulum's `AutoInterface` on each Pi's
  `~/.reticulum/config` (the owner edits; it's outside git) so bots on
  the same LAN find each other directly: faster, and federation keeps
  working when the internet is down. The TCP nodes stay for everyone
  else.
- **Peers run by other people** need a new trust level. Today every peer
  is trusted fully: allow / deny / block from any peer changes this bot's
  people ("latest change wins"). New: `peer add TAG ADDR partner`
  (`bots.trust = 'partner'`). A partner shares HEARD, relays, shared
  rooms and receipts, but its **ROLE / ROLES are ignored** (logged), and
  ours aren't sent to it. Existing peers stay `peer` (full). `peers`
  shows the level.
- Tests: a partner's ROLE is refused; relays and rooms still work; a
  `peer` still shares roles.

#### 22.12.7 Moving One to a Pi 5

Nothing here depends on the Pi model. A Pi 5 (arm64, same OS) has
plenty of memory for `cloudflared`, Gunicorn and Reticulum together. To
keep everyone's view of the bot unchanged, move: `~/RoboCore/data/`
(both DBs, from a fresh `backup_db.py`), `~/RoboCore/secrets/` (LXMF
identity, so the LXMF address and every `peer add` stay valid; channel
keys; web secret, so web accounts and trusted browsers keep working),
`~/.reticulum/` (Reticulum identity), the radio (same name), and the
tunnel token (or make a new one). Hostname `RoboCore-One` again. Then
`check_setup.sh` and `check_live.sh`. A step-by-step goes into
new-pi-setup.md when it happens.

#### 22.12.8 Build order

| Step | Delivers | Owner does |
|---|---|---|
| X1 | **built 2026-12-10**: `g.where` / `g.ip`, page audiences, `[web] tunnel` / `outside` / `admin_host`, cookies and HSTS for outside, per-address sign-in limit, outside trust days, anonymous-from-outside switch and daily cap; tests that fake the tunnel (loopback + `CF-Connecting-IP`) and a LAN visitor forging the header | nothing |
| X2 | domain, tunnel, `cloudflared` service, Access on the admin host; `check_live.sh` learns about `cloudflared` (running, connected, memory, tunnel setting) — **check and guide built 2026-12-10** ([cloudflare-setup.md](cloudflare-setup.md)) | buy the domain, make the tunnel and Access app in the dashboard, run the install commands I give (sudo), put the token in `secrets/` |
| X3 | turn on: `tunnel yes`, `outside public` first, then `members`, then `admin_host` — **2026-12-10: `public` + admin host live and tried from a phone; `members` on the same day** | try each from a phone off Wi-Fi |
| X4 | `partner` trust level for peers run by others | — |
| X5 | home-network peers — **done 2026-12-10, differently**: the home Wi-Fi drops `AutoInterface`'s multicast, so One runs a LAN `TCPServerInterface` (wlan0:4242) and Two connects to it; 1 hop each way (new-pi-setup.md §8) | nothing (done over SSH) |
| X6 | later: verify the Access JWT | Access team name and AUD tag |

X1 is safe to deploy before X2: with `[web] tunnel` = no nothing changes.

### 22.13 Talk from the web: posting to rooms and channels (built 2026-12-10, T1-T4)

The owner's ask (2026-12-10): let people put messages in rooms and
channels from the web. Signed-in users and owners only; from outside
too while `[web] outside` = `members`.

#### 22.13.1 The one rule: the web asks, the listener does

The web never posts by itself. It writes a request to a new table and
the **listener runs it as if the person had sent the command over the
mesh**: `>ROOM text` for a room, a channel post for a channel. So every
existing rule applies unchanged, with no second copy to drift:
membership, bans, read-only rooms, readers, numbered parts, delivery to
every member (and holding for people who are away), shared rooms on the
other bot (`>net@Two` goes to its home bot through federation), logging
and the recording rules. The radio stays the listener's alone.

New table (state DB, schema v13; the listener migrates):

| `web_actions` | |
|---|---|
| `id` | |
| `user_id` | who (their `users` row: radio or Sideband person) |
| `kind` | `room` / `channel` |
| `target` | room name as listed (`net`, `net@Two`) or channel name |
| `text` | what they wrote (codes masked if ever logged) |
| `state` | `queued` → `done` / `refused` / `failed` |
| `result` | the reply the mesh would have given ("You're not in net", "kept; nobody else is in net yet", ...) |
| `created_at`, `done_at` | |

- The listener checks the table every second (like `lxmf_queue`), runs
  each row in order, and writes `state` and `result`.
- The web, after a post, waits up to ~3 s for the row to finish and
  shows the result ("✓ posted to net #42", or the refusal); if the
  listener is slow it says "queued" and the page shows it later.
- Rows older than a day are deleted (they're in the log as events).

#### 22.13.2 Rooms

- **Room list** (`/talk`): the rooms I'm in on this bot, and shared rooms
  from the other bot that I've joined (`net@Two`), each with its newest
  post time. Joining and leaving stay on the mesh for now (v2: join a
  room without a password from the web).
- **A room's page** (`/talk/room/NAME`): its recent posts, **the same
  ones `last NAME` would give me over the mesh** (members only;
  `[room:X] playback no` hides them; bans hide them), newest at the
  bottom, plus a box to post. A member reading their own room's posts is
  what `last` already allows, so it isn't the owners'-view privacy issue
  of 22.12-era "recorded only" (that rule is about owners reading rooms
  they aren't in). Shared rooms from the other bot: posting works; their
  history isn't on this bot, so the page says "read it with
  `last net@Two` on the mesh" (v2: ask the home bot).
- **How it looks to others** (owner, 2026-12-10): marked as web,
  `[net] Ann (web): text`; the log records `via web` too.
- Length: as over the mesh, long posts become numbered parts (at most
  `[room:X] max_parts`); the form shows a byte counter (no JavaScript
  needed for the limit itself: the server refuses with the reason).

#### 22.13.3 Channels

A channel post is a radio broadcast: everyone in range hears it, it can't
be recalled, and it uses airtime. So it's more guarded than rooms.

- **Off unless an owner turns it on per channel**:
  `[channel:NAME] web_post yes` (default no; `[channel:*]` for all).
  Owners turn it on from the Channels and rooms page (like recording).
- **Who**: users and owners who are members of that channel (private
  channels: the members list; hashtag / public: anyone the bot knows as
  a user). **Sideband people may post too** (owner, 2026-12-10): they
  can't post in channels over LXMF, but from the web the bot posts for
  them.
- **What goes on air**: `Ann (web): text` from the bot's radio (the radio
  puts its own name first, so others see `RoboCore-One: Ann (web): text`). At most
  130 bytes in all, one post, no parts; longer is refused with the
  count.
- **Airtime limits**: per person `[web] chan_posts_per_hour` (default
  10) and at least `[web] chan_post_gap_s` (60) between their posts; per
  channel the bot waits at least `[channel:X] web_gap_s` (20) between
  any two web posts. Over the limit: refused with when to try again.
- **Reading a channel on the web** (`/talk/channel/NAME`; owner,
  2026-12-10): **the same as `last NAME` over the mesh** for that person,
  including the in-memory text of unrecorded channels, and private
  channels only for their members. (The owners' history page, 22.12-era,
  stays recorded-only: that's owners reading channels they may not be in.)
- Logged as an `out` channel event with `via web` and the person, like
  the bot's own channel posts (text only if the channel is logged).

#### 22.13.4 Pages and safety

- Nav: **💬 Talk** for signed-in users; owners also see which channels
  allow web posts. Audience `members` (22.12.4), so it opens from
  outside when members can sign in.
- Every post is a POST with CSRF; text is stripped of control
  characters; one-time codes in it are masked in every log.
- The listener refuses a web action for anyone who is blocked, has no
  account, or whose web session has ended in between.

#### 22.13.5 Owner's answers (2026-12-10)

1. Room posts from the web carry a marker: `[net] Ann (web): text`.
2. Sideband people may post to channels from the web.
3. Channels on the web read the same as `last` over the mesh.
4. Join / leave from the web: later (T4).

#### 22.13.6 Build order

| Step | Delivers |
|---|---|
| T1 | **built 2026-12-10**: `web_actions` (schema v13), `webtalk.py` (request / wait / take / finish / recover / tidy; shared by both processes), the listener's `run_web_action` (rooms via `room_post`, the same function `>room text` uses; channels with the limits) checked every second in the LXMF loop; `tests/test_webtalk.py` (36) |
| T2 | **built 2026-12-10**: `/talk` (my rooms; owners: every open room, marked if not a member; shared rooms from peers), `/talk/room/NAME` (posts as `last` for members only, even for owners; readers and read-only rooms get no box; posting waits up to 3 s for the listener and shows its reply; `[web] room_posts_per_hour` 60), nav **💬 Talk** for users and owners (audience `members`); owners: **🌐 allow web posts** per channel on Channels and rooms (`/channels/web_post`, audited); `NEED_VERSION` 13 |
| T3 | **built 2026-12-10**: Talk lists channels (private ones only to members; owners all); `/talk/channel/NAME` reads the newest `[web] channel_lines` (50) as `last` does (`playback.may_play`, the log for logged channels, the listener's RAM ring for unlogged ones) by a `read` request in `web_actions` (schema v15) that the listener answers and the web deletes at once; codes masked; post box only where `web_post` is on, its byte limit shown, warns it goes on the air |
| T4 | **built 2026-12-10**: join / leave rooms from the web (`/talk/room/NAME/join|leave`, audience members; schema v16 drops the CHECK on `web_actions.kind`; the listener runs `rooms.join` with the password and catch-up, or `froom.forward` for a shared room, whose answer comes over the mesh; the password is blanked once run; leave needs "I'm sure"; Talk lists Other rooms). Full history of shared rooms from their home bot: not built (owner: the 50-post copy is enough). **Built early (owner, 2026-12-10), the short version:** the visiting bot keeps the newest 50 posts of a shared room that it passed on (`room_posts` of the proxy room; `[federation] shared_room_keep`), and `shared_seen` (schema v14) notes per person the newest one they were sent; the room page shows each person the copy up to there, nobody else anything. No new federation message. For more: `last net@Two` over the mesh |

After a schema change: restart the listener first (it migrates), then
robocore-lxmf and robocore-web.

---

## 23. One system per federation group (design, not built)

Owner, 2026-12-11: *"this system fundamentally is intended to be one
federated system within that group. People will drive around and talk
to different parts of that system, and nobody is going to want to keep
track of a user being homed to a specific Pi."* Fewer than 100 people
per group, not much traffic. Build plan: [backlog.md](backlog.md) B3.

### 23.1 The model

The group (§10, `[federation] group`, built 2026-12-11) is **one shared
database that every bot keeps a full copy of**. Any bot can answer
anything about anyone in the group: who they are, their profile, their
STATREPs, every room. No person and no room has a home bot.

| Group-wide (every bot has it all) | Per bot (tied to its own hardware) |
|---|---|
| people: identity, name, alias, role, `share`, `receipts`, tags | the MeshCore radio, its contacts, `contacts keep` |
| profiles (`user_info`) and the profile field list | the delivery queue, parked state, airtime |
| STATREPs, the STATREP questions, expected reporters, calls | MeshCore channels and their keys (hyper-local: "use channels") |
| rooms: settings, members, bans, passwords (hashed), posts, read positions | radio/hardware settings, `[bot]` limits, near_h |
| web accounts (login works on every bot: built-in redundancy) | web sessions, trusted devices, one-time codes (per site) |
| who was heard where and when, places (positions) | LXMF bot identity, propagation node |
| group owners | Pi owners (`[bot] allowed_senders`) |

Owner decisions (2026-12-11):
1. **Group owners and Pi owners.** A group owner is an owner on every
   bot in the group (a replicated role). A Pi owner is today's
   `[bot] allowed_senders`: owner of that one bot, its radio and
   hardware settings; it doesn't travel. Group owners can do everything
   that isn't about one bot's hardware; Pi owners can do everything on
   their own bot.
2. **Web logins work on every bot.** The account (username, password
   hash, state) replicates; sessions and trusted devices stay with the
   site that made them.
3. **Group-wide settings** are set once for the group: STATREP questions,
   profile fields, room defaults, places/STATREP sharing rules. Radio
   and airtime settings stay per bot.
4. **Rooms are group-wide.** No local rooms; for hyper-local use a
   MeshCore channel.
5. **Old message types move onto the new layer** as each part is built
   (ROLE/ROLES, HEARD and places, ROOM_OFFER/CMD/DELIVER).

### 23.1a Assumption: every bot has the internet (owner, 2026-12-11)

Every bot in a federation group has an internet connection (home Wi-Fi,
a phone hotspot, a cellular router). The group's traffic between bots
(LXMF over Reticulum's internet interfaces and the propagation node) and
the bots' time (NTP) both come over it. MeshCore LoRa is how *people*
reach a bot; it isn't how bots reach each other. A bot cut off from the
internet keeps serving the people near it over its radio, queues its
group changes, makes no group-wide changes once its clock can't be
trusted (23.3), and catches up when it's back (23.2). A LoRa-only link
between bots (an RNode) is a possible later fallback, not the plan; if
it comes, catch-up has to fit its airtime.

### 23.1b Group settings (built 2026-12-11, step F3, `groupsettings.py`, schema v22)

The group's: `[statrep]` (all), `[room:*]`, `[places]`, `[users]`,
`[relay]`, `[web]` signup/trust_days/admin_always_code/idle_h, `[bot]`
public_commands/user_commands/welcome_on_allow, `[federation]`
share_places, log_keep_days and the audit settings, plus the STATREP
questions (`statrep_fields`) and profile fields (`profile_fields`), row
by row. Everything else is the bot's own (radio, delivery, airtime,
channels, contacts, logging, playback, its owners and report_to, its web
address and port, its tag and peering, `[room:NAME]` until F6, per-person
command lists). Triggers mark a change however it's made; the listener
shares it. Seed values never changed aren't versioned until someone
changes them (every bot has the same seed).

### 23.2 Replication layer (one layer for everything)

*Core built 2026-12-11 (step F1, `fedsync.py`, schema v19); no data
kinds use it yet (F2 on).*

Each bot writes every group-wide change to a **change log** and numbers
its own changes 1, 2, 3, ... (`origin` = that bot's LXMF address, `seq`).

- A change = (origin, seq, at, kind, key, body): e.g. `profile.set`
  (person key, field, value, visibility), `statrep.add` (the whole
  STATREP), `room.post`, `role.set`, `read.pos`, `heard`, `place`.
- People and rooms are always named by keys that are the same on every
  bot: a person by MeshCore public key or `lxmf:<address>`; a room by
  name (group-unique); a STATREP or post by `origin:seq`. Local row ids
  never go on the wire.
- **Sending:** new changes go to every peer in batches (one LXMF
  message holds as many as fit, ~10-20).
- **Catching up:** each bot keeps, per origin, the highest seq it has
  applied. HELLO carries that list ("One: 1234, Two: 877, Three: 50").
  A peer that has more sends the gap, for *any* origin, not just its
  own: every bot has everything, so a bot that was off for a while
  catches up from whoever is up, and a missing One-Three link doesn't
  matter while both reach Two.
- **The log is trimmed** (owner, 2026-12-11): changes are kept
  `[federation] log_keep_days` (about 30). The log is for normal,
  incremental syncs, not a history back to the start. A bot that is
  further behind than any peer's log reaches (off for longer, restored
  from an old backup, brand new) is **too far behind**: it doesn't try
  to replay, it does a full sync (23.2a).
- **Applying** is idempotent: a change seen twice is ignored.
- **Batching and budget:** a catch-up is sent in steps, oldest first,
  with a byte budget per minute per peer (matters if a link is an
  RNode over LoRa; see backlog "Keep in mind").
- **Group membership:** only peers in the same group (same group id)
  exchange changes (§10, built).

### 23.2a Audit and full sync, per data area (owner, 2026-12-11)

*Built 2026-12-11 (step F1a, `fedaudit.py`, schema v20); data areas
register from F2 on. The weekly bucket audit was dropped: an area's
digest already covers every record, so equal digests mean equal data,
and the nightly audit goes down to buckets whenever they differ. A
restored bot also learns from its peers how far its own numbering got,
and carries on after it.*

The data is split into **areas**: people (with roles, tags), profiles,
STATREPs, rooms (settings, members, bans), room posts, read positions,
web accounts, places, group settings. For each area every bot can
compute a **digest**: its records sorted by key, each as (key, version,
hash of its content), hashed together. Two bots with the same data have
the same digest, whatever order it arrived in.

- **Audit** (cheap): two peers swap one digest per area, a few hundred
  bytes in all. Same digests: that area is complete and identical on
  both, checked 100 %, not sampled. Content is in the hash, so a record
  that differs with the same version is caught too.
- **Finding the difference:** if an area's digests differ, it's split
  into 256 buckets (first byte of a hash of each key) and the bucket
  digests are swapped; then the (key, version) lists of only the
  buckets that differ; then each side asks for what it's missing or has
  older. Same merge rules as 23.3 (union, last change wins, tombstones),
  so both end up complete; nobody is "the master".
- **Full sync** = the same with one side empty: how a **new bot is
  brought up** (every area from one peer, then incremental), and how a
  bot that's too far behind catches up. Sent in budgeted batches.
- **Only what every bot keeps** is compared: things that expire by rule
  (room posts past their room's keep, places past `[places] keep_days`)
  only inside the window all bots keep; changes from the last few
  minutes are left out (still on their way). Per-bot data (23.1) never.
- **Health check:** automatic and quiet. Each night the bots audit each
  peer (area digests, tiny); weekly (Sunday night) they also compare
  bucket digests. A mismatch repairs itself and is logged with what was
  fixed; owners are told only if a repair fails or is large (more than
  `[federation] audit_tell` records). The web System page shows each
  area's last audit per peer (ok / repaired N / failed). Owners can
  also run it: `sync audit [PEER]`, `sync full PEER` (bring this bot up
  from PEER).
- Every data area added in F2-F8 registers with the audit: its key, its
  version, what's hashed, and its keep window.

### 23.3 Conflicts

| Data | Rule |
|---|---|
| STATREPs, room posts, places, heard | only added, never edited: no conflicts. A correction is a new STATREP |
| profile fields, name/alias, role, tags, `share`, room settings, web account | last change wins, per field: (time, origin) compared; the origin breaks a tie |
| read positions | the furthest wins (per room, per origin: see 23.5) |
| deletes (forget, ban lifted, account removed, post deleted) | a "deleted" change (tombstone), kept so a bot catching up doesn't bring it back |

**Clock rule** (built 2026-12-11, step F0: `clock.py`, `clock_ok()`;
the listener logs changes, says `clock NOT synced` in its status and
tells the owners after `[bot] clock_alert_min` 10; check_live shows it):
"last change wins" needs good clocks. A Pi has no clock
battery; until its time is synced (NTP, or the radio's) it makes no
group-wide changes and says so (commands that would change shared data
answer "clock not set yet, try in a minute"). `check_live.sh` warns on
an unsynced clock.

### 23.4 People, owners, profiles, STATREPs

*STATREPs built 2026-12-11 (step F5, schema v24, through `groupsettings.py`):
each report has a group id `<origin_id>:<local id>` and travels whole, last
change wins (a report being answered goes once it's been quiet 20 s);
expected reporters travel; web-only reporters travel by the typed name;
the call was already a group setting (F3). The `#N` shown is each bot's
own number for the report.*

*Profiles built 2026-12-11 (step F4, schema v23, through `groupsettings.py`):
every `user_info` field (value and visibility) is the group's, last change wins;
in a group `local` and `shared` both mean anyone in the group (there's no
"this bot" for a profile any more), `private` = the person and owners.*

*People and group owners built 2026-12-11 (step F2, `people.py`,
schema v21). Pi-only commands (a group owner can't): reboot, advert,
channels, join, leave, verify, addchan, delchan, chanpw, info, describe,
last, days, airtime, contacts, peer, queue, unpark, stop, and `group
set`/`group leave`. Per-person command lists (`perms`) stay per bot.
Names: an advert name change travels; LXMF display names still travel
with HEARD.*

- **People:** one person = one key, the same on every bot. Names should
  be unique in the group; a clash is shown with a key prefix (as today).
  RadioManAlpha and RadioManAlpha_p stay two people (owner, 2026-12-11).
- **Roles:** guest/user/blocked replicate (as ROLE does today);
  **group owner** is a new replicated role; Pi owners stay local.
  Owners of one bot can't make themselves group owners; only a group
  owner can name another group owner (the first group owners are set
  by hand when the group starts).
- **Profiles:** `user_info` per field, last change wins; visibility
  rules are the same on every bot. The field list (`profile_fields`)
  is a group setting.
- **STATREPs:** a filed STATREP replicates whole, with its `origin:seq`
  id; `statreps` / `statrep NAME` on any bot sees everyone's. The
  question flow (`statrep_sessions`) stays on the bot being talked to;
  only the result travels. `statrep call` and expected reporters are
  group-wide. Who may see details (owners + the `statrep` tag) holds on
  every bot because tags replicate.

### 23.5 Rooms

*Built 2026-12-11 (step F6, schema v25, `grouprooms.py` on the group layer).
As designed below, plus: each bot keeps numbering posts its own way (`#N`
differs between bots, like STATREPs); playback sorts by time, ties by group
id; a person nobody has heard yet gets a post from the bot where it was
made; the delivery summary comes only from that bot and counts its own
deliveries; a bot that becomes someone's deliverer sends what's unread in
the group once it's 10 minutes old (small duplicates possible right after
a move); posts older than the room's `ttl_days` aren't taken or audited
(that's how far back a new bot gets). Who heard whom travels by the group layer
since F8 (2026-12-11, schema v27, `groupheard.py`: each bot's own heard rows and,
with share_places, its place; they land in fed_heard; HEARD only to peers outside the group). `[room:NAME]` settings are group settings now. `group merge` joining two copies of a room keeps each person's higher
role (owner > member > reader); known limit: rooms a bot makes while running
apart *after* v25 are shared the moment it joins (last change wins), so a
role clash there isn't resolved that way.*

- Every room is group-wide; any bot accepts posts for any room and
  delivers to the people it serves.
- **Posts** get a group id `origin:seq` and a time; every bot shows a
  room's posts in time order (ties by id). Nobody numbers a room
  centrally, so a room works while bots are cut off from each other;
  posts from both sides merge when they reconnect.
- **Read positions** (`last`, `days`, playback, shared_seen) become, per
  person and room, "the highest seq seen from each origin". They merge
  by taking the furthest per origin, so reading on One and then on Two
  never replays or skips.
- **Who delivers a post to a person:** exactly one bot: the one that
  `route()` picks (last heard there, §10.1), using the replicated
  heard data. A bot that isn't the router doesn't deliver; when a
  person moves, the new bot delivers what's unread by the merged read
  position. To check while building: no double delivery when two bots
  hear someone at almost the same time (the read position catches up
  within a heartbeat; a small duplicate is better than a loss).
- Room passwords (hashed), bans, invite-only, read-only, mute: group-
  wide. Existing fedrooms (home-bot model) migrate once and the
  ROOM_* message types retire.

### 23.6 Web accounts

*Built 2026-12-11 (step F7, schema v26, `groupweb.py` on the group layer).
The wrong-password count stays per site (the lock it leads to is shared).*

The account row replicates (username, password hash, state, lock,
invited by). Passwords stay hashed (never sent or logged in clear); a
password change or lock on any bot reaches all of them. Sessions,
trusted browsers and one-time codes stay per site: logging in on Two's
pages works with the same password, and asks for a code if that browser
is new there. Each bot holding the hashes is the cost of the redundancy:
any bot's backups now hold the group's hashes (they already go only to
Two, write-only).

### 23.7 Size and traffic (fewer than 100 people)

Rough daily traffic per bot: profiles rare; STATREPs under 1 KB each
(100 people x a few on an active day = a few hundred KB); room posts the
bulk (a few hundred a day x ~200 B); heard/places throttled per person
(30 min). Well within LXMF over the internet. A full catch-up of a new
bot: everything ever (posts kept per room `ttl_s`, positions 90 days)
— a few MB, sent in budgeted steps. Bots: full mesh; fine to ~10 bots.

### 23.8 Not changing

The rule of §2 (extend through the bot, never the protocol); MeshCore
DMs and channels; the delivery engine; one radio per bot; LXMF as the
bot-to-bot wire.

## 24. Linked identities: one person, several devices (design, not built)

*Asked by the owner 2026-12-11: "do not build it yet". Until it is built,
every person has exactly one identity, and RadioManAlpha (radio) and
RadioManAlpha_p (Sideband) stay two people.*

### 24.1 What it is

A person can have more than one digital identity: a MeshCore radio key,
an LXMF (Sideband) address, both, or later two radios. They are still
**one person**: one name, role, tags, profile, STATREPs, rooms and web
account. A person with only one identity (most people) works exactly as
today, and everything is sent only to the identity they have.

### 24.2 The model

- Each identity keeps its own `users` row (its `addr`, `kind`,
  `last_heard`, who heard it); that's how the radio and Reticulum code
  finds people, and it stays as it is.
- A person is one of those rows, the **person record**; a linked
  identity points to it (e.g. `users.person_id`, NULL = a person of its
  own). Every lookup that means "the person" (roles, `allow`/`perms`,
  tags, profile, STATREPs, rooms, web account, group owner, alias,
  share, receipts) resolves an identity to its person record first.
- A message, command, STATREP or room post from either identity acts as
  the person.

### 24.3 Sending rule: last heard (owner's choice)

- Everything for a person (DMs, relays, room posts, receipts, catch-up,
  playback, owner notices, web codes) goes to **the identity heard most
  recently**, group-wide (each identity's newest `last_heard` and
  `fed_heard` across the group's bots). If they switch from the radio to
  Sideband, what comes next follows them.
- Each identity then takes its usual route: an LXMF address from this
  bot over Reticulum; a radio key by this radio or the bot that heard it
  (as `code_route` does today).
- **Switching moves what's waiting:** messages parked for one identity
  move to the other when the other is heard (like the hand-over of
  §4b), so nothing waits for a device the person isn't using.
- People with one identity: nothing changes.
- Possible later (not asked): a per-person override, `prefer radio` /
  `prefer sideband`; and a "send it to my other device" button on the
  web sign-in code page.

### 24.4 Linking has to be proven

- **By the person:** from the device they already have, `link` → the
  bot answers "send `link 123456` from your other device within 10 min".
  The code proves they hold both devices. The bot confirms on both.
- **By an owner:** on the web Person page, pick the other identity;
  logged with who did it. A link that would raise someone's role (a
  guest identity joining a user) needs an owner.
- A **blocked** identity can't be linked. **Unlink** (`unlink`, or an
  owner on the web): the identity becomes a person of its own again,
  starting fresh; the person record keeps its history.
- When both identities already have data: tags, profile and room
  memberships combine (a clash: the newest value wins), STATREPs and
  history stay attached to the person, and a person keeps at most one
  web account (the person record's; the other is turned off).

### 24.5 Federation

A link travels like any other person field (`person.set`, last change
wins, part of the people audit), so every bot of the group resolves an
identity to the same person and picks the same "last heard" identity.
`group_digest.py` covers it.

### 24.6 What people see

One name everywhere. `whois` and the web Person and People pages list
the person's devices ("radio + Sideband") with when each was last
heard. Owner notices say nothing new; they just arrive on the device
last used.

### 24.7 Build notes

A schema change (the link column, its replication), then routing in the
delivery engine, rooms, relays, receipts, web codes and `tell_owners`,
the `link` / `unlink` commands, the web Person page, `whois`. Tests:
single-identity people unchanged; sending follows the last-heard
identity and moves parked messages on a switch; the link code proof
(wrong code, too late, from the same device); blocked refused; role
raise needs an owner; every bot of the group agrees on the link and on
the route.

## 25. Landing page and news (built 2026-12-12)

*Asked by the owner 2026-12-11: the base web page becomes an
introduction with news and info for anyone, with a link to today's page.
**Approved by the owner 2026-12-11; built 2026-12-12** (`news.py`, schema v28,
web/app.py, `tests/test_news.py`). As built: posts' text up to 3000
characters; the room push is a room post `News: title - first words (send
news to read it)`; net control posting (25.4) not built.*

### 25.1 The pages

| Address | Who | What |
|---|---|---|
| `/` **landing** | anyone (public address too) | the group's intro; news, pinned first, then newest; a small status strip (R/Y/G counts, an open STATREP call) linking to the board; buttons: Status board, Send a STATREP, Sign in; links to the info pages and to "Bot & status" |
| `/bot` **Bot & status** | anyone | today's home page, unchanged (what the bot is, counts, buttons, "On the mesh") |
| `/news/<id>` | anyone (members-only posts: signed in) | one post in full |
| `/info/<slug>` | anyone (or signed in, per page) | info pages written once and updated now and then: frequencies, net schedule, contacts, links, how to join |
| `/owner/news` | owners (admin address) | write, edit, pin, expire and delete posts; edit the intro and the info pages |

The nav gets **🏠 Home** (landing) and keeps the rest. Signed-in people
land on the same page (with their buttons). The landing page must stay
light: it is what the public address serves first.

### 25.2 News posts

- **Fields:** title (1-80), text (up to ~2000, paragraphs), posted by,
  posted at, edited at, **pinned** (yes/no), **expires** (none, or a date
  and time; an expired post leaves the landing page but stays in the
  owners' list and in "older news"), **members only** (yes/no).
- **Order:** pinned first (newest pinned on top), then newest. The
  landing page shows the newest ~5 with "older news" below.
- **Text:** plain text: paragraphs, and web addresses made into links
  (`https://` only). No HTML, no scripts (the pages' CSP already forbids
  them). Everything escaped.
- **Members only:** shown only to signed-in people; the public sees
  neither the post nor that it exists. For anything that shouldn't be
  on the internet (a meeting place, a phone tree). Public posts are on
  the internet: never exact locations or private details.
- **Logged:** every add, edit and delete in the audit, with who did it.

### 25.3 Group-wide

The intro, news and info pages belong to the federation group, like
profiles and the field lists (§23): written on any bot, on every bot
within about a minute (change log, last change wins, part of the audit
and `group_digest.py`). Deleting is a change that travels too.

### 25.4 Who writes

Owners (Pi owners and group owners) on the owners' address. Later, if
asked: a tag such as `news` so net control can post. Not from the
public address.

### 25.5 Over the mesh

- **`news`** (anyone who may use the bot): the current headlines, one
  line each, numbered, pinned first, one per line like `statreps`
  (`1 Net Tue 7pm (pinned)` / `2 Storm watch till Fri`); members-only ones only to people the bot knows as
  users or owners. Same lines on MeshCore and Sideband (Sideband shows
  plain text only: no tabs, no coloured emoji).
- **`news 2`**: that post's text, in parts if long.
- Optional, when posting on the web: **"also send to room NAME"**, so its
  members get it pushed (as a room post by the owner, `[room] Name: title
  - first line ... (news 2)`).

### 25.6 First words

Until an owner writes an intro, the landing page shows a short default
(what RoboCore is, how to get on: radio, Sideband, web) so it is never
empty.

### 25.7 Build notes

A schema change (tables for posts, info pages and the intro; their
replication triggers), the landing and info pages, the owners' News page,
`news` / `news N`, the room push, the help text and command reference.
Tests: order (pinned, newest), expiry, members-only hidden from the
public and from mesh guests, escaping and links, every bot of the group
agrees, edits and deletes travel, the audit log.

## 26. `where`: from you to them, not from the bot (built 2026-12-12)

*Asked by the owner 2026-12-12: "if I say where RadioManAlpha, what I
really want is a heading from my location to RadioManAlpha in his current
position. What I do not want is any distance or heading relative to a bot
location." An old position is fine if it's the best there is, as long as
the reply says when it was from. Humans don't need to know where the bot
is (the owner may want that sometimes: `where bot`, 26.8).
**Approved by the owner 2026-12-12, build later**, with their answers:
miles or km is a group setting, default km (26.6); the web pages show
the distance from the signed-in person (26.7); `where bot` is in (26.8).
Added by the owner 2026-12-12 (later the same day): a person's location
is private unless they share it, with two tags,
`share_location_everyone` and `share_location_searchteam`, and a
`searchteam` tag for the people allowed to find the second kind (26.11).
The live fix in `where NAME` shows the grid too (26.3).
**Built 2026-12-12** (see "As built" at the end of 26.11).*

### 26.1 What changes

Today `where` replies mix two measurements: from the asker to the person
("from your phone: 3.7 km away at 205 degrees") and from the bot's radio
to the person ("4.1km NE of me", "0.50km from me"). Bots without a radio
(Two, Zero) have no position, so their replies have no heading at all,
and asking about yourself gives nothing to measure.

After this change:

- Every distance and heading is **from the asker to the person asked
  about**. Nothing in a `where` reply is measured from a bot.
- The bot's own position is still kept (the web pages use it, 26.7) but
  never shown in `where`.

### 26.2 Positions used

**Their position** is the newest one the bot has for that person, from
any source: radio advert, radio telemetry, Sideband, or one a peer bot
passed on (`via One`). Old ones are used too, while `[places] keep_days`
(90) keeps them, always with their age.

**Your position** is the newest one for the identity you asked from:
asking by radio uses your radio's; asking from Sideband uses your
phone's. (RadioManAlpha and RadioManAlpha_p stay two people until
linked identities, spec 24, are built; then it would be the newest of
either device.)

Ages: `5m ago`, `3h ago`, and from 2 days on the date: `12-10 14:05`.

### 26.3 `where NAME` (only if NAME shares with you, 26.11)

One line, the answer first:

```
RadioManAlpha: 2.3 km at 205 deg SW | radio 12m ago | JN55ab 45.05000,10.05000 | you: phone 3m ago | asking their radio...
```

- `2.3 km at 205 deg SW`: straight line from you to them, heading from
  true north in degrees plus the compass point (8 points). ASCII `deg`,
  not `°` (2 bytes on the radio).
- `radio 12m ago`: which of their devices it came from and when
  (`radio`, `radio advert`, `phone`, `via Two`).
- grid and lat/long of where they are.
- `you: phone 3m ago`: which of your positions it was measured from.
  When yours is old (over an hour) it says so: `you: radio advert
  3h ago (old)`.
- **Close together**: ~~under 50 m, `within 50 m of you`, no heading~~.
  Changed by the owner 2026-12-12 after trying it ("add a heading to all
  of those results where we are measuring the distance from one
  phone/radio to another"): **always a heading**; under 1 km in metres
  (`30 m at 268 deg W`), under 0.1 mi in yards. Only the very same spot
  (e.g. `where` yourself by name) says `same place as you`. At a few
  metres GPS noise can swing the heading; it's shown anyway.
- **No position for you**: their place without distance, and how to fix
  it: `| no position for you: turn on Sideband telemetry` (or `send an
  advert with your location`, by radio).
- **No position for them**: `RadioManAlpha: no position yet`, then the
  radio is asked as today.

Then, as today, when they're a radio user and this bot has a radio, it
asks their radio for a live fix and sends a second message measured from
your newest position:

```
RadioManAlpha now: 2.4 km at 207 deg SW | JN55ab | alt 262m | batt 4.13V
```

The grid is always in it (owner, 2026-12-12); lat/long too when there is
no position for you (nothing to measure from). If their radio doesn't
answer, the second message says so; the first already gave the best
known place.

### 26.4 `where` (about yourself)

No measurement (there's no one else). It tells you what the bot knows
about you, which is what you need to check your location sharing works:

```
You: radio advert 12-11 19:02 | JN55ab 45.05000,10.05000 | asking your radio...
```

then the telemetry message without "km from me":
`Telemetry: 45.05010,10.05020 alt 262m | batt 4.13V`. Over Sideband:
`You: phone 3m ago | JN55ab 45.05002,10.05004`, or the hint to turn on
Sideband's telemetry, as today.

### 26.5 Length

A radio reply is cut at 150 bytes. The parts go in order of use:
distance and heading, their device and age, grid, lat/long, your device
and age, "asking their radio...". If the line is too long, lat/long is
dropped first (the grid stays), then your age. Sideband gets the whole
line.

### 26.6 Units

A group setting `[places] units`: `km` (the default) or `mi` (miles and
tenths: `1.4 mi at 205 deg SW`; under 0.1 mi in yards: `120 yd at 30 deg
NE`). It's in `groupsettings.GROUP`, so it is the same on
every bot of the group and changes reach the others by themselves. It
applies everywhere a distance is shown: `where`, `where bot`, and the
web pages (26.7).

### 26.7 What stays

- The bot's own position is still recorded (`positions`, source `self`).
- **The web Seen and person pages change too** (owner's answer): the
  distance and heading in their "Last place" and places-history columns
  are from **the signed-in person** (the newest position of the mesh
  identity their web account belongs to, any device of theirs the bot
  knows), not from the bot. Same format and units as `where`
  (`2.3 km at 205 deg SW`, `30 m at 268 deg W` close by). When the
  bot has no position for the signed-in person, the column shows the
  grid only, and a note at the top says how to get one (Sideband
  telemetry, or a radio advert with location). Signed-out and outside
  visitors see no distances (as today, outside pages show no places).
- ~~Who may use `where NAME` doesn't change (owners).~~ Replaced by
  26.11: anyone the person shares with (users and owners; never guests).
- Positions travel between bots as today (HEARD, when `share_places` is
  on for that peer).

### 26.8 `where bot`

For the times someone does want to know where a bot is (aiming an
antenna, finding the box): `where bot` is this bot; `where One` (a
bot's tag) is that bot of the group. Owners and users; not guests (a
bot often sits at someone's home).

```
One: 0.4 km at 92 deg E | radio 2h ago | JN55ab 45.05000,10.05000 | you: phone 3m ago
```

- Measured from you, the same way and in the same units as `where NAME`.
- A bot's position is its radio's (`positions`, source `self`). Each bot
  also writes it as the group setting `[places] bot_<tag>` =
  `lat,lon,unix time` (`[places]` is already group-wide, `("places", "*")`
  in `groupsettings.GROUP`), so every bot of the group knows the others'
  with no new message type and no schema change (26.10).
- A bot without a radio has no position: `Two: no position (no radio)`.
  Later an owner may set one by hand (`[bot] location`, in the database
  only, never in git); until then, none.
- A bot's tag wins over a person with the same name; `where NAME` still
  finds the person if no bot has that tag.

### 26.9 Build notes

`listener.py` (`cmd_where`, `where_other`, `telemetry_followup`,
`telemetry_text`, `place_text`, `distance_text` goes), `places.py`
(newest position over all sources, ages, the 50 m rule, heading with
degrees and compass point, km or mi), `groupsettings` (`[places]
units`), the web Seen and person pages (from the signed-in person).
Help text, user guide, command reference PDF. Tests: `where bot` /
`where One` / a bot without a radio, miles, the web columns signed in
with and without a position, you-to-them by radio and Sideband, old
positions with dates, close together, no position for you or them, bots
without a radio give the same answer as One, nothing mentions the bot's
position, the 150-byte cut.

### 26.10 Build guide (for whoever builds it; written 2026-12-12)

**How it works today** (all in the repo as of 99beb69):

- Positions: table `positions` (schema v17), one row per *stay*
  (`pubkey, lat, lon, alt, source, first_at, last_at, times`); a move of
  more than `[places] same_m` (100 m) starts a new row
  (`places.record(db, pubkey, lat, lon, source, alt, at)`). `pubkey` is
  the radio's 64-hex key, or `lxmf:` + the 32-hex LXMF address.
  Sources: `advert` (the listener, from a contact's advert), `telemetry`
  (an answer to `req_telemetry_sync`), `sideband` (lxmf_bot reads the
  location Sideband puts in every message), `self` (the bot's own radio,
  recorded at connect in `listener.py` near "the bot's own position"),
  and `via TAG` (from a peer: `groupheard.py` / `federation._heard` when
  `[federation] share_places` is on). Kept `[places] keep_days` (90).
- `places.last(db, pubkey)` already returns the **newest row of any
  source except self**: that is "their position" for 26.2 as is.
  `places.describe()` adds `grid` and, from `places.home(db)` (the bot's
  `self` row), `km`, `dir`, `deg`: **this is the bot-relative part to
  remove** (or to turn into "from a given point").
  `places.last_all()` (Seen page) and `places.history()` (person page)
  call `describe` with the bot's home.
- `places.away(lat1, lon1, lat2, lon2)` gives "3.7 km away at 205
  degrees"; `degrees()`, `bearing()` (8 points), `km_between()`
  (haversine), `grid()` (6-char Maidenhead) are there to reuse.
- `listener.py`: `cmd_where` (about yourself; owners with an argument go
  to `where_other`), `where_other` (owners: `find_people(mc, arg,
  known=True)`, then `places.last`, then asks the radio), 
  `telemetry_followup` (the second message), `telemetry_text` and
  `distance_text` ("km from me" from `_self_info`, the radio's own
  advert position: remove), `place_text` ("of me": remove),
  `places_of_asker(prefix)` (the asker's newest place: MeshCore prefix ->
  `users.pubkey`, or the lxmf: address), `device()` / `yours()` (source
  words), `ago_short()`. Over LXMF `msg["pubkey_prefix"]` is
  `lxmf:<address>` (`LXMF_PREFIX`). Owners-only for `where NAME` is the
  `msg.get("_role") == "owner"` check at the top of `cmd_where`; `where`
  itself is in `[bot] user_commands` and in `RADIO_FREE` and
  `LXMF_COMMANDS`.
- Web: `/seen` (`web/app.py` -> `webstats.seen()` -> `places.last_all`,
  template `seen.html`, "Last place" column) and `/people/<uid>`
  (`places.history(g.db, key)`, template `person.html`, places table with
  `km dir (deg)` and `moved_km`). Both are owner pages (`need_owner()`);
  the session dict `s` has the signed-in person's id as `s["user_id"]` (`webadmin.person_page(g.db, uid)` gives `key` and `kind`); their places
  key is built like the person page does (`p["key"]` for meshcore,
  `places.LXMF + p["key"]` for lxmf).
- Docs that show the current wording: `docs/make_command_reference.py`
  (the `where` entry, with an example reply), the user guide's `where`
  text, the overview FAQ ("where" isn't in it yet).
- Tests: `tests/test_places.py` (most `where` cases, places, web Seen),
  `tests/test_lxmf.py` (where over Sideband), `tests/test_web.py` (pages);
  `tests/run_tests.py --changed` picks them.

**Suggested shape:**

1. `places.py`: `leg(me, them, units)` -> `"2.3 km at 205 deg SW"`, or
   `"within 50 m of you"` (`"within 50 yd"` in mi), using `km_between` /
   `degrees` / `bearing`; `fmt_age(ts)` (`5m ago`, `3h ago`, from 2 days
   `12-10 14:05`); `units(db)` = `[places] units` (`km` default, `mi`);
   `describe(db, p, me=None)` gets **no default to the bot's home**: it
   measures from `me` when given (the viewer), else only adds the grid.
   Keep `home()` for `where bot`.
2. `listener.py`: rewrite `where_other` / `place_text` /
   `telemetry_followup` per 26.3; `cmd_where` per 26.4; delete
   `distance_text` and every "of me" / "from me". Parse `where bot`,
   `where <bot tag>` before the people lookup (26.8): this bot's own
   `places.home(db)`; other bots from `[places] bot_<tag>`; tags from the
   `bots` table (`is_self` for this one). Let users (not guests) use
   `where bot`/`where TAG`; keep `where NAME` for owners. Order the reply
   parts and cut at `MAX_REPLY` per 26.5.
3. Bot positions: at connect (where `self` is recorded), if the radio
   has a position and it moved more than `same_m` from
   `[places] bot_<own tag>` (or it's unset), `db.set("places",
   f"bot_{tag}", f"{lat:.5f},{lon:.5f},{int(time.time())}", ...)`; the
   group-settings triggers carry it. Nothing for a bot without a radio.
   (Coordinates live only in the databases, never in git; the web
   Settings page will list them, owners only.)
4. Seed `[places] units km` in `db/seed_config.sql` (INSERT OR IGNORE)
   with a description; it is group-wide already.
5. Web: Seen and person pages measure from the signed-in owner's newest
   position (`places.last(db, their key)`), same `leg()` text; no
   position: grid only and a note (26.7).
6. Docs: user guide (`where`), command reference entry and PDF, the
   overview FAQ (add "How far is someone from me?"), owner-tests rows
   (`where NAME` by radio and Sideband on One and Two, `where bot`,
   `where One` from Two, miles, the web columns), testing-guide counts,
   HANDOFF, SESSION_NOTES, backlog item to Done.
7. No schema change; deploy is a normal pull + listener restart (+
   robocore-lxmf is not needed; robocore-web restart for the pages) on
   all three bots.

**Watch out for:** the 150-byte radio cut (test the longest name);
`find_people` returning a bot's own name as a person (bot tags win,
26.8); owners asking from Sideband are a different person from their
radio (RadioManAlpha vs RadioManAlpha_p: "you" is the identity that
asked); `via TAG` positions count as theirs (they are, just heard by
another bot); positions far apart in time (show both ages).

**Added for 26.11:** `where_other` checks `may_find(db, asker_uid,
target_uid)` before anything else (and before asking their radio);
`cmd_where` no longer sends owners-only; `statrep.TAG_RE` to 30
characters; the `searchteam` tag added when someone becomes an owner
(and once, at build, to the current owners); the self command and the
web Profile setting for the share tags. Tests: each tag alone and both,
asker with and without `searchteam`, owner without `searchteam`, a
guest, a user asking about someone who shares nothing (no radio asked),
tags reaching the other bots, the 23/25-character tags accepted, the
self command, owners setting them on others, the web Seen and Person
pages hiding people who don't share with the signed-in owner.

### 26.11 Who may find whom: location sharing (owner, 2026-12-12)

The owner: "they get their own position if they just type where. We
need to create a share location tag that defaults to off on each
person, and only if set to on does the where command work when other
people ask for my location."

**Your location is private by default.** `where` about yourself always
works (26.4). `where NAME` answers only when NAME shares with you:

| NAME has the tag | Who may find them |
|---|---|
| neither (the default) | nobody, **owners included** |
| `share_location_searchteam` | people tagged `searchteam` |
| `share_location_everyone` | any user or owner (never guests) |
| both | as `everyone` |

- **Not shared:** `Carol doesn't share their location with you.` Their
  radio is not asked, nothing is measured, nothing about them is shown.
- **`searchteam` tag:** added automatically to owners, and only to them:
  when someone becomes an owner (`[bot] allowed_senders`, `[lxmf]
  owner_address` / `owners`, `group owner add`), and once at build to
  the two current owner identities, **RadioManAlpha** (radio) and
  **RadioManAlpha_p** (Sideband). Anyone else gets it from an owner:
  `tag NAME searchteam`. Losing the owner role doesn't remove it (an
  owner can `untag`). As built: owners always count as the search team
  (`places.on_team`), and the listener re-adds the tag to any owner
  identity missing it at each settings reload (every minute), so
  untagging a current owner doesn't stick.
- **Per identity:** RadioManAlpha and RadioManAlpha_p are two people
  until linked identities (spec 24): each needs its own tags, and
  sharing from the radio doesn't share the phone.
- **Group-wide:** tags already travel with people (`tag:X` in
  `people.py`), so every bot of the group gives the same answer.
- `where bot` / `where TAG` (26.8) are about bots and don't use these
  tags.
- Their radio's own telemetry permission still applies on top: sharing
  here lets the bot tell you what it knows; their radio decides whether
  it answers a live ask.

**Build notes found while writing this:**

- Tags today are 1-20 characters (`statrep.TAG_RE`);
  `share_location_everyone` is 23 and `share_location_searchteam` 25.
  Widen the limit to 30 (recommended), or shorter names.
- Today only owners set tags (`tag NAME TAG`). Sharing is the person's
  own choice, so they need a way to set it themselves (answer 2 below).

**Owner's answers (2026-12-12):**

1. **Web pages follow the same rule.** Seen and Person show places
   (and distances) only for people who share with the signed-in owner
   (owners have `searchteam`, so people sharing with the team show).
   Others show "doesn't share their location" instead of a place. The
   Person page's "Ask their radio now" is there only when they share.
2. **Who sets the share tags:** the person themself (a command,
   `share location everyone|searchteam|off`, with `share on|off` for the
   profile unchanged, and the web Profile page), **and owners may turn
   it on or off for anyone for now** (`tag` / `untag`, web Person page),
   needed for debugging. The owner will think about the privacy and
   emergency implications later (e.g. whether owners keep turning it
   on, or a search-and-rescue override); revisit before wider use.
3. **Recording stays for everyone.** Positions are recorded as today;
   only showing them to others depends on the tags.

**As built (2026-12-12):** `places.py` (`leg`, `fmt_age`, `units`,
`may_find`, `sharing`, `set_sharing`, `on_team`, `of_user`,
`note_bot` / `bot_place`; `describe` / `last` / `last_all` / `history`
measure only from a given viewer); `listener.py` (`cmd_where`,
`where_other`, `where_bot`, `bot_tag`, `where_line` with the 150-byte
order, `now_text`, `lpp_parts`, `share location` in `cmd_share`,
`ensure_searchteam` in `load_settings`, `note_bot` at connect, web
"Ask their radio now" refused when not shared); tags up to 30
characters (`statrep.TAG_RE`, `people._store`); `[places] units km`
seeded; web Seen / Person (from the signed-in owner, hidden when not
shared, sharing shown) and Profile (who may find me). `where` about
yourself by radio still answers from what's known when the radio or
your contact isn't there. Tests: test_places (98), test_people +2,
test_web +4.

## 27. STATREP alerts to the `statreps` room (built 2026-12-12)

*Asked by the owner 2026-12-12: when a yellow or red STATREP comes in, a
message goes out to a room, so the people watching (net control, a
search team) hear at once instead of having to ask `statreps`. Then: "it
should use the statreps group that now already exists" (the room
`statreps`, made by the owner, 2 members on 2026-12-12), and that room
"should probably go into the seed data for the database so it is always
there". Logged first; then "develop spec 27 now" (owner, 2026-12-12):
**built 2026-12-12** (see 27.5).*

### 27.1 What happens

- Every **yellow or red** STATREP that comes in is posted to the room
  **`statreps`**, once per report: repeats included (a second Y is
  posted again), whether or not a STATREP call is open (section on
  `statrep call` in the user guide; a call only nags people who haven't
  reported, it doesn't change the alerts).
- A report **back to green is not posted**; people can look
  (`statreps`, the web Board).
- The post is the colour and the few words only, for example
  `STATREP Y Ken: power out (#57)`: what is already public on the Board.
  The details (category answers, where it was sent from) stay with owners
  and the `statrep` tag, as today.
- It's an ordinary room post, author the bot, so members get it as their
  own message `[statreps] RoboCore-Zero: STATREP Y Ken: power out (#57)`
  by radio or Sideband, held for them if they're away, like any post.
  **Over MeshCore the colour is the coloured ball** (owner, 2026-12-12),
  as in `statreps`: `[statreps] RoboCore-Zero: STATREP 🟡 Ken: power out
  (#57)`; over Sideband/LXMF the letter (no coloured emoji there). One
  post, two spellings: the post is stored with the letter and the ball
  is put in when it is sent to a MeshCore member (members of one room can
  be on either).

### 27.2 Which bot posts

Only the bot that **first got the report from the person**, however it
came in (MeshCore radio, Sideband/LXMF, or the web), posts it. The bots
the report syncs to (spec 23, F5) never post it: one alert per report
in the group, not one per bot. A report entered by an owner for someone
on the web (*Enter for them*) counts as coming in on that bot.

### 27.3 The `statreps` room is always there (seed)

- Every bot makes sure a room named `statreps` exists, the way the
  owners' `searchteam` tag is made sure of (spec 26.11): at start, and
  if it was deleted. Rooms are group-wide by name (spec 23.5, F6), so the
  group ends up with one `statreps` room, not one per bot; a bot that
  finds the room already there (as now, made by the owner) leaves it as
  it is, members and settings included. A new bot joining the group
  waits for its first sync before making it, so it doesn't race the
  group's own room.
- Made empty, by the bot (`created_by` the bot), owned by the bot
  owners; owners add who should hear the alerts with
  `member add statreps NAME` (net control, the search team). Whether
  people with the `statrep` tag should be added by themselves is open.
- If it is **closed** (`rdel statreps`) or somehow missing when a report
  comes in, the alert isn't lost silently: the **owners are told** (an
  owner notice saying which report couldn't be posted and why). Whether
  the bot should reopen a closed `statreps` room by itself or leave that
  to the owners is open (closing it may be how an owner turns alerts
  off; a setting such as `[statrep] alerts on|off` would make that
  clearer).
- The room name could be a group setting (`[statrep] alert_room`,
  default `statreps`) so another room can be used; empty = alerts off.

The open questions in 27.3 (the `statrep` tag joining by itself,
reopening a closed room, a setting for the room name) are **set aside
by the owner** (2026-12-12): not now.

### 27.4 Tests when built

A yellow and a red from radio, Sideband and the web each give one post
in `statreps` on the bot that got it and none on the others; a repeat Y
posts again; a G doesn't; during a call the same; a MeshCore member
gets the ball and a Sideband member the letter, from the same post; the room made on a
fresh bot, not made twice in a group of three, an existing room kept as
it is; closed room: owners told, nothing posted.

### 27.5 As built (2026-12-12)

- `statrep.pending_alerts(db, origin)`: reports since the last look
  (`[alerts] statrep_last_id`, per bot, not a group setting) whose `gid`
  starts with this bot's origin (spec 23, F5), so a report synced from a
  peer is never posted here. Every way a report is filed goes through
  `statrep.save()` (radio, Sideband, the web form, *Enter for them*,
  `statrep same`, by number), so all are covered. The first look ever
  only notes the newest id: reports from before the deploy aren't posted.
- The listener's one-second loop (`statrep_alerts()`) posts each Y/R as
  a room post with the bot as author (`rooms.post` with uid None; the
  bot's name: the radio's, else `[lxmf] display_name`, else
  `RoboCore-<tag>`), fanned out like any post (`grouprooms.fanout`: each
  member gets it from the bot that hears them). Greens are passed over.
  A web report is posted within a second or two (the web process files
  it; the listener sees it).
- The ball: the post is stored with the letter; `delivery.py` runs every
  radio DM through `engine.radio_text` = `statrep.radio_text`, which
  turns `[statreps] NAME: STATREP Y ` into the ball (only statreps-room
  alerts; other text is untouched). LXMF members get the letter.
- `ensure_alert_room()` (with each settings load, every minute): makes
  `statreps` (empty, `created_by` none) when no room of that name exists,
  open or closed; not while the bot waits for its first full sync. A
  closed one is left closed; alerts then go to the owners
  (`tell_owners`: `STATREP alert not posted: room statreps is closed. ...`),
  and the same when the room is missing.
- Tests: `tests/test_statalerts.py` (20). Owner tests: owner-tests.md §17.
- Tool: `tell_lxmf.py NAME "text"` queues a note to an LXMF person by name
  through the running robocore-lxmf (used to tell the owner this was ready).

## 28. The morning health report (built 2026-12-13)

*Owner, 2026-12-13: "a nice report for every morning that gets sent to
RadioManAlpha_p over lxmf that says status, results of sync, results of
backup... status of security updates... disk space check, ram check".
"build it".*

### 28.1 What it does

- **07:05, every bot** (cron `robocore-health`, `health_report.py
  --collect`): the bot checks itself (`health.collect`, read-only, no
  sudo) and stores the result as the group setting **`[health] <tag>`**
  (compact JSON). Group settings reach every bot of the group (spec
  23.1b), so no new message type was needed.
- **07:20, RoboCore-Zero** (cron `robocore-health-report`,
  `health_report.py --send`): Zero writes the group's report from every
  `[health]` row and queues it for Sideband: to **`[report] to`** (LXMF
  person names, comma-separated, a group setting) or else the bot's
  `[lxmf] owner_address`. The 15 minutes between are for the checks to
  travel (a group change can take up to 10 minutes).
- The times sit after the backups (03:30-04:00) and the system's
  automatic updates (randomised 06:00-07:00).

### 28.2 What's checked (per bot)

Uptime and the listener's time since its last start; the services
(listener, lxmf, web, rnsd, cloudflared where enabled); disk use and
free space; RAM available and swap; temperature and power/heat
throttling (`vcgencmd`); clock synced (NTP); updates waiting (`apt list
--upgradable`: how many, from a security archive, notable ones such as
openssl, libc6, the kernel, ssh, wpasupplicant) and whether a reboot is
needed; the radio port present; last night's backup (integrity of both
DBs, size), its copies to the other Pis and the Mega uploads (from
`logs/backup.log`); today's audit with each peer; the last 24 hours:
messages in, STATREPs, errors in the logs, deliveries not made, messages
stuck over an hour, LXMF sends stuck, people away and what waits for
them; the group digest (one hash of every audit area: the bots must
match) and the last full sync.

### 28.3 The report

Plain ASCII (Sideband: no emoji, proportional font). First line
`RoboCore morning YYYY-MM-DD: all OK` or `N to look at`, then one line
per problem, then five lines per bot, then the group line. Problems:
a service down, no backup or integrity not ok, a copy or upload
failed, disk >= 85%, RAM < 40 MB free, swap >= 80%, >= 75 C, throttled,
clock not synced, rebooted in the last day, security or notable updates
waiting, reboot needed, an audit not ok, stuck messages, errors in the
logs, a bot with no check in the last 6 hours, bots whose copies differ.
Ordinary updates (none notable) show on the bot's line only.
A reboot asked for from the owner's menu (`robomenu.py`, which logs it
in `logs/robomenu.log` just before the Pi goes down) is not a problem:
the report stays "all OK" and adds `Note: Two: rebooted 14h09m ago,
from the menu` (owner, 2026-12-14).

### 28.4 Tools and tests

`health_report.py` (no option: print the report from the checks this
bot has; `--collect --show`: check now and print the facts; `--send
--to NAME`). Cron: `systemd/install_cron.sh --health` (every bot) and
`--report` (the sender). Tests: `tests/test_health.py`.

## 29. Meshtastic: a third way in (design, not built)

*Owner, 2026-12-13: "do we know if meshtastic would support a similar bot
development and could also be supported on the same nodes? likely would
require another radio, and there would be antenna concerns, but I can
take care of those." Then: "fully spec out all the changes needed in spec
29 now. think through changes in all areas, what all needs to change and
what all needs to get built." And: "write no real python code for spec 29
yet. this is just a full analysis and architecture design at this time."*

Status: **design only.** Nothing here is built. Section 29.22 is the
build order; 29.23 the owner's answers (2026-12-13), which this section
now follows; 29.25 the low-traffic mode those answers led to.

### 29.1 In one paragraph

A bot can do on Meshtastic everything RoboCore does on MeshCore. A
Meshtastic radio on a Pi becomes a **third way in**, next to the MeshCore
radio and Sideband (LXMF). It is built the way Sideband was: a small
service, **`robocore-mesht`** (`mesht_bot.py`), owns the radio and meets
the listener in a queue table. Commands, roles, rooms, relays, STATREPs,
`where`, the web and federation then work for Meshtastic people with
little change: they become a third kind of person (`users.kind =
'meshtastic'`, address `mt:!a1b2c3d4`) and a third delivery transport.
The rule of spec §2 holds: **the bot never bridges packets between
MeshCore and Meshtastic**. It ends a message on one mesh and starts a new
one, under its own name, on the other. The biggest pieces of work are the
database change (schema v29: three tables are rebuilt), identity (a
Meshtastic node id can be faked, so a person is their **public key**,
pinned), and delivery rules that respect Meshtastic's busier, shared
airwaves. Rough size: like the LXMF work, about ten build steps
(29.22), each testable on the PC with a fake radio before it goes on air.

### 29.2 Meshtastic as a bot sees it (from the code)

Read from the code copied to the PC on 2026-12-13 (29.24): the Python
library `meshtastic` 2.7.11 (`meshtastic-python` c02cc55), the
protobufs (c850826) and the firmware (1620563). File references are in
those folders.

**Talking to the radio.** The library connects over USB serial
(`SerialInterface(devPath)`), TCP (`TCPInterface(host)`, port 4403: a
Wi-Fi ESP32 radio, or `meshtasticd`, the Linux-native firmware with a LoRa
board on the Pi's pins or a USB LoRa adapter) or Bluetooth. On connect it
downloads the radio's settings, channels and **node database** (everyone
the radio has heard). Incoming packets arrive as **pubsub events on the
library's own thread** (`mesh_interface.py` `_handlePacketFromRadio`):
`meshtastic.receive.text`, `.position`, `.user` (NodeInfo),
`.telemetry`, `.routing`, `.traceroute`, plus `meshtastic.node.updated`,
`meshtastic.connection.established` and `meshtastic.connection.lost`.
Like Reticulum's callbacks: **no database work on that thread** (CLAUDE.md
already says so for LXMF).

**A packet** (`mesh.proto` MeshPacket) carries: `from` and `to` (32-bit
node numbers; the id `!a1b2c3d4` is the same number in hex), `id`
(packet id), `channel` (slot 0-7), `want_ack`, `hop_limit` and
`hop_start` (hops taken = start - limit), `rx_snr`, `rx_rssi`, `rx_time`,
`via_mqtt` (came in over the internet, not radio), `pki_encrypted` and
`public_key` (a direct message encrypted to the bot's key), `relay_node`,
`next_hop`, `xeddsa_signed`.

**Sizes.** Payload at most **233 bytes** (`DATA_PAYLOAD_LEN`); a LoRa
frame is 255 with a 16-byte header, and a public-key DM adds 12
(`RadioInterface.h`), so a DM holds about **227 bytes of text**. RoboCore
would cap Meshtastic replies at **200 bytes** (MeshCore: 150).

**Delivery.** `sendText(text, destinationId, wantAck=True, channelIndex)`
returns the packet with its id. The firmware retries for us: **5 attempts
for a DM, 3 for a broadcast** (`NextHopRouter.h`
`NUM_RELIABLE_UNICAST_ATTEMPTS`, `NUM_RELIABLE_RETX`), then reports a
**routing ACK or NAK** carrying the packet id (`decoded.requestId`). NAK
reasons (`mesh.proto` Routing.Error) that matter to the bot:
`MAX_RETRANSMIT`, `NO_RESPONSE`, `TIMEOUT`, `NO_ROUTE`, `GOT_NAK`,
`TOO_LARGE`, `NO_CHANNEL`, `DUTY_CYCLE_LIMIT`, `RATE_LIMIT_EXCEEDED`,
`PKI_FAILED`, `PKI_UNKNOWN_PUBKEY`, `PKI_SEND_FAIL_PUBLIC_KEY`.

**Rate limits in the firmware** (`PhoneAPI.cpp`): a text message from the
computer is refused with `RATE_LIMIT_EXCEEDED` if it comes **within 2
seconds** of the last one; position, telemetry, waypoint and alert
requests within 10 s; traceroute within 30 s. The radio's send queue
holds **16 packets** (`MAX_TX_QUEUE`) and reports free slots
(`queueStatus`).

**Private DMs need the other node's public key** (firmware 2.5 on). Current
firmware **refuses to send a DM without it** (`Router.cpp`: "Unknown public
key ... refuse legacy DM", `PKI_SEND_FAIL_PUBLIC_KEY`). Keys arrive in the
other node's NodeInfo broadcast (every **3 hours** by default,
`Default.h`) or when the bot asks for it.

**The node database is small:** 100-250 nodes kept in full depending on
the board, 120 on nRF52 (`mesh-pb-constants.h`). On a busy mesh old nodes
are pushed out, **and their keys with them**, so DMs to them fail until
they're heard again. **Favorite** nodes are never pushed out
(`is_favorite`; the library's `setFavorite`).

**Positions and telemetry come by themselves.** Client nodes broadcast
their position every hour by default and device telemetry (battery,
**channel utilisation, own airtime**) every hour. A position carries
**`precision_bits`**: on public channels positions are often rounded on
purpose (a few hundred metres to kilometres).

**Roles** (`config.proto`): CLIENT (normal), CLIENT_MUTE (never
rebroadcasts), CLIENT_BASE (firmware 2.7: "rooftop or attic node that
rebroadcasts like Router Late for packets from or to favorited nodes, and
like Client for all others"), ROUTER and others. **Hops:** 3 by
default, 7 at most (`MeshTypes.h`).

**MQTT.** A node can have an internet uplink; packets that came that way
are marked `via_mqtt`. The radio can be told to ignore them
(`lora.ignore_mqtt`) and to ask others not to upload its packets
(`config_ok_to_mqtt` false).

**The firmware has a tiny reply bot of its own** (`ReplyBotModule.cpp`:
`/ping`, `/hello`, `/test`, a per-sender cooldown; off by default), which
confirms the pattern: answer DMs, include hops/SNR, cool down per sender.

### 29.3 What other bots taught us

Copied to the PC (29.24) and read on 2026-12-13. What to take, and what
not.

| Bot (network) | Idea | For RoboCore |
|---|---|---|
| meshing-around (Meshtastic) | **Favorite every node you talk to** so the firmware keeps its key (their README, "Firmware 2.6 DM Key") | **Adopt** (29.9): the bot favorites its people, like `contacts.py` keeps MeshCore contacts |
| meshing-around | Wait a moment before answering (`responseDelay`) so the reply doesn't collide with the ACK of the message just received | **Adopt**: a short gap, 29.9 |
| meshing-around | Split long text at sentence/word boundaries, then merge short pieces (`modules/system.py`) | We already pack parts (`playback`, relay parts); use the same rule at 200 bytes |
| meshing-around | Mail held for a node and given "when the device is next seen" | We already park and resume on heard; for Meshtastic any packet from the node counts as heard (29.9) |
| meshing-around | Several radios at once (up to nine), messages between networks | Confirms the design; RoboCore keeps one service per radio type |
| meshing-around | Emergency keyword watch, new-node greeting, scheduled messages, games, LLM | Not now. A greeting would spend airtime on strangers: **no** |
| meshing-around | `cmd stop` locks non-admin commands | Interesting for emergencies: question 29.23 |
| meshcore-bot (agessaman, MeshCore) | Rate limits global, per person and per channel | We have airtime budgets per radio and per person; give Meshtastic its own (29.9) |
| meshcore-bot | Open the radio by its fixed `/dev/serial/by-id/` name (`fix-serial-device.sh`) | **Adopt** for both radios (29.5) |
| meshcore-bot | Keyword templates with `{snr}`, `{path}`; web viewer of contacts, mesh graph, live packets; nightly digest | `ping` already answers with signal; mesh graph: later. The digest we have (spec 28) |
| mcbot (MeshCore) | Commands as plugin files; contacts/channels/messages mirrored into SQLite | Mirror the Meshtastic node database into a table (`mt_nodes`, 29.15) |
| TC2-BBS (Meshtastic) | Bulletins and mail; BBSes sync over the air between listed nodes; "radio role must be CLIENT" | Our rooms and federation do this better (over the internet). Keep the role note: **CLIENT** or CLIENT_BASE, never ROUTER (29.5) |
| MESH-API (both) | One program runs a Meshtastic and a MeshCore radio; mirrors channels between them; node map with a network badge on each node; reconnects with growing back-off | **Not** the mirroring (that is bridging, spec §2). **Adopt** the badge per network on people (web, 29.17) and reconnect back-off (29.6) |
| Hops, mesh-ham-bot | Dot/hash command prefixes; bans | RoboCore takes the first word, no prefix; bans exist |

### 29.4 Ground rules

1. **Never bridge** (spec §2). No Meshtastic packet goes out on MeshCore
   or the other way. A relay (`@name text`) or room post is received,
   stored, and sent anew by the bot, labelled with who wrote it.
   **Channels are never mirrored** between the two meshes.
2. **A Meshtastic person is their public key**, pinned on first contact.
   The node id (`!a1b2c3d4`) is the address the radio needs, but any
   node can claim any id. 29.7.
3. **Owner and user commands only in private DMs** (`pki_encrypted`, from
   the pinned key). Anything weaker gets the guest's answer at most.
4. **Nothing from MQTT** (`via_mqtt`): ignored, and the radio set to
   ignore it. RoboCore's own federation already crosses the internet,
   with checks.
5. **Quiet by default, and never on a public channel.** The bot answers
   DMs. It **never answers on a public channel** (one with the public
   default key, e.g. LongFast): not a setting, the code refuses (owner,
   29.23). It may listen there (counts, or text if an owner turns
   logging on). It answers on the group's own channel only where an
   owner turned answers on. It never greets new nodes and never
   broadcasts on start. Meshtastic meshes are shared and often busy;
   bots that chatter there are unwelcome.
6. **Same rules as the other networks:** roles, guests, cooldowns,
   airtime budgets, logging with codes masked, owners told of trouble.

### 29.5 Hardware, radio settings and placement (owner)

**Which Pi first: RoboCore-Zero** (owner, 29.23; Pi 5, plenty of RAM and
USB power). One (Zero 2 W, 512 MB) already runs the listener, LXMF, web
and Reticulum; the new service adds roughly 40-70 MB (the library and
protobuf). Measure on Zero first (health report RAM line) before any
talk of One or Two. USB or a Wi-Fi radio is still the owner's choice
(29.23); the design supports both.

**Two ways to connect the radio:**

| | USB on the Pi | Wi-Fi radio over TCP |
|---|---|---|
| What | Any Meshtastic board on USB | An ESP32 board with Wi-Fi (or `meshtasticd` on another small computer) on the LAN |
| Antenna | Next to the MeshCore antenna: separation needed | **Anywhere with power and Wi-Fi**: attic, mast, far from the MeshCore antenna |
| Device name | `/dev/serial/by-id/...` (never `ttyACMn`: two radios swap) | `tcp:HOST` (fixed address on the router) |
| Risk | USB power on a Zero 2 W with two radios transmitting: use a powered hub | Wi-Fi drops; the radio's Bluetooth goes off when Wi-Fi is on |

Both are supported by the same setting (`[meshtastic] port`). The TCP
option answers the antenna worry best.

**Antennas.** In the US both networks use 902-928 MHz. The Meshtastic
LongFast default sits near 906.875 MHz; the MeshCore radio's frequency is
in `radios` (`radio_info.py`). A few MHz apart is enough for the radios
to decode only their own traffic, but **a radio transmitting close to the
other's antenna can deafen it** while it sends (receiver desense).
Options, cheapest first: antennas a couple of metres apart, or one
directly above the other (the gap in a vertical antenna's pattern is
straight up and down); the TCP radio somewhere else; band-pass filters.
After setup, compare MeshCore's `status` SNR and missed ACKs with the
Meshtastic radio sending and silent (an owner test, 29.20).

**Radio settings** (a new tool, `setup_mt_radio.py`, like
`setup_radio.py`; stop the service first):
- Region US; the **group's own channel and LoRa settings**, copied from
  the group's channel URL (owner, 29.23: the group's own channel, not
  the public one). **Frequency trap:** unless the LoRa `channel_num`
  (frequency slot) is set, the firmware picks the frequency from a
  hash of the *primary channel's name*
  (`RadioInterface::resolveFrequencySlot`). A group channel named
  differently from LongFast is on another frequency than the public
  mesh unless the group pinned the slot. The bot's radio must match the
  group's radios exactly (preset, slot, primary channel), or it hears
  nobody. Listening to LongFast as a secondary channel works only if
  the group shares LongFast's frequency; `setup_mt_radio.py --check`
  says which frequency the radio is on and whether a public-key channel
  is present.
- Role **CLIENT_BASE** (owner, 29.23), never ROUTER. In the firmware
  (`FloodingRouter.cpp`) CLIENT_BASE behaves as CLIENT except that it
  **always rebroadcasts packets from or to a favourited node**, even
  after hearing someone else relay them (late, so others go first). The
  favourites are the people the bot keeps keys for (29.9), so the bot's
  radio becomes a relay for exactly the bot's own people. The cost is
  airtime and room in the radio's 16-packet send queue; the owner's
  condition ("as long as it can still do everything it needs to") is
  watched in 29.9 (relay share) and the health report, and the answer if
  it bites is `setup_mt_radio.py --role CLIENT` (no code change).
- Long name `RoboCore-Zero` etc., short name `RC0`/`RC1`/`RC2` (4
  characters).
- Fixed position = the bot's place (`[places] bot_<tag>`), shared at the
  precision the owner picks; position broadcast every few hours.
- `ignore_mqtt` on, `config_ok_to_mqtt` off, MQTT module off.
- Serial/remote admin and the DM shell off; no admin keys; `is_managed`
  off. Bluetooth off when on USB (nobody should pair with the bot's radio).
- Hop limit 3 (the default).
- Its private key stays on the radio. `meshtastic --export-config` writes
  it in clear text: the backup copies it into `secrets/` (29.18).

### 29.6 Architecture

```
 Meshtastic radio --USB or TCP--> mesht_bot.py (robocore-mesht)
                                    |  library thread: events -> in-memory queue
                                    |  main loop: queue -> mt_queue / mt_nodes (DB)
                                    v
                         mt_queue 'in' (text, position, nodeinfo, telemetry, routing)
                                    |
                        listener: lxmf_loop -> mt_step() (every second, radio or not)
                           handle_mt(): roles, commands, statrep, rooms (same as handle_lxmf)
                           engine.mt_step(): next DM per person -> mt_queue 'out'
                                    |
                         mt_queue 'out' -> mesht_bot sends (gap >= 3 s, wantAck)
                                    -> ACK/NAK -> row 'delivered'/'failed' -> engine
```

**Why a separate service, not inside the listener** (as with LXMF):
- The library runs its own threads and blocking serial reads; the
  listener is asyncio. Kept apart, neither can stall the other.
- The Meshtastic side can be restarted, upgraded or stopped without
  restarting the listener, so **no MeshCore flood advert** each time (the
  CLAUDE.md rule).
- A bot without a Meshtastic radio simply doesn't run the service.
- The pattern is proven: `lxmf_bot.py` + `lxmf_queue` (HANDOFF §14), with
  rows claimed by `UPDATE ... WHERE state = 'new'` so nothing is handled
  twice.

Considered and not chosen: a thread inside the listener (simpler data
flow, but the problems above); talking to the radio from the listener
over TCP only (ties the design to Wi-Fi radios).

**`mesht_bot.py` does:** connect (port or `tcp:HOST`), reconnect with
growing back-off (5 s, doubling to 5 min; MESH-API's lesson), log what
it does (`logs/mesht.log`, codes and passwords masked like `lxmf.log`),
mirror the radio's node database into `mt_nodes`, turn events into
`mt_queue` rows, send `out` rows at the allowed pace and record
ACK/NAK, keep favorites in line with `mt_nodes.want_fav`, and answer
"can't run commands right now" itself when the listener doesn't take a
DM within `[meshtastic] answer_s` (as `lxmf_bot` does). It holds no
command logic.

**The listener does:** in its one-second loop (the one that already runs
`lxmf_step`, the web actions and STATREP alerts, with or without the
MeshCore radio): `handle_mt()` for each new DM, channel line, position,
NodeInfo and telemetry row; `engine.mt_step()` for deliveries.

### 29.7 Identities and addresses

| | Value | Notes |
|---|---|---|
| Address (`users.addr`) | `mt:!a1b2c3d4` | The node id; what `engine.enqueue` and the group layer key on, like `lxmf:<hash>` |
| Identity | the node's **public key** (32 bytes) | Pinned on first contact (`users.mt_key`, `mt_key_at`) |
| Name | NodeInfo long name (up to ~40 characters), short name kept too | A label only, as on MeshCore |

**Why the key and not the id.** A node id is just a number (made from the
board's hardware address) and any node can send with any id. Only a DM
encrypted to the bot's key (`pki_encrypted`) and coming from the pinned
public key proves who it is.

**Rules:**
- **New node:** a row with `kind = 'meshtastic'`, role guest, the key from
  its NodeInfo or from its first private DM.
- **Same id, different key:** not the same person. The bot stops treating
  that id as the known person (commands from it: guest answers only),
  keeps queued messages parked, logs it and **tells the owners once**
  ("RoboCore-Zero: !a1b2c3d4 (Alice) now has a different key: a new
  radio, a reset, or someone pretending. `mt trust Alice` if it's really
  them"). A factory reset or new radio is the usual cause.
- **Owners on Meshtastic:** node ids in `[meshtastic] owners` (per Pi, out
  of git, like `[lxmf] owner_address`), pinned on their first private DM;
  plus anyone the group already made an owner (`people.py`
  `group_owner`). Owner commands only over a private DM from the pinned key.
- **The same human on MeshCore, Sideband and Meshtastic is three
  people** (owner, 29.23: "yes.. they are separate"). Spec §24 (linked
  identities) **may never be built**, for the owner's reasons, so
  nothing in this design waits for it or prepares for it: each
  Meshtastic node is a person of its own, with its own role, profile,
  tags and sharing.

### 29.8 What comes in

| Packet | The bot does |
|---|---|
| **Text DM to the bot**, private (`pki_encrypted`) | A command or plain text, like a MeshCore DM: `handle_mt()` (the `handle_lxmf` shape: roles, guest cooldown, STATREP answers first, current room, relays) |
| Text DM, not private (old firmware, channel key) | Guest answers only; tells the sender to update for private DMs. Newer firmware can't even send these |
| **Text on a channel** | Logged per the channel's settings (29.13). Answered only on channels where an owner turned answers on; never on the default primary channel by default |
| **NodeInfo** (`.user`) | `mt_nodes` updated; a known person's name, short name, key (pin check), hardware, role; counts as **heard** |
| **Position** | For known people: into `positions` (29.12). Others: only `mt_nodes.last_lat/lon` (no history). Counts as heard |
| **Telemetry** | Device metrics for known people (battery): kept on `mt_nodes`; the bot's own radio's channel utilisation and airtime: for status and the health report |
| **Routing ACK/NAK** | Matched to the `out` row by packet id: delivered / failed with the reason |
| Traceroute, waypoints, others | Ignored (logged as counts) |
| **Anything `via_mqtt`**, or from the bot itself | Ignored |
| A packet id seen before | Ignored (the library can repeat after a reconnect) |

**Heard:** any packet from a node (text, NodeInfo, position, telemetry)
calls `engine.heard('mt:!id')`, which resumes their parked messages, and
`fed.heard(..., 'meshtastic')` so the group knows this bot can reach them
(29.14).

**Signal on every packet** (hops = `hop_start - hop_limit`, SNR, RSSI) is
kept on `mt_nodes` and shown by `ping` ("pong: 2 hops, SNR -7.5"), `whois`
for owners, and the web.

### 29.9 Sending and the delivery engine

`deliveries.transport` gets a third value, **`meshtastic`**;
`engine.enqueue(addr, ...)` picks it from `mt:`. `engine.mt_step()`,
called every second like `lxmf_step`:
- **One message in flight per person**, in order (as LXMF).
- **One send to the radio at a time, at most one every `[meshtastic]
  send_gap_s` (3)** seconds: the firmware refuses faster than 2 s.
  Waits while the radio's queue is nearly full (queue status).
- **Answer gap:** a reply to a message just received waits
  `[meshtastic] reply_wait_ms` (1500) so it doesn't collide with the ACK
  the radio is sending for that message (meshing-around's lesson).
- **Text up to `[meshtastic] max_reply` (200 bytes)**. Longer answers are
  split at line/word boundaries into parts `(1/3)`; playback packs lines
  as it does for MeshCore. Late messages get the `12/9 2:25p ` prefix.
- **wantAck on every DM.** The firmware's own 5 attempts replace our
  quick retry ladder. Then:
  - **ACK:** delivered (room read marks, relay receipts, summaries as now).
  - **NAK no route / timeout / max retransmit / no response:** try again
    after `[delivery] retry_after_s`, then park after the usual time;
    resumed when they're heard (any packet).
  - **No key (`PKI_SEND_FAIL_PUBLIC_KEY`, `PKI_UNKNOWN_PUBKEY`):** ask for
    their NodeInfo (send ours with want_response), park; resume when it
    comes.
  - **Too large:** split smaller and resend (a bug: logged).
  - **Rate limited / duty cycle:** wait and resend, no count against the person.
- **Airtime budget per radio** (`[meshtastic] airtime_s_per_10min`, own
  per-person value), estimated from the preset's spreading factor and
  bandwidth (from the radio's LoRa settings, as `delivery.py` does for
  MeshCore from `radios`). Over budget: only replies go. The radio's own
  telemetry (`air_util_tx`, `channel_utilization`) is shown beside it;
  if the **channel is busy (utilisation over `[meshtastic]
  busy_pct`, 25%)** the bot delays non-urgent sends (room posts, playback,
  summaries), never replies, receipts or STATREP alerts. The firmware
  itself holds back at high utilisation; the bot should be politer still.
- **Favorites keep keys:** the bot favorites (`setFavorite`) its owners,
  users, people with something queued, room members and anyone it
  messaged in `[meshtastic] fav_days` (30), up to `[meshtastic] fav_max`
  (a little under the radio's node limit); stale ones unfavorited first.
  This is `contacts.py` for Meshtastic, in `mesht_bot.py` (it owns the
  radio) driven by `mt_nodes.want_fav` set by the listener.
- **Favorites are also who the radio relays for** (CLIENT_BASE, 29.5).
  So favourite only real people, not every guest who once asked
  `help`: a guest is favourited only while something is queued for
  them, and `fav_max` starts at **40**, not near the node limit; raise
  it if keys go missing (NAK `PKI_UNKNOWN_PUBKEY` counted per day).
- **Relay share (the owner's condition on CLIENT_BASE):** the bot knows
  its own airtime (it estimates each send); the radio reports its total
  transmit airtime (`air_util_tx`). The difference is relaying. The bot
  keeps both per hour; `mt` and the health report show "ours 1.2%,
  relaying 3.4%". Problems the health report raises: relaying over
  `[meshtastic] relay_pct` (5%) of the hour, or the bot's own sends
  waiting for room in the radio's queue more than now and then. Either
  means "switch the role back to CLIENT"; the bot doesn't change the
  role itself.
- **Channel posts** (`post CHAN text`, web posting): `sendText` to the slot, no ACK (a broadcast gets
  only the firmware's implicit ack), 200 bytes, the per-channel web gap
  and per-person limits as for MeshCore channels.
- **Expiry, cancel (`stop`), `queue`, `unpark`** work unchanged; `queue`
  lists the transport.

### 29.10 Commands

What a Meshtastic person can use is the listener's command set limited by
**`MT_COMMANDS`** (like `LXMF_COMMANDS`), and `help` shows only those.
Proposed: everything in `LXMF_COMMANDS` plus `where` (positions are
plentiful) and `verify` no (MeshCore channels only).

Commands about "the radio" need to say which radio once there are two:

| Command | Today | With a Meshtastic radio |
|---|---|---|
| `status` | MeshCore radio, LXMF | + a Meshtastic line: connected, nodes heard 24 h, channel use %, our airtime % |
| `ping` | pong + signal | over Meshtastic: hops and SNR of their message |
| `channels`, `join`, `leave`, `post`, `last`, `days`, `info`, `describe`, `addchan`, `delchan`, `chanpw` | MeshCore channels | channel names are unique per bot (29.13), so the name says which radio; `channels` lists both with a mark |
| `advert`, `contacts`, `airtime`, `radio`-type tools | MeshCore | unchanged (MeshCore) |
| **new** `nodes [N]` (owner) | | the Meshtastic radio's node list: name, short, id, hops, SNR, last heard, ★ favourite, 🔑 pinned |
| **new** `mt` (owner) | | Meshtastic radio status: port, firmware, preset, channel use, queue, sends waiting |
| **new** `mt trust NAME` (owner) | | accept a node's new key (29.7) |
| `where NAME` (owner) | asks a MeshCore radio for telemetry | asks a Meshtastic node for its position (firmware limit: one request per 10 s) |
| `allow`, `deny`, `block`, `perms`, `ban` | MeshCore and LXMF people | + Meshtastic people by name, short name or id |
| `@name text` | relay to MeshCore / Sideband | + Meshtastic people; across networks the bot re-sends (29.11) |

Guests on Meshtastic: public commands only, `[bot] public_cooldown_s`
between answers, as everywhere.

### 29.11 Feature by feature

| Feature | On Meshtastic |
|---|---|
| **Rooms** | Members can be Meshtastic people; posts reach them as DMs through the engine. A room with many Meshtastic members costs one DM each: the airtime budget and the busy-channel delay apply. (A room could one day post to a bot-owned Meshtastic channel instead, one broadcast; not in this design.) Plain text with a current room (`use`) posts, as now |
| **Relays** | `@name text` both ways and across networks; part size 200 on Meshtastic, 150 on MeshCore (a long Meshtastic relay to a MeshCore person becomes more parts). Receipts as now |
| **STATREP** | `st`, `ok`, the step-by-step questions, the call and reminders, alerts in the `statreps` room. **Coloured balls** (owner, 29.23), as on MeshCore. Many radios with small screens can't draw emoji; `[meshtastic] emoji` stays as a switch (default yes) in case the group's radios show boxes |
| **where / location sharing** | Positions come by themselves (29.12); `where`, `where NAME`, `where bot`, sharing rules of §26.11 unchanged |
| **Profiles, whois, fields, set/clear, forget me** | Unchanged; `whois` for owners adds node id, short name, key fingerprint, hops/SNR |
| **Playback `last` / `days`** | Lines packed into 200-byte parts |
| **News** | `news`, `news N` |
| **Web codes** (`web` command, one-time codes) | Sent as Meshtastic DMs; masked in every log as now |
| **Welcome on `allow`** | Over Meshtastic |
| **Owner notices** (`tell_owners`) | **To owners' Meshtastic nodes too** (owner, 29.23: an owner of another bot in the group may be Meshtastic-only). Today notices go to RadioManAlpha's radio and Sideband; this generalises it: **every owner, on every network the bot (or a peer) can reach them on**, Meshtastic included, through the engine like any DM. `[meshtastic] tell_owners` (default yes) can turn the Meshtastic leg off |
| **Restart report** | No broadcast on start (rule 5). The existing report to owners mentions the Meshtastic radio |
| **Channels** | 29.13 |
| **Seen / heard** | Meshtastic people in Seen with a 📡 MT badge |

### 29.12 Positions and telemetry

- **Source values** in `positions.source`: `mt-position` (their broadcast),
  `mt-asked` (answer to `where NAME`), `via TAG` from peers as now. No
  CHECK constraint, so no rebuild.
- **Precision:** keep `precision_bits` as an accuracy (metres) on the stay;
  `where` says "within about 1.5 km" when it's coarse; the web map draws a
  circle. Positions coarser than `[meshtastic] min_precision_m` (5 km) are
  kept as "area" only.
- **Volume:** a busy mesh may have hundreds of nodes each sending every
  hour. Only **people the bot knows** (a `users` row: they messaged it, or
  an owner added them) get history in `positions`; everyone else just a
  last-known spot in `mt_nodes`. The 100 m "same place" rule and
  `[places] keep_days` already limit rows.
- **Sharing** (§26.11): unchanged. A Meshtastic node broadcasting its
  position to the whole channel has already made it public on the air,
  but **the bot still shares it only by the person's RoboCore setting**
  (private by default): the bot doesn't widen what it repeats.
- **Group:** positions travel as today (`[federation] share_places`, via
  `group_heard`).
- **Telemetry:** battery and voltage of known people on `mt_nodes`
  (owners see it on the person page); not kept as history.

### 29.13 Channels on the Meshtastic radio

- Up to **8 slots**: slot 0 primary (often LongFast with the public
  default key), 1-7 secondary, each with a name and key (PSK).
- **`radios` gets a `kind`** column (`meshcore` / `meshtastic`) and a row
  for the Meshtastic radio; `channels.radio_id` already exists, so
  channels belong to their radio. Names must be **unique per bot across
  both radios** (the owner names a Meshtastic channel differently, e.g.
  `mt-local`), so `last NAME`, `[channel:NAME]` settings, logging and web
  pages keep working with one name. `channels.kind`: the public default
  key = `public`, an own key = `private`.
- **The group's own channel** (owner, 29.23) is the bot's home on
  Meshtastic: logged and playback as for MeshCore channels; answers
  only if an owner turns `answer` on for it.
- **A public channel** (public default key), if the radio has one:
  **listen only**. `logged` count-only (no text kept) until an owner
  turns text logging on; **no answers and no posts, ever**: `post`,
  web posting and `answer` are refused for a public-key channel in the
  code, whatever the settings say.
- **Keys** of private Meshtastic channels go in `secrets/` like MeshCore
  ones (never printed, never in git); `addchan` over the mesh with a QR
  for the app (the `add_channel.py` rule: filter the QR from any output).
- **Never mirrored** to MeshCore channels (rule 1).

### 29.14 Federation (several bots)

- **People** with `mt:` addresses are group-wide like everyone (spec 23.4):
  role, name, profile, tags. The pinned key travels with the person
  (`person.set` field `mt_key`), so every bot knows the right key.
- **Who can reach them:** only bots with a Meshtastic radio in range.
  `group_heard.how` gets `meshtastic`. The rule "the bot that heard them
  last delivers" (rooms, relays, hand-over) then works unchanged: a
  Sideband person on Two relaying `@Alice` (Meshtastic) has it delivered
  by Zero, which heard Alice.
- **Data volume:** `mt_nodes` stays per bot (not group-wide); only
  known people and their heard rows travel. `[federation]
  sync_bytes_per_min` unchanged; the load test (`test_load`) gets
  Meshtastic people added.
- **Peers outside the group** (fedrooms, HEARD, ROLE): carry `mt:`
  addresses as opaque strings; an older peer ignores what it doesn't
  understand.
- **Roll-out order:** every bot of the group gets the v29 code (and
  restarts) **before** any bot turns on a Meshtastic radio, so nobody
  drops an `mt:` change (the CLAUDE.md gotcha about new group setting
  topics applies to the new `[meshtastic]` group settings too).
- **Channels** are never forwarded between bots (unchanged).

### 29.15 Database: schema v29

State DB (`db/state_v29.sql`, run by the listener as every migration):

| Change | How | Why |
|---|---|---|
| `radios.kind` `meshcore`/`meshtastic`, `radios.port` may be `tcp:HOST` | ADD COLUMN, default `meshcore` | Two radios of two kinds; channels hang off `radio_id` |
| `users.kind` allows `meshtastic`; new `users.mt_id` (`!a1b2c3d4`, UNIQUE), `mt_key` (64 hex), `mt_key_at`, `mt_short`; `users.addr` becomes `COALESCE(pubkey, 'lxmf:' \|\| lxmf_hash, 'mt:' \|\| mt_id)` and the CHECK "some identity" includes `mt_id` | **Table rebuild** (a CHECK and a generated column can't be changed in place) | A third kind of person |
| `deliveries.transport` allows `meshtastic`; new `deliveries.mt_row` | **Table rebuild** | A third transport; the `mt_queue` row carrying it |
| `group_heard.how` allows `meshtastic` | **Table rebuild** (small) | The group knows who can reach a Meshtastic person |
| **`mt_queue`** (new): `dir` in/out, `kind` text/chan/pos/node/tele/ack, `node` (`!id`), `name`, `channel`, `text`, `packet_id` (UNIQUE for in: duplicates ignored), `pki`, `hops`, `snr`, `rssi`, `reply_to`, `state` (in: new/taken/done/timeout; out: new/sending/delivered/failed), `error` (the NAK reason), `created`, `updated` | CREATE | The meeting table, as `lxmf_queue` |
| **`mt_nodes`** (new): `num`, `id`, `long_name`, `short_name`, `hw`, `role`, `key`, `last_heard`, `hops`, `snr`, `rssi`, `via_mqtt`, `last_lat`, `last_lon`, `precision_m`, `battery`, `is_fav`, `want_fav` | CREATE | The radio's node database, mirrored (per bot, never group-wide) |
| `positions.source` new values, `positions.accuracy_m` | ADD COLUMN | 29.12 |
| Indexes | `users(mt_id)`, `mt_queue(dir, state, id)`, `mt_nodes(last_heard)` | |

Log DB: `events.transport` and `stats_daily` take `meshtastic` (no CHECK:
no change); new event kind `mt` for the service's own notes.

**The rebuilds are the riskiest part of the whole design.** `users` is
referenced by most tables and has triggers that mark group changes
(spec 23, v21-v27). The migration follows SQLite's 12-step procedure
(foreign keys off, new table, copy, drop, rename, **recreate every index
and trigger**, `foreign_key_check`, foreign keys on), in one transaction.
Before deploying: run it on **copies of all three bots' real databases**
from last night's backups (on the PC, `ROBOCORE_DATA` scratch), compare
row counts and `group_digest.py` before and after, then `--full` tests.
After deploying: the listener first (it migrates), then robocore-lxmf,
robocore-web, then robocore-mesht (CLAUDE.md order).

### 29.16 Settings

New topic **`[meshtastic]`** (per bot unless marked 🌐 group):

| Field | Default | Meaning |
|---|---|---|
| `enabled` | no | run the service's work (the unit is installed only where there's a radio) |
| `port` | (none) | `/dev/serial/by-id/...` or `tcp:HOST` |
| `owners` | (none) | owners' node ids; out of git |
| `answer_s` | 20 | the service answers "can't run commands" itself after this |
| `max_reply` | 200 | bytes per message |
| `send_gap_s` | 3 | at least this between sends to the radio |
| `reply_wait_ms` | 1500 | wait before answering a message just received |
| `airtime_s_per_10min` / `airtime_person_s_per_10min` | 60 / 20 | as `[delivery]` for MeshCore |
| `busy_pct` | 25 | channel use above this: non-urgent sends wait |
| `fav_days` / `fav_max` | 30 / 40 | favorites kept (29.9); also who the radio relays for |
| `min_precision_m` | 5000 | coarser positions are "area" only |
| `emoji` 🌐 | yes | STATREP balls over Meshtastic (no = letters) |
| `tell_owners` 🌐 | yes | owner notices to owners' Meshtastic nodes |
| `relay_pct` | 5 | relaying (CLIENT_BASE) above this share of an hour's airtime is a health-report problem |
| `export_day` | sun | the weekly export of the radio's settings and key (29.18) |
| `commands` 🌐 | (the list of 29.10) | `MT_COMMANDS` override, like the other command lists |

`[channel:NAME]` for Meshtastic channels: the usual fields plus `answer`
(no by default; impossible on a public key). `[radio] port` for MeshCore moves to
its `/dev/serial/by-id/` name at the same time (both radios on one Pi
must never swap).

### 29.17 Web pages

- **People, Person, Seen:** a 📡 MT badge (MESH-API's lesson) next to the
  MeshCore and Sideband ones; the person page shows node id, short name,
  key fingerprint and when it was pinned, hops/SNR/last heard, battery,
  favourite; **"Ask their radio now"** sends a position request.
- **Traffic and usage:** "Meshtastic in/out" series beside MeshCore and
  Sideband; relays by pair of networks (radio → Meshtastic, etc.).
- **Channels and rooms:** Meshtastic channels with their radio; recorded
  history for logged ones.
- **System:** a Meshtastic tile (connected, firmware, preset, nodes heard,
  channel use, our airtime, sends waiting, last error).
- **Settings:** the `[meshtastic]` topic, owners locked as now.
- **Landing page and help text:** "answers MeshCore radios, Sideband and
  Meshtastic".
- **Owner-only:** a Nodes page (the radio's node list, 29.10 `nodes`).

### 29.18 Operations

- **Service:** `systemd/robocore-mesht.service`, installer
  `systemd/install_mesht.sh` (unit, the passwordless `systemctl
  start|stop|restart robocore-mesht` sudo rule, logrotate for
  `logs/mesht.log`). Python package `meshtastic` pinned in a new
  `requirements-mesht.txt` (it pulls `bleak` for Bluetooth: harmless but
  large; installed only where needed).
- **udev / names:** both radios by `/dev/serial/by-id/`; `check_setup.sh`
  warns on `ttyACMn` in settings.
- **`setup_mt_radio.py`**: set region, preset, role, names, fixed
  position, MQTT and admin off, hop limit; print a summary (never the
  private key). Stop the service first.
- **Backups: weekly** (owner, 29.23). A cron job `robocore-mt-export`
  (Sundays 03:20, `[meshtastic] export_day`) stops robocore-mesht for
  about a minute, exports the radio's config with its private key to
  `secrets/mt_radio.yaml` (mode 600, newest only), starts the service
  again and logs to `logs/backup.log`. The 03:30 backup then carries
  it like the rest of `secrets/`, to the copies and to Mega. If the
  export fails the service is still restarted, and the owners are told.
  Restore with `meshtastic --configure`. `docs/rebuild-a-bot.md` gets
  "the Meshtastic radio"; robomenu gets "Export the Meshtastic radio
  now".
- **`check_setup.sh`, `check_live.sh`:** the service, the port, the
  radio answering, `mt_queue` not stuck.
- **Health report (spec 28):** per bot with a Meshtastic radio: service
  active, connected, nodes heard in 24 h, channel use and our airtime
  (max over the day), DMs not delivered, "key changed" events. Problems:
  radio not connected, channel use over `busy_pct` most of the day,
  sends stuck.
- **robomenu:** "Restart the Meshtastic service", "Meshtastic radio
  status" (`mt`), "Meshtastic nodes", the service log in "Show a log";
  `robomenu.md` gets the Meshtastic lines.
- **Firmware updates** of the Meshtastic radio: by the owner with the
  Meshtastic web flasher, after reading the release notes; then
  `setup_mt_radio.py --check`.

### 29.19 Security

| Threat | Answer |
|---|---|
| Someone claims an owner's node id | Owners only by private DM from the **pinned key** (29.7) |
| A node's key changes | Treated as a stranger until `mt trust` (owners told) |
| Commands injected over MQTT from the internet | `via_mqtt` ignored; radio `ignore_mqtt` on |
| Someone reads the bot's DMs | Private DMs are encrypted end to end by the firmware; channels only with the channel key |
| Remote admin of the bot's radio | Admin keys empty, `is_managed` off, DM shell off, Bluetooth off on USB |
| The bot spams a shared mesh | Quiet by default (rule 5), airtime budget, busy-channel delay, cooldowns, `send_gap_s` |
| Codes and passwords in logs | `mesht.log` and the log DB mask them like everything else (`robodb.mask_codes`, `redact`) |
| Channel keys, radio private key | In `secrets/` and backups only; never printed or committed |
| Positions | Shared only by the person's RoboCore setting (§26.11) |

### 29.20 Tests

**On the PC (suites, fake radio):**
- `tests/test_mesht.py`: a **fake Meshtastic interface** that publishes
  the library's events (text DM private/not, channel text, NodeInfo,
  position with precision, telemetry, routing ACK and each NAK) and
  records `sendText` calls, with the 2-second firmware rule enforced.
  Covers: `mesht_bot` rows (duplicates, MQTT ignored, own packets),
  node mirror, favorites, back-off; the listener's `handle_mt` (roles,
  guests, owner only by pinned key, key change, STATREP answers, rooms,
  relays across all three networks); the engine (one in flight, gap,
  reply wait, ACK/NAK handling, key request, parking/resume on any
  packet, budget, busy channel, 200-byte parts); positions (precision,
  only known people); channels (unique names, defaults).
- **Migration test** (full tier): a v28 database with people, deliveries,
  triggers and group rows upgraded to v29; every row, index and trigger
  still there; group changes still marked; `foreign_key_check` clean.
- `test_load` (full): Meshtastic people added to the busy week.
- Existing suites updated where they list kinds or transports.

**On the air** (new owner-tests rows): DM the bot from a Meshtastic phone;
guest vs allowed; owner commands from the owner's node and refused from
another node claiming its id (if a second radio can be set up so);
relay Meshtastic → MeshCore → Sideband and back; a room with members on
all three; STATREP from Meshtastic; `where NAME`; a node out of range
(parked, resumed when heard); the antenna check (29.5); a busy evening on
the local mesh (channel use, the bot staying polite).

### 29.21 Docs to update when built

Spec (this section: "As built"), HANDOFF (code map, §14-style "how it
works" section, settings, state), CLAUDE.md (the radio, the service, its
gotchas), README, user guide (Meshtastic users: what works, private DMs,
the 200-byte limit), rooms quick guide and card, command reference PDF
(`make_command_reference.py`: new commands, Meshtastic column), system
overview and its PDF, federation overview, locations, backups-and-sync,
new-pi-setup and rebuild-a-bot, testing guide (suite, counts),
owner-tests, robomenu.md, backlog (Done), SESSION_NOTES.

### 29.22 Build order (each step testable on its own)

| Step | What | Needs the radio? |
|---|---|---|
| **M0** | Owner: buy/flash the radio for **Zero**, decide USB or TCP, place antennas, get the group's channel URL; `setup_mt_radio.py` (CLIENT_BASE, the group's channel) | yes |
| **M1** | Schema v29 and the migration, tested on copies of the three real DBs; `users`/`deliveries` code paths accept the third kind (people.py, robodb, profiles, places, webauth, relay, statrep, webadmin, webstats: about 100 places that test "64 hex or lxmf:") | no |
| **M2** | `mesht_bot.py` read-only: connects, logs, mirrors `mt_nodes`, writes `mt_queue` in-rows; nothing answered | yes (fake on PC) |
| **M3** | Listener `handle_mt`: commands by DM, direct answers via `mt_queue` out, identity rules, `MT_COMMANDS`, `help` | yes |
| **M4** | Engine transport: relays, rooms, playback, receipts, STATREP, welcomes, codes; favorites; budgets | yes |
| **M5** | Positions and `where`; telemetry | yes |
| **M6** | Channels on the Meshtastic radio: logging, playback, `post`, web posting | yes |
| **M7** | Federation: `group_heard`, people with `mt:` across the group, delivery by the bot that heard them; load test | two bots, one radio |
| **M8** | Web pages (29.17) | no |
| **M9** | Operations (29.18): service install, checks, health report, robomenu, backups, docs | yes |
| **M10** | On-air tests with the owner (29.20) | yes |

M1 can start with no hardware. Deploy order per step: tests (`--full`
from M1 on), every bot's listener before anything uses the new kind.

### 29.23 The owner's answers (2026-12-13)

| # | Question | Answer | Where it changed the design |
|---|---|---|---|
| 1 | Which Pi, USB or TCP | **Zero.** USB or Wi-Fi radio: not decided yet (both designed) | 29.5, M0 |
| 2 | Which mesh; answer on a public channel? | **The group's own channel. Never answer on the public channel, though perhaps listen** | Rule 5, 29.5 (frequency trap), 29.13 |
| 3 | CLIENT or CLIENT_BASE | **CLIENT_BASE**, relaying for favourited people, "as long as it can still do everything it needs to" | 29.5, 29.9 (fewer favourites, relay share watched), 29.16 |
| 4 | STATREP emoji or letters | **Coloured** | 29.11, 29.16 |
| 5 | Owner notices to Meshtastic | **Yes**: "the owner of a different node might be a meshtastic user" | 29.11 (every owner on every network), 29.16 |
| 6 | Backups of the radio's key | **Weekly** | 29.18, 29.16 |
| 7 | Owners-and-STATREP-only lockdown | **No.** "But we might have an emergency lockdown that gives way lower message allocations to keep traffic low" | 29.25 (designed, optional) |
| 8 | Separate people until §24 | **Yes, separate.** "Linked identities may never be built. there are reasons for that." | 29.7 |

Still open: **USB or a Wi-Fi radio** on Zero (29.5), and whether to
build the low-traffic mode (29.25) with Meshtastic or on its own.

### 29.24 Reference material (on the PC, not in git)

`C:\Users\ka0pi\Documents\Dev\reference\` (outside the repo; shallow
clones, 2026-12-13):

| Folder | What | Commit |
|---|---|---|
| `meshtastic-python` | the Python library 2.7.11: `meshtastic/mesh_interface.py` (send, events), `serial_interface.py`, `tcp_interface.py`, `node.py` (settings, favorites) | c02cc55 |
| `meshtastic-protobufs` | the wire format: `meshtastic/mesh.proto` (MeshPacket, User, Routing errors, Position), `config.proto` (roles, LoRa, MQTT), `telemetry.proto`, `portnums.proto` | c850826 |
| `meshtastic-firmware` | the radio firmware: `src/mesh/PhoneAPI.cpp` (rate limits), `Router.cpp` (private DMs), `NextHopRouter.h` (retries), `RadioInterface.h` (sizes), `mesh-pb-constants.h` (node limits), `src/modules/` (ReplyBot, StoreForward, NodeInfo, Position) | 1620563 |
| `bots/meshing-around` | Meshtastic bot and BBS (SpudGunMan) | |
| `bots/TC2-BBS-mesh` | Meshtastic BBS | |
| `bots/meshcore-bot` | MeshCore bot (agessaman) | |
| `bots/mcbot` | MeshCore bot framework | |
| `bots/mesh-api` | Meshtastic + MeshCore router | |
| `bots/hops` | Meshtastic dot-command bot | |

Refresh with `git -C <folder> pull` when a build step starts, and note
the new commit here.

### 29.25 Low-traffic mode (designed, optional; the owner's "might have")

From answer 7: not a lockdown of who may use the bot, but **much smaller
message allowances** in an emergency, to keep the air clear. It applies
to **both radios** (MeshCore and Meshtastic) and doesn't need Meshtastic
to exist, so it can be built before, with or after §29. Sideband (over
the internet) is not limited by it.

- **Switch:** owner command `traffic low` / `traffic normal`, and a
  switch on the web System page. Group setting 🌐 `[traffic] mode`, so
  the whole group goes quiet together. Logged with who did it; owners
  told on every network; it stays on until an owner turns it off (no
  timer: an emergency decides its own length).
- **What changes while it's on** (all settings in `[traffic]`):
  - Every airtime budget (`[delivery]`, `[meshtastic]`) is multiplied
    by `low_factor` (0.25), the per-person ones too.
  - Non-urgent sends wait until it's off: room posts to people who
    aren't owners, playback (`last`, `days`) over the radio, summaries,
    news, welcome messages, location answers longer than one line.
  - Guests get no answers over the radio (Sideband still answers).
  - Replies are cut at one message (no `(1/3)` parts); the cut says
    "more on the web or Sideband".
- **Always goes**, whatever the budget: STATREP reports, the STATREP
  call and alerts, owner commands and their replies, owner notices,
  relays marked urgent (`@name !text`, a new mark; plain relays wait
  their turn in the smaller budget).
- **Status and health report** show "LOW TRAFFIC since 14:20 (by
  RadioManAlpha)" at the top.
- **Tests:** budgets scaled, the always-go list passing an empty budget,
  waiting sends released in order when it's turned off, the group
  setting reaching every bot.

