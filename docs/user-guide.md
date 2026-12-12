# RoboCore-One user guide

RoboCore-One is a MeshCore node run by a bot on a Raspberry Pi. It listens
on the mesh, answers a few commands, and keeps a log of its channels so
people can see later what was said. This guide covers:

1. [Adding the private channel **Geeks** to your MeshCore app](#1-adding-the-geeks-channel-owner) (owner)
2. [Sharing a private channel with someone else](#2-sharing-a-private-channel)
3. [A brand-new person, from nothing to using the bot and the channels](#3-a-brand-new-person-from-scratch)
4. [Permissions: who may use what, with examples](#4-permissions-owner) (owner)
5. [Channels, rooms and relayed messages: how they differ, and what happens when you're away](#5-channels-rooms-and-relayed-messages-which-is-which)
6. [Rooms: joining, posting, catching up, running them](#6-rooms)
7. [Messaging someone through the bot (relay)](#7-messaging-someone-through-the-bot-relay)
8. [Commands](#8-commands)
9. [What gets logged](#9-what-gets-logged)
10. [Troubleshooting](#10-troubleshooting)

"Boards" today means **channels**: Public, hashtag channels like `#test`,
and private ones like `Geeks`, plus **rooms** the bot keeps, where everyone
gets every post even if they were away (§6). §5 compares the three.

---

## 1. Adding the Geeks channel (owner)

**Geeks** is a *private* channel: only radios that have its secret key can
read or post in it. RoboCore-One has it (slot 2), it is **logged**, and its
description is "Conversations for geeks".

The secret was created on the Pi and saved in two owner-only files:

| File on the Pi | What it is |
|---|---|
| `~/RoboCore/secrets/Geeks.txt` | channel name, the 32-character secret, the share link, slot, date |
| `~/RoboCore/secrets/Geeks.png` | QR code of the share link, for the app to scan |

These never go in git, on the Public channel, or in a normal chat.

### Step 1 — copy the files to the PC

In PowerShell on the Windows PC:

```powershell
scp -r radiomanalpha@RoboCore-One.local:RoboCore/secrets $HOME\RoboCore-secrets
```

This copies the whole `secrets` folder to `C:\Users\<you>\RoboCore-secrets`
(run it again later to pick up new channels).

### Step 2 — add the channel in the MeshCore app

Easiest: **scan the QR code.**
1. Open `RoboCore-secrets\Geeks.png` on the PC screen (double-click it;
   zoom in if it's small).
2. In the MeshCore app on the phone, go to the channels list and tap the
   add (**+**) button, choose to add/join a **private** channel, and pick
   the option to **scan a QR code**.
3. Point the phone at the screen. The app fills in the name (`Geeks`) and
   the secret. Save.

Or **type it in**:
1. Open `RoboCore-secrets\Geeks.txt` in Notepad.
2. In the app, add a private channel and enter the name `Geeks` and the
   32-character secret from the `secret:` line exactly (letters `a`–`f`
   and digits only).

(The exact button names differ a little between app versions; what matters
is "private channel" + the QR code or the name and secret.)

### Step 3 — check it works

- Post `!info` in Geeks. Within a few seconds RoboCore-One answers in the
  channel: `Geeks: Conversations for geeks | logged: yes, text kept`.
- Or DM RoboCore-One `info Geeks`.
- On the Pi you can watch it live: `cd ~/RoboCore && ./watch_channel.py geeks`.

If `!info` gets no answer, the secret doesn't match (a typo), or the bot
answered another `!info` in that channel in the last 5 minutes.

### Step 4 — tidy up

After the phone has the channel, delete the copy on the PC if you don't
need it there (`RoboCore-secrets\Geeks.*`); the Pi keeps the originals.
Anyone who sees the QR or the secret can read Geeks forever.

---

## 2. Sharing a private channel

To let someone into Geeks:

- **Best:** in person, let them scan `Geeks.png` from your screen.
- **Otherwise:** send the share link (the `link:` line in `Geeks.txt`) or
  the QR image over something end-to-end encrypted (Signal, etc.). Never
  over the Public channel, email, or SMS.

Once they have it, they read and post in Geeks like anyone else, and their
posts are logged by RoboCore-One.

**How many people can be in it?** No limit. A MeshCore private channel
isn't a member list on any device — it's a shared key, and every radio
that has the key can read and post. The limits are elsewhere:

- **Each radio** has a fixed number of channel slots (RoboCore-One: 8; 3
  in use). That limits how many channels a radio can join, not how many
  people a channel has.
- **Airtime** is the practical limit: every post is one broadcast that all
  repeaters relay. A few dozen chatty people on one channel start to
  crowd a LoRa mesh.
- **The bot's radio** holds a fixed number of **contacts** (RoboCore-One:
  160). That only matters for things the bot does *by DM*, not for reading
  or logging the channel: the bot logs posts from anyone with the key,
  contact or not. The bot keeps some slots free by itself (see
  "The bot's contact list" in §8).

**Membership with the bot.** Holding the key lets someone read and post;
the bot doesn't know who holds it, because a DM only proves who someone
*is*. To let the bot replay Geeks to them (and later relay it), they
become a **member**, one of three ways:

1. **Verify** (no password needed): they DM `verify Geeks`, the bot DMs
   back a 4-digit code, and they post `!verify 1234` **in Geeks** within
   10 minutes. Only someone with the key can post there, so that proves
   it. The bot DMs `Verified: you're a member of Geeks.`
2. **Password**: you set one with `chanpw Geeks <word>` (by DM; stored
   hashed, never logged), tell people, and they DM `join Geeks <word>`.
   Five wrong tries lock them out for an hour.
3. **You add them**: `member add Geeks Bob`.

`members Geeks` shows who's in and how. Public and hashtag channels need
none of this: `join #test` just works (their keys come from the name).

**Banning**: `ban Bob Geeks 7d spamming` removes Bob's membership and
refuses `join` and playback of Geeks for a week; `ban Bob all` covers
every channel. `bans` lists them, `unban Bob` lifts them. A ban only
limits the bot. Bob can still read Geeks on air if he has the key.

**Removing someone** from a private channel isn't possible: whoever has the
secret keeps it. The way out is a new channel with a new secret
(`add_channel.py create Geeks2` on the Pi), shared with everyone except
that person, and then removing the old one (`add_channel.py remove Geeks`).

**New private channels** (owner, on the Pi):

```bash
cd ~/RoboCore && .venv/bin/python add_channel.py create NAME
```

It picks a random secret, adds the channel to RoboCore-One, saves
`secrets/NAME.txt` and `.png`, and restarts the bot (which sends an advert
and a status report). Then, by DM to RoboCore-One:
`describe NAME <one line about it>`. New channels are logged by default.

---

## 3. A brand-new person, from scratch

### What they need

- A **MeshCore companion radio** — a small LoRa board running MeshCore's
  *companion* firmware (the kind that pairs with a phone), for example a
  Heltec V3, a LilyGO T-Deck/T-Beam, or a RAK WisBlock.
- The **MeshCore app** on their phone (Android or iOS), or the web app.

### Step 1 — set up the radio

1. Flash the radio with **companion** firmware using the MeshCore web
   flasher (Bluetooth companion is the usual choice for a phone).
2. Pair it with the MeshCore app.
3. In the app's settings:
   - **Name**: what others will see (e.g. a callsign or first name).
   - **Radio settings** must match the local mesh. RoboCore-One uses
     **910.525 MHz, bandwidth 62.5 kHz, spreading factor 7, coding rate 5**.
     A radio on different settings can't hear anyone.
4. Send an **advert** (the app has an "advert"/"send advert" button; use
   *flood* if offered). This tells everyone in range — including
   RoboCore-One — that they exist.

### Step 2 — find RoboCore-One

RoboCore-One sends a flood advert when it starts and every 12 hours, so it
shows up in the app's **contacts** after a while. To get it sooner, ask the
owner to DM the bot `advert` (it adverts at once; at most one per 5 min).

### Step 3 — the boards (channels)

| Channel | How to get it |
|---|---|
| **Public** | Already there in every MeshCore app. |
| **#test** (and other hashtag channels) | Add a channel by name: `#test`. Hashtag channels have no secret to share — anyone who knows the name can join. |
| **Geeks** (and other private channels) | Ask the owner; they share the QR code or link privately (section 2). |

In any channel RoboCore-One is in, post **`!info`** to see what the channel
is for and whether it's logged, or **`!help`** for a reminder.

### Step 4 — talk to the bot

Open RoboCore-One in contacts and send it a direct message:

- `info` — every channel the bot is in, and whether each is logged.
- `info Geeks` (or `info #test`) — that channel's description and logging.

Direct messages are acknowledged, so the app shows when the bot got the
message. Anyone may send `info` (one answer per 30 s each).

### Step 5 — the owner lets them in

Everyone starts as a **guest** (only `info` and `help`). The owner decides
what each person may do — see [section 4](#4-permissions-owner). The
short version: once they've adverted, the owner DMs RoboCore-One
`allow <their name>` and they get a welcome message from the bot.

### Step 6 — join a room

Once allowed, they can send `rooms` to see the bot's rooms and
`join lobby` (with the password if it has one), then post with
`>lobby hello`. The whole walkthrough is in [section 6](#6-rooms).

They can also message another person through the bot, even one who's
away: `@Bob hello` ([section 7](#7-messaging-someone-through-the-bot-relay)).

---

## 4. Permissions (owner)

### How it works

Every person the bot hears is in one of four roles. The bot knows people
by their **radio's key**, not their name, so renaming a radio changes
nothing and a stranger can't take over someone's access by copying their
name.

| Role | Who | Can use by DM |
|---|---|---|
| **owner** | keys in the setting `[bot] allowed_senders` (RadioManAlpha) | every command |
| **user** | people you `allow` | the standard user list `[bot] user_commands` — today `ping, temp, status, where, channels, join, leave, verify, info, post, relay, re, receipts, rooms, who, use, mute, me, fields, set, clear, vis, share, whois, forget, last, days, stop, help` — **or** their own list set with `perms` |
| **guest** | everyone else (the default) | `[bot] public_commands` — `info, help` — at most one answer per 30 s |
| **blocked** | people you `block` | nothing; the bot ignores them completely |

- `info` and `help` work for every role except blocked; `help` lists only
  the commands *that* person can use.
- A user who tries something they're not allowed gets
  `'reboot' is for the owner. Try: help`. Guests trying anything else get
  no answer at all (saves airtime).
- `!info` / `!help` posted in a channel work for anyone in that channel,
  whatever their role.
- Changes take effect on the very next message — no restart.

### The commands (DM to RoboCore-One, owner only)

| Send | Does |
|---|---|
| `allow NAME` | make NAME a user with the standard list; the bot DMs them a welcome |
| `perms NAME cmd,cmd,…` | give NAME exactly these commands (+ `info`, `help`); also allows them |
| `perms NAME` | show what NAME can use right now |
| `perms NAME default` | drop NAME's own list; back to the standard user list |
| `deny NAME` | back to guest (also drops their own list, and undoes a block) |
| `block NAME` | the bot ignores NAME |
| `users` | who is allowed (`*` = has their own list) and who is blocked |
| `share location NAME everyone\|searchteam\|off` | turn someone's location sharing on or off for them (allowed for owners for now, for testing; see [Finding people](#7c-finding-people-where)) |
| `tag NAME searchteam` | let NAME find people who share with the search team (owners have it automatically) |
| `sync` / `sync audit [PEER]` / `sync full PEER` | the group-wide change log: how far this bot holds each bot's changes, whether each peer has them all, and the last audit with each (bots catch up and check each other every night by themselves). `audit`: check now and repair what differs; `full`: bring this bot up from a peer, e.g. after restoring a backup |
| `group` / `group set NAME` / `group leave` / `group owners` / `group owner add NAME` / `group owner del NAME` / `group merge [yes]` | the bot's federation group (e.g. RoboCore-Fed0). A bot joins its peer's group by itself; a bot in another group is refused at both ends and you're told why. Changing or leaving needs the peers removed first. Also on the web: System. **People are shared by the whole group** (roles, tags, share, receipts, names): allow someone on One and they're allowed on Two. A **group owner** is an owner on every bot of the group, except one bot's hardware (reboot, radio, channels, contacts, peers): that stays with each bot's own owners. The first group owner is named by a bot's own owner; then only group owners name more. **Group settings** (STATREP questions and settings, profile fields, room defaults and similar) are the same on every bot too; the web Settings page marks them 🌐 group. `group merge`: to join up bots that ran apart (people and group settings): a report first, then `group merge yes` |
| `peer places TAG on|off` | whether positions go to (and come from) that peer bot with its HEARD reports; on by default, so `where NAME` works on whichever bot you ask |
| `airtime` | the radio's transmit time in the last 10 minutes against its budget (60 s), and who it went to |
| `airtime NAME 40` / `airtime NAME default` | NAME's own budget for what's sent to them (seconds per 10 minutes; 0 = no limit), or back to the default (20 s) |

NAME is the name their radio adverts (any capitals), the start of it, or
their key prefix (at least 6 hex characters). Names with spaces work:
`perms Bob Smith ping,where`.

### Examples

**1. A friend should be able to use the bot normally.**

```
You:  allow Bob
Bot:  Bob (b0b0b0b0) allowed: ping, temp, status, where, channels, join, leave, verify, info, post, relay, re, receipts, rooms, who, use, mute, me, fields
Bot:  set, clear, vis, share, whois, forget, last, days, stop, help
Bot → Bob (5 s later):  Hi Bob, you can now use RoboCore-One. Send help for commands, info for channels.
```

**2. Someone should only check the bot is alive and see how far away it is.**

```
You:  perms Alice ping,where
Bot:  Alice can use: ping, where, info, help
```
Spaces after commas are fine (`perms Alice ping, where`). `perms`
*replaces* the standard list for that person — it doesn't add to it.

**3. A trusted helper may also send adverts (one owner command, nothing else).**

```
You:  perms Carol ping,temp,status,where,channels,advert
Bot:  Carol can use: ping, temp, status, where, advert, channels, info, help
```
To give someone the standard list *plus* one command, write the whole
list out like this.

**4. Check what someone has.**

```
You:  perms Carol
Bot:  Carol (own list): ping, temp, status, where, advert, channels, info, help
You:  perms Dave
Bot:  Dave (guest): info, help
You:  users
Bot:  Allowed: Alice*, Bob, Carol* (*own command list)
```

**5. Put someone back on the standard list.**

```
You:  perms Alice default
Bot:  Alice can use: ping, temp, status, where, channels, join, leave, verify, info, post, relay, re, receipts, rooms, who, use, mute, me, fields, set, clear, vis, share, whois, forget, last, days, stop, help
```

**6. Take access away.**

```
You:  deny Bob
Bot:  Bob (b0b0b0b0) is back to guest: info, help only
```

**7. Someone is spamming the bot.**

```
You:  block Mallory
Bot:  Mallory (3a7f09c2) blocked: the bot ignores them. deny Mallory to undo
```
Blocking only affects the bot. It can't stop Mallory reading or posting in
channels they have the key for (for a private channel, the only fix is a
new channel with a new key — see section 2).

**8. Two people have similar names.**

```
You:  allow Bo
Bot:  More than one: Bob b0b0b0b0, Bob Smith b5b5b5b5. Use: allow <key prefix>
You:  allow b5b5b5b5
Bot:  Bob Smith (b5b5b5b5) allowed: ping, temp, status, where, channels, join, leave, verify, info, post, relay, re, receipts, rooms, who, use, mute, me, fields
Bot:  set, clear, vis, share, whois, forget, last, days, stop, help
```
An exact name always wins: `allow Bob` picks Bob, not Bob Smith.

**9. The bot says "No contact 'Erin'".**

RoboCore-One hasn't heard Erin's radio yet. Ask Erin to send a **flood
advert** from her app, wait a minute, and try again. If she's out of range
of RoboCore-One (no repeater path), the bot can't reach her anyway.

### Changing the lists for everyone (on the Pi)

The standard lists are settings. Change them with `set_config.py` (takes
effect within a minute; people with their own `perms` list aren't
affected by the user list):

```bash
cd ~/RoboCore
./show_config.py bot                                                # see them
./set_config.py bot user_commands "ping, where, status, info, help"  # what every allowed user gets
./set_config.py bot public_commands "info, help"                    # what guests get
./set_config.py bot public_cooldown_s 60                            # guests: one answer per 60 s
./set_config.py bot welcome_on_allow no                             # no welcome DM on allow
./show_config.py user                                               # everyone's own lists
```

**Adding a second owner** (full control, including `reboot` and `allow`):
add their 12-character key prefix to `allowed_senders`, comma-separated.
Get the prefix from `perms NAME` / `users` replies or
`./show_history.py -p NAME -i`:

```bash
./set_config.py bot allowed_senders "0ef56ae89e98, b0b0b0b0b0b0"
```
Owners can't be changed with `allow`/`deny`/`perms` — only here.

### Which commands are safe to hand out

| Command | What it lets someone do | Give it to |
|---|---|---|
| `ping`, `temp`, `status`, `where`, `channels`, `info`, `help`, `last`, `days`, `stop`, `me`, `fields`, `set`, `clear`, `vis`, `share`, `whois`, `forget` | health, distance, channel list, channel playback (private channels only for members; 4 per hour), their own profile and others' visible ones | anyone you allow (the standard list) |
| `advert` | make the bot flood an advert (uses airtime; at most one per 5 min) | trusted helpers |
| `describe` | change channel descriptions everyone sees | trusted helpers |
| `join`, `leave`, `verify` | become / stop being a member of a channel (private channels still need the password or the key) | anyone you allow |
| `addchan`, `delchan` | add/remove the bot's hashtag channels (changes what's logged) | owners |
| `members`, `member`, `chanpw`, `ban`, `unban`, `bans` | who's a member, passwords, bans | owners |
| `allow`, `deny`, `block`, `perms`, `users` | change who can use the bot — including making themselves more powerful | owners only |
| `reboot` | restart the Pi (the bot is offline ~1 min) | owners only |

### Seeing who did what

```bash
cd ~/RoboCore
./show_history.py -k role        # every allow/deny/block: who, old -> new role, by whom
./show_history.py -k config      # every settings change, incl. perms lists (with old values)
./show_history.py -k ignored -d 1   # who tried commands they're not allowed, today
```

---

## 5. Channels, rooms and relayed messages: which is which

RoboCore-One gives you three ways to talk to people. They behave very
differently when someone's radio is off.

### The short version

| | **Channel** (Public, #test, Geeks) | **Room** (lobby, club...) | **Relayed message** (`@Bob hi`) |
|---|---|---|---|
| What it is | a shared radio "frequency" everyone with the key hears | a group conversation the bot keeps | a private message the bot passes on for you |
| Who gets it | anyone in range with the channel key | the room's members | one person |
| How it travels | **one broadcast**; repeaters pass it on | the bot sends **each member their own DM** | the bot sends **one DM** to that person |
| Confirmed delivery (ACK) | **no**: nobody knows who heard it | **yes**, per member | **yes** |
| Your radio was off | **you missed it** | **it waits for you** (up to 15 days) | **it waits for you** (up to 7 days) |
| Catching up | ask: `last #test 20` | automatic, plus `last lobby 20` | automatic |
| Sender told about problems | never | if someone was held: `lobby #42: 4/5 delivered (Carol held)` | if they were away: `Bob is away...`, then `Delivered to Bob (was held)` |
| Set up on your phone | add the channel (name or QR/key) | nothing: DM the bot | nothing: DM the bot |
| Airtime per message | one packet, however many listen | one DM per member | one DM |
| Best for | open chatter, nets, "anyone around?" | a group that should all get everything | one person, even if they're away |
| How you send | type in the channel in the app | `>lobby text` (or `use lobby`) | `@Bob text` (answer: `re text`) |

### What "parked" means

When the bot sends you a DM (a reply, a relayed message, a room post),
your radio sends back an ACK. If none comes, the bot tries again: after
30 s on the same route, then after another 30 s by flooding the whole
mesh, then after another 30 s it gives up for now. You're **parked**.

Parking only affects the bot sending things **to you** by DM. It saves
airtime: while you're parked, the bot sends you nothing at all, and
**everything for you waits on its disk**, in order. A reboot of the bot
doesn't lose it.

The bot also parks you **straight away, without sending anything**, if
its radio hasn't heard you for a day (no DM, no advert, no ACK in 24
hours). That keeps it from spending airtime on people who aren't
around, and it's how several bots share the work: only a bot that heard
you lately uses its radio for you.

You're **un-parked as soon as the bot hears from you**:

- you DM the bot anything (`ping` is enough), or
- your radio sends an **advert** (in the app: *Advert*, or wait for the
  automatic one).

Then everything that waited comes in, oldest first, one message every few
seconds. The owner can also un-park you (`unpark NAME`).

### Coming back after being away, case by case

Say your radio was off from 2 pm to 6 pm, and you send an advert at 6.

**Channels.** Nothing happens. Channel posts are broadcasts; the bot
doesn't resend them and your radio didn't hear them. They're not lost,
though: the bot logs its channels, so ask for them:

```
You:  days #test 1
Bot:  #test: 12 from the last 1 day, oldest first, 3 msgs ~9s
Bot:  12/9 2:05p Carol: anyone on?
      12/9 2:30p Dave: net at 7
      ...
```

`last #test 20` gives the last 20 instead. For a private channel like
Geeks you must be a member (§2). Parking plays no part in channels.

**Relayed messages.** They arrive by themselves, in the order they were
sent. A message that arrives more than 5 minutes after it was sent
starts with the time it was sent:

```
Bot:  12/9 2:15p [Alice] are you on tonight?
Bot:  12/9 3:40p [Alice] never mind, call me tomorrow
```

Alice was told once, at 2:16, `<your name> is away: your message waits...`.
When they reach you she gets `Delivered to <your name> 6:01p (was held): ...`.
`re ...` answers her.
Held messages wait up to **7 days**; after that they're deleted and the
sender gets one DM saying so, e.g. `2 messages not delivered in 7 days,
deleted: to Bob (2)` (never for that notice itself).

**Airtime.** The bot keeps its transmitting under a budget: 60 seconds
in any 10 minutes for the radio, and 20 seconds for what it sends to any
one person (about 35 full-length DMs). Over a budget, replies to
commands still go at once; relays, room posts and `last` playback wait
a few minutes. The owner can give someone a bigger or smaller budget
(`airtime NAME`).

**Rooms.** The same: every post from while you were away arrives by
itself, in order, with its time if it's more than 5 minutes late:

```
Bot:  12/9 2:20p [lobby] Bob: net starts at 7
Bot:  12/9 4:05p [lobby] Carol: I'll check in from the car
```

Each post's author was told `lobby #12: 3/4 delivered (<your name> held)`. Posts
wait up to **15 days**. If you'd *left* the room instead, nothing waits.
When you `join` again you're caught up from where you left (the newest
100; older ones with `last lobby N`). If you'd *muted* the room, posts
from that time aren't sent; `last lobby` shows them.

**Replies to your own commands.** If you sent the bot a command just
before your radio went off, its reply waits too. If you come back within
15 minutes you still get it; after that a stale reply is dropped, since
`pong` an hour late isn't useful. Replays (`last`, `days`) you asked for
keep going.

**Order when you come back.** Replies to your commands first, then
relayed messages, then room posts and replays. If the bot is busy with
other people too, it takes turns between everyone, so nobody waits
behind somebody else's long replay.

### Which should I use?

- **Talking to the whole area, or anyone who happens to be listening:**
  a channel. Cheapest on airtime. Missed posts can be looked up later
  (`last`/`days`), but nobody is sure who heard what.
- **A group (club, family, net) where everyone should get everything,
  even people who were away:** a room. Each post costs one DM per member,
  so it suits groups of a few up to 20–30.
- **One person, especially one who may be off the air:** `@name`. Their
  phone gets it when they're back, and you're told.

---

## 6. Rooms

A **room** is a group conversation the bot keeps, like a MeshCore room
server. You talk to it by DM, so a room needs no channel key and no
channel slot on anyone's radio.

| | Channel (Public, #test, Geeks) | Room (lobby, ...) |
|---|---|---|
| How a post travels | one broadcast; whoever is listening hears it | the bot sends each member their own DM, ACKed |
| Your radio was off | you missed it (ask for `last #test`) | it waits for you and arrives in order when you're back |
| Who's in it | anyone with the key | members the bot knows: join, password, invite |
| Set up on your phone | add the channel (name or key) | nothing; just DM the bot |
| Cost in airtime | one packet per post | one DM per member per post |

Use a channel for open chatter that anyone nearby may hear. Use a room
when people should get every message even if they were away.

**Short version:** [docs/rooms-quick-guide.md](rooms-quick-guide.md), one
page on `rooms`, `join`, `use` and shared rooms (`lxtest@Two`).

### Using a room, step by step

You need to be allowed to use the bot first: guests can't use rooms, so
ask the owner to `allow` you (§3, Step 5). Everything below is a DM to
**RoboCore-One**.

**1. See what rooms there are.**

```
You:  rooms
Bot:  Rooms: chat (3), lobby (5, pw) Weekly net. * = yours. join NAME
```

`pw` means it needs a password, `invite` means only the owner can add you,
and `read-only` means only its owners post (announcements). `info lobby`
says more.

**2. Join it.**

```
You:  join lobby
Bot:  lobby needs its password: join lobby <password>
You:  join lobby tuesday42
Bot:  You're in lobby (6 members). Post: >lobby text, or use lobby to post plain text.
```

The password is never written to any log. Five wrong tries lock you out of
that room for an hour.

**3. Post.** Start the message with `>` and the room's name:

```
You:  >lobby Anyone on 2m tonight?
```

The bot doesn't reply. The ✓ (delivered) mark on your phone means it has
your post. Everyone else in lobby gets:

```
Bot → each member:  [lobby] Alice: Anyone on 2m tonight?
```

A post can be about 125 characters. A longer one (easy to type in
Sideband) goes as numbered posts, in order: `[lobby] Ann: ... (1/3)`,
`(2/3)`, `(3/3)`. More than 4 parts is refused:
`Too long for lobby: 600 bytes; at most 4 parts of ~125 bytes. Not sent.`

If someone couldn't be reached, the bot tells you once everyone's copy
has been dealt with: `lobby #42: 4/5 delivered (Carol held)`. Carol still
gets it when she's back. No news means everyone got it.

**4. Talk without typing `>lobby` each time.**

```
You:  use lobby
Bot:  Plain text now posts to lobby (commands still work). use - to stop.
You:  Anyone on 2m tonight?
```

That posts to lobby. Command words still work as commands: `ping` gets
`pong`, not a post. `use -` turns it off (the word `use`, a space, a
dash: a `-` on its own is just text and gets posted); `use` on its own
says which room you're in.

**5. When you were away.** If your radio was off or out of range, the bot
holds your copies (up to 15 days) and sends them in order as soon as it
hears from you again: any DM to the bot, or your radio's advert. A post
that reaches you more than 5 minutes late starts with the time it was
sent:

```
Bot:  12/9 2:25p [lobby] Bob: Net starts at 7
```

**6. Catch up on what was said before.**

```
You:  last lobby 10
Bot:  lobby: last 10 of 57, oldest first, 2 msgs
Bot:  12/9 2:25p Bob: Net starts at 7
      12/9 2:31p Carol: I'll check in from the car
      ...
      end of lobby (10)
```

`days lobby 2` gives the last two days. `stop` cancels a long one. The last
500 posts of each room are kept. Only members may replay a room.

**7. Quiet for a while, or leave.**

| Send | Does |
|---|---|
| `mute lobby 2h` | no lobby posts for 2 hours (`30m`, `2h`, `1d`, `1w`); `last lobby` shows what you missed. `mute lobby off` ends it |
| `leave lobby` | leave. `join lobby` later catches you up on everything since you left (the newest 100, and how to get older ones) |
| `who lobby` | who's in it: `(owner)`, `(reader)` = read only, `(away)` = the bot is holding posts for them, `(muted)` |

**All the room commands for members:**

| Send | Does |
|---|---|
| `rooms` | list rooms (`*` = you're in it) |
| `info lobby` | about a room: description, members, locked or open, logged or not |
| `join lobby [password]` | join |
| `>lobby text` | post |
| `use lobby` / `use -` / `use` | plain text posts to lobby / stop / which room |
| `who lobby` | members |
| `mute lobby 2h` / `mute lobby off` | pause / resume posts |
| `last lobby 20` / `days lobby 2` / `stop` | replay / cancel a replay |
| `leave lobby` | leave |
| `me` | your profile, including your rooms |

### Running rooms (owner)

**A room for a club, with a password:**

```
You:  radd club
Bot:  Room club created; you're its owner. Post: >club hello. Lock it: rpw club <password>, or rset club invite on
You:  rpw club tuesday42
Bot:  club: password set. People join with: join club <password>
```

Then tell people "DM RoboCore-One `join club tuesday42`". Give it a
description on the Pi: `./set_config.py room:club description "Tuesday club net" --new`
(it shows in `rooms` and `info club`).

**An open room anyone you've allowed can join:** just `radd chat`.

**A private room where you choose who's in:**

```
You:  radd family
You:  rset family invite on
Bot:  family: invite on (only the owner adds members).
You:  member add family Bob
Bot:  Bob added to family as member.
You:  member add family Carol reader
Bot:  Carol added to family as reader.
```

A **reader** gets every post but can't post. `member add family Carol member`
lets her post; `member add family Bob owner` makes Bob a co-owner of the
room.

**An announcements room:** `radd news`, then `rset news readonly on`.
People join and get every post; only room owners can post.

**When someone causes trouble:**

```
You:  kick Bob lobby
Bot:  Bob removed from lobby.
```

Bob can join again (with the password, if there is one). To keep him out:

```
You:  ban Bob lobby 7d spamming
Bot:  Bob banned from lobby until 12/16 15:20 (spamming); removed from 1 channel(s)/room(s). ...
```

Leave out `7d` for a ban until you lift it. Use `30m`, `12h`, `7d` or `2w`
for a fixed time. While banned, Bob can't post, join or replay lobby.
`ban Bob all` bars him from every room and channel the bot runs. `bans`
lists bans, and `unban Bob lobby` (or `unban Bob` for all of them) lifts
them. Bans are kept in the database after they're lifted, for the record.

**Closing a room:** `rdel lobby` closes it, and anything not yet sent is
cancelled. Members, places and the last 500 posts are kept, and `radd lobby`
reopens it. `rpw lobby -` removes a password; `rset lobby invite off` and
`rset lobby readonly off` undo those.

**All the owner room commands:**

| Send | Does |
|---|---|
| `radd NAME` | create a room (names: a-z, 0-9, `_`, `-`, up to 20; not a channel's name); also reopens a closed one |
| `rdel NAME` | close it (reopen with `radd`) |
| `rpw NAME <password>` / `rpw NAME -` | set / remove the password |
| `rset NAME invite on\|off` | invite-only |
| `rset NAME readonly on\|off` | only room owners post |
| `member add NAME PERSON [member\|reader\|owner]` | add someone, or change their role |
| `member del NAME PERSON`, `kick PERSON NAME` | remove someone |
| `ban PERSON NAME [7d] [reason]`, `unban PERSON [NAME]`, `bans` | bans |
| `who NAME`, `last NAME N` | work in any room, even ones you're not in |

### How big can a room be?

Each room allows 32 members by default (`[room:*] max_members`). The real
limit is airtime. A post to 30 people is 30 ACKed DMs, about 45 seconds of
sending, more if some need retries. A busy room of 20–30 people is about
what one radio can serve. Members are always kept on the bot's contact
list (160 on RoboCore-One), so very big rooms use it up.

### Room settings (on the Pi)

`./set_config.py room:lobby FIELD VALUE --new` for one room, or
`./set_config.py "room:*" FIELD VALUE` for every room:

| Field | Default | Means |
|---|---|---|
| `description` | — | one line, shown by `rooms` and `info` |
| `logged` | yes | whether post text goes into the permanent log. Posts for catch-up and replay are kept either way (the last `keep`) |
| `keep` | 500 | posts kept per room |
| `catchup_max` | 100 | most posts sent to someone rejoining |
| `ttl_days` | 15 | how long a post waits for someone who's away |
| `max_members` | 32 | |
| `playback` | members | `members` or `no` |
| `summary` | held | tell the author how a post went: `held` (only when someone missed it), `all`, or `no` |

---

## 7. Messaging someone through the bot (relay)

You can send a message to another person *through* RoboCore-One. Why not
just DM them yourself?

- **They're away.** If their radio is off or out of range, the bot keeps
  your message (on its disk, so a reboot doesn't lose it) and sends it
  the moment it hears from them again: any DM to the bot, or their radio's
  advert. It waits up to 7 days.
- **Delivery.** The bot retries, then floods, and gets an ACK, like every
  DM it sends.
- **You don't need them as a contact**, or a route to them. The bot only
  needs to have heard them once.

Like the other commands, you need to be allowed first (§3, Step 5).
This is for people on this MeshCore mesh. Reticulum/Sideband people and
people on other RoboCore bots come later.

### Sending

```
You:  @Bob are you on 2m tonight?
```

Bob gets a DM from RoboCore-One:

```
Bot → Bob:  [Alice] are you on 2m tonight?
```

The bot doesn't reply to you. The ✓ on your phone means it has the
message, and **no news means it was delivered**.

Who to send to:

| Write | Means |
|---|---|
| `@Bob` | the person called Bob, or whose name starts with Bob if only one does |
| `@Bob Smith hello` | a name with spaces: the longest exact name match wins |
| `@b0b0b0b0 hello` | their key prefix (6+ hex characters): always exact |
| `@bob` | an alias, if they've been given one |

If more than one person matches, the bot lists them with their key
prefixes; use the prefix.

### Answering

```
Bot → Bob:  [Alice] are you on 2m tonight?
Bob:        re sure, 7pm
Bot → Alice:  [Bob] sure, 7pm
```

`re` answers whoever last sent you a message through the bot (in the
last two days). `@Alice ...` works too.

### When they're away

```
You:  @Dave call me when you're back
Bot:  Dave is away: your message waits and goes when they're heard (up to 7 days).
      ... later, when Dave's radio is heard ...
Bot:  Delivered to Dave 12/9 6:12p (was held): call me when you're back
```

You get one "away" note per person per hour, however many messages you
send them, and they all arrive in order. A message delivered more than
5 minutes late starts with the time you sent it: `12/9 3:05p [Alice] call me...`.

**Receipts.** `receipts on` tells you about *every* delivery
(`Delivered to Bob 3:42p: are you on 2m...`), not just held ones. Each
receipt is an extra DM to you, so it's off by default. `receipts off`
turns it off again, and `receipts` shows which you have.

### How many messages can I send? (the relay limit)

Each person may send **100 messages an hour** through the bot. In plain
terms:

- **It's a rolling hour, not a clock hour.** The bot looks back 60 minutes
  from right now and counts what you sent. Nothing resets at the top of the
  hour: each message stops counting exactly one hour after you sent it.
  If you hit the limit at 3:40, your 3:00 message drops off at 4:00 and
  you can send one more.
- **It counts what *you* send, to everyone together.** Ten messages to Bob
  and ten to Carol are 20. It doesn't matter who receives them, or how many
  people send to the same person.
- **Every message the bot accepts counts**, including `re` answers and
  messages held for someone who's away. A long message split into parts
  counts once per part. They count when you send them, not
  when they arrive.
- **Refused messages don't count.** Too long, unknown name, no contact, or
  over the limit: none of these use up anything.
- **Only relays count.** Room posts (`>lobby`), commands and replay
  (`last`) have their own rules and don't use this up.
- **At the limit**, the bot answers
  `That's 100 relays this hour (limit 100). Try later.` and does **not**
  keep the message. Send it again once older ones have dropped off.
- **The owner is never limited.**

**Why there's a limit at all.** Every relay is a radio transmission,
more if it needs retries, and the mesh's airtime is shared by everyone in
range. The limit stops one person (or a stuck script) from filling the air.
100 an hour is more than one every 40 seconds for a whole hour, far more than
a normal conversation, so in practice you shouldn't notice it. The owner can
change it (`[relay] per_hour`, below), or set it to 0 for no limit.

**Separate from the limit: speed.** However many messages are waiting, the
bot sends about one radio packet every 1.5 seconds, sharing turns fairly
between everyone it's sending to. If you send several in a row they go out
one after another, in order, each after the previous one was ACKed. They
aren't lost; they just take a moment.

### What it won't do

| Bot says | Why |
|---|---|
| `I can't reach Frank: they're not in my contacts...` | the bot has never heard Frank (or he's blocked). He needs to send an advert or DM the bot once. (If the bot heard him before but dropped him to make room, that's fine: it puts him back when it sends.) |
| `I don't know 'Zed'...` | no one by that name |
| `[Alice] ... (1/3)`, `(2/3)`, `(3/3)` | a message too long for one MeshCore DM (~130 bytes after the `[Alice] ` tag, e.g. typed in Sideband) arrives in numbered parts, in order. With receipts on you get one note, after the last part |
| `Too long: 600 bytes; Bob gets at most 4 parts of ~130 bytes. Not sent.` | longer than 4 parts (`[relay] max_parts`): shorten it. To someone on Sideband (LXMF) there's no limit: it goes whole |
| `That's 100 relays this hour (limit 100). Try later.` | you've sent 100 in the last 60 minutes: see the relay limit above |
| `You're banned from anything on this bot` | `ban NAME all` also stops relays |

People the owner hasn't allowed (guests) can *receive* relays, but can't
send or `re`.

**Owner settings** (on the Pi):

| Setting | Default | Means |
|---|---|---|
| `[relay] per_hour` | 100 | most relays one person may send in any 60 minutes; `0` = no limit. Change with `./set_config.py relay per_hour 200` |
| `[relay] held_notice` | yes | tell the sender when the recipient is away |
| `[delivery] ttl_days` | 7 | how long a held message waits (shared by every DM the bot sends) |

---

## 7a. STATREP: telling the bot how you're doing

A STATREP is a short status report from home: one colour and a few
words, plus as much detail as you want to give. Anyone can send one,
guests too, and anyone can see everyone's colour and few words.

**The colours:** **G** green = all OK, **Y** yellow = some problems,
**R** red = need help.

### The quick way: one DM

```
st y power out, on generator
st g all fine
ok                      (the same as: st g)
st                      shows your current one
```

### More detail: step by step

Send `statrep`. The bot asks the two required questions first:

```
you:  statrep
bot:  STATREP 1/2 (required). Overall, how are you? G=all OK Y=problems R=need help
you:  y
bot:  STATREP 2/2 (required). In a few words?
you:  power out, on generator
bot:  Saved STATREP #57: Y "power out, on generator". More detail next; stop to finish...
      3/15. Everyone in the household OK? G=all OK Y=minor injury/illness R=hurt/missing
```

Your report is **saved as soon as the first two are answered**. Then the
optional questions come one at a time (household, power, water, food,
home, phone, internet, roads, fuel, medical, needs, can you help, notes):

- answer with one letter (G, Y or R), or a few words where it asks for them;
- `-` skips a question, `back` goes back one;
- **`stop`** finishes at any point, and everything you answered is kept.

If you don't answer for 30 minutes, the bot stops asking (what you
answered is kept). Other commands still work in the middle.

**Shortcuts:** `statrep same` (send your last report again, with the time
now); `statrep 1y 4r 5g` (answers by question number: 1 overall, 4 power,
5 water...).

### Looking at STATREPs

| Send | You get |
|---|---|
| `statreps` | how many are red, yellow, green, and who's red or yellow, with their few words |
| `statreps all` | the greens listed too |

Each person is on their own line. By radio a message holds two or three of them; over Sideband the whole list comes in one message, the same lines. Each line is the colour, how long ago, then the name and their words. By radio the colour is a coloured ball, for example `🟡 2h  Ann KA0XYZ: no water` (🔴 red, 🟡 yellow, 🟢 green); Sideband can't show coloured emoji, so there it is the letter: `Y 2h  Ann KA0XYZ: no water`.
| `statrep NAME` | that person's current status |
| `statrep me` | yours, with all your details and where you sent it from |
| `me` | your profile, and your current STATREP at the end |

Reports older than 7 days drop out of these lists.

Owners and people with the **`statrep` tag** also see everyone's details
(`statrep NAME` shows the category answers and a *Where:* line: town or
county and grid square) and `statreps missing` (who hasn't reported).

**Your location is protected.** Each report remembers the town, grid
square and lat/long from your profile at the time (never your street
address). Only you, owners and the `statrep` tag see it; over the mesh
the bot never sends the exact lat/long, not even to owners (that's for
the web, later). Grid square, lat/long, what3words and address are
private by default.

### A STATREP call (owner)

`statrep call` opens a **STATREP call** for 24 hours. While it's open,
anyone (owners too) who DMs the bot and hasn't reported since the call
gets one reminder: *STATREP call: please send yours...* After 24 hours
the call lapses by itself and the reminders stop, for everyone, reported
or not. Nothing is sent to people who don't message the bot.

| Owner sends | Does |
|---|---|
| `statrep call` | open a call (or, if one is open: how it's going) |
| `statrep call new` | start a fresh call now |
| `statrep call off` | end it |
| `statreps missing` | who hasn't reported since the call |
| `tag NAME statrep` / `untag NAME statrep` / `tags` | let someone see full STATREPs (e.g. net control) |

### Alerts: the `statreps` room

Every **yellow or red** STATREP is posted to the room **`statreps`** as
soon as it comes in, by the bot it was sent to (one post per report, not
one per bot), whether it came by radio, Sideband or the web, during a
STATREP call or not. Greens aren't posted. Members get it like any room
post, held for them if they're away:

```
[statreps] RoboCore-One: STATREP 🟡 Ann KA0XYZ: no water (#57)
```

By radio the colour is a coloured ball; on Sideband the letter (`Y`).
The room is always there (the bots make it if it's missing); owners
choose who hears the alerts with `member add statreps NAME` (net
control, the search team) and `member del statreps NAME`. If an owner
closes it (`rdel statreps`), the alerts go to the owners instead, with a
note that the room is closed; `radd statreps` opens it again.

On the Pi, `./show_statreps.py` shows everyone grouped RED, YELLOW, GREEN
and NO REPORT (see the README).

### Your profile has more fields now

`fields` lists them by section; `fields bands` says what one takes. New
fields include tactical call, license class, county, grid square,
what3words, latitude/longitude, bands, backup power, groups, skills,
household. Some (phone, email, street address, medical needs, emergency
contact) are **web only** so they never go over the air; `fields` marks
them with `*`. Exact-location fields (what3words, lat/long) are private
by default.

## 7b. The web pages (home network)

RoboCore-One also has a few web pages, at `http://RoboCore-One.local:8080`
on the home network. From outside the home, the owners will give you the address: anyone
can see the board there, and if you have a web account you can sign in
(password, then the code on your radio or Sideband). From outside, a
browser is trusted for 7 days, STATREPs need an account, and the owners'
pages are on a separate address. People tagged `statrep` (net control)
get **🧮 STATREPs** (the full matrix, who's in, review) from outside too,
once signed in.

**🏠 Home** is the group's front page: the owners' introduction, the
**📰 News** (pinned posts first, then newest; *All news* has the older
ones), the red/yellow/green counts, and the **ℹ️ Info** pages
(frequencies, nets, ...). Some posts and pages are for members only: you
see them once signed in. The same news by radio or Sideband: send `news`
for the headlines, `news 2` for that post. **🤖 Bot & status** (link at
the bottom) is what the bot is and how to use it. Owners write news, the
introduction and the info pages on **🛠️ Owner → 📰 News and info**; it
shows on every bot of the group within about a minute. Public posts are
on the internet: tick *members only* for anything private. Also:
signing in, and **Me** (your account and the browsers you're signed in
on). **Me** shows your profile, rooms, channels and current STATREP;
**Edit** opens the profile form: every field, grouped (Identity, Contact,
Location, ...), each with who may see it (🔒 private: you and the owners;
👥 local: anyone on this bot; 🔗 shared: the other RoboCores too, if you
tick sharing). Fields marked *web only* (phone, email, street address,
medical needs, emergency contact) can only be set here, so they never go
over the air. Leave a field empty to remove it.

**📝 STATREP** (top of every page): pick 🟢 Green, 🟡
Yellow or 🔴 Red and type a few words; that's a whole report. **More
detail** opens the optional questions (power, water, roads, ...: answer
any, skip the rest). *Start from it* fills the form with your last
report; *Same as last time* sends it again with a new time. **My
STATREPs** lists every report you've sent (from the radio, Sideband or
the web), newest first. When an owner has opened a STATREP call, a
yellow note at the top asks for yours until you've sent it.

**Without signing in** the form also asks for your name or callsign. If
the bot already knows that name, it asks you to sign in (or send it from
your radio or Sideband: `st g a few words`), so nobody can report under
someone else's name. Any other name is saved and marked *web, not
verified* until an owner links it to a person (on Review). Owners can
also delete spam there: a web name with all its reports, or one report
(tick the confirm box; it can't be undone; real people's reports can't
be deleted this way).

**💬 Talk** (users and owners): the rooms you're in. Open one to read
its newest posts (the same ones `last ROOM` gives you over the mesh),
newest first; **⬆️ Oldest first** flips the order (and **⬇️ Newest
first** flips it back; channels work the same). Post from the box above the posts. Members get it over the mesh as
`[room] You (web): text`; long posts go out in numbered parts, and the
page tells you the result ("✓ Posted to net #42", or why not, such as
a read-only room). You don't get your own post on your radio or
Sideband, the same as over the mesh: it goes only to the other members. Shared rooms on the other bot (`net@Two`) can be
posted to; their page shows the last 50 posts this bot passed on to you
(for more: `last net@Two` over the mesh). Joining and
leaving work on the web too: **➕ Other rooms** on Talk lists the rooms
you're not in; open one and **Join** (with its password if it has one;
invite-only rooms need their owner). **🚪 Leave** is at the bottom of a
room's page. Joining again catches you up, as over the mesh. At most 60
room posts an hour from the web.

**Channels** are on Talk too: open one to read its newest lines (what
`last` gives you over the mesh; private channels only if you're a
member). Where an owner allowed it (**🌐 allow web posts** on
**Channels and rooms**; off by default), there's a box to send: the
bot's radio sends it to everyone in range as `You (web): text`, one
message of about 110 bytes at most, up to 10 an hour, a minute apart.
It can't be taken back.

**🟢 Board** (anyone, no sign-in): everyone's current colour and few
words, red first, with counts. The details stay with the owners and
people tagged `statrep` (net control), who also get **🧮 STATREPs**:

- **Matrix**: one row per person, a ball per category (⚪ = not
  answered), where they sent it from; filter by area, tag, red/yellow
  only, since the call; **CSV** for a spreadsheet, **Printable** for an
  EOC.
- **Reports in**: who has and hasn't reported (since the call, or the
  last 24 h), *Enter for them* for a report taken by voice, *not
  expected* for people who needn't report. Owners open, restart and end
  a STATREP call here (same as `statrep call`).
- **Review**: every report in full; filter by person, colour, a
  category that isn't green, and age.

Owners also get **👥 People** (search; each person's page: every profile
field, tags, STATREPs, allow / back to guest / block, web account invite,
forced reset, turn off) and **🗂️ Fields** (reword, reorder or retire
profile fields and STATREP questions).

Everything for owners starts at **🛠️ Owner**: People, Fields, Reports
in, and

- **📡 Seen**: everyone the bot knows of (📻 adverts and DMs, 🌐
  Sideband, 🔗 heard by the other bot), with *never DMed* for people only
  heard as adverts; repeaters, room servers and sensors apart. **📍 Last
  place**: the grid square, distance and heading **from you** (your
  newest position) of each person who shares their location with you
  (`share location`, [7c](#7c-finding-people-where)), and how long
  they've been there. Others show "doesn't share their location". With
  no position for you, only the grid squares, and a note how to get one.
- **📍 Places** on a person's page (owners only): every place their
  radio has reported, newest first: grid square, exact spot with a map
  link, from–to, how many times heard there and how far each move was.
  Only if they share their location with you; distances from you.
  A move of more than 100 m starts a new row, so you can see whether
  someone stays put. Sideband people appear too when Sideband's
  telemetry (location) is on: every message they send carries it.
  **📡 Ask their radio now** asks for a telemetry
  position (their radio must allow telemetry and location for the bot).
  Kept 90 days (`[places] keep_days`). Over the mesh: `where NAME`.
  Peer bots pass positions to each other (shown as *via One* / *via
  Two*), so this works whichever bot heard them. People stay in control:
  nothing is kept unless their own radio or Sideband shares its location.
  Useful when looking for someone in the field: the history shows where
  they were and when.
- **📊 Traffic and usage**: messages per day (radio and Sideband, in
  and out), relays between Sideband and the radio, the commands people
  use, delivery results, the ACK rate and the busiest hours; 7 days to a
  year. **🗑️ Messages deleted undelivered**: per day and who they were
  waiting for.
- **💬 Channels and rooms**: members, post counts and settings. **📜**
  opens what the bot *recorded* in a logged channel or room (search,
  last day / 7 / 30 days). Channels and rooms that aren't recorded (🔒)
  never show their messages here: channel text kept in memory for
  playback and room posts kept for members catching up stay private.
  Owners can **record** a channel or room from now on (tick "they've
  been told" first) or **stop recording** it; earlier unrecorded
  messages are never recovered.
- **🛰️ System**: the `check_live.sh` checks as green / yellow / red
  tiles (services, radio, peers, queue, errors, backups, power, disk),
  the delivery queue, parked people and the peer bots.
- **⚙️ Settings**: the bot's settings by topic, each with its note; a
  change is logged and used within a minute. The owners list can't be
  changed here.
- **🧾 Audit**: who changed what (settings, roles, tags, fields, web
  sign-ins, STATREP calls), newest first.

**Getting an account.** Nobody signs themselves up: an owner sends
`webinvite YOURNAME`. The bot DMs you a setup code, good for 24 hours,
and the address of the setup page: over Sideband if that's how the bots
know you, by radio if it's MeshCore (a bot without a radio asks the bot
that heard you last to send it). The owner sees the code too, and can
give it to you by voice or text if the DM can't reach you. There you
type your mesh name, the code, a username and a password (at least 10
characters; a few words is easiest). The code works on **any** of the
group's bots' pages, once. Lost the code? DM the bot `web` for a new one.

**Signing in.** Username and password, then the bot DMs a 6-digit code to
the radio or Sideband your account belongs to; type it in (10 minutes).
Tick **Trust this browser for 30 days** to skip the code on that browser
(the password is still needed). If your radio is out of range the code
waits until the bot hears you; an owner can give you a one-off code
instead (`webcode YOURNAME`, read to you by voice).

**Forgot the password?** DM `web reset`, then use the reset page with the
code. A new password signs you out on every browser.

Safety: passwords are kept only as a scrambled fingerprint (nobody, owners
included, can read them); codes never appear in the bot's logs; five wrong
passwords lock the account for 15 minutes; a browser left alone for 12
hours is signed out.

## 7c. Finding people: `where`

**Your own position:** send `where`. The bot tells you what it knows
about you and from which device, so you can check your location
sharing works:

```
You: radio advert 12-11 19:02 | JN55ab 45.05000,10.05000 | asking your radio...
Telemetry: 45.05010,10.05020 alt 262m | batt 4.13V
```

By radio it also asks your radio for a live fix (your radio must allow
telemetry and location for the bot). From Sideband it's the location
Sideband sends with your messages when its telemetry is on.

**Someone else:** `where NAME`, only if they share their location with
you (below). The answer comes first, measured **from you** (from the
device you asked from), never from a bot:

```
Bob: 2.3 km at 205 deg SW | radio 12m ago | JN55ab 45.05000,10.05000 | you: phone 3m ago | asking their radio...
Bob now: 2.4 km at 207 deg SW | JN55ab | alt 262m | batt 4.13V
```

- `2.3 km at 205 deg SW`: straight line, degrees from true north as on a
  map (a hand compass differs by the local declination). Under 1 km
  it's in metres (`30 m at 268 deg W`; yards in miles), always with the
  heading; at a few metres GPS jitter can swing it.
- `radio 12m ago`: which of their devices it came from (*radio*, *radio
  advert*, *phone*, or *via Two* when another bot heard them) and when.
  From 2 days on it gives the date: `12-10 14:05`.
- `you: phone 3m ago`: the position of yours it was measured from;
  `(old)` when that's over an hour old. With none it tells you how to
  get one (Sideband telemetry, or an advert with your location).
- The second message is their radio's live answer, if it gives one.
- Over the radio a long line drops the lat/long first (the grid stays).
- Distances are in km, or miles if the owners set `[places] units mi`.

**A bot:** `where bot` (the bot you're talking to) or `where One`,
`where Two`... (a bot of the group by its tag): its radio's position
from you. A bot without a radio says `Two: no position (no radio)`.

**Who can find you.** Your location is **private by default**: nobody
can use `where` on you, owners included. You choose:

| Send | Who can find you |
|---|---|
| `share location off` | nobody (the default) |
| `share location searchteam` | people with the **searchteam** tag (owners have it; an owner gives it with `tag NAME searchteam`) |
| `share location everyone` | anyone the bot lets in (users and owners; never guests) |
| `share location` | shows what you have now |

The same choice is on the web Profile page. Your radio and your
Sideband are two people to the bot, so each has its own setting. The
bot still records where your devices said they were (that's how `where`
about yourself works); sharing only decides who else sees it, by
`where` and on the owners' web pages. Until the owner decides about
privacy and emergencies, owners can also turn someone's sharing on or
off (`share location NAME everyone|searchteam|off`). All the ways to set
it, with the tags: [location-sharing.md](location-sharing.md).

## 8. Commands

Every command, with examples, in one printable file:
[RoboCore-commands.pdf](RoboCore-commands.pdf) (rebuilt from
`docs/make_command_reference.py`).

**Anyone, in a channel the bot is in**

| Post | Bot answers in the channel |
|---|---|
| `!info` | `<channel>: <description> \| logged: yes/no` (once per channel per 5 min) |
| `!help` | how to use `!info` and DM `info` |

**Anyone (guests), by DM to RoboCore-One**

| Send | Reply |
|---|---|
| `info` | all channels and whether they're logged |
| `info <channel>` | that channel's description and logging |
| `help` | the commands *you* can use |

**Allowed users** (after `allow`), by DM: `ping`, `temp`, `status`,
`where`, `channels`, plus the above — or their own list (`perms`).

**Owner, by DM**

| Send | Does |
|---|---|
| `help` | list of commands |
| `ping`, `temp`, `status` | alive check, Pi temperature, health report |
| `where`, `where NAME`, `where bot` | your own position; someone's, from you, if they share it; a bot's: see [Finding people](#7c-finding-people-where) |
| `advert` | flood advert now (not more than one per 5 min) |
| `channels` | the radio's channel slots |
| `@NAME text`, `re text`, `receipts on\|off` | message someone through the bot: see [section 7](#7-messaging-someone-through-the-bot-relay) |
| `rooms`, `join ROOM [pw]`, `>ROOM text`, `use ROOM`, `who ROOM`, `mute ROOM 2h`, `last ROOM N`, `leave ROOM` | rooms: see [section 6](#6-rooms) |
| `radd`, `rdel`, `rpw`, `rset`, `kick`, `member add ROOM NAME [reader]` | (owner) running rooms: [section 6](#running-rooms-owner) |
| `join <channel> [password]` | become a member (Public and hashtag channels: just join; private: the password, or `verify`) |
| `leave <channel>` | stop being a member |
| `verify <channel>` | the bot DMs you a code; post `!verify 1234` in that channel within 10 minutes |
| `addchan #name` / `delchan #name` | (owner) put a hashtag channel on the radio / remove it |
| `members <channel>` | (owner) who's a member, and how they got in |
| `member add\|del <channel> <name>` | (owner) add or remove a member |
| `chanpw <channel> <password>` / `chanpw <channel> -` | (owner) set or remove a channel's join password |
| `ban <name> <channel>\|all [7d] [reason]` | (owner) bar someone; `30m`/`12h`/`7d`/`2w` for a limited time |
| `unban <name> [<channel>]` / `bans` | (owner) lift bans / list them |
| `describe <channel> <text>` | set the description (`describe <channel>` shows it, `describe <channel> -` clears it) |
| `reboot` | reboot the Pi |
| `allow` / `deny` / `block <name>` | let someone use the bot / back to guest / ignore them |
| `perms <name> [cmd,cmd \| default]` | show or set one person's own command list |
| `users` | who is allowed and blocked |
| `last <channel> [N]` | replay the last N messages of a channel to you (default 10; `all` or a number above 100 goes back up to 500) |
| `days <channel> D` | replay the last D days (up to 14; newest 100 unless you add `all`) |
| `stop` | cancel the rest of a playback |
| `me` | your profile, role, channel memberships |
| `fields` | the profile fields you can set |
| `set <field> <value>` | e.g. `set call KA0XXX`, `set loc Lawrence KS` (60 characters at most) |
| `clear <field>` / `clear all` | remove one field / everything |
| `vis <field> private\|local\|shared` | who sees a field: private = you and the owner; local (default) = anyone here |
| `share on` / `share off` | list you to other RoboCore bots (once there are any) |
| `whois <name>` | someone's visible profile and when the bot last heard them |
| `forget me` | delete your profile (asks first: `forget me yes`); your role and the message log stay |
| `user <name>` | (owner) everything about someone, private fields too |
| `setinfo <name> <field> <value>` | (owner) set a field for someone; `-` clears it |
| `queue` | DMs waiting to go out, per person; who is parked |
| `unpark <name>` | send a parked person's waiting messages now |
| `contacts` | (owner) the radio's contact list: how full, how many kept, who would be dropped next |
| `contacts tidy` / `drop <name>` / `add <name>` | (owner) make room now / take someone off the radio / put them back |
| `contacts keep <name>` / `keep -<name>` / `keep` | (owner) never drop someone / undo / list |

**The bot's contact list.** The bot's radio can only talk to people it
holds as contacts, and it holds a fixed number (160 on RoboCore-One). If
it ever filled up, someone new couldn't reach the bot at all. So the bot
always keeps 10 slots free (`[contacts] free`). When it needs room, it
drops the people who matter least first: blocked people, then repeaters
and people who never talked to the bot, then guests, the longest-quiet
first. It never drops owners, allowed users, room or channel members,
anyone with messages waiting, or people the owner pinned with `contacts
keep`. Nobody is forgotten: the bot still knows them, and if it needs to
send them something (a relayed message, a room post) it puts them back on
its radio first. Someone who was dropped can also just DM the bot or send
an advert as usual.

**How the bot sends DMs.** Every DM it sends (replies, welcomes, reports)
waits in a queue and goes out one at a time per person: the next message
to you only after your radio has acknowledged the last one. Several
people are served in turn, so a long reply to one person doesn't hold up
anyone else. With no acknowledgement it resends after 30 s, then floods
it after 60 s; after 90 s it **parks** you: your messages wait until the
bot hears from you again (any DM, or your advert), then continue where
they stopped. A reply to a command you sent more than 15 minutes earlier
is dropped rather than delivered late. A message that reaches you more
than 5 minutes after it was written starts with when it was written,
e.g. `12/9 2:25p Report: ...`, and the app shows that time too.

**Profiles.** Nothing about you is stored unless you set it, and you can
remove it any time. Fields: `name` (name or handle), `call` (callsign),
`loc` (town or area, never an exact location), `gear` (radio, node,
antenna), `note`. The owner can add more. A conversation:

```
You:  set call KA0XYZ
Bot:  Saved call: KA0XYZ - anyone here can see it (whois). vis call private to hide it.

(When the bot is in a federation group your profile is on every bot of it, and the reply says "anyone in group NAME can see it". `private` fields stay between you and the owners, on every bot.)

(In a federation group STATREPs are shared too: one filed on any bot shows on every bot's `statreps`, `statrep NAME` and web pages, about half a minute later. Each bot numbers reports its own way, so `#N` can differ between bots.)

(Rooms too: in a federation group every room is on every bot, with its posts, members, password, bans and settings. Post or join on whichever bot you reach; the bot that heard you last delivers to you, and what you've read on one bot isn't sent again by another. Each bot numbers posts its own way, so `#N` can differ.)

(And your web account: in a federation group the same username and password work on every bot's web pages, and a password change on one works on all. A browser new to a bot's pages still asks for a code there.)
You:  set loc Lawrence KS
You:  vis loc private
Bot:  loc is now private.
You:  me
Bot:  You: Bob, user | call KA0XYZ | loc Lawrence KS (private) | share off
Them: whois bob
Bot:  Bob (b0b0b0b0): call KA0XYZ | heard 2m ago
```

**Playback** (`last` / `days`). Ask for a channel's history and it comes
by DM, oldest first, every message whether you saw it or not, one line
each: `12/9 2:25p Alice: hello`. Several short lines share one DM to save
airtime; long ones are cut with `...`. The first answer says how many and
roughly how long (`#test: last 10 of 37, oldest first, 3 msgs ~9s`); the
last DM ends with `end of #test (10)`. Examples:

```
last #test            the last 10
last #test 50         the last 50
last #test all        everything held (up to 500)
days Public 2         the last 2 days (newest 100)
days Public 7 all     the whole week, up to 500
stop                  cancel what hasn't been sent yet
```

Private channels (Geeks) play back only to owners and the channel's
members. Others get 4 playbacks an hour. Unlogged channels only have what
arrived since the bot last restarted. Playback is in the standard user list, so
everyone you `allow` can use it.

Private channels are added on the Pi with `add_channel.py` (section 2).

---

### Over Reticulum (LXMF, e.g. Sideband)

RoboCore-One also has an LXMF address (ask the owner, or look for
RoboCore-One in Sideband's announces). Send it the same commands as by
DM: `help`, `ping`, `status`, `info`, `rooms`, `last #test 10`, ...
Same rules: guests get `info` and `help`, the owner decides the rest (the
owner can `allow` you by your Sideband name once you've messaged the
bot). Answers come back in one message, usually within a few seconds; a
playback comes as one message too, not a string of short ones.

Rooms and relays work across both: a room can have MeshCore and Sideband
members, and `@name text` reaches someone on the other network
(`[Ann] text`). To the bot your Sideband identity and your MeshCore radio
are two different people, each with their own rights, rooms and
`use` room. If you're out of reach, messages wait for you at the bot
(never at a propagation node) and go when you next message the bot or
your app announces itself.

Not over LXMF: `verify`. If the bot's main program is down
you get "can't run commands right now" after about 20 seconds.

### Other RoboCores (federation)

There are two RoboCore bots now, **RoboCore-One** and **RoboCore-Two**,
and more can join. They talk to each other over Reticulum, so:

- **Your rights follow you.** If either bot's owner allows or blocks you,
  that holds on both. Each bot keeps its own owners.
- **`@name` reaches people near the other bot.** The bot that heard them
  most recently sends it on its own radio; they see `[You] text` from that
  bot. The away/delivered notes come back to you, and `re` works back.
- **Shared rooms.** Rooms belong to one bot and stay local unless its
  owner shares them. A shared room shows in `rooms` on the other bots as
  `lobby@One`. From any bot you can `join lobby`, `leave lobby`,
  `>lobby text`, `use lobby` and `who lobby`. The room's home bot
  decides (passwords, bans, read-only) and its answer comes to you
  through your bot. If your bot has its own room with the same name, use
  `lobby@One` for the shared one. These work from another bot too:
  `mute lobby 2h`, `last lobby 20` / `days lobby 2` (`stop` works),
  catching up on what you missed when you re-join, and, if you're one of
  the room's owners, `rset`, `rpw`, `kick` and `member`. Being an owner
  of your own bot gives no rights in another bot's room. If you post and
  some members are near another bot, you get a second summary from it:
  `lobby #42 via Two: 1/2 delivered (Dan held)`.
- **Waiting messages follow you.** If a bot couldn't reach you (you're
  parked there) and then another bot hears you, your waiting relays, notes
  and room posts move to that bot and come from it, with their times.
- **Owner:** `peers` (each bot: up or DOWN, last seen, anything waiting),
  `peer add TAG <its LXMF address>` and `peer del TAG` (both bots must add
  each other), `rset ROOM federate yes|no` (share a room or make it local
  again).

## 9. What gets logged

- **Logged channels** (all of them today, including Geeks): every message's
  text, who sent it and when, **kept forever** in the bot's log database
  on the Pi — for search, catch-up, and weekly recaps. `!info` / `info` tell
  anyone whether a channel is logged.
- A channel set to **not logged** keeps only who/when on disk; the text
  stays in the bot's memory (last 500 messages) and is gone on restart.
- **DMs to and from the bot** are logged, with each delivery attempt and
  acknowledgement.
- The logs are on the Pi only, readable by the owner only, never in git.
- Owner views (on the Pi, `cd ~/RoboCore` first): `./show_history.py`,
  `./watch_channel.py <channel>`, `./show_queue.py`, `./show_config.py`; change a setting
  with `./set_config.py`.

---

## 10. Troubleshooting

| Problem | Likely cause |
|---|---|
| The bot doesn't answer anything, and my DMs get no delivered tick | The bot or its Pi is down. Owner: check the Pi (monitor, or `ssh`); if it's frozen, unplug it for 10 seconds. It starts by itself, DMs the owner `RoboCore-One rebooted...`, and anything queued for people goes out then. A DM with no delivered tick didn't reach the bot: send it again once it's back. |
| RoboCore-One isn't in my contacts | Not heard its advert yet (every 12 h); ask the owner for `advert`. Check radio settings match. |
| My DM shows no delivered tick | Out of range, or no path yet; the app retries. Send an advert first so the bot learns a route. |
| The bot's answers come late, all at once | You were out of range and got **parked**; sending anything (or an advert) resumes them. Owner: `queue` shows who's waiting, `unpark <name>` retries now. |
| DM delivered but no answer | Guests only get `info` and `help` (once per 30 s); other commands are ignored until the owner sends `allow <you>`. Blocked people get nothing. |
| No answer over LXMF (Sideband) | Wait 20–30 s: if the main program is down, the "can't run commands" answer comes after 20 s. Guests only get `info`/`help`. The bot must have announced (Sideband shows it) and know your key: press Announce in Sideband once. |
| `!info` gets no answer | Someone asked in the last 5 minutes, or (private channel) your secret doesn't match. |
| Can't see Geeks messages | The name doesn't matter, the secret does: re-add with the exact 32-character secret or scan the QR again. |
