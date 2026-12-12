# Location sharing: who can find you with `where`

How to turn someone's location sharing on or off (spec §26.11). It is a
**tag on the person**, so it's the same on every bot of the group and
reaches the others within about a minute, whichever bot you set it on.

## The three levels

| Level | Tag on the person | Who can use `where NAME` on them |
|---|---|---|
| **off** (the default) | none | nobody, owners included |
| **searchteam** | `share_location_searchteam` | people with the **`searchteam`** tag (owners always count) |
| **everyone** | `share_location_everyone` | any user or owner; never guests |

`where` about yourself always works. The bot records positions for
everyone either way; sharing only decides who else sees them, by `where`
and on the owners' web pages (Seen, Person → Places, "Ask their radio
now").

A radio and a Sideband are **two people** to the bot (e.g. RadioManAlpha
and RadioManAlpha_p): set each one.

## The person sets their own

By radio or Sideband, a DM to any bot:

```
share location everyone
share location searchteam
share location off
share location            (shows what you have now)
```

Or on the web: **Profile** → "📍 Who may find me with where" → Save.

## An owner sets it for someone

Allowed for owners for now (owner's decision 2026-12-12, for debugging;
the privacy and emergency side is in the backlog). Any of these:

**By radio or Sideband:**

```
share location NAME everyone
share location NAME searchteam
share location NAME off
```

**With the tags directly** (the same thing, one tag at a time):

```
tag NAME share_location_everyone
untag NAME share_location_everyone
tag NAME share_location_searchteam
untag NAME share_location_searchteam
```

If someone has both tags, `everyone` wins. `share location` keeps only
one; with `tag` remove the other yourself.

**On the web:** Owner → People → the person → 🏷️ Tags: type
`share_location_everyone` (or pick it from the list) and **Add tag**; ✖
removes it. The 📍 Places card shows "location sharing: everyone /
searchteam / off".

## The search team

`searchteam` is a tag on the people who may find those sharing with the
search team:

```
tag NAME searchteam
untag NAME searchteam
```

Owners get it by themselves (each bot adds it to any owner identity
missing it, every minute) and always count as the team, so untagging an
owner doesn't stick while they're an owner.

## Checking

- `share location` from that person: their level.
- `tags` (owners): everyone's tags, on any bot.
- Web: the person's page, 📍 Places card heading.
- From someone else: `where NAME`. Not shared →
  `NAME doesn't share their location with you.`

## From a script on a Pi (the assistant)

People data changed outside the listener must go through the group's
change log, or it stays on one bot:

```
cd ~/RoboCore && .venv/bin/python - <<'EOF'
import robodb, people, places
db = robodb.RoboDB(); db.open()
people.share_from(db)                      # first, or the change stays on this bot
uid = db.state.execute("SELECT id FROM users WHERE name = ?", ("NAME",)).fetchone()[0]
print(places.set_sharing(db, uid, "NAME", "everyone", "OWNER (via Claude)"))
EOF
```

## Current settings

- 2026-12-12: **RadioManAlpha** and **RadioManAlpha_p** (the two owner
  identities) share with **everyone** (set on One, owner's ask).
