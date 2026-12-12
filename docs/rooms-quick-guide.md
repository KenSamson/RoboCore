# Rooms: quick guide

A **room** is a group chat the bot keeps. You talk to it by DM, from
MeshCore or from Sideband (LXMF), and every member gets every post as
their own DM, even if they were away when it was sent. (The full story is
in the [user guide, §6](user-guide.md#6-rooms).)
A printable one-page card of the commands: [RoboCore-rooms-card.pdf](RoboCore-rooms-card.pdf)
(rebuild with `python docs/make_rooms_card.py`).

You need to be allowed to use the bot first (guests can't use rooms).

## The five commands you need

| Send to the bot | Does |
|---|---|
| `rooms` | list the rooms you can join |
| `join NAME` | join one (`join NAME password` if it has one) |
| `use NAME` | from now on, plain text you send goes to that room |
| `>NAME text` | post one message to a room, without `use` |
| `use -` | stop: plain text is a command again |

Commands still work while you're in `use` mode, so `rooms`, `ping`,
`who NAME` and so on are answered as usual. Send `use` alone to see
which room you're posting to.

## Local rooms and shared rooms

> **In a federation group (One and Two are one, since 2026-12-11)** every
> room is on every bot: use the plain name (`lxtest`) whichever bot you
> talk to; it's the same room. What follows (`@Two` names) is only for
> rooms of bots outside your group.

Each room lives on one bot. A room that its owner has shared with the
other RoboCores shows up on every bot, with its home bot's name after
an `@`:

```
You:  rooms
Bot:  Rooms: lxtest * (2), lxtest@Two. * = yours. join NAME
```

Here `lxtest` is a room on the bot you're talking to, and `lxtest@Two`
is a different room that lives on RoboCore-Two. They are two separate
conversations that happen to share a name. **Copy the name exactly as
`rooms` shows it:**

```
join lxtest@Two
use lxtest@Two
>lxtest@Two hello from the radio
```

If there's only one room with that name, the short name (`join lxtest`)
is enough. If your bot also has its own room with that name, the short
name means your bot's own room, so add `@Two`.

People in a shared room can be on either bot and on either network. A
MeshCore user joining through RoboCore-One and a Sideband user talking
to RoboCore-Two see each other's posts: `[lxtest] Name: text` on the
room's home bot, `[lxtest@Two] Name: text` on the other one. The
room's home bot decides passwords, bans and read-only, even for people
joining through another bot.

## A first session, start to finish

```
You:  rooms
Bot:  Rooms: lxtest@Two. * = yours. join NAME
You:  join lxtest@Two
Bot:  lxtest@Two is at Two: asked it to add you; its answer follows.
Bot:  You're in lxtest (2 members). ...
You:  use lxtest@Two
Bot:  Plain text now posts to lxtest@Two (commands still work). use - to stop.
You:  hello everyone
Bot:  [lxtest] Alice: hi, welcome!
You:  use -
```

## More, when you want it

| Send | Does |
|---|---|
| `who NAME` | who's in it (`(away)`: the bot is holding posts for them) |
| `last NAME 20` / `days NAME 2` | catch up on what was said (`stop` cancels) |
| `mute NAME 2h` / `mute NAME off` | quiet for a while (`30m`, `2h`, `1d`, `1w`) |
| `leave NAME` | leave; joining again later catches you up |
| `info NAME` | about a room: description, members, locked or open |
| `me` | your profile, including the rooms you're in |

## For owners

| Send | Does |
|---|---|
| `radd NAME` | make a room on this bot (a-z, 0-9, `_`, `-`, up to 20 characters) |
| `rset NAME federate yes` | share it with the other RoboCores (`no` makes it local again) |
| `rpw NAME password` / `rpw NAME -` | lock it with a password / unlock |
| `rset NAME invite on` / `readonly on` | members only by invitation / announcements only |
| `rdel NAME` | close it (posts are kept; `radd NAME` reopens it) |

A room is made on the bot you send `radd` to. RoboCore-Two has no radio
yet, so make its rooms from Sideband.
