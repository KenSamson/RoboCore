# RoboCore — handoff (state as of 2026-12-12, midday CST)

## 0. Start here (new AI session)

This section is the whole briefing. The rest of this file (§1 onward) is
the reference map; parts of §7-§8 are history from before federation
(marked below).

### 0.1 Where the project is

| | |
|---|---|
| **Project folder (PC)** | `C:\Users\ka0pi\Documents\Dev\RoboCore-1` (Windows 11; PowerShell is the main shell, Git Bash also there; `gh` works only in PowerShell) |
| GitHub | https://github.com/KenSamson/RoboCore, **public**, branch `main` (the Pis pull from it) |
| RoboCore-One | Pi Zero 2 W, **the only radio** (MeshCore on `/dev/ttyACM0`). `ssh -n -o BatchMode=yes radiomanalpha@RoboCore-One.local` (LAN 192.168.216.59) |
| RoboCore-Two | Pi Zero 2 W, no radio (LXMF only). `RoboCore-Two.local` often doesn't resolve from the PC: use `ssh -n -o BatchMode=yes -o HostKeyAlias=RoboCore-Two.local radiomanalpha@192.168.216.84` |
| RoboCore-Zero | Pi 5, 16 GB, NVMe, no radio. `ssh -n -o BatchMode=yes radiomanalpha@192.168.216.82` (the IP; `.local` is unreliable). Has full sudo (say before installing/changing system settings/rebooting) |
| On each Pi | checkout `~/RoboCore`, venv `~/RoboCore/.venv`, DBs `data/robocore.db` (state, schema **v28**) and `data/robocore-log.db` (log, v3), logs in `logs/` |

All three are in federation group **RoboCore-Fed0** and on the internet
through their own Cloudflare tunnels (public and `-admin` addresses; the
domain stays out of git).

### 0.2 What to read, in this order

1. **[CLAUDE.md](CLAUDE.md)** (loaded automatically): access, rules,
   gotchas, the normal change → test → deploy workflow. Its "Rules /
   gotchas" list is the most important part; each one bit us once.
2. **This §0** (state, what's switched on, what's open, how the owner
   works).
