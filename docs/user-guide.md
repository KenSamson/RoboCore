# RoboCore-One user guide

RoboCore-One is a MeshCore node run by a bot on a Raspberry Pi. It listens
on the mesh, answers a few commands, and keeps a log of its channels so
people can see later what was said. This guide covers:

1. [Adding the private channel **Geeks** to your MeshCore app](#1-adding-the-geeks-channel-owner) (owner)
2. [Sharing a private channel with someone else](#2-sharing-a-private-channel)
3. [A brand-new person, from nothing to using the bot and the channels](#3-a-brand-new-person-from-scratch)
4. [Commands](#4-commands)
5. [What gets logged](#5-what-gets-logged)
6. [Troubleshooting](#6-troubleshooting)

"Boards" today means **channels**: Public, hashtag channels like `#test`,
and private ones like `Geeks`. Bot-hosted rooms with catch-up and playback
are designed ([robocore-spec.md](robocore-spec.md)) but not built yet.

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

Everyone starts as a **guest**: only `info` and `help` (one answer per 30 s).
To let someone use the bot, the owner DMs RoboCore-One:

| Owner sends | Result |
|---|---|
| `allow Bob` | Bob becomes a **user**: `ping`, `temp`, `status`, `where`, `channels`, `info`, `help`. The bot DMs Bob a welcome. |
| `perms Bob ping,where` | Bob gets **exactly** those (plus `info`, `help`); also allows him if he wasn't. Owner commands can be given one at a time this way, e.g. `perms Bob ping,advert`. |
| `perms Bob` | shows what Bob can use |
| `perms Bob default` | back to the normal user list |
| `deny Bob` | back to guest (and drops his own list) |
| `block Bob` | the bot ignores Bob completely (`deny Bob` undoes it) |
| `users` | who is allowed (`*` = own list) and who is blocked |

Notes:
- The person must be in RoboCore-One's contacts, so **they advert first**
  (step 1). Names are matched exactly (any case), then by the start of
  the name; if two match, the bot lists them with key prefixes — use
  `allow b0b0b0b0`.
- Identity is the radio's key, not the name: renaming a radio doesn't
  change what it may do; a different radio with the same name gets
  nothing.
- Admin commands (`reboot`, `join`, `leave`, `describe`, `allow`, …) stay
  with the owner unless given explicitly with `perms`.
- The normal user list is the setting `[bot] user_commands`; the guest
  list is `[bot] public_commands` (see `./show_config.py bot`).

What the owner can see about a newcomer (on the Pi):

```bash
cd ~/RoboCore
./show_history.py -p NAME -i      # everything to/from that name, with key prefix
./show_history.py -k role         # who was allowed/denied/blocked, and by whom
```

---

## 4. Commands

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
| `where` | your distance from RoboCore-One |
| `advert` | flood advert now (not more than one per 5 min) |
| `channels` | the radio's channel slots |
| `join #name` / `leave #name` | add/remove a hashtag channel |
| `describe <channel> <text>` | set the description (`describe <channel>` shows it, `describe <channel> -` clears it) |
| `reboot` | reboot the Pi |
| `allow` / `deny` / `block <name>` | let someone use the bot / back to guest / ignore them |
| `perms <name> [cmd,cmd \| default]` | show or set one person's own command list |
| `users` | who is allowed and blocked |

Private channels are added on the Pi with `add_channel.py` (section 2).

---

## 5. What gets logged

- **Logged channels** (all of them today, including Geeks): every message's
  text, who sent it and when, **kept forever** in the bot's log database
  on the Pi — for search, catch-up, and weekly recaps. `!info` / `info` tell
  anyone whether a channel is logged.
- A channel set to **not logged** keeps only who/when on disk; the text
  stays in the bot's memory (last 500 messages) and is gone on restart.
- **DMs to and from the bot** are logged.
- The logs are on the Pi only, readable by the owner only, never in git.
- Owner views (on the Pi, `cd ~/RoboCore` first): `./show_history.py`,
  `./watch_channel.py <channel>`, `./show_config.py`.

---

## 6. Troubleshooting

| Problem | Likely cause |
|---|---|
| RoboCore-One isn't in my contacts | Not heard its advert yet (every 12 h); ask the owner for `advert`. Check radio settings match. |
| My DM shows no delivered tick | Out of range, or no path yet; the app retries. Send an advert first so the bot learns a route. |
| DM delivered but no answer | Guests only get `info` and `help` (once per 30 s); other commands are ignored until the owner sends `allow <you>`. Blocked people get nothing. |
| `!info` gets no answer | Someone asked in the last 5 minutes, or (private channel) your secret doesn't match. |
| Can't see Geeks messages | The name doesn't matter, the secret does: re-add with the exact 32-character secret or scan the QR again. |
