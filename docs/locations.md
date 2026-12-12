# Locations: where they come from, where they're kept, how they're used

Notes for whoever works on `where`, places, the Seen and person pages, or
STATREP locations. State as of 2026-12-12, with spec §26 built: every
distance is from the one asking, and a location is private unless the
person shares it.

## Two separate kinds of location

1. **Places** (`positions` table): where someone's **device** said it
   was: GPS from their radio or phone. Automatic, owners only.
2. **Profile location** (`user_info` fields `loc` (town/county), `grid`,
   `latlon`): what the **person typed** in their profile. Copied into
   each STATREP when it's filed (`statreps.loc/grid/latlon`), so a report
   keeps where they said they were at the time. Not from GPS.

The rest of this page is about places.

## Where places come from

Only from the person's own device; the bot never guesses.

| Source | When | Code |
|---|---|---|
| `advert` | their MeshCore radio sends an advert with a position | `listener.py` (contact adverts) |
| `telemetry` | the bot asks their radio (`where NAME`, web "📡 Ask their radio now"); their radio must allow telemetry and location for the bot | `listener.ask_position` |
| `sideband` | Sideband with telemetry on adds its location to every message | `lxmf_bot.py` |
| `via TAG` | another bot of the group heard them and passed on **its newest** position of them (with `[federation] share_places`, on) | `groupheard.py`, `federation._heard` |
| `self` | the bot's own radio position, at connect | `listener.py` |

## Where they're stored

`positions` in each bot's `data/robocore.db` (schema v17, `places.py`):

- one row per **stay**: `pubkey` (radio key, or `lxmf:` + address),
  `user_id`, `lat`, `lon`, `alt`, `source`, `first_at`, `last_at`,
  `times` (how often heard there);
- a move of more than `[places] same_m` (100 m) starts a new row; staying
  put only updates `last_at` and `times`;
- kept `[places] keep_days` (90), then deleted (`places.tidy`);
- **per bot**: the full history isn't copied between bots. Only each
  bot's newest own position of a person travels (as `via TAG`), so each
  bot's history differs. It travels **as it changes** (owner 2026-12-12):
  a move of more than `same_m` at once, a newer fix of the same place at
  most every `[places] share_min` (5 min; raise it if the bots chatter
  too much). Telemetry answers and adverts the radio kept by itself
  count too. A stay extended by a newer fix takes that fix's source. One has the advert history from its radio; Two
  and Zero mostly have Sideband and `via` rows;
- in the nightly backups like everything else. The coordinates never go
  in git.

## Is the history easy to see?

**Yes, on the web, for owners:** People → a person → **📍 Places**: up
to 100 stays, newest first. Each row has:
- the grid square and lat/long, with a link to OpenStreetMap;
- the altitude;
- the distance and heading from you (the signed-in owner), if the bot has a position for you;
- first and last time there;
- how many times they were heard there, and from which source;
- how far they had moved from the stay before.

The **Seen** page shows each person's last place.

**Not so easy:**
- No map of a whole track (each row links to its own map).
- No history over the mesh: `where NAME` gives only the newest.
- No history merged across bots: check each bot's page.
- A radio and a phone are two people (spec §24 not built), so one human's
  history is split in two.

Reading it by hand on a Pi:
```
.venv/bin/python -c "import sqlite3; c=sqlite3.connect('data/robocore.db'); [print(r) for r in c.execute(\"select datetime(last_at,'unixepoch','localtime'),source,round(lat,4),round(lon,4),times from positions where user_id=(select id from users where name='NAME') order by last_at desc limit 20\")]"
```
(Don't paste real coordinates anywhere public.)

## How places are used

| Where | What it shows | Who |
|---|---|---|
| `where` (mesh) | your own position the bot knows (device, age); by radio also asks your radio | users |
| `where NAME` (mesh) | their newest place, distance and heading from you, their device and age, yours; asks their radio | users and owners, **only if NAME shares with them** |
| `where bot` / `where TAG` (mesh) | a bot's radio position from you (`[places] bot_<tag>`, group-wide) | users and owners |
| web Seen | last place per person who shares with you (grid, distance from you) | owners |
| web person page | the history table above; "Ask their radio now" (only if they share) | owners |
| group sync | newest position travels with "heard" rows | bots |
| STATREPs | **not** places: the profile location (above); exact lat/long only on the web, never over the air | owners, `statrep` tag |

Privacy rules that hold today: a person's places are shown to others
only if they share them (`share location everyone|searchteam|off`, tags
`share_location_everyone` / `share_location_searchteam`; the
`searchteam` tag, owners always; off by default, owners included);
positions are still recorded for everyone; nothing exact over the air
in STATREPs; positions come only from devices that chose to send them;
the street address is never stored in a report. Owners may also turn
someone's sharing on for now (debugging); the privacy and emergency
side is in the backlog.

## Spec §26 (built 2026-12-12)

Every distance and heading is **from the asker to the person** (or from
the signed-in owner on the web), never from a bot, in `[places] units`
(km or mi, group setting). `where bot` / `where One` give a bot's
position; each bot writes its own to `[places] bot_<tag>` at connect
(when it moved more than `same_m` or a day went by). Who may find whom:
§26.11 and the privacy rules above. Code: `places.py` (`leg`,
`fmt_age`, `may_find`, `set_sharing`, `note_bot`), `listener.py`
(`cmd_where`, `where_other`, `where_bot`, `where_line`). How to set
sharing: [location-sharing.md](location-sharing.md).

Ideas not asked for yet (ask the owner before building):
- a map page of a person's track;
- merging history across bots.
