# RoboCore — Session Notes (evening of 2026-12-08 → afternoon of 2026-12-09)

What was built, what works, what's in place on the Pi, and what we learned
along the way — the full history. **For the current state in one page, see
[HANDOFF.md](HANDOFF.md).** [README.md](README.md) is day-to-day usage;
[docs/user-guide.md](docs/user-guide.md) is for people using the bot.

## Tonight in one paragraph

Starting from an empty folder and a Pi Zero 2 W with a MeshCore companion
radio on USB, we put the project on GitHub, gave Claude SSH access to the Pi,
set the radio's location and clock, exchanged the first messages with
RadioManAlpha, and built `listener.py`: a systemd service that answers
commands over the mesh (`ping`, `temp`, `status`, `where`, `advert`,
`reboot`, `help`), keeps the radio's clock right, sends a flood advert and a
status report every 12 hours, announces reboots, logs every message, and
rotates its logs. Both nodes now share telemetry with each other. Everything
was tested over the mesh, including remote reboot and crash recovery.

## 2026-12-09 in one paragraph

Fixed the `advert` command answering "skipped" every time (it was a
resent copy of the same DM, not the timer), made the listener log channel
messages and added `channels` / `join #name` / `leave #name` so hashtag
channels can be followed over the mesh (`#test` verified). Added
`add_channel.py` for private channels, including `create` with a QR code
and an owner-only `secrets/` folder. Installed Reticulum (`rns` + `lxmf`)
on the Pi with the PC's config, made `rnsd` a boot service, turned off
transport (routing for others), and added 8 tested public nodes (4 US,
4 abroad). The MeshCore⇄Reticulum relay was researched and designed
([docs/reticulum-relay.md](docs/reticulum-relay.md)) but not built.
Finally, every outgoing DM is now tracked for delivery: `IN ack` with the
round-trip time, otherwise a direct retry at 30 s, a path reset and
flood-routed resend at 60 s, and `OUT noack` at 90 s.
In the afternoon the plan for what comes next took shape: MeshCore's room
server firmware was researched from source
([docs/room-server-research.md](docs/room-server-research.md)), and a full
spec was written for growing the bot into a store-and-forward relay with
bot-hosted rooms, a SQLite state database, a log database, and
bot-to-bot federation over Reticulum that never bridges MeshCore packets
([docs/robocore-spec.md](docs/robocore-spec.md)). Later the owner shaped
it further: an INI-style `config` table, per-channel `description`,
`logged` (kept forever, for weekly recaps) and `keep` (500; unlogged
channels held in RAM like the room server), `info`/`!info` so everyone can
see what's logged, playback with `last`/`days` (100 normally, up to 500
when asked explicitly, even messages already seen), round-robin delivery,
a users table with opt-in profile info, and room-server-style commands.
Both databases were then **built on the Pi** (`db_init.py`, schema v1,
66 + 16 indexes, config seeded) and **put in use**: the listener now takes
its settings from the `config` table (re-read every minute) and logs every
event to the log DB, channels following their `logged` setting (new
channels logged by default); the old `messages.log` history (141 lines)
was imported.
In the last stretch the bot gained `info` / `info #ch` (for anyone) and
`!info` / `!help` in channels, `describe` for channel descriptions,
roles (`allow`, `deny`, `block`, `perms` per-person command lists,
`users`), viewers so the owner never needs SQL (`show_config.py`,
`set_config.py`, `show_history.py`, `watch_channel.py`), and a private,
logged channel **Geeks**. The user guide and [HANDOFF.md](HANDOFF.md)
were written for the next session.

## Current status at a glance

| Area | State |
|---|---|
| GitHub repo | **Public**: https://github.com/KenSamson/RoboCore (branch `main`) |
| Pi | Raspberry Pi Zero 2 W, Debian 13 "trixie" (Raspberry Pi OS 64-bit), Python 3.13.5, hostname `RoboCore-One` |
| Radio | MeshCore companion on USB `/dev/ttyACM0` (CH340, `usb-1a86_USB_Single_Serial…`), node name **RoboCore-One** |
| Radio settings | 910.525 MHz, BW 62.5 kHz, SF7, CR 4/5, 20 dBm; location set and advertised |
| Mesh link | Two-way DMs with **RadioManAlpha** confirmed; direct, zero-hop route. Replies are acked in ~0.8 s, reports ~2.1 s |
| Listener | `listener.py` running as systemd service `robocore-listener` (starts at boot, auto-restarts 10 s after a crash) |
| Crash restart | Tested ✅: `kill -9` at 23:52:02 → systemd restarted it, back listening 23:52:13 (`NRestarts=1`) |
| Commands over mesh | `ping`, `temp`, `status`, `where`, `advert`, `reboot`, `help` — all tested from RadioManAlpha ✅; `channels`, `join #name`, `leave #name` added 2026-12-09; `join #test` tested ✅; `info`, `info #ch`, `!info` ✅ and `describe` ✅ on air; `!help`, roles (`allow`/`deny`/`block`/`perms`/`users`) fake-radio tested only |
| Roles | owner = `[bot] allowed_senders`; users (`allow`) get `[bot] user_commands` or their own `perms` list; guests `info, help`; blocked ignored. Nobody but the owner allowed yet |
| Private channel Geeks | Created 13:50 (slot 2), logged, "Conversations for geeks"; key + QR in `secrets/`; not yet added to the owner's phone |
| RadioManAlpha location | Known from its advert ✅ and from live telemetry ✅ (≈0.5 km from RoboCore-One, altitude ≈260 m; telemetry permission for RoboCore-One granted in the app on RadioManAlpha) |
| RoboCore-One telemetry | Radio telemetry modes base/loc/env = 1 (per-contact); RadioManAlpha flags `0x0e` (base + location + environment) — set by `grant_telemetry.py`, read back ✅. Tested from the app ✅: battery and temperature, **no location** (the radio has no GPS; telemetry location comes only from a GPS sensor, not the advert position). Answered by the radio firmware, so it doesn't appear in the Pi's logs |
| Remote reboot | `reboot` over the mesh tested ✅ (23:36:56 request → back up and reporting 23:38:08) |
| Boot behaviour | Tested ✅ (3 reboots under cron, 1 under systemd at 23:53): listener starts, waits for NTP (~40 s), sets radio clock, sends reboot notice + flood advert + report |
| Message log | `logs/messages.log` verified ✅ for IN (`cmd`, `dup`, `chan`, `ack`) and OUT (`reply`, `reboot-notice`, `advert`, `report`, `retry`); `noack` not seen yet |
| Log rotation | `/etc/logrotate.d/robocore` installed ✅; forced rotation at 23:58 produced dated copies, and new lines (ping at 23:59:38) landed cleanly in the emptied logs |
| DM delivery | Every outgoing DM tracked: `IN ack` with round-trip time ✅ (report 11:08 acked in 2.2 s; replies ~0.8 s). No ACK → `OUT retry` at 30 s (direct), at 60 s path reset + **flood** resend, `OUT noack` at 90 s; an ACK to any attempt = `IN ack … after retry N`. All paths tested with a fake radio ✅. On air: the 11:15 report needed the 30 s direct retry and was acked 0.8 s later ✅; flood step and `noack` not needed yet |
| Duplicate DMs | Resent copies (same sender timestamp + text) ignored and logged as `IN dup` ✅; `advert` confirmed fixed by the owner at 10:14 |
| Channels | Channel messages logged as `IN chan` ✅ (Public test 10:20). Radio has 8 slots: `0=Public`, `1=#test` (joined over the mesh, message logged 10:26 ✅) |
| Private channels | `add_channel.py create/add/remove/list` on the Pi; first real one, **Geeks**, created 13:50 ✅ (QR scan in the app not yet tested) |
| Reticulum | `rnsd` 1.6.2 running as enabled systemd service ✅; transport **off**; 9 TCP interfaces up (see Reticulum section); survives reboot not yet tested |
| MeshCore⇄Reticulum relay | Designed only — [docs/reticulum-relay.md](docs/reticulum-relay.md); waiting on the owner's answers |
| Group messaging / rooms | Room server firmware researched ([docs/room-server-research.md](docs/room-server-research.md)): per-member ACKed, in-order push, 32 members / 32 posts in RAM, no delivery report to the author. Direction chosen for the spec: build room features into the bot |
| Next big step | [docs/robocore-spec.md](docs/robocore-spec.md): config table, channel info/logging/keep, playback, users, round-robin delivery engine, DM relay, rooms, federation, channel links, second radio; 9 open questions |
| Databases | **In use** since 13:28 — `~/RoboCore/data/robocore.db` (state: 52 settings, channels, radio, users, contacts) and `robocore-log.db` (every event since 2026-12-08 23:41, FTS5, kept forever). State DB is schema v2 (bans, channel passwords). Listener settings come from `config`; TSV `messages.log` still written (`[logging] tsv`) |

## Timeline (times CST)

