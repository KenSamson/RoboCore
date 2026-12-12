# Federation: how the bots work together (overview)

RoboCore runs as several bots that act as **one system**. Today that's
three bots in the group **RoboCore-Fed0**: **One** (the only radio),
**Two** and **Zero** (no radios yet, LXMF only). This page is the
overview: what federation covers, how it works, and where the details
are. State as of 2026-12-12.

More detail: [backups-and-sync.md](backups-and-sync.md) (the daily sync
and how to check it), spec §10 (federation) and §23 (one system per
group), [federation-build.md](federation-build.md) (build log, design as
built, gotchas: read it before changing federation code), HANDOFF §15
(code-level notes), [system-overview.md](system-overview.md) (diagrams
and the FAQ).

---

## The idea in one paragraph

People drive around and talk to whichever bot is near, by radio or by
Sideband. Nobody should have to know which Pi someone "belongs" to. So
every bot of a group holds the same people, profiles, STATREPs, rooms,
web accounts and group settings, and any bot can answer any question.
What only one bot can do (send over **its** radio) is done by the bot
that last heard that person. Bots talk to each other over **LXMF**
(Reticulum), never by bridging radio packets.

## Two levels: peers and groups

- **Peers** are bots that know each other: each adds the other with
  `peer add TAG <LXMF address>` (owners; both sides; addresses stay out
  of git). A peer is up while its 10-minute heartbeat (PING/PONG)
  arrives, down after 3 missed. Anything from a non-peer is dropped and
  logged. Peering is a full mesh of pairs; bots never forward for each
  other (Reticulum does the routing).
- **A group** is peers that share everything (schema v18, backlog B1):
  `[federation] group` name plus a random `group_id`. A new bot joins its
  peer's group automatically; a peer in another group is refused. All
  three bots are in RoboCore-Fed0. Peers outside your group (none today)
  only get the older, narrower message types (roles, heard, relays,
  federated rooms).

## What federation covers

| Area | What happens | How |
|---|---|---|
| **People** | roles, tags, names, aliases, share, receipts, group owners: the same on every bot | `people.py`, last change wins per field |
| **Owners** | Pi owners (`[bot] allowed_senders`) are per bot; **group owners** (`group owner add`) are owners on every bot except a few Pi-only commands | `people.py` |
| **Profiles** | every field and its visibility; the profile field list | group layer (`user_info`, settings) |
| **STATREPs** | every report, who's expected, the questions, the call time | group layer (`statrep`, `statrep_expect`); report numbers #N are each bot's own |
| **Rooms** | rooms, members, bans, posts, read positions: all rooms are group-wide | `grouprooms.py` |
| **Room delivery** | exactly one bot sends each post to each member: **the bot that heard that person last** (none heard: the bot where it was posted). Sideband members get it over LXMF; radio members from a bot with a radio that heard them | `grouprooms.deliverer_here`, `fanout`, catch-up every minute |
| **Relays** (`@name text`) | the message goes to the bot that heard the person most recently, which delivers by its radio; receipts and `re` work across bots; LXMF people are sent from the bot where it was written | `federation.route()`, DM type, `hand_over()` |
| **Who heard whom** | each bot's "I heard X at T, by radio/Sideband" (at most every 30 min per person), with that bot's newest position of X when `share_places` is on; **a newer position goes at once** when X moved more than `[places] same_m`, else at most every `[places] share_min` (5 min) (owner 2026-12-12) | `groupheard.py` |
| **Web accounts** | one account works on every bot's web pages (username, password hash, state, lock); sessions and codes stay per site | `groupweb.py` |
| **Web sign-in codes** | the code goes by whatever reaches the person: Sideband from here, a radio through the bot that heard it | `webauth.notify` |
| **Owner notices** | to every owner's Sideband, and to an owner's radio through the bot that heard it (marked `[Zero] ...`) | `tell_owners` → `webauth.notify` |
| **News** | posts, info pages, the intro | `news.py` (kind `news`) |
| **Group settings** | everything in `groupsettings.GROUP` (`[statrep]`, `[room:*]`, `[places]`, web policy, command lists, federation sharing/audit...) | triggers on the config table |

**Not shared (per bot):** its radio and **channels** (a channel is a
radio slot; it never reaches Sideband and isn't copied between bots),
its Pi owners, its delivery queue, its web address and tunnel, its logs,
its backups, its position **history** (only each person's newest
position travels, see [locations.md](locations.md)).

## How it works underneath

1. **Transport:** bot-to-bot messages are LXMF messages with the title
   `robocore/1` and JSON content (`{"v":1,"id","ts","from","t",...}`).
   The listener writes them to `fed_out` and `lxmf_queue` (kind `fed`);
   `robocore-lxmf` sends and receives them. Retries every `retry_min`
   (5) while a peer is down, at once when it's heard again; expire after
   `ttl_days` (7); duplicates dropped (`fed_seen`). At home One and Two
   use a direct TCP link on the LAN; public Reticulum nodes otherwise.
2. **The group layer** (backlog B3, F1-F9, v1.0.0): every shared change
   goes into a **change log** with its origin bot and time; bots **pull**
   what they lack with SYNC/CHANGES on each heartbeat; the receiver
   applies **last change wins**. Changes are refused while the clock
   isn't synced. See [backups-and-sync.md](backups-and-sync.md).
3. **Nightly audit** at 04:00 between every pair: digests per area, then
   repair; a **full sync** monthly or when a bot was away too long.
   Owners are told only on failure or a big repair.
4. **Older message types** (still used with peers outside the group, and
   for some cross-bot jobs): HELLO, PING/PONG, ROLE/ROLES, HEARD, DM
   (relays and receipts), ROOM_* (federated rooms of the first design).

## The radio rule

A bot sends over its radio only to people **its radio heard** within
`[federation] near_h` (24 h). Someone not heard lately is parked there,
and their waiting messages are **handed over** to the bot that did hear
them. That's why a bot without a radio still "delivers" to radio people:
it passes the job to One.

## Checking it

- `group_digest.py` on every bot: identical = in agreement (wait 5 min
  after a change).
- `peers` (mesh, owners): who's up. `sync`, `sync audit PEER`,
  `sync full PEER`.
- `bash check_live.sh`: services, peers, queues.
- `lxmf_queue` rows stuck in `sending`: see backups-and-sync.md.

## Adding a bot

[new-pi-setup.md](new-pi-setup.md) (set up a Pi, `peer add` both ways,
it joins the group and gets a full sync); [rebuild-a-bot.md](rebuild-a-bot.md)
for a wiped or replaced one.

## Not built (designed or asked)

- Linked identities (spec §24: one person with a radio and a phone;
  **don't build yet**). Until then RadioManAlpha and RadioManAlpha_p
  are two people on every bot.
- `where` measured from you, `where bot` (spec §26, approved).
- Partner peers run by other people (spec §22.12, X4).
- F10 health module (backlog).
