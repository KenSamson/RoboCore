# RoboCore system overview

How MeshCore, Reticulum (LXMF) and several RoboCore bots fit together, so
that someone on a MeshCore radio near one Pi and someone on Sideband
talking to another Pi can message each other, share rooms, and have
messages **wait for them** when they're out of reach.

Printable version with pictures: [RoboCore-overview.pdf](RoboCore-overview.pdf)
(built by `make_overview_pdf.py`).

**Three ways to talk:**

| You want to... | Send to your bot | Crosses to the other bot and network? |
|---|---|---|
| reach one person | `@NAME text`, answer with `re text` | yes: the bot that heard them last delivers it; waits up to 7 days |
| talk as a group | `join net@Two`, `use net@Two`, then plain text (or `>net@Two text`) | yes, if the room's owner shared it (`rset ROOM federate yes`) |
| a quick call to radios nearby | post in the channel in your MeshCore app; replay with `last #test 20` | no: a channel stays on its own mesh |

State as of 2026-12-09 22:30. What's verified on air and what isn't is
marked. Deeper detail: [HANDOFF.md](../HANDOFF.md) §11–§15,
[federation-build.md](federation-build.md), the spec
[robocore-spec.md](robocore-spec.md) §6–§10.

---

## 1. The pieces

```mermaid
flowchart LR
  subgraph PiOne["RoboCore-One (Pi)"]
    R1[MeshCore radio<br/>USB] --- L1[robocore-listener<br/>commands, rooms, relay,<br/>delivery engine, federation]
    L1 --- DB1[(robocore.db)]
    DB1 --- X1[robocore-lxmf<br/>LXMF bot]
    X1 --- N1[rnsd]
  end
  subgraph PiTwo["RoboCore-Two (Pi)"]
    R2[MeshCore radio<br/>not yet] -.- L2[robocore-listener]
    L2 --- DB2[(robocore.db)]
    DB2 --- X2[robocore-lxmf]
    X2 --- N2[rnsd]
  end
  Ann((Ann<br/>MeshCore radio)) -- LoRa DMs --- R1
  Bob((Bob<br/>Sideband phone)) -- LXMF over the internet --- N2
  N1 == "Reticulum (internet)<br/>LXMF robocore/1 between bots" === N2
  Bob -. "LXMF (any bot can reach him)" .- N1
```

Each Pi runs the same three services:

| Service | Owns | Talks through |
|---|---|---|
| `robocore-listener` | the MeshCore radio, every command, roles, rooms, relays, the **delivery engine** (the queue that waits for people), and **federation** | the radio; the database |
| `robocore-lxmf` (`lxmf_bot.py`) | the bot's Reticulum identity and LXMF address | `rnsd`; the `lxmf_queue` table |
| `rnsd` | Reticulum itself (shared instance, transport off) | the internet (and later Reticulum radios) |

The listener and the LXMF bot never call each other: they meet in the
database (`lxmf_queue`: `in` rows from people and bots, `out` rows to
send). Each Pi has **its own database**: people, rooms and queues are
per bot, and federation (section 4) keeps the bots in step.

## 2. Two kinds of people

| | MeshCore person (Ann) | LXMF person (Bob) |
|---|---|---|
| Identity | radio public key (64 hex) | LXMF address (32 hex), stored as `lxmf:<hash>` |
| Reaches a bot by | LoRa DM to that bot's radio | LXMF from Sideband/MeshChat to that bot's address |
| "Near" a bot means | **that bot's radio heard them** (advert or DM) | nothing: LXMF goes over the internet, so **any bot** can reach Bob |
| Size limit | ~150 bytes per DM: long text is split into numbered parts `(1/3)` | none: playback and long text arrive as one message |
| Commands | all | all but `verify` |
| Rights | `users.role` (guest / user / admin / blocked) + owners in settings | the same table; owners from `[lxmf] owner_address` / `owners` |