| Time | What happened |
|---|---|
| 12-08 evening | `git init`, first commit, GitHub CLI installed, repo **KenSamson/RoboCore** created private, then made public |
| ~22:50 | Radio found on `/dev/ttyACM0`; `radio_info.py` read it: name RoboCore-One, 910.525 MHz / 62.5 kHz / SF7, no contacts |
| ~22:57 | SSH key from this PC added to the Pi; Claude can run commands on the Pi |
| ~23:05 | Radio location set and a flood advert sent; RoboCore-One heard RadioManAlpha's advert (first contact) |
| 23:11 | Radio clock was 2026-02-28 → set from the Pi |
| 23:14 | First reboot test: `sync_radio_time.py` from cron set the clock at boot |
| ~23:16 | First DM to RadioManAlpha ("Hello from RoboCore-One", acked); reply "Hello back..." read |
| 23:19 | `listener.py` live with `ping` / `temp` / `status` / `help` |
| 23:23–23:27 | 12-hour flood advert + status report + reboot notice added; reboot test passed |
| 23:33–23:38 | `reboot` command and message counters; remote reboot over the mesh worked |
| 23:41 | `logs/messages.log` (every message in/out) |
| 23:51 | Moved from cron to the systemd service; crash test at 23:52 restarted in 10 s |
| 23:53 | Reboot under systemd: came back by itself |
| 23:58 | Log rotation installed and forced once; logging continued cleanly |
| 12-09 00:05 | `where` + `advert` commands; RadioManAlpha's location learned from its advert |
| 00:09 | `advert` limited to one per 5 min; `where` answers at once, telemetry follows |
| 00:13 | RoboCore-One telemetry granted to RadioManAlpha; `where` shows altitude, battery, temperature |
| 00:15 | App telemetry from RoboCore-One: battery + temperature, no location (no GPS) |
| ~00:30 | Session notes; `CLAUDE.md` / `AGENTS.md` handoff for future AI assistants |
| 07:18 | Owner reports `advert` always says "skipped"; logs show each `Advert` arriving twice with the same `sent_at` |
| 09:08 | Duplicate-DM filter + 3 s pause before a commanded advert deployed |
| 10:14 | `advert` works first time (owner confirmed) |
| 10:18 | Channel messages logged; channels listed at startup (only `Public`) |
| 10:20 | Public channel test logged ✅ (an earlier `#test` message wasn't: channel not on the radio) |
| 10:24 | `channels` / `join` / `leave` commands and `add_channel.py` deployed |
| 10:26 | `join #test` → slot 1; #test message logged ✅ |
| ~10:31 | `add_channel.py create`: random secret, QR code, `secrets/` folder (qrcode + pypng installed) |
| 10:38 | `rns` + `lxmf` installed; PC's `~/.reticulum/config` copied; `rnsd` started by hand; only pi.kcmo.net reachable |
| 10:53 | Owner ran `install_rnsd.sh`: `rnsd` is a boot service with a passwordless restart rule |
| 10:59 | Pi config: transport off, dead testnet hosts disabled, 8 public nodes added; `rnsd` restarted, all 9 interfaces up |
| 11:08 | ACK tracking for outgoing DMs deployed; report acked in 2182 ms |
| 11:12 | One automatic retry 30 s after an unacknowledged DM deployed |
| 11:15 | Third attempt at 60 s (path reset + flood resend), give up at 90 s, deployed. The restart's report wasn't acked; the direct retry at 11:15:51 was, in 0.8 s: first real retry ✅ |
| ~11:20 | Session notes brought up to date |
| afternoon | Discussion: only DMs get ACKs (channels never do, private or not); idea of a bot-managed group using per-member DMs |
| afternoon | MeshCore room server source read (`examples/simple_room_server`, `ClientACL.h`, `BaseChatMesh.cpp`); findings + options A/B/C written up |
| afternoon | Spec for SQLite store-and-forward, bot-hosted rooms and Reticulum federation between RoboCore bots; owner added: log everything into a separate, compressed log DB |
| afternoon | Explained how MeshCore rooms work (catch-up of the last 32 posts, per-member ACKed push, lost on power cycle) |
| ~13:20 | Owner's additions to the spec: INI-style config table; per-channel description / logged (forever) / keep (500, RAM for unlogged); `info` and `!info`; `last`/`days` playback (100 normally, up to 500 on request, replays even seen messages); round-robin delivery; users + profile commands; room-server-style commands. Log DB changed from monthly compressed files to one file kept forever (compression deferred to the future trim functions) |
| ~13:21 | `db_init.py` + `db/*.sql`: both databases created on the Pi, checked (integrity ok, 600 perms); listener untouched |
| 13:28 | Listener moved to the databases (`robodb.py`): settings from `config`, all logging to the log DB, unlogged channels in RAM; restarted; report ACKed in 2.1 s |
| 2026-12-10 10:24 | **Design: web screens + profiles + STATREP** written to spec §22 (owner: home network only, username + password + mesh DM code, One for now, Pi 5 maybe later; STATREP over the mesh step by step). Field lists for the owner to edit before coding; not built |
| 2026-12-10 10:30 | Owner's answers for §22: `st` short status; owners make web accounts (invite); guests may send STATREPs; anyone sees the short form, details for owners + new `statrep` tag; plain HTTP for now; trust browser 30 days; summary drops after 7 days; 24 h reminder on mesh/web; owner "Reports in" screen. Field lists still with the owner |
| 2026-12-10 10:37 | Owner: **one combined STATREP** (one table; `overall` + `status_text` required, the rest optional; mesh `stop` after the required two) and profile fields **what3words** and **lat/long** (optional, private by default). Field lists approved ("looks good for now"); §22 ready to build |
| 2026-12-10 11:00 | Owner: own profile + last STATREP on the mesh, others' with permission, **location is sensitive**. `me` ends with my current STATREP; full views add *Where:* (town/grid; exact lat/long web only, never over the mesh; street address never in a report); grid private by default (**state DB v11**). Tests 451/451 |
| 2026-12-10 11:11 | **W6a: usage data (log DB v3)**: `stats_daily` daily counters (counts only, backfilled from all 543 older events on One), command word on every command event (old ones filled in: word / post / relay / (text)), `delivery` events when acked/parked/failed/expired, unlogged channels and LXMF commands counted. Tried on a copy of One's log first. Tests 470/470 |
| 2026-12-10 11:28 | **First cross-bot room on air**: `lxtest` on Two (made from Sideband, `rset lxtest federate yes`); the owner joined `lxtest@Two` from MeshCore via One; posts went both ways (MeshCore -> One -> Two -> Sideband, ACKed; Sideband -> Two -> One -> MeshCore, ACKed). Both bots also keep a local `lxtest`. Gap seen: on One, Two's posts arrive tagged `[lxtest]`, the same as One's own lxtest, and Two's join answer says `>lxtest` (which means One's room there). Added docs/rooms-quick-guide.md |
| 2026-12-10 | **Shared-room labels**: on another bot a shared room is always named in full: posts `[lxtest@Two] Name: text`, join/who/post answers and playback say `lxtest@Two` (`fedrooms.qualify`). **Command reference PDF** `docs/RoboCore-commands.pdf` (64 commands, who may use each, examples), built by `docs/make_command_reference.py`, which fails if a command has no entry (CLAUDE.md step 8) |
| 2026-12-10 | **Overview PDF** `docs/RoboCore-overview.pdf` (built by `docs/make_overview_pdf.py`): two bots on two Pis with MeshCore and LXMF crossing between them, then "three ways to talk" (a message, a shared room, a channel) each as a step-by-step picture with its commands; system-overview.md gets the same table |
| 2026-12-10 | **W3, the web skeleton** (spec §22.8): state DB v12 (`web_accounts`, `web_codes`, `web_sessions`, `web_trusted`), `webauth.py`, `web/` (Flask under Gunicorn, service `robocore-web`, `install_web.sh`), mesh commands `webinvite`, `web` / `web reset`, `webcode`; codes masked in every log and blanked in the queue; `check_live`/`check_setup` know the service; `tests/test_web.py` (79). 549/549. Owner ran `install_web.sh` on One 13:05. **Verified live 13:11–13:15:** `webinvite RadioManAlpha` → setup code DM ACKed in 0.7 s → setup page made the account → sign out → password + sign-in code DM (ACKed 0.7 s) → signed in; no code in any log, queued copies blanked. Setup page now says which part is wrong (unknown name / no invitation / wrong code). Not yet tried: trusted browser, `web reset`, `webcode`, Sideband codes |
| 2026-12-11 | **RoboCore-Zero set up and online** (assistant alone, owner's go-ahead): new-pi-setup.md end to end on a Pi 5 (25 min, no installer changes), joined RoboCore-Fed0, full sync from One in ~1 min, web pages, own Cloudflare tunnel `robocore-zero` (`zero.`/`zero-admin.`, Access with the `owners` policy). Found: room member `joined_at`, room and web account `created_at` not overwritten by incoming records, so One and Two disagreed for a day; fixed, plus whole-group consistency checks in test_grouprooms and `group_digest.py`. Setup book, cloudflare-setup "Another Pi", backlog (Two's web, logs in RAM) updated |
| 2026-12-11 | **v1.0.0 released** (owner): tag `v1.0.0` on 5e8143b, GitHub release https://github.com/KenSamson/RoboCore/releases/tag/v1.0.0 |
| 2026-12-11 | **B3 F9 done: load test, rebuild, full sync first.** `tests/test_load.py` (3 bots, 100 people, a busy week ~1.7 MB/day; Two wiped and rebuilt). Fixed: full sync skipped recent records while ADVANCE passed them; early records dropped (now retried a day); placeholder rooms shared over the real record; merge audit dropped during a full sync (`start_soon`); fed_out order within a second (ids sort by time). Owner's rule: no audits without a full sync in `full_sync_days` (30), monthly full sync, a new bot full-syncs first with SYNC hold; owner-started audits always run; `sync full` without a peer. docs/rebuild-a-bot.md; overview + PDF, command PDF. Backlog: F10 health check, Mega backups, v1.0.0, Zero/web/Cloudflare (both hostnames). Tests now run in a Terminal tab (owner). 1154 full / 1133 regression |
| 2026-12-11 | **B3 F8 heard and places built**: schema v27, `groupheard.py`; HEARD retired inside the group (still to peers outside). 1129 full / 1126 regression |
| 2026-12-11 | **Web account merge done on air** (owner, 15:31): report listed RadioManAlpha's account ("RadioManAlpha (active)", no hash) as One only; audit "repaired (rooms 1, web accounts 1)"; account rows identical on both (checksum); no hash in merge-report.txt or listener.log. The two lxtest owners were re-shared ("kept from both sides": roles equal, joined_at differed), harmless |
| 2026-12-11 | **B3 F7 web accounts built**: schema v26, `groupweb.py`: account row travels (hash only over LXMF, never shown); sessions/codes/fails per site. **Fixed the test_audit flake**: a new bot with a higher origin id got plain first audits instead of a full sync (1 run in 4 failed); a new bot now asks for a full sync itself first. Backlog: web codes for people without a radio via a helper (owner). 1121 full / 1118 regression |
| 2026-12-11 | **Merge keeps the higher room role**: `Kind.resolve` in the group layer; at `group merge yes` the bot uses the dry run's copy of the peer's values and shares the resolved one as a change made now (it wins). Room roles: owner > member > reader. Known limit (spec 23.5): rooms made apart after v25 are shared on joining, last change wins. test_grouprooms 31; 1113 full. test_audit failed once in a full run (not reproduced in 5 runs since): watch it |
| 2026-12-11 | **Rooms merge done on air** (owner, 14:52): the two lxtest rooms joined: 14 posts (9 from One, 5 from Two) in time order, members and posts identical on both (checksum); audit "repaired (room posts 14, rooms 3, settings 1)". Found: membership merged last-change-wins, so RadioManAlpha (owner of One's lxtest, member of Two's, joined there later) ended up a member; RadioManAlpha_p owner. A merge should keep the higher room role |
| 2026-12-11 | **B3 F6 rooms group-wide built**: schema v25, `grouprooms.py` on a new kind registry in the group layer: rooms, members, bans, posts (group id, time order), read positions (merged by max per origin), room settings; one bot delivers (heard last), catch-up after a move; M4 proxies removed, ROOM_* only outside the group; summaries only from the posting bot. Bugs caught by the suite: module-wide registry, lazy origin id, proxy cleanup timing, tie order. test_grouprooms 30; 1112 full |
| 2026-12-11 | **STATREP merge done on air** (owner, 14:34): report "Settings, profiles, STATREPs: 0 differ, 5 on one side only" (One's 4 reports, Two's 1 from Sideband); `group merge yes`: audit "repaired (statreps 5)" on both. Both bots hold the same 5 reports and versions (checksum) |
| 2026-12-11 | **B3 F5 STATREPs built**: schema v24 (`statreps.gid`, triggers on statreps/statrep_expect) through `groupsettings.py`; a report travels whole once quiet 20 s; expected reporters, web-only reports (by name) and deletions travel; sessions stay local; audit area "statreps"; in `group merge`. Test clock fix: test_people/test_settings now an hour ahead of real time (noon-fixed clock broke in the afternoon). test_settings 41; 1082 full. Also backlog: move Cloudflare to RoboCore-Zero after federation (owner) |
| 2026-12-11 | **Profiles merge done on air** (owner, 12:38): report "Settings and profiles: 0 differ, 11 on one side only" (the owner's 11 fields, One only); `group merge yes`: 11 versioned on One, audit "repaired (profiles 11)" on both. Both bots' profile rows (value, visibility) and versions identical (checksum) |
| 2026-12-11 | **B3 F4 profiles built**: schema v23 triggers on `user_info`, shared through `groupsettings.py` (value + visibility, last change wins), audit area "profiles", part of `group merge`; in a group local/shared mean the whole group (the `set` reply says so), private stays private. test_settings 30; 1071 full |
| 2026-12-11 | **Settings merge done on air** (owner, 11:15): report "Settings: 0 differ, 4 on one side only" (One's hand-set command lists, relay per_hour, room:* ttl_days; same values as Two's seed); `group merge yes`: One 46 versioned, Two 42; audit "repaired people 1, settings 46" (the question/field rows had a version from each bot: same content, the versions made one; and the leftover name version). Both bots' versions and values now identical (checksum) |
| 2026-12-11 | **B3 F3 group settings built**: `groupsettings.py`, schema v22: triggers mark changes to config/statrep_fields/profile_fields (any way they're made); group-wide ones (spec 23.1b) shared, last change wins, audit area, part of `group merge`; web Settings marks 🌐 group. Bugs caught by the suites: OR REPLACE in a trigger fails under an upsert (now an upsert); a peer's change erased a pending local one. test_settings 22; 1063 full |
| 2026-12-11 | **People merge done on air** (owner, 10:48): dry run "One has 2 people, Two 2: 0 new each, 0 differ, 1 set on one side only", then `group merge yes`: One versioned 4 fields, Two 3, audit repaired 3 (RadioManAlpha share to Two, RadioManAlpha_p receipts to One, a name). Both now hold the same people; RadioManAlpha stays owner on One only (Pi owner). One name version still differs (same value; it was under 5 min old, so the audit left it): tonight's audit aligns it. The report now lists fields set on one side only too (test_people 31) |
| 2026-12-11 | **B3 F2 people group-wide built**: `people.py`, schema v21 (`person_versions`, `users.group_owner`): role, name, alias, share, receipts, group owner, tags per field, last change wins, through the change log and the audit; web changes too; ROLE/ROLES only outside the group; group owners (owners everywhere but not PI_ONLY hardware commands); one-time merge with a dry-run report (`group merge`, then `yes`); a never-audited group peer is audited at once. test_people 29; 1039 full / 1036 regression |
| 2026-12-11 | **B3 F1a audit and full sync built**: `fedaudit.py`, schema v20 (`sync_audits`): per-area digests, 256 buckets, both-ways repair (newest version, then hash), full sync + ADVANCE, FULL_PLEASE from a peer whose log can't reach, restored bots carry on their numbering, nightly audit at 04, owners told on failure/big repair, `sync audit|full`, System page. Weekly bucket audit dropped (digest covers every record). test_audit 27; 998 full / 995 regression |
| 2026-12-11 | **B3 F1 replication core built**: `fedsync.py`, schema v19 (`changes`, `sync_marks`, `bots.origin_id`), SYNC/CHANGES between same-group peers, catch-up from any peer for any origin, byte budget, trimmed log (30 d) with "too far behind" logged, appliers per kind, owner `sync`. test_sync 27 (three bots); 970 full / 967 regression; on air: a test.ping from One reached Two in under a second (an echo back to One found and fixed). No data kinds yet (F2) |
| 2026-12-11 | **B4 `--changed` built** (owner: F0 ran every suite for a small change): `tests/changed.py` picks suites from the git diff vs origin/main, per changed function (callers, command words), constants followed, module code -> direct importers, seed fields, schema/runner -> all; lists code no suite covers. F0 commit: 6 of 15 suites. Owner: git, not file dates or hashes. test_changed 12; 943 full |
| 2026-12-11 | **B3 F0 clock guard built**: `clock.py` (NTP via timedatectl/timesyncd, date floor 2026-12-01), listener `clock_watch` (logs changes, `clock NOT synced` in status, owners told after `[bot] clock_alert_min` 10), check_live clock line; test_clock 10, test_places 50; 931 full. Owner: bots are assumed to have the internet (spec 23.1a); change log trimmed (~30 days) with per-area digest audit + full sync, nightly/weekly health check (spec 23.2a, backlog F1a); run only the suites touched (backlog B4) |
| 2026-12-11 | **Design: one system per federation group** (spec §23, backlog B3 F0-F9), not built. Owner: people aren't homed to a Pi; people, profiles, STATREPs, rooms, web logins shared by every bot in the group (<100 people). Decisions: group owners + Pi owners; web logins on every bot; group-wide settings; all rooms group-wide (channels for hyper-local); old types (ROLE, HEARD, ROOM_*) move onto one replication layer (per-origin change log, catch-up from any peer) |
| 2026-12-11 | **Federation groups** (backlog B1; owner's decisions: name + random id, automatic join, no change while peered; name RoboCore-Fed0): schema v18, HELLO carries group, another group refused both ends (only HELLO), owners told once, `group` command, web System form. test_federation 110, test_web 268; 916 full / 913 regression |
| 2026-12-11 | **Test tiers** (owner's ask; backlog B2): `tests/tier.py`, `run_tests.py` regression by default, `--full` for all; test_engine 3-4 full-only. test_places' `settle()` waited 20 s each time for Sideband deliveries (no LXMF bot in tests): now radio deliveries only, 133 s -> 13 s. Regression 884 ~2 min, full 887 ~2.5 min (was ~4.5). Owner: a future bot may have an LXMF radio (RNode) or both kinds: noted in backlog 'Keep in mind' |
| 2026-12-11 | **where fixes from the owner's on-air test**: on Two (no radio) `where RadioManAlpha` from Sideband answered with RadioManAlpha_p (the only name it knew, matched as a prefix); `where` now also looks up radio users in the users table. Replies name the devices: `(radio advert 2h ago)`, `(phone ...)`, `from your phone: N km away at D degrees` (owner: radio vs phone explained the different distances). Owner wants RadioManAlpha and RadioManAlpha_p kept as two people. 887/887 |
| 2026-12-11 | **Web codes across the group** (owner's ask, commit 3531653): the code DM goes the way that reaches the person (Sideband from here; this radio; or, for MeshCore people, the bot that heard them last: a bot without a radio always hands over); the inviting owner sees the code and the route (mesh reply and web note); setup/reset codes work on every bot (WCODE, own hash each; WCODE_USED stops the others); bot-to-bot copies blanked by tidy. `[web] url` set on each Pi to its public address, so code links work away from home. New suite test_webcodes (29); regression 1168/1168. Also: STATREP label fix (owner shown as guest on Two/Zero), security basics on all Pis, One upgraded and rebooted, Pi Connect WayVNC loop stopped on One and Two |
| 2026-12-11 | **statreps one per line** (owner's ask): `statreps`, `statreps missing` and `tags` put each person on their own line. By radio: new lines instead of ` \| `, two or three per message, each within max_reply bytes (new `pack_lines`, counts bytes). Over LXMF: one message, nobody's words cut. First tried coloured dots and tabs: Sideband showed neither (owner), then padded columns (the bot sent them lined up; Sideband's proportional font doesn't keep them). Settled (owner): the same line on both networks, `Y 2h  Name: words`, letter and age first so the names start together. test_statrep 73; regression 1174 |
| 2026-12-11 | **`[web] outside_detail`** (owner's ask, on by default): with `outside members`, the full-STATREP pages (matrix, Reports in, review, enter for, link web) also open on the public address for signed-in owners and the `statrep` tag (net control); the 🧮 link stays there; untagged people get 'Not for you'; owner pages still only on the admin address. Read-only on the Settings page (set_config.py on the Pi). Owner to check whether anything on those pages is too sensitive for outside. test_web 277; regression 1181 |
| 2026-12-11 | Signed-out STATREPs from outside turned on on all three bots for testing (`outside_anonymous yes`; a test report from RadioWomanAlpha reached every bot). License class gets **Advanced** (group field list: changed on One, spread by itself; seed updated); owner's two identities set to Advanced. **Talk pages newest first** (owner's ask), with an ⬆️ Oldest first / ⬇️ Newest first button (`?order=old`), rooms and channels. Post box moved above the posts. test_webtalk 90; regression 1186 |
| 2026-12-11 | **Health check of all three Pis** (owner's ask, 23:05): check_live 0 problems everywhere; group_digest identical; no web or listener errors. WayVNC loop stopped (last failure 20:14 One, 20:16 Two). Two: Wi-Fi chip SDIO errors at 18:52 and 21:06 (recovered by itself; watch). One: a USB timeout at the 22:03 listener restart (harmless). Two and Zero hold 3 owner notices addressed to the radio they can't send (expire 12-18; backlog). check_live read only 5 backup.log lines, so Zero's cloud lines hid 'integrity ok': now 12 |
| 2026-12-11 | **Owner notices on radio-less bots** (owner's ask): `tell_owners` now routes each MeshCore owner's note with `webauth.notify()` like web codes: this radio, else handed to the bot that heard them (`[Two] text`, new DM kind `report` accepted by `_dm`), else not queued (Sideband owners get it as before). The 3 stuck notices on Two and Zero cancelled. test_webcodes 34 (also: its helpers ordered by message id, which is random; now by delivery id); regression 1191 |
| 2026-12-11 | **Linked identities designed** (owner's ask; spec §24, backlog; not built, "do not build it yet"): one person with a radio key, an LXMF address or both; sending rule **last heard**, group-wide, so notices follow a device switch; linking proven by a code from the other device or by an owner. A test owner notice from Zero reached the owner's radio through One as `[Zero] ...` (ack 0.8 s) and Sideband directly |
| 2026-12-11 | **Docs for the next session** (owner's ask): HANDOFF header brought up to date (three bots, tunnels, what's switched on for testing: `outside_anonymous`, `outside_detail`, statrep tags); CLAUDE.md gotchas: `people.share_from` for scripts, Sideband shows no tabs/emoji, ASCII test output and random message ids, owner notice routes and when a sync notifies, waiting with Monitor. Overview FAQ grows to 15 questions (shared vs per bot, which bot, STATREP visibility, signed-out STATREPs, Sideband layout, owner notices, a bot off) |
| 2026-12-11 | **Landing page and news designed** (owner's idea; spec §25, backlog; for the owner to approve, not built): `/` an intro + news (pinned, expiring, members-only) + status strip; today's page to `/bot`; info pages; group-wide; owners write on the admin address; `news` / `news N` over the mesh |
| 2026-12-12 | **Landing page and news built** (owner approved spec §25 at bedtime, "try to resolve issues on your own"): schema v28 `news` table (posts, info pages, intro) with dirty triggers; `news.py` (rules, safe text, mesh lines, `GroupNews` via the group layer, audit area `news`); web `/` landing, `/bot` (old home), `/news`, `/news/<gid>`, `/info/<slug>`, `/owner/news` (owners, admin address), 🏠 Home in the nav, Owner tile, audit kind `news`; `news` / `news N` for everyone (members-only to users/owners), LXMF one message; `tests/test_news.py` 74 cases; command reference PDF 71 commands. Lesson: the old home's "board only" note for outside visitors had a test; kept it on the landing page |
| 2026-12-12 | **Stuck 'sending' LXMF rows fixed** (found while checking news reached the bots): restarting robocore-lxmf a few seconds after the listener left One's 4 federation messages 'sending'; the new lxmf_bot only resent them at its hourly check (and only if 10+ min old), so One sent nothing to Two or Zero. Now: all at lxmf_bot start, then any over 10 min every 10 min (`lxmfq.resend_stuck(con, 0)`, `<=`); test_lxmf 78 |
| 2026-12-12 | **News checked live on the three bots**: deployed 048ab9f + d0b3ab7 (schema 28 everywhere, pages 200); a members-only test post on One reached Zero 23:56:01 and Two 23:56:16 once the stuck rows went; its delete reached both within ~20 s; `group_digest` identical (news 1 = the deleted post's record; right after a change the digest may differ for 5 min: audit_settle_s); check_live 0 problems on all three. The test post never showed publicly (members only) |
| 2026-12-12 | **Morning check** (owner's question): backups 03:30 ok on all three (integrity ok), 03:35 copies between Pis ok, 04:00 Mega upload of all three ok (3 kept each); group_digest identical on all three; no stuck 'sending'; the owner's first news post "Web site live!" on every bot. |
| 2026-12-12 | **Spec §26: `where` from you to them** (owner's ask, approved, build later; 2c75658): no distance or heading from a bot; newest position of any of the person's devices with its age; under 50 m no heading; `where bot` / `where One`; `[places] units` km (default) or mi as a group setting; web Seen/person pages measure from the signed-in person. Found while explaining: Sideband `where` gave no heading because Two/Zero have no position and asking about yourself has nothing to measure. |
| 2026-12-12 | **FAQ: channels vs rooms** (owner's ask; 99beb69): five questions in system-overview §8 and the overview PDF (channels never reach Sideband, your own radio sends channel messages, channels are per radio, bots without a radio have none). |
| 2026-12-12 | **Handoff for a new session** (owner's ask): HANDOFF §0 "Start here" (project folder, how to reach each Pi, what to read in order, state, testing switches, open items, how the owner works, recent lessons); stale §2 rows fixed; old §7z/§7y/§8 marked as history; CLAUDE.md points to §0 and its §22/§23 lines brought up to date. The commit list at the end of this file stops at 2026-12-10: use `git log` for later commits (the timeline rows name them). |
| 2026-12-12 | **Docs for building and running** (owner's asks): spec §26.10 build guide (today's code file by file, suggested shape, bot positions as group setting `[places] bot_<tag>` instead of SYNC); `docs/backups-and-sync.md` (schedule per Pi from the real crontabs, copies, Mega, checks; how a change travels, audits, full syncs); `docs/federation-overview.md` (peers, groups, what's shared and what isn't, delivery rules); `docs/locations.md` (sources, `positions` table per bot, the history on the web person page, uses, privacy). All linked from HANDOFF §0.2 and CLAUDE.md. |
| 2026-12-12 | **Spec §26.11: location sharing** (owner's design; d6ceaa5): private by default; tags `share_location_everyone` / `share_location_searchteam`; `searchteam` tag automatic for owners; owner answers: web pages follow the same rule, owners may turn sharing on for now (debugging; privacy/emergency later, backlog), recording stays for everyone. The live fix shows the grid. |
| 2026-12-12 | **Spec §26 built** (owner: "build spec 26"): `places.py` `leg` / `fmt_age` / `units` / `may_find` / `set_sharing` / `note_bot`, `describe` measures only from a viewer; listener `where` (yourself; `where NAME` from you, only if shared; `where bot` / `where TAG`; the 150-byte order: lat/long, then your age, then the name), live fix `NAME now: ... | grid | alt | batt`, `share location everyone|searchteam|off` (owners also for others), `ensure_searchteam` every settings reload, bot position to `[places] bot_<tag>` at connect, web locate refused when not shared; tags up to 30 characters; `[places] units km` seeded; web Seen/Person from the signed-in owner, 🔒 when not shared, Profile "who may find me". Docs: user guide §7c, command reference PDF, overview FAQ + PDF, locations, owner-tests §15. Tests: test_places 50→98 (rewritten for spec 26), test_people +2, test_web +4. Lesson: owners re-get `searchteam` every minute, so it's simplest that owners always count as the team. |
| 2026-12-12 | **Owners share their location with everyone** (owner's ask): RadioManAlpha and RadioManAlpha_p tagged `share_location_everyone` on One by script (`people.share_from` + `places.set_sharing`); reached Two and Zero within a minute. New `docs/location-sharing.md`: how to set it (the person, an owner by command or tag, the web, a script). |
| 2026-12-12 | **A heading on every distance** (owner tried `where RadioManAlpha` from Sideband on Zero: `within 50 m of you`, no heading): `places.leg` now always gives the heading; under 1 km in metres (`30 m at 268 deg W`), under 0.1 mi in yards; only the very same spot says `same place as you`. Spec 26.3/26.6/26.7, user guide, command PDF, owner-tests updated; test_places 99. |
| 2026-12-12 | **Places travel as they change** (owner: Sideband `where RadioManAlpha` on Zero said `via One 3h ago` though the radio had answered telemetry minutes before). Cause: a place went to the group only with a heard note (once per 30 min per person), the 09:53:06 note carried the 06:56 advert (telemetry came 3 s later), telemetry answers sent no note, and adverts the radio kept by itself weren't recorded. Now: `federation.heard` sends a newer place at once (a move over `same_m`), or a newer fix after `[places] share_min` (5, group setting); `ask_position` calls `fed.heard`; `note_contact_place` takes in the radio contact's newer advert on `where`; a stay extended by a newer fix takes its source. test_grouprooms +3, test_places +1. Owner: watch the chatter; location matters. |
| 2026-12-12 | **Coloured balls in `statreps` by radio** (owner): over MeshCore each line starts with 🔴/🟡/🟢 instead of R/Y/G (`statrep.BALL`, `summary(lxmf=False)`); still packed 2-3 people per message (owner's choice); LXMF keeps the letters (Sideband has no coloured emoji). Also: explainer videos `relay_two_bots`, `room_three_bots`, `statrep_three_bots`, the pipeline guide `docs/video-pipeline.md` and `video/make_video.py`; backlog: STATREP alerts to a room (decisions logged, not built). test_statrep +1. |
| 2026-12-12 | **STATREP alerts to the `statreps` room (spec 27)** (owner: "develop spec 27 now"): yellow/red reports filed on a bot are posted once to `statreps` by that bot only (gid origin), greens not, repeats yes, during a call or not; bot as author; ball by radio (`engine.radio_text` = `statrep.radio_text`), letter on Sideband; `ensure_alert_room()` makes the room if missing (not while holding for a first full sync); closed or missing: `tell_owners`. Progress `[alerts] statrep_last_id` (per bot; the first look skips older reports). `rooms.post` takes uid None (the bot). New `tests/test_statalerts.py` (20). New tool `tell_lxmf.py NAME "text"` (queues a Sideband note through robocore-lxmf). |
| 2026-12-13 | **Spec §29: Meshtastic designed** (owner: "fully spec out all the changes needed in spec 29 now"; "write no real python code for spec 29 yet"): read the Meshtastic Python library 2.7.11, protobufs and firmware (sizes 233/227 bytes, 2 s text rate limit, 5 DM attempts with routing ACK/NAK, private DMs need the key, node DB 100-250 so favorites keep keys, CLIENT_BASE, precision_bits, via_mqtt) and six bots (meshing-around, TC2-BBS, meshcore-bot, mcbot, MESH-API, hops); design: `robocore-mesht` + `mt_queue` like LXMF, `mt:!id` people pinned by key, owners only by private DM, quiet by default, engine transport with send gap/reply wait/budget/busy channel, schema v29 (rebuild users, deliveries, group_heard), web, ops, security, tests, build order M0-M10, questions §29.23. Reference clones in `C:\Users\ka0pi\Documents\Dev\reference\` (outside git). No code. |
| 2026-12-13 | **Spec §29: owner's answers** (§29.23): Zero; the group's own channel, never answer on a public one (code refuses; listen only), frequency-slot trap noted from the firmware; CLIENT_BASE (firmware always relays for favourites, so favourites cut to 40 and relay share watched, `relay_pct`); coloured balls; owner notices to every owner on every network; weekly radio export `robocore-mt-export`; separate people, §24 may never be built. New §29.25 low-traffic mode (optional). Open: USB or Wi-Fi. No code. |
| 2026-12-14 | **Morning checks** all ok (backups, copies, Mega, audits, 07:05 checks, report delivered 07:20:15); its one item was Two's reboot, which the owner did from robomenu after updating Two. **Health report: a reboot from the menu is a note, not a problem** (owner: "Note that the reboot happened, but from the menu"): `health.menu_reboot()` reads `logs/robomenu.log` (a `reboot ok` line up to 10 min before the boot), `[health]` gets `reboot_by: menu`, report adds `Note: ...`. test_health 42 -> 50; totals 1459 / 1438. |
| 2026-12-13 | **robomenu: the owner's menu of routine jobs** (owner: "a python script in ~ ... menu items ... apt update and upgrade ... backups ... a sync ... a full compare with each other node ... logging ... the last time each one was done"): `robomenu.py` + `robomenu.md` in the repo, linked into `~` on all three Pis; System / RoboCore / Backups / Group sync / Logs; per other bot in `NODES` a compare (`sync audit X`) and a full sync (`sync full X`), handed to the running listener through `[console] sync` (new `console_step` in the listener's one-second loop, reply in `[console] sync_result`); each job logged to `logs/robomenu.log`, "When was each job last done" also shows what the Pi knows (apt history, newest backup, last audit per peer, boot). New `tests/test_robomenu.py` (41). |
| 2026-12-13 | **Morning health report (spec 28)** (owner: "a nice report for every morning ... over lxmf"): `health.py` (collect + report) and `health_report.py`; every bot checks itself at 07:05 (cron `--health`) into the group setting `[health] <tag>` (no new federation message: group settings travel), Zero sends the report at 07:20 (cron `--report`) to `[report] to` or `[lxmf] owner_address`. `tell_lxmf.py` split into find()/send(); `group_digest.setup()` reused. Found while checking: Two had 24 Raspberry Pi updates waiting (openssl, libc, wpasupplicant): unattended-upgrades covers only Debian's archive, not the `rpt` packages. New `tests/test_health.py` (42). |
| 2026-12-10 | **Places shared between bots; bearings** (owner's asks): HEARD carries the person's newest own position (not one a peer passed on); the peer keeps it as `via One`/`via Two`; `[federation] share_places` yes, per peer `peer places TAG on|off` (off: nothing sent or taken). `where` gives `N km away at D degrees` from the asker (true north) and km/direction from the bot; Places table shows degrees. Owner: useful for finding people in the field / rescue; people control it by sharing their location or not. test_federation 88, test_places 43; 885/885 |
| 2026-12-10 | **where over Sideband** (owner's ask, after the park/receipts tests passed on air and advert positions showed up): lxmf_bot reads the location Sideband puts in every message's telemetry field (0x02, lat/lon x1e6) and keeps it as a place (`lxmf:<address>`, source `sideband`; never logged); `where` works over LXMF (your Sideband position); owners' `where NAME` gives lat/long, grid, km from the bot and from the asker, then asks the radio and sends the answer back the way it was asked. test_places 40; 874/874 |
| 2026-12-10 | **Places, expiry notices, radio-gone alert, airtime budget** (owner's asks): schema v17 `positions` + `places.py` (a stay per place from adverts with a position and telemetry; 100 m = same place; 90 days; owners only: Seen **Last place**, Person **📍 Places** with map links and **Ask their radio now**, `where NAME`); an advert without a position no longer wipes the last one; expired relays/room posts tell the sender once (never about a notice) and count per person (`stats_daily` `expired`, Traffic 🗑️); radio gone 10 min → LXMF owners told, and told when it's back (not on a bot that never had a radio); `db NNM` in status; airtime budget enforced: radio 60 s / 10 min, each person 20 s (own via `airtime NAME <s>`), over it only replies go. test_places 31, test_engine 35; 865/865 in 14 suites |
| 2026-12-10 | **Federation load and lag noted** (owner's question): the radio is the limit (~20-40 DMs/min per bot), not federation; two weak spots for links over the internet written into HANDOFF §A/C2: head-of-line blocking per peer batch, and order swaps after a failed send; load test deferred (owner: not now) |
| 2026-12-10 | **Docs: moving between bots; master test list** (owner's questions): system-overview §4b (who heard you last delivers; parked → handed to the bot that heard you; limits; channels never forwarded; membership only on the home bot), §6/§6b/§7 brought up to date (web from outside, Talk, LAN link); overview PDF rebuilt (moving between bots, Talk, status, diagram no longer "home only"); `docs/owner-tests.md` is now the master real-world test list (at-a-glance table; new §7 STATREPs, §8 web at home, §9 from outside, §10 Talk, §12 Two's radio, §13 home link); linked from CLAUDE.md, HANDOFF, testing-guide |
| 2026-12-10 | **T4 built (join / leave from the web)**: schema v16 (no CHECK on `web_actions.kind`); listener: join via `rooms.join` (+ catch-up) or forward to the home bot, leave via `rooms.leave` or forward; password blanked in `finish`; pages: Other rooms on Talk, join form / leave (I'm sure) on a room's page. Full shared-room history dropped (owner: 50-post copy). test_webtalk 85; 823/823 |
| 2026-12-10 | **Talk verified live**: owner turned on web posts for #test and posted from the web; the radio sent `RadioManAlpha (web): ...` (logged as out, "sent (web, by RadioManAlpha)"), seen on the owner's phone in #test. Room posts earlier reached the owner's Sideband (author's own radio gets no copy, by design). `[channel:#test] web_post` left yes |
| 2026-12-10 | **T3 built (channel pages)**: Talk lists channels; `/talk/channel/NAME` reads as `last` through the listener (schema v15: `web_actions` kind `read`; `playback.may_play` + `playback.fetch`, ring for unlogged; JSON result, deleted by the web once read; codes masked); post box where `web_post` is on. test_webtalk 72; 810/810 |
| 2026-12-10 | **Shared rooms readable on the web** (owner: keep only 50): schema v14 `shared_seen`; `FedRooms.keep_copy` saves ROOM_DELIVER posts (new and catch-up) under the proxy room, newest 50 (`[federation] shared_room_keep`), and the newest seq per recipient here; `webtalk.shared_view` shows each person the copy up to their seq. Also: the room page notes the author gets no copy (web only). test_federation 80; 796/796. Live on both (v14) |
| 2026-12-10 | **T2 built (Talk pages)**: `/talk`, `/talk/room/NAME` (posts as `last`, members only even for owners; post box; waits up to 3 s for the listener's reply; `[web] room_posts_per_hour` 60), nav 💬 Talk, owners' 🌐 allow web posts per channel (`/channels/web_post`), `NEED_VERSION` 13, textarea styled. Fixed: hourly-cap minutes rounding. test_webtalk 57; 788/788 |
| 2026-12-10 | **T1 built (talk from the web, listener side)**: schema v13 `web_actions`; `webtalk.py`; `cmd_post` split so `room_post()` serves `>room` and the web; `run_web_action` (rooms marked `Name (web)`, reply `Posted to net #N.`; channels: `[channel:X] web_post` (default no), `Name (web): text` <=130 bytes, `[web] chan_posts_per_hour` 10, `chan_post_gap_s` 60, `[channel:X] web_gap_s` 20, private = members, Sideband allowed) run each second from `lxmf_loop`; restart puts running back to queued; rows kept a day. test_webtalk 36; 767/767 |
| 2026-12-10 | **Talk from the web designed**: spec §22.13 (web_actions queue run by the listener as mesh commands, so membership/bans/read-only/parts/federation/logging stay one code path; rooms: history as `last`; channels: per-channel `web_post` switch, 130 bytes, per-person and per-channel airtime limits, recorded text only; owner answered: `(web)` marker, Sideband may post to channels, channel reading same as `last`, join/leave later; T1-T4). Not built |
| 2026-12-10 | **X5 done: LAN link between the bots**. AutoInterface came up on both Pis but found no peers: the home Wi-Fi drops multicast to joined groups (an ff12 test group and ff02::1:3 never arrived; ff02::1 and unicast IPv6 did). Instead: One `[[LAN server for RoboCore peers]]` TCPServerInterface on wlan0:4242, Two `[[LAN link to RoboCore-One]]` to RoboCore-One.local:4242 (AutoInterface off again, with a note). rnpath: 1 hop each way on the LAN (Two needed One to re-announce; restarted One's robocore-lxmf). Peers up, check_live clean (Two: no radio). Config backups `config.bak-2026-12-10-x5` |
| 2026-12-10 | **Action item** (owner): post to rooms and channels from the web; noted in HANDOFF §7y with the points to settle; not designed yet |
| 2026-12-10 | **X3: `outside members` on** (owner's go): public host now serves sign-in, Me, Profile, STATREP for account holders; detail/owner pages still admin host only. Checked from the PC: /login 200, /me 302, /statreps and /owner 403 |
| 2026-12-10 | **X2 done, X3 stage 1 live**: owner made the tunnel, Zero Trust Free, Access app + `owners` policy (checked: Include Emails = owner), routes for both hostnames; assistant filled forms, owner saved. Verified from the PC over the internet (public 403 then 200 per stage; admin host redirects to Access) and the owner's phone (Access via passkey, then password + mesh code; Me/STATREPs/Owner opened; session marked outside). `[web] outside public`, `admin_host` set. Tidy: outside visitors get no Sign in / STATREP links when refused, and the STATREP page says so before the form. 731/731 |
| 2026-12-10 | **X2 prepared**: docs/cloudflare-setup.md (the owner's steps: settings first, tunnel, Access on one-admin, install, routes to 127.0.0.1:8080, open in stages); `check_live.sh` Outside section (cloudflared running/ready/memory; PROBLEM if it runs with `[web] tunnel` off). Owner: only RoboCore-One goes on the domain. `[web] tunnel yes`, `outside off` set on One |
| 2026-12-10 | **X1 built: home vs outside** (owner bought a domain for Cloudflare; not in git): `where_from()` (loopback = outside only with `[web] tunnel`; `CF-Connecting-IP` believed only from loopback; fails closed), `AUDIENCE` for every page, `[web] outside` off/public/members, `admin_host`, refusals logged; outside wrong passwords limited per address / name and not counted toward the account lock (`webauth.login(count=False)`); 7-day trust; Secure cookies (form cookie too) and HSTS; anonymous STATREPs from outside off by default + daily cap; Owner/STATREPs links point to the admin host; Settings can't change tunnel/outside/admin_host/lan_only. 729/729 |
| 2026-12-10 | **Outside access designed** (owner's ask: Cloudflare domain + free plan, federate with Pis at home and on the internet, maybe a Pi 5): spec §22.12. Found: `lan_ok` lets loopback in, so `cloudflared` would make every visitor look like home; fix designed (g.where / g.ip). Federation already uses Reticulum over public TCP nodes, so internet peers need only `peer add`; designed a `partner` trust level so other people's peers can't change our roles. `.us` can't hide WHOIS contact details. Not built |
| 2026-12-10 | **Overview PDF: the web pages** (owner's ask): new last page (diagram: browser on the home LAN, robocore-web beside the listener, code DM out; table of every page by who sees it), status row; system-overview.md §6b to match |
| 2026-12-10 | **Recorded traffic, recording switch, spam delete** (owner's asks): 📜 history of logged channels and rooms for owners (log events with text only; unlogged channels' RAM text and unlogged rooms' catch-up posts are never shown, and the Channels page no longer shows room posts); record / stop recording a channel or room from the web (`[channel:X]`/`[room:X] logged`, needs "they've been told"); owners delete web, not-verified STATREPs (one, or a name with all of them; confirm box; logged). 696/696 |
| 2026-12-10 | **STATREP without signing in** (spec 22.9b): name or callsign + the form; a name the bot knows is asked to sign in (owner's rule; the page doesn't say whose name it is); others go on a web-only person (remote, `web:<n>`, guest), marked not verified, kept out of Reports in and mesh lookups; 6/hour per device; owners link them on Review. 673/673 |
| 2026-12-10 | **W7, owner pages**: 🛠️ Owner hub; Seen, Traffic and usage (inline SVG charts from `stats_daily`, relays from events), Channels and rooms, System (`check_live.sh` as tiles, cached 60 s), Settings (owners and `call_at` locked), Audit. `webstats.py`; the stylesheet URL carries its time so browsers pick up a new one. 652/652 |
| 2026-12-10 | **W6, owner pages**: Board (anyone) + Home counts; for owners and the statrep tag: matrix (filters, CSV, print), Reports in (open/restart/end a call, enter for someone, not expected), Review; owners: People, Person (roles told to peers via `federation.role_changed` from the web process, welcome DM, block signs out of the web), tags, web account invite/reset/off, Fields (reword/reorder/retire). `webadmin.py`. 626/626 |
| 2026-12-10 | **W5, STATREP on the web**: `/statrep` (big G/Y/R + few words, optional ones folded, start from last), `/statrep/same`, `/statrep/history` (every report, via, answers, where); STATREP call note on Me/form/history; nav link; web reports logged with transport web and end a mesh conversation in progress. 579/579 |
| 2026-12-10 | **W4, my profile on the web**: Me shows the profile by section with who sees each field, rooms, channels, current STATREP (ball); `/profile` edits every field (choices as menus, several-of as checkboxes, web-only fields allowed), who sees each, and sharing; a bad field is shown again while the rest save; private values aren't logged (`profiles.save_form`). 565/565 |
| 2026-12-10 10:52 | **W1 + W2 built and deployed** (both Pis migrated to v10): profile field definitions (27 fields, types, web-only), STATREP over the mesh (`st`, `ok`, `statrep` with `stop`, `same`, by number), `statreps`/`statrep NAME`/`missing`, tags, owner's 24 h **STATREP call** (owner: reminders only during a call; owners reminded too; lapses after 24 h), `show_statreps.py`. Guest cooldown doesn't apply to STATREP commands. `db_init.py` honours ROBOCORE_DATA. Tests 444/444. `fdee1b5` `f9c47e1` |
| 2026-12-10 10:57 | **Web pages laid out** (spec §22.9: public Home / Send a STATREP / status board; Me; STATREP matrix, review, Reports in, enter for someone; Seen, People, Person, Traffic, Channels/rooms, System, Settings, Audit, Fields) with the look (🟢🟡🔴 balls, category emojis, inline SVG charts) and **data gaps** (§22.9a). Relay events now log from/to transport |
| 2026-12-10 10:20 | **Testing guide** ([docs/testing-guide.md](docs/testing-guide.md)) and `check_live.sh` (read-only health check): the owner can run all tests and checks on the PC and Pis without Claude. Tried as written: PC, One, Two 376/376; live check 0 problems on both. Owner: keep the guide current as tests change (CLAUDE.md workflow step 7) |
| 2026-12-10 10:01 | **M3/M4 follow-ups built and deployed** (both Pis): relay limit counts relays via peers; `mute`, `last`/`days`, catch-up and room admin (room owners only) from another bot; parked messages handed to the bot that hears the person; post summaries per bot (ROOM_RESULT). `4b76c86` `e5e749e`. Tests 376/376. Not yet on air |
| 2026-12-10 09:46 | **Radio only for people heard here within 24 h** (spec §10.1, `[federation] near_h`): others park straight away, no airtime. **Sideband people's names travel** to peer bots (HEARD rns-net), so `@Bob` works on a bot Bob never messaged. `1a93692`, listeners restarted on both Pis. Tests 362/362 |
| 22:40 | Owner chose **Mega** for future cloud backups (after comparing with Google Drive); plan written to [docs/cloud-backup-plan.md](docs/cloud-backup-plan.md), not built. Also `docs/system-overview.md` (MeshCore + LXMF + federation big picture, guest → user) |
| 22:27 | Docs pass for federation: HANDOFF §15 + code map/settings/plan, user guide "Other RoboCores", spec §10/§20 status, README, CLAUDE.md. On-air relay and room tests left for 2026-12-10 |
| 22:23 | **Federation M4 deployed** (`51b36db`): federated rooms, `rset ROOM federate yes\|no`, proxy rooms `lobby@One`, forwarded join/leave/post/who/use, one ROOM_DELIVER per peer. Tests 354/354 |
| 22:15 | **Federation M2 + M3 deployed** (`fe2f2f2`, `325dbce`): roles follow people (last change wins), HEARD, relays to people near another bot (DM), notes back, `re` across |
| 22:07 | **Federation M1 on air** (`ba1eba7`, state v9, DBs backed up 22:05): One and Two peered, HELLO both ways, PING/PONG, "peer Two is UP". One's lxmf_bot had started without its DB during the migration and dropped Two's first hellos; restarted; it now retries the DB every minute |
| 22:00 | Owner: "LXMF it is. start building federation ... take good notes"; also a heartbeat, and plan for 3+ Pis. Build log started: [docs/federation-build.md](docs/federation-build.md) |
| 21:54 | **LXMF direct only** (`bf12297`, listener + robocore-lxmf restarted on both Pis): no propagation node for sends; a failed send parks; an announce from a parked person resumes them. Owner's federation rules written to spec §10.1 (`00661f7`). Tests 299/299. Not yet seen on air: a park and an announce-resume |
| 21:40 | **Long room posts split** (`338485e`, both listeners restarted): numbered posts of their own, up to `[room:*] max_parts` 4; one summary after the last. Tests 297/297. **Not tested on air yet** (owner-tests.md §2) |
| 21:33 | Owner tried `use lxtest` then `-` / `- - -` to stop: those were posted to the room (the stop is `use -`); user guide now says so. Long-relay test postponed by the owner (owner-tests.md §2, "to test later") |
| 21:30 | **Long relays split** (`e08198e`, both listeners restarted; One's restart also made `223f999` live): to MeshCore people, `[Ann] ... (i/n)` parts up to `[relay] max_parts` 4; to LXMF people whole; one receipt per split relay. Tests 295/295. **Not tested on air yet** |
| 21:19 | Owner tested on RoboCore-One: `last #test 5` from Sideband (one LXMF message, 1.2 s), Sideband → `@RadioManAlpha` reached the radio (0.6 s), MeshCore → `@RadioManAlpha_p` reached Sideband (1.4 s), room `lxtest` made over LXMF, joined over MeshCore, a MeshCore post reached Sideband (1.9 s). Playback reply wording for LXMF fixed after (`223f999`, live on One at its next restart) |
| 21:10 | **Delivery engine sends over LXMF** (`0fae03a`, state v8 on both Pis, DBs backed up first): `users.addr`, `engine.lxmf_step`, all commands but where/verify over LXMF, allow/perms for LXMF people, relay/room notes on radio-less Pis. Tests 290/290 |
| 21:00 | Owner enabled **RoboCore-Two's listener without a radio** (`15ee03d`: a missing radio is logged once, then hourly, instead of every 10 s). From Sideband: `rooms`, `queue`, `help` answered; `status` says the radio isn't connected. `check_setup.sh` on Two: only the radio missing |
| 20:55 | Owner tested from Sideband: RoboCore-One answered `help`, `status`, `ping`, `rooms` in ~1 s and `last #test 5` with "MeshCore only for now"; RoboCore-Two (no listener) answered "can't run commands right now" after the 20 s wait (owner saw it a little later) |
| 20:46 | **Commands over LXMF** deployed (state DB v7 `lxmf_queue` on both Pis; RoboCore-One's listener restarted once). Found on the way: SQLite refused `lxmf_bot`'s DB writes from Reticulum's threads, so no LXMF event had reached the log DB; now all DB work is in its main loop. Tests 264/264 (new `test_lxmf.py` 34; `test_playback` was flaky on a day boundary, fixed) |
| 20:33 | Owner installed `robocore-lxmf` on both Pis (`install_lxmf.sh`): enabled, running, sudo rule in. Replies now go **direct first** (before, they were left at the propagation node, where Sideband never collected them); the bot answers any sender (`[lxmf] ack`). RoboCore-One's direct reply to "testing..." delivered in 1 s; **owner confirmed it on the phone**; RoboCore-Two the same at 20:34. Installer re-run on both (logrotate): One 0 missing, Two only the radio + listener |
| 20:13–20:24 | Owner's Sideband messages **received direct** on both Pis; the bots' replies were left at the propagation node (one failed to reach it) and never showed up on the phone |
| 20:01 | **`lxmf_bot.py`** running on both Pis (by hand): receives LXMF, asks the propagation node every 5 min (path → link → request → complete in 3–5 s, 0 waiting), announces at start/+3/+6/+10 min then every 30 |
| 19:53 | RoboCore-Two's first announce: the one-time **proof-of-work stamp took 108 s** on all 4 cores (an earlier run that was stopped mid-stamp left its worker processes running at 100% CPU, which looked like a hang). Then its test was **delivered direct** to the owner's phone |
| 19:40 | **LXMF from the Pis** (`lxmf_send.py`): owner's propagation node and Sideband address put in `[lxmf]` on each Pi (not in git); each Pi got its own identity `secrets/lxmf_identity`. RoboCore-One's test **delivered direct** (2 hops); owner confirmed on the phone |
| 19:30 | **Off-Pi backups to RoboCore-Two** (owner's choice): RoboCore-One got a backup-only key; on Two it's `restrict,command="/usr/bin/rrsync -wo -no-del -no-overwrite ~/RoboCore-One-backups"`. Two's host key checked against the PC's record before trusting it. `copy_backups.sh` + cron 03:35 on One, prune to 60 at 03:50 on Two. Tested: all 4 backups copied, checksums identical; second run copies nothing; shell, read-back, delete, overwrite and writing outside the folder all refused |
| 19:26 | Owner ran the sudo steps on RoboCore-Two (sqlite3, `install_service.sh --no-start`, `install_rnsd.sh`). `check_setup.sh`: 3 missing, all radio-related (radio, bot service enabled/running) as the doc predicts; rnsd up with 10 interfaces and its own identity |
| 19:23 | **RoboCore-Two** set up by following docs/new-pi-setup.md (no radio yet): owner added the PC's key; clone + venv (meshcore 2.3.24, rns 1.6.2, lxmf 1.3.2, same as One), `db_init` (settings identical to One's except tag `R2` and the channel descriptions), backup cron + test backup ok, Reticulum config copied from One. Doc fixes found doing it: SSH key options for a password-only Imager setup, `dialout` already set by Imager, and `install_service.sh --no-start` for a Pi without a radio (else the bot restarts every 10 s). Owner's sudo steps pending |
| 19:04 | **New-Pi setup kept in the repo** (owner's request): `docs/new-pi-setup.md` (every step in order, what's per-bot, what's not copied), `check_setup.sh` (read-only check; RoboCore-One: 0 missing), `setup_radio.py`; `install_service.sh` now also installs the reboot rule and the persistent-journal override, `systemd/install_cron.sh` the nightly backup. Note: two bots on one mesh would both answer `!info` |
| 18:57 | Owner added the journald override: **journal persistent** (written to `/var/log/journal`, test entry seen). `/var/log/journal` alone hadn't been enough (Pi OS drop-in). Docs updated (CLAUDE.md access when the Pi is unreachable, backups, journal; HANDOFF §2/§10; user guide troubleshooting) |
| 18:48 | **Contact management** (`contacts.py`): keep `[contacts] free` (10) slots empty, drop blocked -> repeaters/strangers -> guests (oldest first), never owners/users/members/anyone with mail waiting/favourites/pins; re-add from the DB before the engine sends (relay to someone dropped works); newcomers added when full; `CONTACTS_FULL`/`CONTACT_DELETED` handled; owner `contacts [tidy|drop|add|keep]`. 41 cases (230/230 all suites). Radio reports **160** max, holds 1. Deployed |
| ~18:20–18:37 | **Pi offline** (not reachable by name or IP; RoboCore-Two next to it was fine). Owner power-cycled it; back 18:37, all services up, throttled=0x0. No cause visible: journal isn't persistent, listener log quiet since 15:20. Not related to the backup cron (runs 03:30 only) |
| 18:01 | **Nightly backups**: user crontab on the Pi, `30 3 * * *` `backup_db.py --keep 30 >> logs/backup.log` (tagged `# robocore-backup`). Ran the exact cron line under a bare `env -i` /bin/sh: both DBs backed up, integrity ok, listener untouched. Off-Pi copy still to do |
| ~15:55 | Test suites moved into the repo (`tests/`, `run_tests.py`): 188/188 on the PC and on the Pi from its checkout (real logs untouched). `docs/owner-tests.md`: the owner's on-air checklist (exact sends + expected replies) |
| ~15:45 | User guide §5 (new): channels vs rooms vs relayed messages (table), what "parked" means, coming back after being away case by case (channels: nothing resent, use last/days; relays: arrive in order, 7 days; rooms: arrive in order, 15 days, leave/mute differ; command replies dropped after 15 min), order on return, which to use. Later sections renumbered 6-10 |
| ~15:35 | Next-steps plan written into HANDOFF §8 (tracks: A on-air proof, B non-Reticulum dev, C Reticulum phases 3-6 after the owner's Reticulum work on other boxes, D owner decisions) |
| ~15:30 | `relay, re, receipts` added to `[bot] user_commands` (owner's request); seed and docs updated |
| 15:18 | **DM relay** (`relay.py`): `@name text` -> `[Alice] text` through the engine (DB, ACKed, parked while away, sent when heard, survives restarts), `re`, `receipts on/off`, away note once an hour + delivered-after-held note. 27 cases incl. restart. `[relay] per_hour` 20 -> 100 (owner: "set pretty high"; 0 = no limit). Away-note limit moved from memory to the DB at the owner's request. Deployed. No Reticulum yet |
| ~15:20 | Room commands `post, rooms, who, use, mute` added to `[bot] user_commands` (owner's request). User guide: new §5 Rooms (what a room is vs a channel, member walkthrough, owner walkthrough incl. kick/ban, limits, settings), §3 Step 6; later sections renumbered 6-8. HANDOFF §11: how rooms are built |
| 15:08 | **Rooms** (`rooms.py`, state v6): `>room` posts fanned out per member through the engine, places moved on ACK, held for parked people, catch-up on rejoin, author summary when someone's held, `use`, `mute`, room playback, password/invite/read-only/reader, kick, room bans, close/reopen. 49 cases pass. `[room:*] ttl_days` 7 -> 15 (owner's request). **`backup_db.py`** added (owner's request); backups taken before and after the v6 migration. Deployed; room commands owner-only for now |
| ~14:58 | `join`, `leave`, `verify` added to `[bot] user_commands` on the Pi at the owner's request; seed and docs updated |
| 14:54 | **Channel membership** (`members.py`): `join #ch [pw]`, `leave`, `verify` (code DM'd, posted as `!verify 1234` in the channel), owner `members`, `member add/del`, `chanpw` (salted PBKDF2, 5 tries/hour), `ban NAME #ch\|all [7d] [why]`, `unban`, `bans`; bans refuse join and playback. The old radio `join/leave` became `addchan/delchan` (owner `join #new` still adds). Passwords masked before logging. 38 cases pass; deployed. Not yet in `user_commands` |
| ~14:50 | Profile commands added to `[bot] user_commands` on the Pi at the owner's request; seed default and docs updated |
| 14:47 | **Profile commands** (`profiles.py`): `me`, `fields`, `set`, `clear`, `vis`, `share`, `whois`, `forget me [yes]`; owner `user NAME`, `setinfo NAME F V\|-`. `help` now adds usage hints for the commands each person has. 27 cases pass; deployed. Owner-only until added to `user_commands` |
| ~14:45 | `last`, `days`, `stop` added to `[bot] user_commands` on the Pi at the owner's request (everyone allowed can use playback; private channels still members-only, 4/hour); seed default and docs updated |
| 14:41 | **Playback on air**: `last #test 5` from RadioManAlpha → `#test: last 3 of 3, oldest first, 2 msgs ~6s`, then the 3 lines in one 150-byte DM, then `end of #test (3)`; ACKed 654/939/557 ms. The owner's app shows the packed lines as three lines (the long one wraps), so packing stays |
| 14:38 | **Playback + late times** (state v5): `last #ch [N\|all]`, `days #ch D [all]`, `stop` (`playback.py`), lines `12/9 2:25p Name: text` packed into ≤150-byte DMs, private channels for owners/members only, 4/hour for others, via the engine at low priority. Late messages (queued >5 min before first send) go out with their queue time as the timestamp — the owner confirmed the app shows the packet time (Parking test 1 showed 2:25, test 2 2:28) — and a `12/9 2:25p ` prefix. 30 fake-radio cases pass; owner-only until added to `user_commands` |
| 14:28 | **Parking tested on air.** RadioManAlpha switched off; two test DMs queued from the Pi: test 1 sent 14:25:05, resent 32 s, path reset + flood 63 s, noack + parked 95 s, test 2 never sent (held). Back on, DM `queue` 14:28:17 → resumed: reply `Waiting: RadioManAlpha 2` (flood, path relearned), then test 1 and test 2 in order, each ACKed ~0.6 s. Note: a resumed message shows `1 send(s)` in `show_queue --done` because parking resets the attempt counter (the log has every attempt) |
| 14:20 | **Index audit at scale**: synthetic DB with 1M events, 100k deliveries, 2k users; every runtime and viewer query timed with `EXPLAIN QUERY PLAN`. Found: case-insensitive channel lookups couldn't use the (case-sensitive) channel index (rare channel 420 ms → 0.2 ms after log v2); `pubkey LIKE 'prefix%'` can't use an index (now a range); `show_history -p` used `LIKE '%x%'` (now prefix first, 466 ms → 0.3 ms); the engine's tick query walked all users (now starts from queued deliveries, ~1 ms); two foreign keys without indexes. State v4 + log v2 migrations. Rules written down in HANDOFF §9 |
| 14:11 | **Round-robin delivery engine** live (`delivery.py`, state DB v3): every DM queued, one in flight per person, round-robin with priority, same retry ladder kept in the DB (survives restarts), parking after noack until heard again, stale replies dropped, expiry; owner `queue`/`unpark`, `show_queue.py`. 17 fake-radio cases pass; first on-air report through the queue ACKed in 2.0 s |
| ~14:05 | Documentation pass: [HANDOFF.md](HANDOFF.md) (one-page state for a new session), README rewritten, CLAUDE.md/AGENTS.md updated, user guide §4 **Permissions** with examples and a "safe to hand out" table, Geeks capacity note (no member limit: a private channel is a shared key). `set_config.py` added so settings change without SQL; fixed: tools now honour `ROBOCORE_DATA`, and `deny` no longer logs removing a list that didn't exist |
| 13:56 | Roles: `allow`/`deny`/`block`/`perms`/`users`. Owner = allowed_senders; users get `[bot] user_commands` or their own list (`[user:<key>] commands`); guests `info, help`; blocked ignored. Fixed: people who DM'd were stored as `user`, now `guest`. Fake-radio tested (22 cases), deployed; `public_commands` set to `info, help` on the Pi |
| 13:51 | Private channel **Geeks** created (`add_channel.py create`, slot 2; secret + QR in `secrets/`, never shown); description "Conversations for geeks", `logged = yes` set explicitly. [docs/user-guide.md](docs/user-guide.md) written: adding Geeks to the app, sharing private channels, a new person from scratch |
| 13:49 | `describe #test …` tested on air ✅ |
| 13:47 | `describe #name <text>` (owner only) sets a channel description over the mesh; `-` clears; changes logged with the old value. Fake-radio tested, deployed |
| 13:45 | Viewers so the owner needn't use SQL: `show_config.py`, `show_history.py`, `watch_channel.py` (read-only; tested on the Pi). History is ordered by time, since the imported rows got later ids than the first new ones |
| 13:34 | `info` / `info #name` (by DM, open to anyone with a 30 s cooldown) and `!info` / `!help` in channels (answered on the channel, 5 min cooldown) deployed; on air 13:39–13:40 ✅: `info` and `info #test` answered and ACKed (0.7 s), `!info` in #test answered on the channel 3 s later |
| 13:30 | `import_msglog.py --write`: 141 old TSV lines imported (0 unreadable); re-run imports nothing |
| ~13:35 | State DB schema v2 on the Pi (live, no restart): `bans` table and an optional channel join password. Bans and membership only govern what the bot does (playback, relays); reading a channel on air is decided by its key alone |

## One-time setup that was done (in case it ever has to be redone)

On this Windows PC:

1. `winget install --id GitHub.cli`, then `gh auth login` as KenSamson.
2. `gh repo create KenSamson/RoboCore --private --source . --push`, later
   `gh repo edit … --visibility public`.
3. `ssh-keygen -t ed25519` (no passphrase), public key pasted into the Pi's
   `~/.ssh/authorized_keys`.

On the Pi — steps run by hand in the Connect shell because they need the
sudo password:

1. `sudo systemctl enable --now ssh`
2. Reboot permission for the `reboot` command:
   `echo 'radiomanalpha ALL=(root) NOPASSWD: /usr/sbin/reboot' | sudo tee /etc/sudoers.d/robocore-reboot`
   (+ `chmod 440`, `visudo -cf` check)
3. `sudo bash ~/RoboCore/systemd/install_service.sh` (service, its sudo rule,
   cron entry removed)
4. `sudo install -m 644 ~/RoboCore/logrotate/robocore /etc/logrotate.d/robocore`
   (the installer now does this too)

Done by Claude over SSH (no sudo): clone + venv + `pip install meshcore`,
radio location, radio clock, telemetry permissions (`grant_telemetry.py`),
pulling code and restarting the service.

In the MeshCore app on RadioManAlpha: location sharing in adverts, and
telemetry/location permission for the RoboCore-One contact.

## What's in the repo

| File | Purpose |
|---|---|
| `listener.py` | The long-running service: answers commands, periodic adverts/reports, reboot notice, radio clock, logging |
| `radio_info.py` | One-shot: print radio settings, battery, contacts (stop the listener first) |
| `setup_radio.py` | Show/set radio name, position, LoRa settings, TX power (stop the listener first) |
| `check_setup.sh` | Read-only check that a Pi is set up like RoboCore-One |
| `docs/new-pi-setup.md` | Step-by-step setup of another Pi |
| `sync_radio_time.py` | One-shot: wait for NTP, set radio clock (stop the listener first). Its `wait_for_ntp`/`ntp_synced` are reused by the listener |
| `systemd/robocore-listener.service` | systemd unit: runs the listener as `radiomanalpha`, `Restart=always`, `RestartSec=10`, logs appended to `logs/listener.log` |
| `systemd/install_service.sh` | `sudo` installer (safe to re-run): removes cron entry, stops a non-systemd listener, installs unit + sudo rule + logrotate config, enables and starts |
| `logrotate/robocore` | logrotate rules: `listener.log` weekly ×8, `messages.log` monthly ×24, both early at 5 MB; `copytruncate`, gzip, dated names |
| `.gitattributes` | Forces LF line endings for `.sh`, `.service`, `.py` (repo is edited on Windows) |
| `grant_telemetry.py` | `NAME [--revoke]`: set radio telemetry modes to per-contact and grant/revoke a contact's base/location/environment flags (stop the listener first) |
| `requirements.txt` | `meshcore` (2.3.24), `qrcode[png]` (8.2 + pypng), `lxmf` (1.3.2, pulls `rns` 1.6.2) |
| `add_channel.py` | `list` / `create NAME` / `add NAME` / `remove NAME`: radio channels, mainly private ones; hidden secret prompt, QR code, saves `secrets/NAME.txt/.png`; stops/starts the listener itself |
| `systemd/rnsd.service`, `systemd/install_rnsd.sh` | Reticulum shared instance as a boot service + its passwordless start/stop/restart rule |
| `docs/reticulum-relay.md` | Research and proposed design for the MeshCore⇄LXMF relay (not built) |
| `db_init.py` | Create/upgrade the state and log databases in `data/` (schema files in `db/`), seed config; `--check` reports versions, tables, rows, integrity. Safe to re-run; doesn't touch the radio |
| `robodb.py` | Database access for the listener: settings (`get`, channel lookups with `channel:*` fallback), log events, radios/channels/users/contacts, RAM ring for unlogged channels. Never lets a DB problem stop the listener |
| `show_config.py`, `show_history.py`, `watch_channel.py`, `dbview.py` | Read-only viewers: settings + channel table; history with filters and search; live channel watch (every 10 s). `dbview.py` holds the shared formatting |
| `set_config.py` | Change one setting without SQL (`TOPIC FIELD VALUE`, `--unset`, `--new` for new per-channel/user settings); logged |
| `HANDOFF.md` | One-page current state for starting a new session |
| `import_msglog.py` | One-time import of `logs/messages.log*` into the log DB (dry run without `--write`; never doubles rows) |
| `db/state_schema.sql`, `db/log_schema.sql`, `db/seed_config.sql` | Schema v1 of both databases and the default settings |
| `docs/user-guide.md` | For people: adding a private channel (Geeks) to the app, sharing it, a new user from scratch, commands, what's logged, troubleshooting |
| `docs/room-server-research.md` | How MeshCore's room server firmware works (login, posts, ACKed per-member push, limits) and options for RoboCore |
| `docs/robocore-spec.md` | Draft spec: databases, delivery engine, rooms, DM relay, federation, channel links, second radio, phases, open questions |
| `CLAUDE.md`, `AGENTS.md` | Handoff for AI assistants: Pi access, workflow, what needs the owner, rules |
| `README.md` | Setup, commands, service, sudo rules, log rotation, message log format |
| `SESSION_NOTES.md` | This file |
| `pi.txt` | Original notes (`vcgencmd` commands) |

## What the listener does

1. **At start:** waits for the Pi's clock to be NTP-synced (≈40 s after boot),
   connects to the radio, sets the radio's clock from the Pi.
2. **Reboot notice:** if this is a new boot (boot ID differs from
   `logs/last_boot_id`), DMs RadioManAlpha
   `RoboCore-One rebooted: up since <time>, CPU <temp>`. Restarting only the
   listener does *not* send one.
3. **Flood advert + report:** sends a flood advert at start and every 12 h
   (`ADVERT_EVERY_S`), each followed by a DM to RadioManAlpha:
   `Report: <status line>`. The "new" message counter resets after each report.
4. **Commands** (DMs from `ALLOWED_SENDERS` only — currently RadioManAlpha,
   key prefix `0ef56ae89e98`; others are logged and ignored):

   | Send | Reply |
   |---|---|
   | `ping` | `pong` (+ SNR / hops when the radio reports them) |
   | `temp` | `CPU 38.1C` |
   | `status` | `up 0h1m \| load 0.91 \| mem 232M \| disk 4% \| CPU 39.2C \| thr 0x0 \| radio 4.34V \| msgs 4 new/4 boot` |
   | `where` | At once: `You (advert 12-09 00:07): 38.7xxxx,-94.5xxxx, 0.49km from me \| asking telemetry...`; ~3 s later: `Telemetry: 38.7xxxx,-94.5xxxx alt 258m, 0.50km from me \| batt 4.13V \| temp 26.2C` (or `no reply` after ~15 s without permission) |
   | `advert` | `Flood advert sent` (restarts the 12-hour timer), or `Advert skipped: last one 44s ago. Try again in 4m15s` within 5 min of any advert |
   | `reboot` | `Rebooting in 10s`, then reboots the Pi |
   | `channels` | channel slots and names on the radio |
   | `join #name` / `leave #name` | add / remove a hashtag channel (its messages get logged) |
   | `help` | `Commands: ping, temp, status, where, advert, reboot, channels, join, leave, help (join/leave #name)` |
   | anything else | `Unknown '<word>'. Try: help` |

   Commands are case-insensitive (`Ping` works). `msgs N new/M boot` = messages handled since the last 12-hour report /
   since the listener started.
   A resent copy of a command (same sender, `sender_timestamp` and text,
   within 15 min) is logged as `IN dup` and not run again. A commanded
   advert waits 3 s so the ACK for the command gets out first.
5. **Delivery tracking:** every DM it sends (reply, report, reboot notice,
   `where` follow-up) is followed in `messages.log` by `IN ack` (with
   round-trip time). Without an ACK: resent at 30 s on the same route, at
   60 s the contact's path is reset and it is resent flood-routed, and at
   90 s `OUT noack`. Retries reuse the timestamp with attempt 1 / 2.
6. **Channels:** messages on the radio's channels (now `Public`, `#test`)
   are logged as `IN chan`; channel names (never secrets) are logged at each
   start. Channel messages never run commands and are never acknowledged.
7. **Adverts heard** from other nodes are logged (`advert heard from X loc=…`
   and an `IN advert` line in `messages.log`).
8. **Reconnects** every 10 s if the radio disconnects; if the process itself
   dies, systemd restarts it after 10 s.

## What's set up on the Pi

| Item | Where / what |
|---|---|
| Project checkout | `~/RoboCore` (git clone of the GitHub repo), venv in `~/RoboCore/.venv` |
| Service | `/etc/systemd/system/robocore-listener.service`, enabled (`multi-user.target`). The old cron `@reboot` entry was removed; crontab has only the nightly backup (`# robocore-backup`, 03:30) |
| Reboot permission | `/etc/sudoers.d/robocore-reboot`: `radiomanalpha ALL=(root) NOPASSWD: /usr/sbin/reboot` (only reboot, nothing else) |
| Service permission | `/etc/sudoers.d/robocore-listener`: passwordless `systemctl start/stop/restart robocore-listener` only |
| SSH | Enabled at boot; this Windows PC's ed25519 key is in `~/.ssh/authorized_keys` (passwordless from the PC) |
| Logs | `~/RoboCore/logs/listener.log` (everything), `~/RoboCore/logs/messages.log` (messages only, TSV), `~/RoboCore/logs/last_boot_id`; rotated copies alongside as `*.log-YYYYMMDD[.gz]` |
| Log rotation | `/etc/logrotate.d/robocore`, run daily by Debian's `logrotate.timer` |
| Backups | user crontab `30 3 * * * ... backup_db.py --keep 30 >> logs/backup.log 2>&1  # robocore-backup`; folders in `~/RoboCore/backups/`; `35 3 * * * ... copy_backups.sh RoboCore-Two.local  # robocore-backup-copy` with `~/.ssh/robocore_backup` (made 2026-12-09, write-only on Two) |
| System journal | persistent since 18:57 on 2026-12-09: `/etc/systemd/journald.conf.d/50-robocore-persistent.conf` (`Storage=persistent`, `SystemMaxUse=200M`) overrides Pi OS's `40-rpi-volatile-storage.conf`; files in `/var/log/journal/` |
| User groups | `radiomanalpha` already in `dialout` (serial access) |
| Reticulum | `~/.reticulum/config` (edited copy of the PC's; original kept as `config.from-pc-2026-12-09`), own identity in `~/.reticulum/storage`, log `~/.reticulum/logfile` |
| rnsd service | `/etc/systemd/system/rnsd.service`, enabled; `/etc/sudoers.d/robocore-rnsd`: passwordless `systemctl start/stop/restart rnsd` |
| Databases | `~/RoboCore/data/` (mode 700): `robocore.db`, `robocore-log.db` (600, WAL, gitignored). No `sqlite3` CLI installed yet — `sudo apt install sqlite3` for hand queries, or use Python |
| Secrets | `~/RoboCore/secrets/` (mode 700, files 600, gitignored) for private channel secrets + QR codes: `Geeks.txt`, `Geeks.png` |

Pi health at last check: never throttled (`0x0`), ~35–37 °C, ~210 MB RAM
available of 415 MB (rnsd ≈ 43 MB, listener ≈ 27 MB), 4% of 117 GB SD used.

## Learnings / gotchas

- **A second process can open the DB mid-migration.** robocore-lxmf
  restarted while the listener (or itself) migrated to v9 and ran without
  a DB, silently dropping messages it had already acked on the LXMF level.
  Restart the listener first after a schema change; lxmf_bot now retries
  the DB every minute and logs it.
- **`sudo -n systemctl restart a b`** needs a password: the sudo rules
  allow one unit per command.
- **Ordering by a 1-second timestamp** isn't ordering: rows made in the
  same second come back in any order (a test picked the wrong `fed_out`
  row). Select by content, or keep a sequence when order matters.

- **Raspberry Pi OS keeps the system journal in RAM** (`Storage=volatile`
  in a `/usr/lib` drop-in), so after a hang or power cut there's no record
  of why. `mkdir /var/log/journal` alone doesn't change that; an `/etc`
  drop-in with `Storage=persistent` does. Found after the 18:20 outage.
- **The radio reports its own contact limit** (device query
  `max_contacts`): RoboCore-One is 160, not the 100 in the spec.
- **Python was already there.** Raspberry Pi OS ships Python 3.13; packages must
  go in a venv (system pip is "externally managed").
- **The radio forgets its clock** (companion firmware has no RTC). It showed
  2026-02-28 before we set it. The listener now sets it at every start, but
  only after the Pi is NTP-synced (the Pi Zero has no RTC either, so its time
  is wrong for ~40 s after boot).
- **Trust the Pi's clock, not the PC's.** The Pi syncs via NTP; Windows
  reported its clock as "Free-running System Clock".
- **Only one program can own `/dev/ttyACM0`.** Stop the listener before
  running `radio_info.py` or `sync_radio_time.py`, or close the phone app if it
  is connected by Bluetooth.
- **The radio's name is `RoboCore-One`**, not `RoboCore-1`.
- **`path_len = 255`** on a received DM means direct / no flood path.
- **Restarting the listener** resets the message counters and sends an
  extra advert + report (the 12-hour timer restarts).
- **`pkill -f listener.py` inside an SSH command kills the SSH command
  itself** (its own command line matches). This caused two short outages
  before we moved to systemd. Now: `sudo systemctl restart robocore-listener`.
- **Background processes started over SSH** need `setsid … < /dev/null &`
  inside `( … )` or SSH hangs / the process dies with the session — another
  reason to let systemd own the process.
- **cron `@reboot` only starts once**; a crash would leave the listener down
  until the next boot. systemd `Restart=always` fixes that.
- **Rebooting needs sudo** (password) unless a sudoers rule allows it — hence
  the narrow `robocore-reboot` rule.
- **After a reboot, SSH/mDNS takes 1–2 min** before `RoboCore-One.local`
  resolves and port 22 answers.
- **Raspberry Pi Connect's shell** is browser-based; for Claude to work on the
  Pi we use SSH with a key from this PC instead.
- **`gh` (GitHub CLI)** was installed during the session; it is on the
  PowerShell PATH but not Git Bash's.
- **Telemetry ≠ location in the contact.** A contact's stored location only
  changes when an *advert with location* is heard. Telemetry is a separate
  request/response, and the other node must grant telemetry/location
  permission to the requester in its contact settings.
- **Slow replies invite repeats.** `where` first waited ~15 s for telemetry,
  so commands got re-sent and three flood adverts went out within 12 s.
  Fixed: `where` answers at once and follows up; `advert` is limited to one
  per 5 minutes.
- **The sender's app resends a DM when it misses the ACK**, and the copy
  arrives as a normal new message with the *same* `sender_timestamp` and text.
  It happened on every `advert` command, probably because the flood advert
  took the air right as the ACK was due, so the resend got "Advert skipped:
  last one 5s ago". Fixed (2026-12-09): the listener ignores a repeat of
  (sender, sender_timestamp, text) seen in the last 15 min (logged as
  `IN dup`), and waits 3 s before sending a commanded advert. Two messages
  with *different* `sent_at` really were sent twice.
- **Channel messages were silently dropped** until 2026-12-09: auto-fetch
  pulls them off the radio, but the listener had no `CHANNEL_MSG_RECV`
  handler. Now logged as `IN chan`. The radio only hears channels it has the
  name + secret for; RoboCore-One has just `0=Public` (listed in
  `listener.log` at each start).
- **Channels can't be discovered from the air:** a channel packet carries
  only a 1-byte channel hash plus ciphertext, no name. Hashtag channels'
  keys are `sha256("#name")[:16]`, so they can be added by name alone:
  mesh commands `join #name` / `leave #name` / `channels` (the listener does
  it without a restart). Private channels need the 16-byte secret:
  `add_channel.py add NAME` on the Pi (hidden prompt; restarts the
  listener). Removing a channel = setting the slot to an empty name and
  zero secret.
- **Channel QR / share link** (docs.meshcore.io/qr_codes):
  `meshcore://channel/add?name=<url-encoded>&secret=<32 hex>`.
  `add_channel.py create NAME` makes a random secret, shows the QR in the
  terminal and saves `secrets/NAME.txt` + `.png` (dir 700, files 600,
  gitignored). qrcode 8 defaults to Pillow for PNG; the script uses
  `PyPNGImage` (pypng) instead, so no Pillow install is needed.
- **Telemetry permissions (MeshCore firmware, `examples/companion_radio/MyMesh.cpp`):**
  the node has three modes — base (battery), location, environment — each
  0 = deny (default), 1 = per-contact flags, 2 = allow everyone. Contact flag
  bits: `0x01` favourite, `0x02` base, `0x04` location, `0x08` environment,
  `0x10` remote CLI. No reply at all unless base is granted. Set with
  `set_telemetry_mode_*` and `change_contact_flags` in meshcore_py.
- **With permission granted, telemetry answers in ~3 s** over a direct
  (zero-hop) path.
- **Telemetry location needs a GPS chip.** RoboCore-One answers telemetry with
  battery and temperature only; the firmware doesn't substitute the advert
  position. Its position is still visible to others through its adverts.
- **DM ACKs:** `send_msg` returns `MSG_SENT` with `expected_ack` (4 bytes)
  and `suggested_timeout` (ms); the `ACK` event carries the same code (hex)
  and `trip_time` (ms). The ACK can be dispatched before the code is
  registered, so early ACKs are kept for 60 s. Channel messages and adverts
  are never acknowledged. A retry is `send_msg(..., timestamp=<same>,
  attempt=1)`: new ACK code, and the receiver can tell it's a resend; an ACK
  to any code means delivered. Flood: `reset_path(contact)` (needs the full
  32-byte key, i.e. a contact dict, not a 6-byte prefix) and the next
  `send_msg` goes out flood (`MSG_SENT type == 1`).
- **Only DMs are acknowledged in MeshCore.** Channel messages (Public,
  hashtag or private) are broadcast and never ACKed; a room server gets
  ACKs by pushing each post to each member as a DM.
- **Companion firmware limits** (default build, `companion_radio/MyMesh.h`):
  `MAX_CONTACTS 100`, `OFFLINE_QUEUE_SIZE 16` (messages the radio holds
  until the Pi fetches them). A bot can only DM people it has as contacts.
- **Room server limits** (`simple_room_server`): 32 clients, last 32 posts
  in RAM (lost on power cycle), only admins saved to flash, post ≤ 151
  chars, push every 1.2 s, ACK timeout direct 4 s + 2 s/hop, flood 12 s,
  3 failures → member paused until active. RoboCore-One can log in to a
  room (`send_login`; posts arrive with `txt_type` 2 + `signature`) but
  can't be one (different firmware).
- **The radio answers telemetry by itself**, without involving the Pi, so
  requests *to* RoboCore-One never appear in the Pi's logs.
- **meshcore_py runs async event handlers as separate tasks**, so a command
  handler can wait for another event (e.g. a telemetry reply) without
  blocking the listener.
- **Each listener restart costs a flood advert**, so batch code changes
  before restarting rather than restarting for every small change.
- **logrotate lives in `/usr/sbin`**, which isn't on the normal user's PATH
  (`logrotate: command not found` doesn't mean it's missing).
- **Rotate with `copytruncate`** because systemd holds `listener.log` open in
  append mode; a rename-style rotation would keep writing to the old file.
- **The repo is public** — don't commit secrets, Wi-Fi details, or exact
  home coordinates.

## Reticulum (2026-12-09)

- `rns` 1.6.2 + `lxmf` 1.3.2 in the venv. `rnsd -s` is the shared instance,
  run by the `rnsd` systemd service; log `~/.reticulum/logfile`; check with
  `~/RoboCore/.venv/bin/rnstatus`.
- Config started as an exact copy of the PC's `~/.reticulum/config` (not in
  git; backup on the Pi as `config.from-pc-2026-12-09`). Changed on the Pi
  only (the PC's file is untouched):
  - `enable_transport = false`: RoboCore-One is a plain client and doesn't
    route or relay traffic for other nodes. (`rnstatus` no longer shows a
    "Transport Instance" line.)
  - Amsterdam and BetweenTheBorders testnet hosts disabled (dead from the PC
    too: timeout / connection refused).
  - 8 public nodes added from directory.rns.recipes, chosen by TCP test from
    the Pi (connect time):

    | Interface | Host:port | Connect |
    |---|---|---|
    | (from PC config) TCP Client Interface | pi.kcmo.net:31313 | — |
    | US wisco.network | rns.wisco.network:4242 | 45 ms |
    | US g00n.cloud Dallas | dfw.us.g00n.cloud:6969 | 53 ms |
    | US Simply Equipped | rns.simplyequipped.com:4242 | 57 ms |
    | US East | 45.77.109.86:4965 | 68 ms |
    | UK h.acked.co.uk | 188.166.83.139:4242 | 136 ms |
    | SE Gothenburg bnZ | 91.207.113.250:4242 | 148 ms |
    | DE RNS Node Germany 001 | 202.61.243.41:4965 | 160 ms |
    | AU SKSLAN | solarpunk.au:4242 | 269 ms |

    All 9 came up after the restart at 10:59. Also reachable but not added:
    MichMesh rns.michmesh.net:7822, NEPAMesh reticulum.nepamesh.com:4242,
    Washmesh reticulum.washmesh.net:7242, walla.world us1.rns.walla.world:4242,
    AT-Vienna rns.radical.computer:4242, SWISS swiss-rns.cl0ud.ch:4242,
    Brazil rns.birdsnet.com.br:4242, Bangkok reticulum.ghostrack.io:1381,
    rmap.world:4242. Triplebit Minneapolis 23.188.56.190:9050 timed out.
- Node lists: https://directory.rns.recipes (needs JavaScript; gives hosts,
  no locations; places above come from node names) and https://rmap.world.
  reticulum.network/connect.html no longer lists nodes itself.
- Many directory nodes are `BackboneInterface` servers; a
  `TCPClientInterface` connects to them fine (same framing), which keeps the
  config the same style as the PC's.
- The MeshCore⇄LXMF relay is designed, not built: [docs/reticulum-relay.md](docs/reticulum-relay.md).
- **LXMF bot (evening):** RoboCore-Two runs rnsd with the same config
  (own identity). Each Pi has an LXMF identity in `secrets/lxmf_identity`
  and runs `lxmf_bot.py` as `robocore-lxmf` (after rnsd). Settings in
  `[lxmf]` on each Pi: `owner_address`, `propagation_node`, `display_name`,
  `ack`, `sync_min`, `announce_min`. Learnings:
  - RNS 1.6 stamps every announce with proof-of-work, made once per
    destination and saved. On a Pi Zero 2 W: ~108 s on 4 cores. It runs
    in worker processes; kill the script mid-stamp and the workers keep
    going (kill them by PID, they are orphans of the old script).
  - Reticulum threads keep Python alive after main() returns: scripts
    end with `os._exit`.
  - Only one LXMRouter per identity at a time: stop `robocore-lxmf`
    before `lxmf_send.py`.
  - A reply left at the propagation node only reaches the phone if
    Sideband syncs from that node; reply direct first.
  - `sudo -n systemctl restart a b` (two units) needs a password: the
    sudo rules allow one unit per command. Restart them one at a time.
  - `deliveries.route` has a CHECK (direct/flood): LXMF deliveries leave it
    NULL. A CHECK can't be changed with ALTER; a computed column can be
    added (`users.addr`, VIRTUAL, indexed), which saved touching every
    query that wants "where to send".
  - SQLite connections belong to the thread that opened them: Reticulum
    calls back on its own threads, so `lxmf_bot` queues work for its main
    loop. The error was swallowed by robodb (logged to stdout = /dev/null).
  - The phone's messages came in direct (a link), even though
    `Transport.has_path` to the phone was false at that moment; LXMF finds
    the path itself when sending DIRECT.

## Open items / ideas

- **Power-loss test of the radio clock:** the reboots kept the radio powered,
  so we haven't seen the listener fix a fully reset radio clock.
- **No SNR on incoming DMs:** the radio reports `snr=None` for direct
  messages, so `ping` only says `pong`. Signal info would need another source
  (e.g. the radio's RX log / stats).
- **Flood retry resets the stored path** to that contact, so DMs flood
  until the ACK of the flood brings back a fresh path. Watch `messages.log`
  for `sent flood` lines that keep happening after a recovery.
- **Counters across restarts:** could persist the counters to disk.
- **No extra advert on a plain restart:** remember the last advert time on
  disk so restarting the service for a code update doesn't flood the mesh.
- **GPS for RoboCore-One** (hardware) if its telemetry should include location.
- **Other contacts:** only RadioManAlpha has telemetry permission
  (`grant_telemetry.py`); command access for others is now `allow`/`perms`.
- **This PC's clock** isn't syncing (Windows Time "free-running").
- **Reticulum after a reboot:** `rnsd` is enabled but hasn't been through a
  real reboot yet (owner chose not to reboot on 12-09).
- **Relay questions for the owner** (end of docs/reticulum-relay.md): first
  address-book entries, propagation node, the bot's LXMF name, whether
  unknown Reticulum senders reach RadioManAlpha.
- **Untested:** the flood-routed retry and `noack` on air (e.g. with
  RadioManAlpha switched off); `leave #name` over the mesh; `add_channel.py add/create` with
  a real private channel; scanning the generated QR in the MeshCore app.
- **Group messaging with ACKs:** room server researched in
  [docs/room-server-research.md](docs/room-server-research.md); choose a real
  room server (2nd radio), the same features in the Pi bot, or both.
- **Spec:** [docs/robocore-spec.md](docs/robocore-spec.md); 9 open
  questions at the end (sign-up policy, receipts, TTL, default `logged`
  for unlogged channels, `forget me` vs the log, bot tag, syntax, long
  Reticulum messages, keep the TSV?). Next build step: the round-robin
  delivery engine with queue state in `deliveries`.
- **Changing a setting** takes effect within a minute, no restart
  (except `[radio] port/baud`, used at the next reconnect). Untested on
  air: an unlogged channel (set `[channel:#test] logged = no` to try).
- **Roles on air:** `allow`/`perms` untested with a real second person.
- **Channel descriptions:** only `Public` and `#test` are seeded; set
  real ones with `describe #name <text>` over the mesh.
- **PC Reticulum config** still lists the two dead testnet hosts and none of
  the new nodes; copy changes back if wanted.

## Quick reference

From this PC (PowerShell):

```powershell
ssh radiomanalpha@RoboCore-One.local
```

On the Pi:

```bash
tail -f ~/RoboCore/logs/listener.log                                # live log
column -t -s $'\t' ~/RoboCore/logs/messages.log | less -S           # message log
systemctl status robocore-listener                                  # is it running?
sudo systemctl stop robocore-listener                               # stop it (no password)
sudo systemctl start robocore-listener                              # start it
cd ~/RoboCore && git pull && sudo systemctl restart robocore-listener   # update code
sudo systemctl stop robocore-listener && cd ~/RoboCore && .venv/bin/python radio_info.py; sudo systemctl start robocore-listener   # radio info
vcgencmd get_throttled; vcgencmd measure_temp                       # health
~/RoboCore/.venv/bin/rnstatus                                       # Reticulum interfaces
sudo systemctl restart rnsd                                          # after editing ~/.reticulum/config
cd ~/RoboCore && .venv/bin/python add_channel.py list               # radio channels
cd ~/RoboCore && .venv/bin/python db_init.py --check                # databases
cd ~/RoboCore && ./show_config.py                                   # all settings + channels
cd ~/RoboCore && ./show_history.py 100 -m                           # last 100 messages
cd ~/RoboCore && ./watch_channel.py test                            # watch #test live
cd ~/RoboCore && .venv/bin/python -c 'import sqlite3;[print(r[0]) for r in sqlite3.connect("data/robocore.db").execute("select line from v_config_ini")]'   # all settings
```

## Commit history

| Commit | Change |
|---|---|
| `c7660a1` | Initial commit (README, pi.txt) |
| `0f92b12` | `radio_info.py`, requirements, .gitignore |
| `5ac6d64` | `sync_radio_time.py`, boot-time clock sync |
| `4dcceb0` | `listener.py`: ping / temp / status / help |
| `d7fa405` | Flood advert at start + every 12 h |
| `a6004b0` | Status report DM with each advert |
| `49e9807` | Reboot notice DM |
| `905f84c` | `reboot` command; message counters in `status` |
| `3ae2d0e` | `logs/messages.log` for every message in/out |
| `205cddc` | This file |
| `b9b59d7` | systemd service + installer (replaces cron) |
| `f3b1d28` | logrotate config |
| `fbf99c5` | Installer leaves a running service alone; README log rotation |
| `8af4cbc` | `where` and `advert` commands; log adverts heard |
| `beaa7c8` | `advert` rate limit (5 min); `where` answers at once, telemetry follows |
| `ec5322a` | `where` shows all telemetry readings; `grant_telemetry.py` |
| `c97c5cd`, `45fd6ce` | Notes: telemetry permissions and app test |
| `f81cf47` | Notes: timeline, setup steps, final status |
| `874427b` | `CLAUDE.md` / `AGENTS.md` handoff for AI assistants |
| `29ecfa0` | Ignore resent duplicate DMs; 3 s pause before a commanded advert |
| `3784144` | Log channel messages; list the radio's channels at startup |
| `2557b59` | Notes: channels |
| `e02d4ce` | `join` / `leave` / `channels` commands; `add_channel.py` for private channels |
| `eaeb768` | Notes: `join #test` tested |
| `6b0afd6`, `308e683` | `add_channel.py create` with QR code and `secrets/` folder |
| `f57551c` | Docs for `create` |
| `e8e1713` | Reticulum: rnsd service files, relay design doc |
| `020ddcf` | Notes: rnsd service installed |
| `990af7e` | Notes: everything from 2026-12-09; Reticulum nodes + transport off |
| `f820666` | ACK tracking for outgoing DMs (`IN ack` / `OUT noack`) |
| `53e179f` | Docs: ACK tracking |
| `e5a0a4a` | One retry 30 s after an unacknowledged DM |
| `28461df` | Docs: retry |
| `abc2e19` | Flood-routed third attempt at 60 s, give up at 90 s |
| `9f6f64f` | Notes: everything from 2026-12-09 |
| `9893ecd` | Room server research |
| `85d8b76` | Spec: store-and-forward, rooms, federation; `data/` gitignored |
| `0537ebc` | Notes: everything from 2026-12-09 |
| `e585ea5` | Databases: state + log schema v1, config table, `db_init.py`; spec for info, playback, users, room-style commands |
| `42e1920` | Notes: databases built, spec additions |
| `242b492` | Listener: settings from the config table, logging to the log DB; `import_msglog.py` |
| `aa9066b` | Notes and spec: listener on the databases |
| `25b3de6` | State DB schema v2: bans, optional channel join password |
| `141dd37` | Notes: schema v2 |
| `6313433` | `info` by DM (also for anyone), `!info` / `!help` in channels |
| `5e5fd71` | Docs: info commands |
| `a19e625` | Notes: info tested on air |
| `dd2a990` | Viewers: `show_config.py`, `show_history.py`, `watch_channel.py` |
| `7a5252e` | History ordered by time |
| `53d6c76` | Docs: viewers |
| `7535a95` | `describe #channel <text>` |
| `84cc7ec` | Docs: describe command |
| `4c3bb02` | User guide; Geeks channel |
| `279f466` | Roles: allow / deny / block / perms / users |
| `51227c7` | Docs: roles |
| `9f59f92` | HANDOFF.md, README rewrite, permissions guide, `set_config.py` |
| `9c8c5d7` | show_config footer example fixed |
| `1e53343` | Round-robin delivery engine |
| `f34bb2c` | Engine docs; index audit: state v4, log v2, indexed query forms |
| `d5a05cc` | Notes: parking verified on air |
| `decd505` | Playback (last/days/stop), late-message times, state v5 |
| `a574320` | Docs: playback |
| `d614ce3` | Notes: playback verified on air |
| `6c3d381` | Playback commands in the default user list |
| `fbc1031` | Profile commands |
| `42e8162` | Docs: profiles |
| `a6eb518` | Profile commands in the default user list |
| `3cd9bc7` | Channel membership |
| `a548a7c` | Docs: membership |
| `70ec8f7` | Membership commands in the default user list |
| `179ee45` | allow: send the whole command list |
| `d869118` | Rooms; backup_db.py |
| `d2ed439` | Docs: rooms, backups |
| `30cbcb0` | Room commands in the user list; rooms chapter in the guide; HANDOFF §11 |
| `ef6a523` | DM relay |
| `0ffc2da` | relay: per_hour 100, 0 = no limit |
| `e764440` | Docs: relay (user guide §6 incl. the relay limit in plain English, HANDOFF §12) |
| `d0b4bff` | Relay commands in the default user list |
| `6d28915` | HANDOFF: next-steps plan |
| `b720501` | User guide: channels vs rooms vs relay, and being away |
| `e3863e9` | Tests in the repo |
| `194a703` | docs/owner-tests.md: on-air checklist |
| `313dc8b` | Nightly backups (cron on the Pi); docs |
| `e337790` | Contact management |
| (this commit) | Docs: contact management |
| `aed05d3` `4e96c5d` `96c79b8` | `lxmf_send.py`: one LXMF message from the bot's identity; always exits; waits for the announce stamp |
| `75126e1` `03d7505` | `lxmf_bot.py`: receive, propagation-node sync, announces; sync logging |
| `9978380` | lxmf_bot replies direct first; `robocore-lxmf` service + `install_lxmf.sh`; logrotate `lxmf.log` |
| (this commit) | Docs + check_setup: LXMF bot |
| `7c5a9a4` | Commands over LXMF: `lxmf_queue` (state v7), `lxmfq.py`, listener `lxmf_loop`, `test_lxmf.py` |
| `05e744b` | Docs: commands over LXMF |
| `15ee03d` | listener: missing radio logged once, then hourly |
| `42542da` `8e4a35f` | Docs: RoboCore-Two's listener runs without a radio |
| `0fae03a` | Delivery engine over LXMF (state v8) |
| `223f999` | Playback reply wording over LXMF |
| `44f6d70` | Docs: LXMF transport |
| `e08198e` | Relay: long messages split into numbered parts |
| `26c08ff` | Docs: long relays, `use -`, test-later list |
| `338485e` | Rooms: long posts split into numbered posts |
| `0f322e2` `1fbd507` | Docs: long room posts |
| `00661f7` | Spec §10.1: federation rules |
| `bf12297` | LXMF direct only; announces resume parked people |
| `6146d02` | Docs: LXMF direct only |
| `ba1eba7` | Federation M1: peers, robocore/1 messages, outbox, heartbeat (state v9) |
| `fe2f2f2` | Federation M2: roles shared, HEARD |
| `325dbce` | Federation M3: relays via peers |
| `10b2aee` | Build log: M2/M3 deployed, test steps |
| `51b36db` | Federation M4: federated rooms |
| `8e146a6` | Build log: M4 deployed, tomorrow's tests |
| `a967c0e` `1d1a7fe` | Docs pass: federation |
| `e4fb6ab` `a663037` | System overview |
| `6a132fd` | Cloud backup plan (Mega) |
| `1a93692` | near_h radio rule; LXMF names travel |
| `6238091` `da5295d` | Docs: near_h rule, LXMF names |
| `4b76c86` `e5e749e` | M3/M4 follow-ups |
| (this commit) | Docs: M3/M4 follow-ups |