3. **[docs/system-overview.md](docs/system-overview.md)**: the big picture
   (MeshCore + LXMF + three bots, who delivers what) and the **FAQ**
   (§8: identity, web accounts, what's shared, channels vs rooms...).
   Read it all; it's the quickest way to the mental model.
   Then **[docs/federation-overview.md](docs/federation-overview.md)**:
   how the three bots act as one system, what is shared and what stays
   per bot, who delivers to whom.
4. **[docs/backlog.md](docs/backlog.md)**: everything asked for and not
   built. New asks go there.
5. **[docs/owner-tests.md](docs/owner-tests.md)**: what the owner still has
   to try on air / Sideband / browser. Add a row for anything new that
   only the suites cover.
6. **[docs/backups-and-sync.md](docs/backups-and-sync.md)**: how the
   nightly backups (Pi copies, Mega) and the group sync work, and how to
   check both. Read it before touching either.
7. **[docs/testing-guide.md](docs/testing-guide.md)** before running or
   adding tests (counts and suite table must stay current).
8. Skim **§1-§6 and §11-§15 of this file**: code map (§4), settings (§5),
   and how rooms, relay, contacts, LXMF and federation work.
9. **Only for the task at hand:**
   - [docs/robocore-spec.md](docs/robocore-spec.md): §22 web screens,
     §23 one system per group (built: v1.0.0), §24 linked identities
     (design, **don't build**), §25 landing page and news (built),
     §26 `where` from you to them and §26.11 location sharing (built
     2026-12-12; "As built" at the end of §26.11).
   - [docs/location-sharing.md](docs/location-sharing.md): how to set
     who can find someone with `where` (tags on the person).
   - [docs/locations.md](docs/locations.md) for anything about `where`,
     places, the Seen/person pages or STATREP locations (sources,
     storage, the history view, privacy).
   - [docs/federation-build.md](docs/federation-build.md) before touching
     federation (add to its log as you go).
   - [docs/user-guide.md](docs/user-guide.md) when users see the change
     (and [docs/rooms-quick-guide.md](docs/rooms-quick-guide.md)).
   - `docs/make_command_reference.py` when a mesh command changes (rebuild
     `docs/RoboCore-commands.pdf`); `docs/make_overview_pdf.py` when the
     overview or FAQ changes (keep its FAQ list the same as the .md).
   - [docs/cloudflare-setup.md](docs/cloudflare-setup.md),
     [docs/new-pi-setup.md](docs/new-pi-setup.md),
     [docs/rebuild-a-bot.md](docs/rebuild-a-bot.md),
     [docs/cloud-backup-plan.md](docs/cloud-backup-plan.md) for Pi work.
   - [SESSION_NOTES.md](SESSION_NOTES.md): full history and commit list;
     search it (e.g. for a feature name), don't read it all.
10. The assistant's memory file (`MEMORY.md` in the Claude project folder,
   loaded automatically): run test suites visibly in a Terminal tab.
11. Old session transcripts (only if a detail is missing everywhere
   else): `transcripts/` in the project folder, gitignored (zips from
   the app's Export; they hold private details: never commit or share).

### 0.3 State (checked 2026-12-12 morning)

- **Version 1.0.0** (tag `v1.0.0`, 2026-12-11) plus: landing page and
  news (spec §25, schema v28), the LXMF 'sending' fix, spec §26, FAQ on
  channels. Last commit at handoff: see `git log` (99beb69 and this one).
- **Tests:** 1459 cases full (`python tests/run_tests.py --full`, ~3 min),
  1438 regression (default, ~2 min), all passing at the last run (2026-12-14, after menu reboots in the health report; test_health).
- **All three bots:** listener, robocore-lxmf, robocore-web, rnsd active;
  schema 28; `group_digest.py` identical on all three (every area:
  people, profiles, statreps, rooms, news, settings, web accounts,
  heard); no LXMF rows stuck 'sending'; `check_live.sh` 0 problems (Two
  and Zero only warn "no radio").
- **Backups 2026-12-12:** 03:30 every bot backed up (integrity ok), 03:35
  copies between Pis ok (One → Two and Zero, Two → Zero, Zero → Two),
  04:00 Zero uploaded all three to Mega (encrypted, checked, 3 kept each).
- **The owner's first news post** "Web site live!" (from the web) is on
  all three bots.

### 0.4 Switched on for the owner's testing (remind them; ask before changing)

- `[web] outside_anonymous yes` on all three: signed-out STATREPs from
  outside (capped 30/day/bot). A test one from "RadioWomanAlpha" exists.
- `[web] outside_detail` (default on): signed-in owners and the
  `statrep` tag see full STATREP pages on the public address.
- RadioManAlpha and RadioManAlpha_p are tagged `statrep`.

### 0.5 Open: waiting on the owner or decided "later"

- **Owner to try** (owner-tests.md): news (owner News page, `news` /
  `news N` by radio and Sideband, room push, edit/delete reaching
  peers); statreps by radio; tagged sign-in on the public address; Talk
  order; plus the older rows needing a second person ("Bob").
- **Spec §26 built 2026-12-12** (`where` from you to them, `where bot`,
  `[places] units`, location sharing §26.11): owner to try on air
  (owner-tests §15). Owners may turn on someone's sharing for now
  (debugging); the privacy/emergency question is in the backlog.
- **Don't build:** spec §24 linked identities (owner: "do not build it
  yet"; 2026-12-13: "Linked identities may never be built. there are
  reasons for that."). RadioManAlpha (radio) and RadioManAlpha_p
  (Sideband) stay two people; Meshtastic nodes will be separate too.
- **Not built from §25:** net control posting news (§25.4).
- **Spec §29 Meshtastic** (designed 2026-12-13, not built; owner: design only): owner answered §29.23 (Zero, group channel only, CLIENT_BASE, colours, notices, weekly export, separate people); open: USB or Wi-Fi radio, and the radio itself. Low-traffic mode designed in §29.25 (optional). Reference code (Meshtastic library, protobufs, firmware, six other bots) on the PC in `C:\Users\ka0pi\Documents\Dev\reference\`, outside the repo.
- **Backlog:** F10 health module; web codes for people without a radio;
  logs in RAM on SD-card Pis; and the rest of docs/backlog.md.
- **Hardware:** radios for Two and Zero (when one arrives: plug in, stop
  the listener, `setup_radio.py --name ...`, start it, then channels;
  docs/new-pi-setup.md).
- **Watch:** Two's Wi-Fi chip hiccups (brcmfmac errors).
- **Zero's full sudo** stays until the owner says to remove it.

### 0.6 How the owner works (follow this)

- Plain, short answers; they read on a phone sometimes. Use they/them.
- New features: they often say "write a spec", review it here, then
  "approve, build later" or "build it". Specs go in robocore-spec.md
  as a new § with the owner's decisions recorded; asks go in the
  backlog. Don't build a spec that isn't approved.
- When they say "I'm going to bed, resolve issues on your own": build,
  test (`--full` for schema/federation), deploy, verify live on all
  three, update the docs, and leave a clear morning summary.
- After a build: update SESSION_NOTES (timeline + commit list),
  HANDOFF, user guide, owner-tests, testing-guide counts, and the PDFs
  when commands or the overview change (CLAUDE.md workflow steps 6-8).
- Deploy order after a schema change, on each Pi: listener (it migrates,
  and sends an advert: batch restarts), wait for the new schema, then
  robocore-lxmf, then robocore-web.
- Run test suites visibly in a Terminal tab so they can watch.
- Never print secrets (keys, `secrets/`, backup folders, rclone.conf,
  cloudflared certs/tokens), never put the domain, LXMF addresses,
  Wi-Fi or exact coordinates in git; never type their passwords.

### 0.7 Learned in the last sessions (also in CLAUDE.md)

- **Federation is pull-based:** a change reaches peers when their SYNC
  heartbeat (10 min) shows they lack it, usually under a minute after a
  change in practice. `group_digest.py` leaves out changes younger than
  5 min, so digests differ briefly after a change: wait and rerun.
- **Restarting robocore-lxmf right after the listener queued federation
  messages** used to leave them 'sending' and stall that bot for up to
  an hour; fixed 2026-12-12 (resent at start and every 10 min). After a
  deploy, still check `lxmf_queue` for old 'sending' rows.
- **Windows console is cp1252:** ad-hoc Python printing emoji needs
  `PYTHONIOENCODING=utf-8`; test labels stay ASCII.
- **Scripts changing people data** outside the listener call
  `people.share_from(db)` first.
- **`where`** (spec §26, built 2026-12-12) measures only from the one
  asking; a person's location is private unless they `share location`
  (owners count as the search team and get the `searchteam` tag by
  themselves). Tags can be 30 characters now.
- **Channels are per radio** (never reach Sideband, never shared by the
  group); rooms are the group-wide, both-networks way. See the FAQ.

---

## 1. What RoboCore is

A **Raspberry Pi Zero 2 W** (`RoboCore-One`) with a **MeshCore companion
LoRa radio** on USB. A Python service, `listener.py`, owns the radio and
acts as a bot on the mesh:

- answers **DM commands** (with roles: owner / allowed users / guests / blocked),
- **logs** every DM, ACK, retry, advert and channel message to **SQLite**,
  kept forever (per-channel `logged` switch),
- answers **`!info` / `!help`** posted in its channels,
- sends every DM through a **round-robin delivery engine**: queued in the
  DB, one in flight per person, ACK-tracked (retry at 30 s, flood at 60 s,
  park at 90 s until the person is heard again), survives restarts,
- keeps the radio's clock right, adverts every 12 h with a status report
  to the owner.

The owner's own node is **RadioManAlpha** (key prefix `0ef56ae89e98`).

The long-term plan ([docs/robocore-spec.md](docs/robocore-spec.md)):
store-and-forward DM relay, bot-hosted rooms with per-member ACKed
delivery and playback, and bot-to-bot federation over **Reticulum** —
extending MeshCore *through the bot*, never by bridging packets.

## 2. Where things are

| | |
|---|---|
| GitHub | https://github.com/KenSamson/RoboCore — **public**, branch `main` |
| Dev PC | Windows 11, repo at `C:\Users\ka0pi\Documents\Dev\RoboCore-1` |
| Pi | `ssh radiomanalpha@RoboCore-One.local` (key auth from the PC); checkout `~/RoboCore`, venv `~/RoboCore/.venv` |
| Second and third Pi | **RoboCore-Two** (Pi Zero 2 W) and **RoboCore-Zero** (Pi 5): no radios yet; listener runs without a radio (LXMF commands work), robocore-lxmf and robocore-web running, peers of One in group RoboCore-Fed0. How to reach them: §0.1. When a radio arrives: plug it in (the listener connects by itself) → `setup_radio.py` (listener stopped) → channels ([docs/new-pi-setup.md](docs/new-pi-setup.md) steps 5, 10–12) |
| Radio | `/dev/ttyACM0`, node **RoboCore-One**, 910.525 MHz / BW 62.5 kHz / SF7 / CR5 / 20 dBm |
| Services | `robocore-listener` (the bot), `rnsd` (Reticulum, transport off), `robocore-lxmf` (the LXMF bot, after rnsd), `robocore-web` (the web pages, Gunicorn on 8080), `cloudflared` (the tunnel) — on all three Pis, enabled at boot |
| Databases | `~/RoboCore/data/robocore.db` (state + settings + DM queue + rooms + LXMF queue + federation and group tables + news, **schema v28**), `~/RoboCore/data/robocore-log.db` (event log, schema v3, FTS5) — mode 600, gitignored |
| Text logs | `~/RoboCore/logs/listener.log` (runtime), `logs/messages.log` (TSV, still written while `[logging] tsv = yes`), `logs/backup.log` |
| Backups | Each Pi: `~/RoboCore/backups/<date-time>/` nightly 03:30 (`backup_db.py --keep 30`, includes `secrets/`: never print). 03:35 copies: One → Two and Zero, Two → Zero, Zero → Two (`copy_backups.sh`, write-only keys via `rrsync`); receivers prune to 60 at 03:50. 04:00 Zero uploads every bot's newest to Mega, encrypted (`cloud_backup.sh`; never print rclone.conf). All in `logs/backup.log` |
| System journal | **Persistent since 2026-12-09 18:57** (`/var/log/journal`, capped at 200 MB). Raspberry Pi OS sets `Storage=volatile` in `/usr/lib/systemd/journald.conf.d/40-rpi-volatile-storage.conf`; overridden by `/etc/systemd/journald.conf.d/50-robocore-persistent.conf` (`Storage=persistent`, `SystemMaxUse=200M`). `journalctl --list-boots`, `journalctl -b -1` = the previous boot |
| Secrets | `~/RoboCore/secrets/` (700/600, gitignored): `Geeks.txt` + `Geeks.png` (private channel key + QR). Never print, commit or send them |

Channels on the radio (8 slots): `0 Public`, `1 #test` ("A really cool
test channel"), `2 Geeks` (private, "Conversations for geeks"). All logged.

## 3. How to work on it

**Change → deploy loop** (from the PC):

```powershell
python -m py_compile listener.py           # 1. edit + compile on the PC
git add … ; git commit ; git push          # 2. Pi pulls from GitHub (end commits with the Co-Authored-By line)
ssh -n -o BatchMode=yes radiomanalpha@RoboCore-One.local 'cd ~/RoboCore && git pull -q && sudo -n systemctl restart robocore-listener'
ssh -n -o BatchMode=yes radiomanalpha@RoboCore-One.local 'systemctl is-active robocore-listener; tail ~/RoboCore/logs/listener.log'
```

Then ask the owner to send the test message from RadioManAlpha, and read
the result with `./show_history.py` on the Pi.

**Test without airtime first: `python tests/run_tests.py`** (regression
tier, 1438 cases, about 2 min; `--full` = all 1459; `--changed` = only the suites for what changed (git), about 2½ min: before
schema/federation changes, releases, or when the owner asks; tiers in
`tests/tier.py` and the testing guide; `python tests/run_tests.py rooms` for one suite, `-v`
for every line). Each suite drives the real code against a fake radio in
a throwaway `ROBOCORE_DATA`, with no hardware and no real data, on the PC or
the Pi (no need to stop the listener). Run it before every deploy; add
cases to the matching `tests/test_*.py` when you change a feature. The
fake radios are small classes at the top of each suite (`send_msg`
schedules an ACK unless the person is "deaf", which is how parking is
tested).

**Rules that bit us** (full list in CLAUDE.md):
- Each listener **restart sends a flood advert + report** — batch changes.
- **One program per serial port**: stop the listener before any other radio
  script (`add_channel.py` does it itself).
- Don't `pkill -f listener.py` over SSH (kills the SSH command). Use systemctl.
- **Public repo**: no secrets, Wi-Fi, coordinates. Channel secrets never on
  a command line, in output you'll paste, or in git — filter
  `add_channel.py` output (it prints a QR of the secret).
- sudo with a password needs the owner. Passwordless only: start/stop/restart
  of `robocore-listener`, `rnsd` and `robocore-lxmf`, and `/usr/sbin/reboot`.
- Anything on RadioManAlpha (sending messages, app settings) — ask the owner.
- Use meshcore_py **2.3.24** on the Pi as the API reference (read its source
  in the venv), and MeshCore's `examples/companion_radio/MyMesh.cpp` for
  firmware behaviour.
- Message limits are bytes: DM replies ≤150, channel posts ≤130 (the
  radio prepends "RoboCore-One: "). Use ASCII `...`, not `…`.

## 4. Code map

| File | Role |
|---|---|
| `fedaudit.py` (F9 additions) | full sync first: `ready()` = a full sync within `[federation] full_sync_days` (30, group setting; `last_full_sync`); not ready: no audits by itself, peers' nightly ones answered NOT_READY, asks a ready peer for a full sync (`_want_full`); a new empty bot sends SYNC `hold` so peers hold the change log; monthly full sync at audit_hour; all expired: the lowest origin counts as good (owners told). Full syncs take everything (no settle cut). Owner-started audits (`sync audit/full`, `group merge`) always run; one asked during a run starts after it (`start_soon`) |
| `groupheard.py` | who heard whom group-wide (backlog B3 F8, schema v27): `group_heard` (person, bot origin, how, at, name, place); each bot writes its own rows from `federation.heard()` (30 min throttle) and the group layer carries them (kind `heard:<addr> <origin>`); arriving rows go into fed_heard (where, route(), hand-over) and the place into positions as via TAG if `[federation] share_places`. HEARD only to peers outside the group |
| `news.py` | the landing page and news (spec §25, schema v28): one `news` table (kind post / page / intro, gid; post: pinned, members_only, expires_at); rules (order, expiry, members only), `html()` (escaped, https links only), `mesh_list` / `mesh_one` / `chunks` for `news` / `news N`; `GroupNews` shares rows through the group layer (kind `news:<gid>`, audit area `news`, last change wins, deletes travel). Pages in web/app.py: `/` landing, `/bot`, `/news`, `/news/<gid>`, `/info/<slug>`, `/owner/news`; audit kind `news` |
| `groupweb.py` | web accounts group-wide (backlog B3 F7, schema v26): kind `web_account:<addr>` (username, password hash, state, lock, invited_by, pw_set_at); last change wins; a username taken by someone else here is left off; per site: fails, last login, sessions, trusted browsers, codes; the merge report shows username and state, never the hash |
| `grouprooms.py` | rooms group-wide (backlog B3 F6, schema v25): kinds `room:`, `room_member:`, `room_ban:`, `room_post:` (gid `<origin_id>:<that bot's #>`), `room_read:` ({origin: furthest #}, merged by max) registered on the group layer (`groupsettings.register`, a `Kind` per key type, handlers per instance). One bot delivers a post to a person: the one that heard them last (`deliverer_here`; nobody heard them: the posting bot); `fanout` for posts made here; `_catch_up` every minute for people who moved (unread posts older than 10 min); cursors (`last_delivered_seq`) <-> read marks; M4 proxy rows of same-group peers removed; ROOM_* only with peers outside the group (fedrooms.py); summaries only from the posting bot; posts past `ttl_days` not taken and out of the audit |
| `groupsettings.py` | group settings (backlog B3 F3, schema v22 `setting_versions`, `setting_dirty` + triggers): `GROUP` lists the group's settings ([statrep], [room:*], [places], [users], [relay], web policy, bot command lists, federation sharing/audit); `statrep_fields` and `profile_fields` rows too. Triggers mark any change (command, web, set_config.py, sqlite); `step()` shares marked group keys as `setting.set` (waits while no group or the clock is unsynced); applier last-change-wins (records a pending local change first); audit area "settings"; in the `group merge` report; web Settings shows 🌐 group. **Profiles (F4, schema v23)** ride the same layer: triggers on `user_info` mark `user_info:<addr> <field>` (value + visibility), audit area "profiles"; in a group local/shared both mean anyone in the group, private stays private. **STATREPs (F5, schema v24)** too: `statreps.gid` = `<origin_id>:<local id>`, triggers mark `statrep:<gid>` (the whole row, shared once quiet for 20 s so a report being answered goes once) and `statrep_expect:<addr>`; web-only reporters travel by name; audit area "statreps"; `statrep_sessions` and reminder times stay per bot; the call (`[statrep] call_at`) was already a group setting. Report numbers (#N) are each bot's own |
| `people.py` | people group-wide (backlog B3 F2, spec 23.4, schema v21 `person_versions`, `users.group_owner`): per person and field (role, name, alias, share, receipts, gowner, tag:X) when and where last changed; changes go in the change log as `person.set` (robodb `on_role`/`on_person` hooks: listener, and the web via `people.share_from`); applier last-change-wins; audit area "people"; one-time merge `group merge` (dry run, PEOPLE_ASK/SNAP, report in `logs/merge-report.txt`) then `group merge yes` (PEOPLE_MERGE: both version their fields, then audit); group owners (`group owner add|del`), owners everywhere except `PI_ONLY` commands; ROLE/ROLES only to peers outside the group |
| `fedaudit.py` | audit and full sync per data area (backlog B3 F1a, spec 23.2a, schema v20 `sync_audits`): areas register with `add_area(Area(name, rows, get, put))` (F2 on); AUDIT (one digest per area) → AUDIT_R (256 bucket digests) → KEYS → NEED/ROWS, newest (version, hash) wins both ways; full sync = the same + ADVANCE (the change log carries on); FULL_PLEASE from a peer whose log no longer reaches this bot; nightly at `[federation] audit_hour` 4, owners told past `audit_tell` 20 or on failure; `sync audit [PEER]`, `sync full PEER`; System page shows the last audit |
| `fedsync.py` | the group-wide change log (backlog B3 F1, spec 23.2, schema v19 `changes`, `sync_marks`): `record(kind, key, body)` (refused while the clock isn't synced), SYNC (what each bot holds per origin) and CHANGES (batches of the gap, any origin, oldest first, `[federation] sync_bytes_per_min`), only between peers in the same group; appliers per kind (`on_apply`, later steps); log trimmed after `[federation] log_keep_days` 30; owner `sync` |
| `places.py` | where people have been (schema v17 `positions`): a stay per place from adverts with a position, telemetry answers (`where NAME`, web "Ask their radio now"), Sideband, via peers, the bot's own place; grid, `leg()` ("2.3 km at 205 deg SW" from a viewer, never the bot), `fmt_age`, `[places] units` km/mi, `same_m` 100, `keep_days` 90; spec 26.11 sharing: `may_find`, `sharing`, `set_sharing` (tags share_location_everyone / share_location_searchteam, `searchteam`; owners always on the team); bots' positions `[places] bot_<tag>` (`note_bot`, `bot_place`) |
| `listener.py` | the bot: connect/reconnect, commands, roles, channel logging, `!info`, adverts/reports, settings reload every minute. All DMs out via `send_dm()` → the engine |
| `relay.py` | DM relay `@name text`: name resolution, checks (contact, blocked, ban, length, `[relay] per_hour`), `re` target, receipts, the held/delivered notes to the sender (engine hook `on_relay`) — §12 |
| `contacts.py` | the radio's contact list: who's kept, drop order, `tidy` to keep `[contacts] free` slots empty, `ensure` (re-add from the DB before the engine sends; engine hook `ensure_contact`), newcomers added when the radio is full, firmware overwrites tracked; `contacts` command data; logged as kind `contact` — §13 |
| `rooms.py` | bot-hosted rooms: create/close, passwords, invite-only/read-only, join/leave/kick, `>room` posts numbered per room in `room_posts` (last `keep`), fan-out through the engine (`enqueue_room`: one message, a delivery per member), each member's place `last_delivered_seq` moved on ACK (engine), catch-up on rejoin, author summary (`on_room_done`), mute, `use` (current room: plain text posts), playback from `room_posts` |
| `backup_db.py` | online backup of both DBs to `backups/<date-time>/`, integrity check, keeps 10 (cron runs it nightly with `--keep 30`) |
| `members.py` | channel membership: join policy (`[channel:*] join`), passwords (salted PBKDF2, 5 tries/hour), verify codes (`!verify 1234` in the channel, 10 min, single use), owner add/remove, bans (channel or all, expiry, history); logged as kind `member`. The listener masks passwords (`redact()`) before any log |
| `statrep.py` | STATREP (spec §22.5a–22.6): `st`/`ok`, the step-by-step conversation (`statrep_sessions`), `same`, by number, views (`current`, `summary`, `missing`, `detail`), tags (`user_tags`; `statrep` = sees details), the owner's STATREP call (`[statrep] call_at`, 24 h) and its reminders (`statrep_expect`). Listener: `cmd_st/ok/statrep/statreps/tag/untag/tags`, answers routed by `statrep_answering()` before the guest gate (no cooldown, no room fallback), reminder appended by `statrep_reminder()` |
| `webauth.py` | web accounts (spec §22.8, W3; state DB v12): invites, one-time codes (HMAC with `secrets/web_secret`; DMed with log kind `webcode`, priority 0, expiring with the code), scrypt passwords, lockout, sessions and trusted browsers (only token hashes stored), `tidy()` (listener, every 5 min; blanks queued code DMs after a day). Listener: `cmd_webinvite` / `cmd_web` / `cmd_webcode`; `web` is open to guests (`WEB_COMMANDS`, no cooldown). `robodb.mask_codes()` keeps "code 123456" out of every log (listener, messages.log, log DB, lxmf.log, web.log) |
| `webadmin.py` | owner web pages (W6): people list, person page, roles from the web (same rules as `allow`/`deny`/`block`, told to peers through `federation.role_changed`, welcome DM queued), tags, Fields (reword / reorder / retire) |
| `webstats.py` | owner web pages (W7): Seen, Traffic and usage (from `stats_daily`; relays from log events), Channels and rooms, System (runs `check_live.sh` at most once a minute and shows it as tiles), Settings (config table; owners and `statrep call_at` locked), Audit |
| `web/` | the web pages (Flask; `robocore-web` = Gunicorn 1 worker 4 threads, `web/gunicorn_conf.py`, port `[web] port` 8080, log `logs/web.log`): Home, Sign in, Code, Setup, Reset, Me (W4: profile by section, rooms, channels, current STATREP), Profile (W4: edit every field and who sees it; `profiles.save_form`, `profiles.by_section`), STATREP form (also without signing in: a known name is asked to sign in, others are saved web/not verified and linked on Review; `statrep.save_anonymous`, `known_person`, `link`), same-as-last and My STATREPs (W5; `statrep.web_questions`, `from_form`, `save_web`, `last_values`, `history`); W6: Board (anyone), STATREP matrix (filters, CSV, print), Reports in (open/end a call, enter for someone, not expected), Review (owners and the `statrep` tag; `statrep.board`, `matrix`, `reports_in`, `review`, `csv_rows`), People, Person, Fields (owners; `webadmin.py`); W7 (owners, from the 🛠️ Owner hub): Seen, Traffic and usage, Channels and rooms (with 📜 recorded history of logged channels/rooms only, and record on/off), System, Settings, Audit (`webstats.py`); owners delete web, not-verified STATREPs on Review (`statrep.delete_web`). Each request opens its own DB connections and never migrates (needs v12 from the listener). Code DMs go into the delivery queue; the listener sends them within a tick. LAN only, CSRF on every form, cookies HttpOnly + SameSite=Strict. Installed by `sudo bash systemd/install_web.sh` (unit, sudo rule, logrotate) |
| `show_statreps.py` | Pi tool, read-only: RED/YELLOW/GREEN/NO REPORT, `NAME`, `--missing`, `--since`, `--area`, `--csv` |
| `health_report.py` | the morning health report (spec 28): `--collect` (cron 07:05, every bot) stores `[health] <tag>`; `--send` (cron 07:20, Zero) queues the group's report for Sideband (`[report] to`, else `[lxmf] owner_address`); no option prints it; `--collect --show` prints this bot's facts |
| `robomenu.py` | the owner's numbered menu of routine jobs on each Pi (linked as `~/robomenu.py`, notes `~/robomenu.md`): apt update/upgrade, backups, restarts, health, a compare and a full sync per other bot (`NODES`; through `[console] sync` -> `listener.console_step`), logs; each job logged to `logs/robomenu.log`, "When was each job last done". A new bot: add its tag to `NODES` (robomenu.md) |
| `tell_lxmf.py` | a note to an LXMF (Sideband) person by name, through the running robocore-lxmf (`--list` shows who): `.venv/bin/python tell_lxmf.py RadioManAlpha_p "text"` |
| `profiles.py` | profile commands: fields from `profile_fields` (v10: type, max_len, default visibility, `mesh` = settable over the air; plus any `[user-fields]`), `user_info` rows with visibility, `whois` (private hidden except to owner/self), `forget me` (keeps role), owner `user`/`setinfo`; changes logged as kind `profile` |
| `playback.py` | `last`/`days` planning: parse, rights (channel `playback` setting, members for private), rate limit, fetch (log DB or RAM ring), `12/9 2:25p Name: text` lines packed into ≤150-byte DMs, `playback_requests` rows. Queued through the engine as kind `playback` (priority 2); `stop` = `engine.cancel()` |
| `delivery.py` | `DeliveryEngine`: the DM queue (`messages`/`deliveries`) for MeshCore **and LXMF** (`lxmf_step`, §14), round-robin tick, retry ladder, ACK matching (incl. early/late ACKs and after a restart), parking/resume, expiry, `queue`/`unpark` data |
| `robodb.py` | all database access for the bot: `get/set/unset` settings, `chan()` lookup with `channel:*` fallback, `event()` log writes, radios/channels/users/contacts, roles, RAM ring for unlogged channels. Never raises — DB trouble is logged and the bot keeps going |
| `db_init.py` + `db/*.sql` | create/upgrade both DBs (`PRAGMA user_version` migrations: state v1 `state_schema.sql`, v2 `state_v2.sql` (bans, passwords), v3 `state_v3.sql` (queue columns), v4 `state_v4.sql` (indexes), v5 `state_v5.sql` (`deliveries.prefix`), v6 `state_v6.sql` (`room_posts`, `users.current_room_id`, `messages.reported_at`), v7 `state_v7.sql` (`lxmf_queue`), v8 `state_v8.sql` (`users.addr` computed key, `deliveries.lxmf_row`); log v1 `log_schema.sql`, v2 `log_v2.sql` (case-insensitive channel index)), seed settings (`seed_config.sql`, INSERT OR IGNORE). Runs automatically when the listener starts |
| `show_config.py`, `set_config.py` | view / change settings without SQL |
| `show_history.py`, `watch_channel.py`, `show_queue.py` | view the log / follow a channel live / the DM queue (read-only); `dbview.py` = shared formatting |
| `add_channel.py` | list/create/add/remove radio channels; private-channel secrets + QR into `secrets/` |
| `import_msglog.py` | one-time TSV → log DB import (done: 141 rows) |
| `radio_info.py`, `sync_radio_time.py`, `grant_telemetry.py`, `setup_radio.py` | radio utilities (stop the listener first); `setup_radio.py` sets name/position/LoRa settings |
| `systemd/`, `logrotate/` | service units and installers: `install_service.sh` (listener + its sudo rule + reboot rule + logrotate + persistent journal), `install_rnsd.sh`, `install_lxmf.sh` (LXMF bot service + sudo rule + logrotate), `install_cron.sh` (nightly backup, no sudo), `journald-robocore.conf`; log rotation |
| `lxmf_bot.py` | the LXMF (Reticulum) side, service `robocore-lxmf`: receives messages (direct, and from `[lxmf] propagation_node` every `sync_min`), puts them in `lxmf_queue` for the listener, sends the answers (direct first, node only as fallback); answers "can't run commands right now" itself if nobody takes a message in `answer_s`; announces at start/+3/+6/+10 min then every `announce_min` (max a day). All DB work in its main loop (Reticulum's callback threads can't use the SQLite connection). Logs `logs/lxmf.log` + log DB (kind `lxmf`, transport lxmf), passwords masked. Identity `secrets/lxmf_identity` (600) — §14 |
| `federation.py` | bot ↔ bot over LXMF (§15): peers (`bots`), outbox `fed_out` with retry, dedupe `fed_seen`, HELLO + PING/PONG heartbeat, roles shared (ROLE/ROLES), who heard whom (HEARD → `fed_heard`), `route()`/`where()` for relays, DM type; `peers`/`peer` commands call it |
| `fedrooms.py` | federated rooms (§15): `rset ROOM federate yes\|no`, offers, proxy rows (`lobby@One`), forwarded join/leave/post/who, `fanout()` (local + one ROOM_DELIVER per peer) |
| `lxmfq.py` | the `lxmf_queue` table (in/out, states) and LXMF people (`users.kind = 'lxmf'`); used by both sides |
| `lxmf_send.py` | send one LXMF message from the bot's identity (`--show` = its address; first run makes the identity). **Stop `robocore-lxmf` first** (one router per identity). First announce of a new identity makes a one-time proof-of-work stamp: ~2 min on a Pi Zero, saved after |
| `check_setup.sh` | read-only check of a Pi against [docs/new-pi-setup.md](docs/new-pi-setup.md); RoboCore-One: 0 missing |
| `docs/system-overview.md` | **the big picture** with diagrams: MeshCore + LXMF + federation, a MeshCore person on one Pi and a Sideband person on another, parking, rooms, channels, status and gaps |
| `docs/testing-guide.md` | how the owner runs all tests (`tests/run_tests.py`) and the live health check (`check_live.sh`) on the PC and Pis; **keep its counts and suite table current** |
| `check_live.sh` | read-only health check of a running Pi (services, radio, peers, queues, errors, backups) |
| `docs/cloud-backup-plan.md` | **future work:** off-site backups to Mega (concept, design, credentials, steps) |
| `docs/federation-build.md` | **federation build log**: design, decisions, what's built, gotchas, next steps (read before touching federation) |
| `docs/user-guide.md` | for people: private channels, new users, **permissions with examples**, commands, logging |
| `docs/robocore-spec.md` | the design (config, channels, playback, users, rooms, relay, federation, DBs, phases, open questions) |
| `docs/room-server-research.md`, `docs/reticulum-relay.md` | research behind the spec |

## 5. Settings (config table)

INI-style: `[topic] field = value`. See all with `./show_config.py`,
change with `./set_config.py TOPIC FIELD VALUE` (or over the mesh for
descriptions/roles). The bot re-reads within a minute.

| Topic | Holds |
|---|---|
| `bot` | `allowed_senders` (owners), `report_to`, `public_commands` (`info, help`), `user_commands` (`ping, temp, status, where, channels, join, leave, verify, info, post, relay, re, receipts, rooms, who, use, mute, me, fields, set, clear, vis, share, whois, forget, last, days, stop, help`), `public_cooldown_s`, `welcome_on_allow`, `tag` |
| `radio`, `adverts`, `messages`, `reboot` | port/baud, advert interval/gaps, reply sizes + duplicate window, reboot delay |
| `delivery` | the engine: `tick_ms` 1500, `max_inflight` 3, `retry_after_s`/`flood_after_s`/`park_after_s` 30, `park` yes, `stale_reply_s` 900, `late_after_s` 300 (queue time + `12/9 2:25p ` prefix on late messages), `ttl_days` 7 (DMs), `keep_done_h` 48, `airtime_s_per_10min` 60 and `airtime_person_s_per_10min` 20 (enforced since 2026-12-10), `expiry_notice` yes |
| `logging` | `tsv`, `dms`, `unlogged` (meta/skip) |
| `channel:*` / `channel:<name>` | `description`, `logged` (default yes), `keep` (500), `playback`, `join`, `commands`, `info_cooldown_s` |
| `user:<key prefix>` | `commands` — that person's own list (set by `perms`) |
| `playback` | `default_n` 10, `max_messages` 100, `max_days` 14, `per_user_per_hour` 4 (channel `keep` 500 is the hard ceiling) |
| `relay` | `per_hour` 100 (0 = no limit; owners never limited), `held_notice` yes |
| `contacts` | `free` 10 (slots kept empty), `tidy_min` 10 (0 = never automatically), `max_drop` 20, `readd` yes, `add_new` yes, `keep` (pinned names/keys), `max` 100 (only if the radio doesn't say; RoboCore-One says 160) — §13 |
| `room:*` / `room:<name>` | `description`, `logged` yes, `keep` 500, `catchup_max` 100, `ttl_days` 15, `max_members` 32, `playback` members, `summary` held (§11) |
| `lxmf` | `owner_address` (the owner's Sideband address), `propagation_node`, `display_name` (RoboCore-One / RoboCore-Two), `ack` yes/owner/no, `sync_min` 5, `announce_min` 30 (max 1440), `answer_s` 20 (wait for the listener before saying commands are offline), `owners` (more owner addresses). Set per Pi (`--new`), not seeded; addresses are kept out of git |
| `federation` | `tag` (empty = hostname's last part: One/Two), `heartbeat_min` 10 (down after 3 missed), `retry_min` 5, `ttl_days` 7, `near_h` 24 |
| `users`, `user-fields` | `user-fields`: profile fields; `users`: sign-up settings for features not built yet |

## 6. Commands (DM to RoboCore-One)

The complete, current list is `docs/RoboCore-commands.pdf` (built from `docs/make_command_reference.py`); the table below is the short version from 2026-12-09.

| Who | Commands |
|---|---|
| guests (anyone) | `info`, `info <channel>`, `help` |
| allowed users | + relay (`@NAME text`, `re text`, `receipts on\|off`), rooms (`rooms`, `join`/`leave ROOM`, `>ROOM text`, `use ROOM\|-`, `who ROOM`, `mute ROOM 2h\|off`, `last`/`days ROOM`), `join`, `leave`, `verify`, `ping`, `temp`, `status`, `where`, `channels`, `last`, `days`, `stop`, and the profile commands `me`, `fields`, `set F V`, `clear F\|all`, `vis F private\|local\|shared`, `share on\|off`, `whois NAME`, `forget me [yes]` (or their own `perms` list) |
| owner | + federation (`peers`, `peer add TAG <LXMF address>`, `peer del TAG`), room admin (`radd`, `rdel`, `rpw`, `rset` incl. `rset ROOM federate yes\|no`, `kick`, `member add\|del ROOM NAME [reader\|owner]`, `ban NAME ROOM`), `user NAME`, `setinfo NAME F V\|-`, `advert`, `reboot`, `addchan #x`, `delchan #x`, `members`, `member add\|del`, `chanpw`, `ban`, `unban`, `bans`, `describe <ch> <text>`, `allow`, `deny`, `block`, `perms`, `users`, `queue`, `unpark <name>`, `contacts [tidy\|drop NAME\|add NAME\|keep NAME\|keep -NAME]` |
| anyone, in a channel | `!info`, `!help` (answered in the channel, once per 5 min per channel) |

How to use roles, with examples: [docs/user-guide.md §4](docs/user-guide.md#4-permissions-owner).

## 7. Verified vs not

**Verified on air (from RadioManAlpha):** all original commands incl.
remote reboot; crash restart; boot sequence; DM ACKs (replies ~0.7 s,
reports ~2 s) and a real direct retry; channel logging (Public, #test);
`join #test`; `info`, `info #test`, `!info` in #test; `describe #test`;
DB logging + settings from config since 13:28; rnsd with 10 interfaces up;
**LXMF** (20:00–20:35): a test from each Pi delivered direct to the
owner's Sideband; the owner's messages received direct on both Pis;
propagation-node sync completes (0 waiting); `robocore-lxmf` service
running on both; the bot's direct "got it" reply seen on the phone
(RoboCore-One 20:33, RoboCore-Two 20:34);
**delivery engine** live since 14:11 (state DB v3; startup report queued,
sent and ACKed in 2.0 s). Index audit at scale (1M events) done 14:20:
state v4 / log v2 indexes deployed; see §9.
**Retry ladder + parking on air** (14:25–14:28, RadioManAlpha switched
off): resent at 32 s, flooded at 63 s, noack + parked at 95 s, second
message held; RadioManAlpha back on, DM `queue` → resumed, `queue` reply
first (flood: path had been reset), then both held messages in order, all
ACKed in ~0.6 s. `queue` over the mesh verified too.

**Tested only with the fake radio:** roles (`allow`/`deny`/`block`/`perms`/
`users`, 22 cases), unlogged channels (RAM ring, text kept off disk),
`!help`, guest cooldown, reply splitting, `set_config.py`; the delivery
engine (17 cases: round-robin + priority, order per person, ladder with
path reset, parking/resume, stale replies dropped, late/early ACKs, ACK
after a restart, send errors, max_inflight, expiry) and replies through
the listener.

**Playback + late prefix** (14:38, state v5): 30 fake-radio cases
(defaults, explicit 250/900/all, days caps, private rights, members,
`playback = no`, RAM ring, packing ≤150 bytes, footer, long lines cut,
rate limit, `stop`, late prefix + queue time on air, retries reuse it,
playback never prefixed); dry run on the Pi's real logs OK. **On air
14:41:** `last #test 5` → header, 3 lines packed in one DM, footer, all
ACKed within 4 s; the app shows packed lines as separate lines (a long
one wraps).

**Profiles** (14:47): 27 cases through the listener (set/clear/vis/share,
length and field checks, whois rules incl. ambiguous names and key
prefixes, owner user/setinfo with two-word names, forget me confirm,
role kept, guests ignored, logging).

**Membership** (14:54): 38 cases (open join, password + lockout, hash
stored, verify code right/wrong/wrong channel/single use, members, owner
add, ban with duration, ban all, playback refused when banned, unban,
leave, owner `join #new` adds to the radio, addchan/delchan, passwords
masked in listener.log and the log DB).

**Rooms** (15:07, state v6): 49 cases through the real engine with a fake
radio (fan-out, places on ACK, parked member gets posts in order when
heard, author summary `2/3 delivered (Dave held)`, `use`, too-long refused,
password, invite-only, reader, leave + catch-up, mute, playback, who/rooms/
info/me, room ban, kick, close/reopen, password not logged). Backups taken
before and after the v6 migration (`backups/2026-12-09_150748`, `_150817`).

**DM relay** (15:18): 27 cases through the real engine (names with spaces,
key prefix, `re`, refusals, away note once an hour, delivered-after-held
note, receipts, per-hour limit, owner unlimited, blocked, ban all, parked
relay delivered after an engine restart).

**Contact management** (18:48): 41 cases with a 20-contact fake radio
(kept/drop order, tidy, drop logged and kept in the DB, relay and room post
to a dropped person re-add them, re-add on a full radio makes room, a
newcomer added when full, kept people never dropped, `contacts`
add/drop/keep, `readd no`). On the Pi: the radio reports **160** contacts
max, holds 1 (RadioManAlpha), auto-add on, no overwrite;
startup logged `contacts on radio: 1/160`, `contacts_seen` now filled from
the radio. Nothing has needed dropping yet.

**Never tested:** contact management on a busy radio (only 1 contact so far); `contacts` over the mesh; relay over the mesh; rooms over the mesh; membership over the mesh (`join`, `verify` with a real
`!verify` post in Geeks, `chanpw`); profile commands over the mesh; `days` and `stop` over the mesh; a late-prefixed message
on air; `unpark` over the mesh; resume triggered by an advert
(only by a DM so far); a restart while a DM is in flight on air; `leave #name` over the mesh; Geeks in the phone app (QR scan) and
the bot's `!info` answer there; roles with a real second person; rnsd
across a reboot; radio clock after full power loss.

## 7z. Reaching the Pis from outside (history, 2026-12-10; done: tunnels on all three, see docs/cloudflare-setup.md)

Spec §22.12: web pages through a Cloudflare Tunnel (free plan; domain
the owner buys), page audiences, home vs outside decided from loopback +
`CF-Connecting-IP`, an admin hostname behind Cloudflare
Access, a `partner` trust level for peers run by other people, and
`AutoInterface` for home-network peers. Federation already crosses the
internet over Reticulum; it never goes through Cloudflare. Build order
X1-X6. **X1 is built** (2026-12-10): it changes nothing until `[web]
tunnel` = yes; then loopback is outside, and `[web] outside` (off /
public / members) and `[web] admin_host` say what opens. The owner's
domain is in the Cloudflare account, never in git. **X2 done and X3 stage 1 live
(2026-12-10):** tunnel `robocore_tunnel` (cloudflared 2026.12.0, ~39 MB)
with routes for the public and admin hostnames to `http://127.0.0.1:8080`;
Access app `one-admin` with policy `owners` (Allow, the owner's email;
Cloudflare-account passkey or email code); `[web] outside public`,
`admin_host` set. The owner signed in from a phone off Wi-Fi on the admin
host (Access, password, mesh code) and opened Me, STATREPs, Owner. **`outside members` on since 2026-12-10 ~15:50**: anyone
with a web account signs in on the public host (password + mesh code;
STATREP detail and owner pages stay on the admin host). Next if wanted:
X4 partner peers; X6 Access JWT check.
**X5 done (2026-12-10):** the home Wi-Fi drops the multicast that
Reticulum's `AutoInterface` uses (tested: ff12 groups never arrive,
ff02::1 does), so instead One's `~/.reticulum/config` has a
`TCPServerInterface` on wlan0 port 4242 and Two a `TCPClientInterface` to
`RoboCore-One.local:4242`. Both bots now reach each other in 1 hop over
the LAN; the public TCP nodes stay for everyone else and as a fallback.
Backups of the old configs: `~/.reticulum/config.bak-2026-12-10-x5`.

## 7y. Post to rooms and channels from the web (history, 2026-12-10; built T1-T4)

**T1 built 2026-12-10** (schema v13 `web_actions`, `webtalk.py`, the
listener runs them; `tests/test_webtalk.py`); **T2 built 2026-12-10**: **💬 Talk** and
room pages (read as `last`, post box), owners' per-channel
**🌐 allow web posts** switch. Shared rooms on the web (owner, 2026-12-10): the visiting bot keeps
the newest 50 posts it passed on (schema v14 `shared_seen`,
`[federation] shared_room_keep`), shown to the people it passed them to;
for more, `last net@Two` over the mesh. **T3 built 2026-12-10**: channel
pages (read as `last`, through the listener: schema v15 lets
`web_actions` be a `read`, whose answer the web deletes once shown; post
box where an owner allowed web posts). **Verified live 2026-12-10**: the
owner posted to a room (Sideband got it) and to #test from the web (web
posts turned on for #test; heard on the owner's phone in the channel).
**T4 built 2026-12-10**: join / leave
rooms from the web (schema v16: `web_actions.kind` checked in code; the
listener runs `rooms.join` / `rooms.leave` or forwards to a shared room's
home bot; passwords blanked after the run). The full shared-room history
from the home bot was dropped by the owner's choice: the 50-post copy,
and `last net@Two` over the mesh for more. Talk from the web is complete.
**Designed 2026-12-10: spec §22.13** (the web queues a request in
`web_actions`, the listener runs it through the mesh code paths; channels
off per channel by default, airtime limits; owner's answers recorded in §22.13.5;
build T1-T4). Not built. The points it settles:

- **Rooms**: the same rules as `>ROOM text`: members only, read-only and
  bans respected, the post goes through `rooms.post` (numbered parts,
  delivery to every member, federation for shared rooms), labelled as
  coming from the web. A room page could show the recent posts the
  person may already read (`last`), and only for rooms they're in.
- **Channels**: the bot's radio posts it (the web never touches the
  radio: queue it for the listener), 130 bytes, prefixed with the
  person's name; only channels they've joined (private ones need
  membership); a per-person rate limit so the radio isn't flooded.
  Reading a channel on the web follows the recording rules (logged ones
  only; never RAM-only text).
- Who may: users and owners (not guests); from outside only with
  `outside members`; everything logged with who posted, and one-time
  codes masked as usual.



*History (2026-12-10, before federation and v1.0.0): the tracks below are kept for reference; what's open now is §0.5 and docs/backlog.md.*

Phases 0–2 of the spec are built: the delivery engine, playback,
profiles, membership, rooms and the local DM relay. Phases 3–5
(Reticulum) wait on the owner's Reticulum setup on other machines.
Until then, the work is in four tracks. Inside each track, items are in
the order to do them.

### A. Prove what's built, on air (owner + a second person; no code)

The step-by-step checklist, with exact messages and expected replies, is
[docs/owner-tests.md](docs/owner-tests.md): **the master list of
everything still to try in the real world** (mesh, Sideband, web pages
at home and from outside, Talk, federation, RoboCore-Two's radio, the
home link), with an at-a-glance table on top. The summary of the mesh
part:

Everything since the delivery engine has only been tested against a fake
radio. One session with a second MeshCore user covers most of it:

1. `allow` the second person; check the two-part command list arrives.
2. **Relay:** `@them hi` both ways; `re`; switch their radio off, send
   two, check the "away" note, switch on, and check both arrive in order
   plus the "Delivered (was held)" note. Also check that an **advert**
   (not a DM) resumes delivery.
3. **Rooms:** `radd lobby`, they `join lobby`, post both ways, `use
   lobby`, radio off/on (held copies + author summary), `leave` + `join`
   (catch-up), `last lobby 5`.
4. **Membership:** add Geeks to both phones (user guide §1–2), `verify
   Geeks` + post `!verify 1234` in Geeks; `chanpw`, `join Geeks <pw>`;
   `!info` in Geeks.
5. **Leftovers:** `days`, `stop`, `unpark`, profile commands, a
   late-prefixed DM (radio off > 5 min), a listener restart while a DM is
   in flight, rnsd and the radio clock across a full power cut.

Read the results in `./show_history.py -d 1` and `./show_queue.py --done 20`.

### B. Development that doesn't need Reticulum (can start any time)

1. ~~Put the test suites in the repo~~ **done** (`tests/`, `python
   tests/run_tests.py`, 1288 cases in 23 suites). Still to do: one shared fake radio
   module instead of a copy in each suite, and tests for the parts with
   none yet (`info`/`!info`, `allow`/`perms`, the report).
2. ~~Nightly backups~~ **done** (2026-12-09): user crontab on the Pi runs
   `backup_db.py --keep 30` at 03:30 (log: `logs/backup.log`, a few
   lines a night). Check with `crontab -l` and `./backup_db.py --list`.
   **Off-Pi copy done** (19:30): to RoboCore-Two nightly with a
   write-only key (can only add files; tested: no shell, no reading, no
   delete, no overwrite, no writing outside the folder). Still optional: a
   copy on the PC (off the Pis entirely). Restoring is a stop / copy /
   start, written down in `backup_db.py`.
3. ~~Contact management~~ **done** (2026-12-09, §13): keeps
   `[contacts] free` slots empty, drops the least needed first, puts
   people back from the DB when the bot messages them; owner `contacts`.
   RoboCore-One holds 160 contacts and has 1, so this matters later.
4. ~~**Airtime budget**~~ **built 2026-12-10**: a rolling 10-minute
   window, radio (`airtime_s_per_10min` 60) and per person
   (`airtime_person_s_per_10min` 20, one person's own via owner
   `airtime NAME <s>`); over a budget only priority 0 goes. Estimated
   with Semtech's formula from the radio's SF/BW/CR. Not measured on air.
5. ~~**Expiry notices**~~ **built 2026-12-10**: one DM per sender
   (`2 messages not delivered in 7 days, deleted: to Bob (2)`; never
   about a notice; `[delivery] expiry_notice`), counts per person in
   `stats_daily` kind `expired` (Traffic page). Also built then: the
   radio-gone alert to LXMF owners (`[bot] radio_down_alert_min` 10),
   the clock alert (`clock.py`, backlog B3 F0: unsynced for `[bot] clock_alert_min`
   10 min -> owners told on the radio and Sideband; `clock NOT synced` in status; check_live line),
   `db NNM` in `status`/the report, and places (`places.py`).
6. **Room-server-style CLI** (spec §15): `ver`, `clock` / `clock sync`,
   `neighbors` (from `contacts_seen`), `stats`, and `get` / `set` of
   config over the mesh (owner only, with the same checks as
   `set_config.py`).
7. **Room niceties:** `describe ROOM text`; let room owners (not only
   bot owners) run `rpw`, `rset`, `kick` and `member` for their own room;
   room joins/leaves in the author summary.
8. **Weekly recap** (spec §17): a per-channel/room summary of the week
   from `events`, DMed to the owner or posted on request. Decide whether
   an LLM or plain statistics writes it.
9. **Housekeeping:** watch disk and DB size in the daily report; a
   monthly `VACUUM`/`ANALYZE`; alert the owner if the radio
   disconnects and doesn't come back.

### C. Reticulum (after the owner's Reticulum work on other machines)

**Built 2026-12-09 evening (§14):** both Pis have an LXMF identity and
run `robocore-lxmf`; **commands over LXMF** go through the listener's
roles and commands via `lxmf_queue` (verified from Sideband 20:51 on
RoboCore-One). Owner's decisions so far: transport stays off;
propagation node and owner address in `[lxmf]` on each Pi; display names
RoboCore-One / RoboCore-Two; the owner's LXMF address is an owner.
**LXMF transport in the delivery engine** (21:10, state v8): playback,
rooms, relay both ways between MeshCore and LXMF, receipts and welcomes
reach LXMF people; `allow`/`perms` find them by name. Verified from
Sideband + RadioManAlpha 21:14–21:19. **C1 is done.** Long relays (21:30)
and room posts (21:40) are split into numbered parts for MeshCore people
(not yet tested on air). An LXMF person and a MeshCore person are two users even when they're the
same human (linking them is designed, spec §24, not built). RoboCore-Two's listener runs
without a radio since 21:00 and answers LXMF commands.

**What the bot needs from the owner's side first.** At least one other
Reticulum node that reliably reaches the Pi (check with
`rnpath`/`rnprobe` both ways), plus a Sideband or MeshChat user to test
with. Decisions are needed on:

- **Transport:** does the Pi keep `enable_transport = true`?
- **Propagation node:** use one (which?) for people who are offline.
- **Display name:** the bot's LXMF name (e.g. `RoboCore-One`).
- **Who may message the bot from Reticulum.**

[docs/reticulum-relay.md](docs/reticulum-relay.md) has the research and
open questions.

1. **Phase 3, Reticulum people as addresses — DONE 2026-12-09** (§14):
   a separate service (`lxmf_bot.py`) instead of `rns_bridge.py` inside
   the listener; LXMF people are users (`kind = 'lxmf'`, `users.addr`),
   go through the same command handler and the delivery engine; dedup by
   LXMF message hash. Long relays and room posts are split into numbered
   parts (§11, §12; spec question 8 answered). Still to test on air: a
   long Sideband relay and room post (owner-tests.md §2, §3), and
   one side offline for a long time (parking over LXMF is covered by tests).
2. **Phase 4, federation (bot ↔ bot over LXMF) — BUILT 2026-12-09
   22:00–22:23** (M1–M4, §15, build log [docs/federation-build.md](docs/federation-build.md)).
   One and Two are peered; hellos and heartbeats verified on air.
   The M3/M4 follow-ups were built 2026-12-10 (`4b76c86`, `e5e749e`, see
   §15). **Next:** the owner's on-air tests (relay via Two; a federated
   room; mute/last/catch-up/admin from Two). Real `ROOM_DELIVER` and
   handover to a peer's MeshCore people need RoboCore-Two's radio.
   **Load and lag (owner's question 2026-12-10; to do before bots link
   over the internet, not urgent on the home link):**
   - The limit is each bot's radio (one packet per `[delivery] tick_ms`
     1.5 s, ACK-paced: ~20-40 DMs/min), not federation, which sends one
     small message per event (a room post to N people near Two = one
     `ROOM_DELIVER`), heartbeats every 10 min and `HEARD` at most every
     30 min per person. Enforcing `[delivery] airtime_s_per_10min` (B4)
     matters more for busy rooms.
   - **Head-of-line blocking** (`federation._send_due`): a peer gets the
     next `BATCH` (10) only when every message of the current batch has
     settled, so one slow LXMF delivery (70 s was seen over the public
     nodes) stalls everything else to that peer. Fix: keep up to
     `BATCH` in flight as a sliding window instead.
   - **Order after a failure** (`_results` / `_send_due`): a failed send
     waits `[federation] retry_min` (5) while later ones go ahead, so the
     far bot can get room posts (and a held/delivered summary before its
     post) in swapped order. Room posts keep their numbers, nothing is
     lost. Fix: per-peer ordering for `ROOM_DELIVER` (hold later ones
     behind an earlier failure, or have the receiver queue by seq).
   - **Measure it:** a load test on the fake wire (`tests/test_federation.py`
     style) with internet-like delays and drops, reporting latency and
     order; owner said "not now" (2026-12-10).
3. **Web screens, bigger profiles, STATREP** ([spec §22](docs/robocore-spec.md)):
   **W1 + W2 built and deployed 2026-12-10 10:52** (both Pis on state DB
   v10; `fdee1b5`, `f9c47e1`): 27 profile fields (`profile_fields`), one
   STATREP table (`overall` + `status_text` required), `st`/`ok`/`statrep`
   over the mesh (anyone, guests too), `statreps`, `statrep NAME`,
   `statreps missing`, tags (`statrep` sees details), the owner's 24 h
   **STATREP call** with reminders, `show_statreps.py`. Not yet tried on
   air. **Next:** the web (W3–W7), pages laid out in spec §22.9 with the
   data gaps in §22.9a (W6a: `info.cmd`, delivery-settled events,
   `stats_daily`). Relay events carry `from_t`/`to_t` since 2026-12-10.
   **v11** (2026-12-10): grid private by default; reports' *Where:* line
   (`statrep.where`) for owners/tag/self, exact lat/long only with
   `exact=True` (web), never over the mesh; `me` ends with the current STATREP.
   **W6a (log DB v3, 2026-12-10):** `stats_daily` counters (`db.count()`,
   every `db.event()` adds 1), `info.cmd` on command events (old ones
   backfilled; `listener.cmd_name()`), `delivery` events when a delivery
   settles (`DeliveryEngine._settled`). The web's Traffic page reads these.
3a. **Cloud backups to Mega (future work, owner's choice 2026-12-09):**
   plan and design in [docs/cloud-backup-plan.md](docs/cloud-backup-plan.md)
   (rclone + crypt, nightly 03:45 on both Pis, keep 30, restore test).
   Also covers RoboCore-Two's own backups, which aren't copied off the Pi
   today. Needs the owner first: a separate Mega account, `apt install
   rclone`, `rclone config`.
4. **Phase 5, private channel links:** `link fam@KC <-> fam@STL`, best
   effort, with loop prevention (spec §9). Only for bots on different
   meshes.
5. **Phase 6, second radio** on the hub (spec §18).

### D. Decisions for the owner (any time; they shape B and C)

The still-open questions in [spec §21](docs/robocore-spec.md#21-open-questions-for-the-owner):

- **Sign-up policy** (`[users] open_signup`)
- **Receipts default:** off, as built.
- **TTLs:** DMs 7 days, rooms 15. Same or different?
- **Metadata for unlogged channels**
- **`forget me` and old log rows**
- **Bot tag:** e.g. `KC`; needed for federation.
- **Message syntax:** `@`, `>` and `use` as built, OK?
- **Long Reticulum messages:** cut or split?
- **TSV log:** keep `messages.log`?

### Suggested order

A (one afternoon with a second person) → then (B2 backups and B3
contact management done) → then, once the owner's
Reticulum boxes are ready, C1 phase 3. B4–B9 fill the gaps, B4 first if
rooms get busy.

## 9. Performance at scale (index audit, 14:20)

Every query the bot and viewers run was timed on a synthetic DB with
1,000,000 log events (~3 busy years), 100,000 deliveries and 2,000 users.
After the fixes all interactive lookups take ≤ 7 ms on the PC (the Pi
Zero is roughly 10× slower: still well under 0.1 s). Rules that keep it so:

- Look up by **key prefix with a range** (`pubkey >= ? AND pubkey < ?||'g'`),
  never `LIKE 'abc%'` on `pubkey` (case-sensitive column: no index).
- **Channel/name filters**: `channel = ? COLLATE NOCASE` (index is NOCASE
  since log v2); names by prefix `LIKE 'bob%'` (NOCASE index). `LIKE '%x%'`
  can't use any index — `show_history -p` only falls back to it.
- **Recaps/reports**: filter `events` on `channel`, `kind` and **`ts`**
  directly (6 ms for a week of a busy channel). Don't filter the views
  (`v_messages`, `v_daily_counts`) on their computed `time`/`day` columns:
  that scans the whole log (0.3–1.4 s at 1M rows).
- Full-text search is fast for real words; a word in half of all messages
  makes the sort expensive (0.4 s) — add `-d DAYS` for those.
- Housekeeping deletes finished deliveries every minute, so its cost stays
  small; the first run after a long outage may take a second.

## 10. Daily commands (on the Pi, `cd ~/RoboCore`)

```bash
systemctl status robocore-listener            # running?
tail -f logs/listener.log                     # live runtime log
./show_history.py 50 -m                       # recent messages
./show_history.py -k noack,retry,ignored -d 1 # delivery problems / refused senders today
./show_queue.py --done 10                     # DMs waiting / parked, last 10 delivered
./backup_db.py                                # back up both DBs (backups/, keeps 10; cron does it nightly at 03:30)
./backup_db.py --list; cat logs/backup.log    # what backups there are / did last night's work
journalctl -b -1 -n 50                        # how the previous boot ended (journal is persistent)
vcgencmd get_throttled                        # 0x0 = never under-voltage / throttled since boot
./watch_channel.py geeks                      # follow a channel live
./show_config.py                              # all settings + channel table
./set_config.py channel:#test logged no --new # change a setting
.venv/bin/python db_init.py --check           # DB health
.venv/bin/rnstatus                            # Reticulum interfaces
tail -f logs/lxmf.log                         # LXMF bot: messages in/out, syncs, announces
sqlite3 -readonly data/robocore.db "select id,dir,state,peer,substr(text,1,40) from lxmf_queue order by id desc limit 10"
sudo systemctl restart robocore-lxmf          # after git pull of lxmf_bot.py / lxmfq.py (announces again)
sudo systemctl restart robocore-listener      # after git pull (sends an advert!)
```

## 11. Rooms: how they work

**Long posts** (21:40, `338485e`): a post too long for one MeshCore DM
becomes up to `[room:*] max_parts` (4) posts of its own, text ending
`(i/n)` (`relay.split_text`), consecutive seq numbers, so catch-up and
playback need nothing new; `rooms.summary` answers only for the last part.
Split in every room, even all-LXMF ones (harmless). Not yet tested on air.

How to *use* rooms (member and owner walkthroughs, every command, example
replies): [user guide §6](docs/user-guide.md#6-rooms). This section is
how they're built, for someone changing the code.

**Idea.** A room is a group conversation the bot hosts, like a MeshCore
room server, carried entirely by DMs: no channel key, no channel slot. A
post goes to each member as its own ACKed DM, through the same delivery
engine as every other DM, so people who are away (parked) get their copies
in order when they're heard again.

**A post, end to end** (`listener.cmd_post` → `rooms.post` → `engine.enqueue_room`):

1. `>lobby text` (or plain text with a current room: `handle_message`
   turns `>...` and, for users with `users.current_room_id` set, any
   non-command word into the internal command `post`; the `post` permission
   gates both).
2. `rooms.post` checks: room open, sender a member (bot owners always
   may), not banned, not a `reader`, `read_only` rooms only for room owners,
   text ≤ `max_reply` − header − 12 bytes (room for a late prefix). Too
   long = refused, never split.
3. In one transaction: `rooms.next_seq` +1 → `seq`; row in `room_posts`
   (pruned to `keep`); recipients = members not left, not muted, not the
   author, with a pubkey, not blocked; the author's place moves to `seq`.
4. `engine.enqueue_room`: **one** `messages` row (kind `room`, `room_id`,
   `room_seq`, text `[lobby] Alice: text`, `expires_at` = now +
   `ttl_days`) and **one `deliveries` row per member**. Priority 2 (after
   replies, alongside playback).
5. The engine sends as usual (round-robin, retries, park). Parked people
   are skipped by `pick()` (`u.parked = 0`), so their copies wait without
   airtime; `heard()` resumes them in order.
6. On each ACK, `delivered()` moves that member's
   `room_members.last_delivered_seq` to `MAX(current, seq)`.
7. When none of the post's deliveries is queued or in flight,
   `_room_progress` stamps `messages.reported_at` (once) and calls
   `engine.on_room_done` → `listener.on_room_done` → `rooms.summary`: a
   `receipt` DM to the author, `lobby #42: 4/5 delivered (Carol held)`,
   per `[room:*] summary` (held = only if someone was held; all; no).
8. Logged as event kind `room` (room, author, text if `logged`, info
   `{seq, to}`); membership changes as kind `member`.

**Catch-up.** `leave` sets `left_at` (the row and place stay) and cancels
their unsent copies. `join` (or `member add`) of someone with a row brings
them back and returns their old place; `listener.queue_catchup` queues the
posts after it from `room_posts` (newest `catchup_max`, within
`ttl_days`, not their own) via `enqueue_room`, which reuses the post's
`messages` row if it still exists (unique `(room_id, room_seq)`). New
members start at the current `seq`: no history flood; `last lobby N` for
history.

**Data** (state DB; v1 tables + v6):

| Table | What |
|---|---|
| `rooms` | name (NOCASE), `pw_hash`/`pw_salt` (PBKDF2, shared code with `members.py`), `invite_only`, `read_only`, `max_members`, `next_seq`, `created_by`, `closed_at` (rdel; reopen with radd). `home_bot_id` NULL = hosted here (federation later) |
| `room_members` | (room, user) → `role` owner/member/reader, `last_delivered_seq`, `muted_until`, `joined_at`, `left_at` |
| `room_posts` (v6) | (room, seq) → author, text, ts: the last `keep` posts, logged or not; source for catch-up and `last`/`days ROOM` |
| `users.current_room_id` (v6) | `use lobby` |
| `messages.reported_at` (v6) | author summary sent |
| `bans` | `scope = 'room'`, `room_id` (`members.ban(..., room=(id, name))`); `scope = 'all'` also sets `left_at` on every room |
| `playback_requests` | `target_kind = 'room'` for room playback (rate limit, `stop`) |

**Code.** `rooms.py` holds the rules and SQL (no radio). The `listener.py`
section "Rooms" holds the commands (`cmd_post`, `cmd_rooms`, `cmd_who`,
`cmd_use`, `cmd_mute`, `cmd_radd`, `cmd_rdel`, `cmd_rpw`, `cmd_rset`,
`cmd_kick`, `_room_playback`, `queue_catchup`, `on_room_done`). Shared
commands decide channel vs room by name: `join`, `leave`, `info`, `last`,
`days`, `member add|del`, `ban`, `unban` try a channel first, then a room.
Room names can't equal a channel's name (with or without `#`), so that's
never ambiguous. `delivery.py` gained `enqueue_room`, `_room_progress`, the
place update in `delivered()` and the `on_room_done` hook. `members.py`
bans take a `room=`.

**Permissions.** Members: `post, rooms, who, use, mute` (+ `join, leave,
last, days, info`) are in `[bot] user_commands`. Owner only: `radd, rdel,
rpw, rset, kick, member, ban, unban, bans`. Room-level `owner` role (from
`radd`, or `member add ROOM NAME owner`) lets someone post in a read-only
room; managing the room is still bot-owner only.

**Watching it on the Pi.**

```bash
./show_queue.py                       # room copies waiting per person (kind room)
./show_history.py -k room -d 1        # today's posts (text if the room is logged)
./show_history.py -k member -d 1      # joins, leaves, kicks, bans, passwords set
sqlite3 -readonly data/robocore.db "SELECT r.name, u.name, m.role, m.last_delivered_seq, m.left_at FROM room_members m JOIN rooms r ON r.id=m.room_id JOIN users u ON u.id=m.user_id"
```

**Limits / not built.** 32 members per room by default; airtime is the
real limit (a post = one DM per member, ~1.5 s each). No federation
(rooms on other bots), no room `describe` command (use `set_config.py
room:NAME description ...`), no room-owner self-management, no §15
room-server CLI (`ver`, `clock`, `get`/`set`, `neighbors`).

**Tests:** `tests/test_rooms.py` (49 cases): the listener and the real engine with a fake radio.

## 12. DM relay: how it works

How to *use* it: [user guide §7](docs/user-guide.md#7-messaging-someone-through-the-bot-relay).

`@name text` (`handle_message` maps a leading `@` to the internal command
`relay`) → `relay.resolve` (longest exact name over the first 4 words,
then name / alias / key prefix / unique name start via `profiles.find_users`)
→ `relay.check` (not yourself; not banned from `all`; recipient has a full
key, isn't blocked and **is a contact on the radio**; text fits
`max_reply` − tag − 12; `[relay] per_hour` unless owner, 0 = off) →
`engine.enqueue(..., "relay", author_id=sender)`: a `messages` row
(kind `dm`, `log_kind` `relay`, `author_id`) and a `deliveries` row,
priority 1. From there it's an ordinary engine delivery: in the DB,
retried, parked when the person doesn't ACK, resumed in order when
they're heard (DM or advert), across restarts.

The engine calls `on_relay(d, 'held')` when it parks a relay and
`on_relay(d, 'acked')` on delivery; `listener.on_relay` → `relay.notice`
decides what to tell the sender and queues it as a `receipt` (priority 0):

- held: "X is away ..." once per sender+recipient per hour (checked in the
  DB: `messages.reported_at` within the hour), if `[relay] held_notice`.
- acked: "Delivered to X 3:42p (was held): ..." if the sender has
  `users.receipts = 1` (`receipts on`) or the message had been held.

`re text` → `relay.last_from`: the author of the newest relay delivered
to me (from `deliveries`/`messages`, which keep 48 h; `keep_done_h`).
Logged: the incoming DM as usual, plus an event kind `relay` (who → whom,
no text).

LXMF people are reached by name like anyone (`@RadioManAlpha_p`) or by
address prefix (`@58cea53b`, `@lxmf:58cea53b`), both ways (§14).
**Long relays** (21:30, `e08198e`): too long for one MeshCore DM →
`relay.split_text` at word boundaries into `[Ann] ... (i/n)` parts of
≤138 bytes (12 kept for the late prefix), queued together in order, up to
`[relay] max_parts` (4); refused past that. To LXMF people: whole. Receipts:
`relay.notice` skips all but the last part and quotes part 1. Each part
counts toward `per_hour`. **Not yet tested on air** (owner-tests.md §2).
Not built: remote addresses (`@bob@KC`) need federation (spec §10); an `inbox` command (not needed while
parking delivers everything); telling the sender when a held relay
finally expires (it's just marked expired).

Tests: `tests/test_relay.py` (27 cases), including a parked relay
delivered after an engine restart.

## 13. Contact management: how it works

**Why.** MeshCore can only decrypt a DM from someone the radio holds as a
contact, and it can only send to one. The radio's table is fixed
(RoboCore-One: 160, from the device query). When it's full, a new
person's advert isn't stored (the radio sends `NEW_CONTACT` + `CONTACTS_FULL`
instead), so they can't reach the bot. The firmware's own "overwrite
oldest" (autoadd bit 0, off on RoboCore-One) would drop anyone, members
included, so the bot manages it.

**Who's kept** (never dropped by a tidy): owners (`allowed_senders`),
users/admins, room members (not left), channel members (except `via
seen`), anyone with deliveries queued/in flight/parked, the radio's
favourites (flags bit 0), and `[contacts] keep` (names or key prefixes;
`contacts keep NAME`).

**Drop order** for everyone else: blocked people first; then repeaters,
room servers, sensors and people who never talked to the bot; then guests;
oldest first within each (the later of the radio's `lastmod` and
`users.last_heard`).

**When.** At startup (after reading the radio; `contacts_seen` is synced,
`on_radio` 0/1) and every `tidy_min` minutes (from `advert_loop`): if
more than `max − free` are on the radio, drop up to `max_drop`. On
`CONTACTS_FULL`, tidy straight away. Dropped people stay in
`contacts_seen` (on_radio 0) and `users`.

**Putting people back.** The engine calls `ensure_contact(pubkey)` before
sending to someone the radio doesn't hold; `contacts.ensure` re-adds them
from `contacts_seen`/`users` (flood route, name cut to 31 bytes), making
room first if full. So relays, room posts, replies and reports all work
for people who were dropped. `relay` accepts anyone with a full key in the
DB. A newcomer's advert that the radio couldn't store (radio full,
`add_new` yes, chat type) is added after making room; if the radio isn't
full, `NEW_CONTACT` means manual-add mode or the hop limit, so it's only
recorded.

**Logging.** Every add/drop/overwrite is an event of kind `contact`
(direction `sys`) with the reason; the listener log has a summary line.

**Owner command.** `contacts` → `Contacts 87/160, 40 kept, aim 10 free.
Next out: Xena (blocked 3d), Rpt2 (repeater 70d), ...`; `contacts tidy`;
`contacts drop NAME` (warns if they're kept: they come back when
needed); `contacts add NAME` (from the DB); `contacts keep NAME` /
`keep -NAME` / `keep`.

**meshcore_py notes.** `update_contact` in 2.3.24 needs
`out_path_hash_mode` (0) as well as `out_path_len` −1 / `out_path` "" for
a flood route. `remove_contact` doesn't update `mc.contacts`; contacts.py
pops/adds entries itself. `CONTACTS_FULL` and `CONTACT_DELETED` exist in
2.3.24 (subscribed only if present).

Tests: `tests/test_contacts.py` (41 cases, a 20-contact fake radio).

## 14. Commands over LXMF: how it works

```
phone (Sideband) --LXMF--> rnsd --> lxmf_bot.py --(lxmf_queue 'in')--> listener lxmf_loop
                                                                         | handle_lxmf: same roles,
phone <--LXMF (direct, else node)-- lxmf_bot.py <--(lxmf_queue 'out')----+ COMMANDS, help
```

- **Two processes, one table.** `lxmf_bot.py` owns Reticulum; the listener
  owns commands, roles, the radio and the delivery engine. They meet in
  `lxmf_queue` (state v7): `in` rows `new` → `taken` → `done` (or
  `timeout`); `out` rows `new` → `sending` → `delivered` / `failed`
  (`node` only on rows from before 21:54: sends are **direct only** since
  `bf12297`, nothing is left at the propagation node, spec §10.1; the node
  is still asked for incoming messages). Each row is claimed with `UPDATE ... WHERE state = 'new'`, so
  nothing is handled twice. Finished rows are pruned after 7 days; the log
  DB keeps the text (kind `lxmf`).
- **The listener's `lxmf_loop`** (every second) runs whether or not the
  radio is connected (`_mc` is None while it's away; settings are then
  reloaded by the loop itself). Commands not in `RADIO_FREE` answer
  "needs the radio".
- **Who's who.** An LXMF sender's `pubkey_prefix` is `lxmf:<address>`.
  Owners: `[lxmf] owner_address` and `[lxmf] owners`. Everyone else is a
  `users` row with `kind = 'lxmf'` (guest when new; `users.role` decides).
  Guests: public commands only, with the same cooldown; blocked: ignored.
- **What works:** `LXMF_COMMANDS` in listener.py (all but `where` and
  `verify`); `help` shows only those. Plain text posts to the current room
  (`use ROOM`, `use -` to stop), as on MeshCore.
- **Direct answers** go straight to `lxmf_queue` (multi-part answers joined
  with newlines into one message: no 160-byte limit). **Everything else**
  (playback, room posts, relays, receipts, welcomes) goes through the
  delivery engine like MeshCore DMs:
  - `users.addr` (state v8, computed) is the MeshCore key or
    `lxmf:<address>`; `engine.enqueue(addr, ...)` picks the transport;
    room fan-out takes each member's own transport. `sender_key()` in the
    listener gives the sender's addr for either network.
  - `engine.lxmf_step()` (called by `lxmf_loop` every second, radio or
    not): reads results first (`lxmf_queue` state via
    `deliveries.lxmf_row`: `delivered`/`node` → acked, room progress and
    relay notes as usual; `failed` → parked), then sends the next message
    to each LXMF person with nothing in flight. A playback's waiting
    parts go as one message (`LXMF_BATCH` 60). Late messages get the
    `12/9 2:25p ` prefix like on MeshCore. `deliveries.route` stays NULL
    (it only allows direct/flood).
  - Parked LXMF people resume when they next message the bot
    (`engine.heard('lxmf:...')` in `handle_lxmf`), when their app
    **announces** (lxmf_bot's announce handler sets `users.last_heard` for
    known LXMF people; `engine.lxmf_wake`, every 5 s, resumes anyone heard
    after `deliveries.next_try_at`, which is the park time), or `unpark`.
  - The MeshCore loop (`run`/`step`/`pick`/`timed_out`) only touches
    `transport = 'meshcore'`. While the radio is away `lxmf_step` also does
    the housekeeping (expiry, cleanup).
  - The relay/room notice hooks are set in `main()` (they were set only
    when the radio connected: a radio-less Pi sent no notes).
- **Roles:** `allow`/`deny`/`block`/`perms` find LXMF people the bot has
  heard from (by name or address prefix) as well as radio contacts; the
  welcome goes over LXMF. Their own command list is
  `[user:lxmf:<10 hex>] commands`.
- **Nobody listening** (RoboCore-Two, or the listener restarting): after
  `[lxmf] answer_s` (20 s) `lxmf_bot` answers "can't run commands right
  now" and marks the message `timeout`; the listener never runs it late.
- **Tests:** `tests/test_lxmf.py` (65 cases, no Reticulum needed).
- **Verified on air** 21:14–21:19 (RoboCore-One): `last #test 5` from
  Sideband (one message), Sideband → `@RadioManAlpha` (MeshCore, 0.6 s),
  MeshCore → `@RadioManAlpha_p` (LXMF, 1.4 s), room `lxtest` made over
  LXMF, joined over MeshCore, MeshCore post reached Sideband (1.9 s).

## 15. Federation: how it works

*The current overview (groups, what's shared, who delivers) is
[docs/federation-overview.md](docs/federation-overview.md); the daily sync is
[docs/backups-and-sync.md](docs/backups-and-sync.md). The notes below are from
the first build (2026-12-09/10) and still describe the message types and
relays.*

Built 2026-12-09 22:00–22:23; full design, decisions and gotchas in
[docs/federation-build.md](docs/federation-build.md) (read it first).
Spec §10, §10.1.

```
RoboCore-One listener ── fed_out ──> lxmf_queue (kind fed) ──> lxmf_bot ══LXMF robocore/1══> lxmf_bot ──> lxmf_queue ──> RoboCore-Two listener
                       <── fed.step() every second: inbound, results, heartbeat, outbox ──>
```

- **Peers:** `bots` rows; this bot is `is_self`, its tag from
  `[federation] tag` (One / Two). Explicit on both sides: `peer add TAG
  <LXMF address>` (owner; bot addresses are the first line of each
  `lxmf.log`, kept out of git). Any number of peers, full mesh, no
  forwarding between bots.
- **Group** (schema v18, backlog B1): `[federation] group` (One and Two:
  RoboCore-Fed0) and `group_id` (random, made by the bot that started
  it). HELLO carries both; `bots.fed_group/fed_group_id/group_state`
  (ok / none / refused). No group: joins the peer's. Another group id:
  refused both ends, only HELLOs pass, owners told once. `group`,
  `group set NAME`, `group leave` (owner; change/leave refused while
  peered); web System shows and sets it.
- **Wire:** LXMF title `robocore/1`, JSON `{"v":1,"id","ts","from","t",...}`.
  Types: HELLO, PING/PONG, ROLE/ROLES, HEARD, DM (relay/receipt),
  ROOM_OFFER/CLOSE/CMD/DELIVER. Non-peers: ignored and logged with the
  `peer add` line to use.
- **Delivery between bots:** direct only; failed → queued again, retried
  every `retry_min` or at once when the peer is seen (message or
  announce); expire after `ttl_days`. Heartbeat PING every
  `heartbeat_min`; up/down changes logged; `peers` shows it.
- **People:** roles follow people (last change wins by `users.role_ts`;
  owners per bot, never sent). Each bot tells its peers whom its radio
  heard (`fed_heard`, at most every 30 min per person).
- **Relays:** `fed.route(key)`: whoever heard the person most recently
  (this radio, a peer's radio, or the bot their last relay came from)
  delivers; LXMF people always from here. Notes come back as receipts;
  `re` works across.
- **Rooms:** local unless `rset ROOM federate yes` on the home bot; the
  home bot keeps all room state; peers keep a proxy row (`lobby@One`) and
  forward `join`/`leave`/posts/`who`; `use` works on a proxy. Fan-out:
  members near a peer go as one ROOM_DELIVER per peer.
- **Deploying a schema change:** back up, restart `robocore-listener`
  first (it migrates), then `robocore-lxmf` (one unit per sudo command).
- **Radio only for people heard here** (2026-12-10 09:46, `1a93692`):
  `DeliveryEngine.send` parks a MeshCore person before a first send or
  resume when `last_heard_here()` (users.last_heard, contacts_seen
  last_advert, last ACK, the radio contact's last_advert) is older than
  `[federation] near_h` (24 h; 0 = off). Older test suites set it to 0.
- **LXMF people's names travel** (same commit): `HEARD` with `how
  rns-net` from `handle_lxmf`; the peer makes them a guest and takes the
  name while it hasn't heard them itself.
- **M3/M4 follow-ups** (2026-12-10 10:01, `4b76c86` `e5e749e`, both Pis):
  - relay `per_hour` also counts parts in `fed_out` DMs (kind relay, by
    author key);
  - `Federation.hand_over()` (from `_heard`, MeshCore only): a person
    **parked here** whom a peer now routes to gets their waiting relay /
    receipt / room deliveries sent there as DMs (with the original time
    prefix), cancelled here (`last_error 'handed to TAG'`). Replies and
    playback stay;
  - ROOM_CMD ops `mute`, `last`/`days` (`rooms.playback_plan`, shared
    with the local `_room_playback`; sent as DM kind playback), `admin`
    (`rset`/`rpw`/`kick`/`member`, words forwarded; `FedRooms._admin`
    allows only the room's own owners, `room_members.role 'owner'`);
    catch-up on re-join (`FedRooms._catchup` → ROOM_DELIVER without
    report);
  - post summaries: ROOM_DELIVER `report=1` is stored on the peer as
    messages of the proxy room (`enqueue_room`), so `engine.on_room_done`
    → `froom.room_done()` sends **ROOM_RESULT** {room, seq, ok, held};
    the home bot tells the author `ROOM #n via TAG: x/y delivered (...)`
    per the room's `summary` setting.
- **Tests:** `tests/test_federation.py` (73 cases: two DBs, a fake wire); engine rule in `test_engine.py` §8.
- **Verified on air:** peering, HELLO both ways, PING/PONG, up/down
  (22:07). **Not yet:** a relay via a peer, a federated room (steps in the
  build log, 22:15 and 22:23 entries).