To a bot, Ann's radio and Ann's Sideband are **two different people**
(two keys), each with their own rights, rooms and current room.

## 2b. From guest to user

Nobody signs up; **an owner lets people in.** Step by step:

```mermaid
flowchart LR
  A["New person<br/>DMs a bot (MeshCore)<br/>or messages it (Sideband)"] --> B["guest<br/>info, help only<br/>(1 answer / 30 s)"]
  B -- "owner: allow NAME" --> C["user<br/>standard list:<br/>rooms, relay, playback,<br/>profile, ..."]
  B -- "owner: perms NAME cmd,cmd" --> D["user with<br/>their own list"]
  C -- "deny NAME" --> B
  C -- "block NAME" --> E["blocked<br/>ignored"]
  D -- "perms NAME default" --> C
  E -- "deny NAME" --> B
```

1. **Be heard.** The person DMs any bot (`help` is enough) from their
   MeshCore radio, or messages a bot's LXMF address from Sideband. The
   bot records them as a **guest**: `info` and `help` answer, nothing
   else (and nothing at all for other commands, to save airtime).
   MeshCore people should send an **advert** too, so the bot has their
   full key.
2. **The owner allows them.** An owner (RadioManAlpha on MeshCore, or the
   owner's Sideband address) sends `allow NAME` to the bot that heard
   them. NAME is their radio's advert name or their Sideband name, the
   start of it, or a key prefix; the bot lists matches if it's unsure.
   They're now a **user**: the standard list (`[bot] user_commands`):
   rooms, `@name` relays, `re`, receipts, `last`/`days`, profiles, ...
   The bot sends them a **welcome** (over their own network) saying what
   they can do.
3. **Optional, finer control:** `perms NAME cmd,cmd,...` gives them
   exactly those commands (plus `info`, `help`); `perms NAME default` goes
   back to the standard list; `deny NAME` makes them a guest again;
   `block NAME` makes every bot ignore them. `users` lists who's allowed
   and blocked.
4. **Across bots (federation):** the role **travels**. Allowed (or
   blocked) on RoboCore-Two means the same on RoboCore-One within a
   heartbeat or so, and their name becomes known there, so people on One
   can `@` them. Each bot keeps its **own owners**, and a `perms` command
   list stays on the bot where it was set (only the role travels).
   If two owners disagree, the **latest change wins**.
5. **Two networks, two people.** Ann's MeshCore radio and Ann's Sideband
   are separate entries: allow each one (`allow Ann`,
   `allow Ann_p`).

What it takes from the person: one message to a bot (plus an advert on
MeshCore). What it takes from the owner: one `allow`. No passwords, no
forms. A room or a private channel can still ask for its own password
on top (`join lobby <pw>`).

**Not built:** self sign-up. The setting `[users] open_signup` (default
`no`) is reserved for it; the idea is that "yes" would let anyone use
relays and rooms without being allowed first. It would need limits
(per-hour relay caps already exist) and probably an owner notice ("new
user Ann joined") before turning it on. There's also an `admin` role in
the database (meant for helpers who can allow people but not change the
bot); no command grants it yet.

## 3. Waiting for people who are away (one bot)

Everything a bot sends to a person (relays, room posts, playback, notes)
goes through its **delivery engine**: one queue per person, in order,
each message acknowledged.

```mermaid
stateDiagram-v2
  [*] --> queued
  queued --> inflight: sent
  inflight --> acked: ACK (MeshCore) / delivered (LXMF)
  inflight --> parked: no ACK after DM + flood (MeshCore) / direct send failed (LXMF)
  parked --> queued: heard again
  parked --> expired: 7 days (rooms 15)
  acked --> [*]
```

- **MeshCore:** the radio is only used for people **this radio heard
  within the last 24 h** (a DM, an advert or an ACK; `[federation]
  near_h`, since 2026-12-10). Anyone else is parked straight away, with
  no airtime spent. For those it does send to: DM, resend, flood resend;
  no ACK → the person is **parked**. Everything for them waits on the Pi. When this bot's radio
  **hears them again (an advert or a DM)**, their queue resumes, oldest
  first; late messages carry the time they were sent (`12/9 4:20p ...`).
- **LXMF:** sent **direct only** (never left at a propagation node, by
  the owner's rule); a failed send parks the person. They resume when
  they **message the bot or their app announces** (lxmf_bot hears the
  announce). A bot that doesn't know Bob's key yet asks Reticulum for it
  and parks until the announce arrives.
- The sender of a relay is told **once** when it's held ("Bob is away:
  your message waits...") and when it finally gets through.
- Rooms: each member has a place (`last_delivered_seq`); a parked member
  gets the missed posts when they're back, and someone who left and
  re-joins is caught up.

## 4. Federation: several bots acting as one

Bots peer with each other explicitly (`peer add TAG <address>` on both).
They talk over **LXMF** (title `robocore/1`, a small JSON message per
event), direct only, and keep a per-peer outbox: a message to a bot
that's down **waits** and goes when the bot is seen again (heartbeat
PING every 10 min; `peers` shows up/DOWN).

What the bots share:

| Shared | How |
|---|---|
| **People** | roles, names, aliases, tags, profiles: the group's; the latest change wins; Pi owners stay per bot, group owners are owners everywhere |
| **Who is near whom** | each bot's "my radio heard Ann at 22:05" (at most every 30 min per person), with the place if `share_places`; a newer place goes sooner (a move at once, else every `[places] share_min`, 5 min); peers outside the group get `HEARD` |
| **Relays** | `@name` goes to the bot that heard that person **most recently** (its radio, a peer's radio, or the bot their last relay came from); notes come back; `re` works back |
| **Rooms** | in a group, every room, member, post, ban and read position is on every bot; one bot delivers each post (whoever heard the person last). Peers outside the group: only rooms shared with `rset ROOM federate yes` |
| **STATREPs, settings, web logins** | the group's; one password works on every bot's pages |
| **Channels** | **not shared** (see section 6) |

The rule behind it (owner, spec §10.1): **identity is shared,
reachability is local.** A bot only uses its radio for someone its radio
heard; no bot floods for someone who isn't near it. LXMF people are
reached over the internet, so the bot that has the message sends it
itself.

**Federation group.** The bots that peer form one named group
(RoboCore-Fed0 for One and Two), with a random id they compare on every
HELLO. A new bot with no group joins the group of the bot it peers with;
a bot already in another group is refused at both ends (its owners and
ours are told), so two separate federations can't be joined by
accident. The owner sees and sets the group with `group` or on the web
System page.

**One system per group** (spec §23, built 2026-12-11): everything above
marked "the group's" is kept the same on every bot. Each change goes to
the others at once over the **change log** (it waits while a bot is
down); each night every pair **audits** (compares and repairs); once a
month each bot does a **full sync** (copies everything from another),
and a bot does no audits without one in the last 30 days. A new or
rebuilt bot does its full sync first, with the change log held back
meanwhile: [rebuild-a-bot.md](rebuild-a-bot.md).

### 4b. When someone moves between bots

Which bot's radio sends to a MeshCore person is decided per message, by
**who heard them last** (the bot's own radio, a peer's `HEARD` report, or
the bot their last relay came through). LXMF people are always sent to
directly by the bot that has the message.

Ann is in a room at Two, and One heard her last:

1. A post comes; Two hands it to One (`ROOM_DELIVER`); One's radio sends it.
2. Ann has gone out of One's range: no ACK. One retries, floods once,
   then **parks** her (about 90 s) and holds the post.
3. Later Two's radio hears her (advert or DM). Two tells One (`HEARD`).
4. One sees she's parked there **and** Two heard her more recently, so it
   **hands everything waiting for her to Two** (room posts, `@` relays,
   receipts; oldest first, each keeping its original time) and cancels
   its own copies. Two's radio delivers them.

Nothing waits on One for her to come back, and it works both ways. Limits:

- One only hands over once it has **parked** her; while it's still
  trying (the first ~90 s) it keeps its chance.
- Command answers and `last` playbacks aren't handed over (ask again).
- `HEARD` about the same person goes out at most every 30 min, so a
  handover can wait until the next report.
- **Channels are never handed over or forwarded**: a channel post is one
  broadcast that every radio in range hears by itself.

Room membership, passwords and bans are the group's: every bot of the
group holds them, so joining works the same on any bot. (For a peer
outside the group a shared room still lives on its home bot, and
joining from there asks the home bot.)

## 5. The scenario: Ann (MeshCore near One) and Bob (Sideband via Two)

### Bob → Ann

```mermaid
sequenceDiagram
  participant Bob as Bob (Sideband)
  participant Two as RoboCore-Two
  participant One as RoboCore-One
  participant Ann as Ann (MeshCore)
  Note over One,Two: earlier: One's radio heard Ann -> HEARD to Two
  Bob->>Two: LXMF "@Ann are you on?"
  Two->>Two: route(Ann): heard by One
  Two->>One: DM {to Ann, "[Bob] are you on?"} (waits if One is down)
  One->>Ann: MeshCore DM "[Bob] are you on?"
  alt Ann out of range
    One->>One: no ACK -> Ann parked (waits up to 7 days)
    One->>Two: receipt "Ann is away: your message waits..."
    Two->>Bob: LXMF note
    Ann-->>One: later: advert or DM (heard again)
    One->>Ann: "12/9 10:41p [Bob] are you on?"
    One->>Two: receipt "Delivered to Ann ... (was held)"
    Two->>Bob: LXMF note
  else Ann in range
    Ann-->>One: ACK
  end
  Ann->>One: "re yes, 7pm"
  One->>Bob: LXMF "[Ann] yes, 7pm" (direct: LXMF people are reached from here)
```

### Ann → Bob

Ann DMs One: `@Bob hi`. Bob is an LXMF person, so **One sends it
itself**, straight over LXMF; Two isn't involved. If Bob's phone is off,
the direct send fails, Bob is parked on One, and the message goes when
Bob's Sideband announces or Bob messages One. Ann gets the "away" and
"delivered" notes over MeshCore.

**One knows who "Bob" is** as soon as Bob has messaged *any* bot: the
bot they messaged tells its peers their name (`HEARD`, fixed 2026-12-10), so
`@Bob` works on One even if Bob only ever talked to Two.

### A shared room

```mermaid
sequenceDiagram
  participant Bob as Bob (Sideband)
  participant Two as RoboCore-Two
  participant One as RoboCore-One (home of lobby)
  participant Ann as Ann (MeshCore)
  Note over One: owner: rset lobby federate yes
  One->>Two: ROOM_OFFER lobby  (Two lists "lobby@One")
  Bob->>Two: join lobby
  Two->>One: ROOM_CMD join (Bob)
  One->>Two: receipt "You're in lobby (2 members)"
  Two->>Bob: LXMF answer
  Bob->>Two: >lobby hello all
  Two->>One: ROOM_CMD post
  One->>One: stored as lobby #7
  One->>Ann: MeshCore DM "[lobby] Bob: hello all" (parks if away)
  Ann->>One: >lobby hi Bob
  One->>Bob: LXMF "[lobby] Ann: hi Bob" (direct; parks if Bob is offline)
  Note over Two: posts sent through Two to its MeshCore people are labelled [lobby@One]
```

- The **home bot** (One) is the only authority: members, post numbers,
  passwords, bans, read-only.
- People on other bots use the room by name (`lobby`, or `lobby@One` if
  they have a local room of the same name): `join`, `leave`,
  `>lobby text`, `use lobby` + plain text, `who lobby`. The home bot
  answers through their bot.
- Fan-out: members near another bot's radio (MeshCore people heard by
  Two) get posts **through that bot** (one `ROOM_DELIVER` per bot, which
  then queues and parks per person); everyone else, including all LXMF
  members, gets them from the home bot.
- Waiting: each member's copy is queued and parked separately, so Ann
  being away never holds up Bob, and the other way round.

## 6. Channels

MeshCore **channels** (Public, #test, Geeks) are radio broadcasts on one
bot's mesh. Today:

- The bot **logs** them (if `logged`) and anyone allowed can **play them
  back** by DM, from either network: `last #test 20`, `days #test 2`
  (one message over LXMF, numbered DMs over MeshCore).
- LXMF people can't post into a channel over LXMF or follow it live;
  signed in on the web pages they can read a channel (as `last`) and,
  where an owner allowed it, post to it (the bot's radio sends
  `Name (web): text`).
- **Channel federation is not built.** The design (spec §9, phase 5) is
  a **link** per channel, opt-in and off by default: text heard on
  `fam` at one bot is re-posted on `fam` at the other as `[alice@One]
  text`, best effort (channels have no ACKs), with loop protection, and
  only between bots on **different** RF meshes (on the same mesh both
  bots hear the channel already). Rooms are the federated, store-and-
  forward way to talk as a group; channels stay local.

## 6b. The web pages (RoboCore-One, home network)

`robocore-web` (Flask + Gunicorn, port 8080) runs beside the listener
on RoboCore-One: on the home network at `http://RoboCore-One.local:8080`,
and from the internet through a **Cloudflare Tunnel** (two hostnames: a
public one for the board and members' sign-in, and an owners' one behind
Cloudflare Access; docs/cloudflare-setup.md). It shares `robocore.db`
with the listener and never touches the radio: sign-in codes, posts and
other DMs are queued and the listener sends them (LoRa or LXMF).

```
browser (home LAN) --HTTP--> robocore-web --> robocore.db <-- robocore-listener --DM--> radio / Sideband
```

- **Anyone, no sign-in:** the Board (everyone's colour), and Send a
  STATREP (a name the bot knows is asked to sign in; others are saved
  as *web, not verified*).
- **Signed in** (owner sends `webinvite NAME`; password + a code by DM):
  Me, Profile, Send a STATREP, My STATREPs, and **💬 Talk** (users and
  owners): read rooms and channels as `last` gives them, post to rooms
  (`[room] Name (web): text`) and to channels where an owner allowed it,
  join and leave rooms. Each request is run by the listener exactly as
  the mesh command would be. Shared rooms on another bot show the last
  50 posts this bot passed on to you.
- **Owners and the `statrep` tag:** Matrix, Reports in, Review (link web
  names to people).
- **Owners:** People, Seen, Traffic and usage, Channels and rooms
  (recorded history of logged ones only; record on/off), System,
  Settings, Audit, Fields; delete web spam.

Owner actions on the web follow the mesh commands' rules and are logged
with who did them. Details: user guide §7b, spec §22.

## 7. Status

| | |
|---|---|
| MeshCore commands, rooms, relay, parking | built, verified on air |
| LXMF commands, LXMF people in rooms and relays, MeshCore ⇄ LXMF relay | built, verified on air (2026-12-09 21:14–21:19) |
| LXMF direct only + announce resumes a parked person | built, tests pass; not yet seen on air |
| Long relays / posts split into numbered parts | built, tests pass; not yet seen on air |
| Federation: peers, heartbeat, up/down | built, **verified on air** (One ⇄ Two, 22:07) |
| One system per group: people, profiles, STATREPs, settings, rooms, web logins, who heard whom | built 2026-12-11; merged on air (One and Two); load test: 100 people, a busy week, a wiped bot rebuilt |
| Federation: roles, HEARD, relay via a peer, receipts back | built, tests pass; **on-air test 2026-12-10** |
| Federated rooms | built, tests pass; **on-air test 2026-12-10**. Delivery *through* a peer to its MeshCore people needs RoboCore-Two's radio |
| Web pages: sign-in by mesh code, profiles, STATREPs (also signed out), owners' pages | built, verified on One (2026-12-10) |
| Web pages from outside (Cloudflare Tunnel; Access for owners) | built, verified from a phone off Wi-Fi (2026-12-10) |
| Talk from the web: rooms, channels, join/leave | built; room post and #test channel post verified on air (2026-12-10); join/leave not yet tried |
| One ⇄ Two direct over the home network (TCP, wlan0:4242) | built, verified 1 hop each way (2026-12-10) |
| Handover when someone moves to the other bot | built, tests pass; needs RoboCore-Two's radio to see on air |
| Channel links (federated channels) | **not built** (spec §9) |

Known gaps (also in [federation-build.md](federation-build.md)):

- Built 2026-12-10 (not yet on air): waiting messages move to the bot
  that hears the person; `mute`, `last`/`days`, catch-up and room admin
  (room owners only) from another bot; post summaries from each bot.
- Ann's radio and Ann's Sideband are two people; linking them into one
  person (sending to the device heard last) is designed (spec §24), not built.

## 8. FAQ

**How does a bot know who someone is?**
By their cryptographic identity, never their name. Each person's record is keyed by **addr**: a MeshCore radio's public key (64 hex, Ed25519), or **lxmf:** plus the LXMF address (32 hex, a hash of their Reticulum identity) for Sideband. Messages on both networks are signed and encrypted with these keys, so copying someone's name doesn't make you them. Federation uses the same keys, so every bot in the group agrees on who is who.

**Does MeshCore have something like the LXMF address?**
Yes: the radio's public key. A direct message carries only its first 6 bytes; the bot looks up the full key in the radio's contacts, which fill in when the person's radio sends an advert. That's why someone brand new is sometimes asked to send an advert first.

**What happens when someone renames their radio or Sideband profile?**
Nothing changes but the label. The bot updates the name on the same record; role, tags, profile, STATREPs and web account stay with them.

**Are my radio and my phone one person?**
No: two. RadioManAlpha (radio) and RadioManAlpha_p (Sideband) are separate people in the bot. That's the owner's choice for now (2026-12-11). Linking a radio and a phone into one person is designed (spec §24: messages go to whichever device was heard last) but not built.

**What if someone gets a new phone or radio?**
The identity lives on the device. A new phone or a Sideband reinstall without restoring its identity, or a radio reflashed with a new key or replaced, shows up as a new person. The old record keeps its history; role, tags and web account have to be moved over by hand.

**How is a web account linked to someone's radio or Sideband?**
It is born attached; it is never linked afterwards. (1) The person reaches any bot of the group first (a DM, an advert, or a Sideband message such as **help**); that makes their record, shared with the other bots. (2) An owner sends **webinvite NAME** (or Invite on the web Person page): the account is made on that record. (3) The setup code goes to that radio or Sideband; typing it in proves they hold the device, then they pick a username and password. (4) Every later sign-in is the password plus a code sent to the same device. **webinvite** for a name no bot has heard says it doesn't know them.

**What about someone with no radio and no Sideband?**
They can send a STATREP on the web without an account; it shows as *Name (web, not verified)*, and an owner can link it to the real person on Review once they turn up on the mesh. They can't have a web account until then (accounts without a device: not planned).

**Who can see the full STATREPs from outside the home?**
Signed-in owners and people tagged **statrep** (net control), on the bot's public address (**[web] outside_detail**, on by default). Everyone else sees the board. Owner pages stay on the owners' address.

**What is shared by the whole group, and what belongs to one bot?**
Shared by every bot of the group (change it on any bot, the others follow within about a minute): people, roles and tags, profiles and the profile field list, STATREPs and the STATREP questions, rooms, web accounts, who heard whom, and the group settings. Per bot: its radio and channels, its owners (the Pi's owners), its delivery queue, and its web address and internet settings.

**Which bot should I message?**
Any of them: they give the same answers about the group. A bot without a radio still answers over Sideband; what it has to send to someone's radio it passes to the bot that heard that radio.

**What's the difference between a channel and a room?**
A **channel** (Public, #test, Geeks) is MeshCore radio only: a name and a key, and a message is **one broadcast** that any radio in range holding the key hears. Nothing is stored, resent or confirmed. A **room** is a group the bots keep: each post goes to **each member on their own**, by MeshCore DM to radio people and by LXMF to Sideband people, and waits up to 15 days for anyone who's away. For a group with Sideband people in it, or people who may be off the air, use a room; for open radio chatter, a channel (one packet, however many listen).

**Does a channel message reach Sideband people?**
No, never, from any bot. Channels exist only on MeshCore radios; the bots don't copy channel messages to LXMF. Sideband people can read a channel's log afterwards (**last #test 20**, **days #test 1**) from a bot that logs that channel, today only One.

**Which radio sends a channel message?**
Usually not a bot at all: when you type in a channel in the MeshCore app, **your own radio** broadcasts it and repeaters pass it on. A bot that has the channel only hears and logs it. A bot transmits on a channel in just two cases, a post from its web **Talk** page and an answer to **!info**, and then always from **its own radio**, on channels in that radio's slots.

**Are channels shared by the group like rooms are?**
No. Each bot's channels are the slots on its own radio: One having #test doesn't give Two or Zero #test. Each bot with a radio needs a channel added itself (**addchan #name**, or **add_channel.py** on the Pi for a private one). "Created on a bot" just means "on that bot's radio"; any radio holding the key is in the channel.

**Can a bot without a radio use channels?**
No. It can't join one (**addchan** needs the radio), and a channel post on its web Talk page fails with "The radio isn't connected right now"; it isn't handed to a bot that has a radio. It has no channel log either, since it never heard any. Today One is the only bot with a radio, so every channel message a bot sends comes from One.

**Who sees what in a STATREP?**
Everyone, even signed out: the board, each person's colour, few words and how long ago. Owners and people tagged **statrep** (net control): every answer, where it was sent from, who hasn't reported. Over the mesh nobody ever gets an exact position. Guests are marked *(guest)*; a STATREP sent on the web without signing in is marked *(web, not verified)*.

**Can someone send a STATREP without an account?**
Yes, on the web: at home always; from outside only while **[web] outside_anonymous** is on (capped at 30 a day per bot, 6 an hour per device). A name or callsign the bots already know is asked to sign in instead, so nobody can report as someone else. By radio or Sideband anyone can send **st g|y|r**.

**Why do the bot's Sideband replies look like its radio replies?**
Sideband shows no tabs and no coloured emoji, in a font where letters have different widths, so columns don't line up. Replies are plain lines, the same on both; over Sideband a long list comes as one message instead of several.

**Where do the bots' notices to owners go?**
To every owner's Sideband, and to an owner's radio by the bot's own radio, or, from a bot without one, through the bot that heard that radio, marked with where it came from (**[Zero] ...**). A sync only sends a notice when it fails or repairs a lot, so a quiet group sends none.

**How far is someone from me, and who can find me?**
Send **where NAME**: their newest position, and the distance and heading **from you** (from the device you asked from: your radio's or your phone's newest position), e.g. `2.3 km at 205 deg SW`, with how old each position is. Nothing is measured from a bot; **where bot** or **where One** gives a bot's position from you. Your location is **private by default**: nobody can find you, owners included, until you send **share location everyone** (any user) or **share location searchteam** (only people with the **searchteam** tag; owners have it), or set it on the web Profile page. **where** about yourself always works. Distances are in km or miles (a group setting).

**What happens when a bot is off or loses the internet?**
The others carry on. When it's back it catches up by itself (its peers' change logs, then an audit); messages waiting for people wait in the queue. Every bot is backed up nightly to another Pi, and Zero uploads all three, encrypted, to Mega.
