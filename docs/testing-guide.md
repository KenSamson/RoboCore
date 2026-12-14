# Testing guide: running the checks yourself

Three kinds of checks, all of which you can run without Claude:

| | What it checks | Where | Time | Touches anything? |
|---|---|---|---|---|
| **1. Test suites** (`tests/run_tests.py`) | the code: 1459 cases with simulated radios and throwaway databases; **regression** tier by default (1438 cases), `--full` for all | PC or any Pi | ~2 min (full ~2½ min on the PC; longer on a Pi) | **No.** It never opens the radio or the real databases, sends nothing, and needs no stopped services |
| **2. Live check** (`check_live.sh`) | the running system: services, radio, peers, queues, errors, backups | each Pi | seconds | **No.** Read-only |
| **3. Setup check** (`check_setup.sh`) | the Pi is set up right: packages, venv, cron, sudo rules, Reticulum | each Pi | seconds | **No.** Read-only |

Then there are the **real-world tests** that need people, radios,
Sideband or a browser: the master list is
[owner-tests.md](owner-tests.md) (an at-a-glance table, then exact
steps); those you do by hand.

Every check ends with a one-line total and exits 0 only if everything
passed, so you can also use them in scripts.

---

## 1. Test suites

### Tiers: regression and full

The cases come in two tiers (owner's ask, 2026-12-11):

| Tier | Command | What runs | When |
|---|---|---|---|
| **regression** (default) | `python tests\run_tests.py` | the main paths and every bug found on the air: 1438 cases, ~2 min on the PC | before every small deploy |
| **full** | `python tests\run_tests.py --full` | everything, including slow edge cases: 1459 cases, ~2½ min on the PC | before a database (schema) change, a federation change or a bigger release, and whenever you ask |

Full-only right now: test_engine sections 3-4 (a stale reply dropped on
resume, a late ACK unparking someone, send errors walking the retry
ladder: ~20 s of waiting for ACK timeouts). As suites grow, slow edge
cases go to full; anything that broke on the air stays in regression.

How a test is marked (`tests/tier.py`): a whole suite with the line
`TIER = "full"` near the top runs only with `--full`; a section inside a
suite is wrapped in `if tier.FULL:` and prints `SKIP (full only) ...`
otherwise. A suite run on its own (`python tests\test_engine.py`) runs
in full.

### Only what changed (`--changed`)

While building, `python tests\run_tests.py --changed` runs only the
suites that cover your change. "Changed" comes from git (not file
dates): everything that differs from what's on GitHub. For Python files
it looks at which functions changed, follows who calls them, turns
command handlers into their words (`cmd_where` → `where`) and picks the
suites that mention those. Shared files (the database code and schema,
the test runner) run everything. The full regression run is still the
rule before a deploy that touches shared code (CLAUDE.md).

### On the PC

In PowerShell:

```powershell
cd C:\Users\ka0pi\Documents\Dev\RoboCore-1
```

```powershell
git pull
```

```powershell
python tests\run_tests.py
```

### On a Pi

From the PC, without logging in:

```powershell
ssh radiomanalpha@RoboCore-One.local "cd ~/RoboCore && git pull -q && .venv/bin/python tests/run_tests.py"
```

```powershell
ssh radiomanalpha@RoboCore-Two.local "cd ~/RoboCore && git pull -q && .venv/bin/python tests/run_tests.py"
```

Or in a shell on the Pi (SSH or Raspberry Pi Connect):

```
cd ~/RoboCore && .venv/bin/python tests/run_tests.py
```

`git pull` only updates the code on disk; the running bot keeps the old
code until its listener is restarted, so testing doesn't change the live
bot.

### Options

| Command | Does |
|---|---|
| `python tests\run_tests.py` | all suites, regression tier |
| `python tests\run_tests.py --full` | all suites, everything |
| `python tests\run_tests.py --changed` | only the suites that cover what changed since GitHub (`origin/main`): uncommitted edits, commits not pushed yet, new files. It prints each suite it picked and why, the ones not needed, and changed code no suite covers (to check by hand, e.g. `check_live.sh`) |
| `python tests\run_tests.py --since HEAD~3` | the same, compared with another commit |
| `python tests\run_tests.py engine --full` | one suite, everything |
| `python tests\run_tests.py rooms` | only suites whose name contains `rooms` (also: `federation`, `relay`, `engine`, `lxmf`, `playback`, `members`, `profiles`, `contacts`, `statrep`, `stats`) |
| `python tests\run_tests.py federation rooms` | several |
| `python tests\run_tests.py -v` | also show every PASS line (and the SKIP lines of full-only sections), not just failures |

(On a Pi, use `.venv/bin/python tests/run_tests.py ...` instead.)

### Reading the result

```
ok   test_contacts    41/41  (5s)
ok   test_engine      32/32  (16s)  1 section(s) full only
FAIL test_rooms       50/51  (26s)
     FAIL join from Two: Dan is a member at One
...
1078/1139 cases passed in 20 suites (regression, 128s); FAILED: test_rooms
Not run (full only): 1 section(s). python tests/run_tests.py --full runs everything.
```

- `ok` = every case in that suite passed. `FAIL` lists each failing case
  by name, with what it got on the next line.
- If a suite **crashed**, its last 15 output lines are shown (a Python
  traceback).
- The total line says which tier ran and how long it took. All good =
  `1079/1139 cases passed in 20 suites (regression, ...)`, or with `--full`
  `1082/1459 cases passed in 20 suites (full, ...)` (the counts grow as
  tests are added; they're in [HANDOFF.md](../HANDOFF.md)). After a
  regression run, the next line says what was left for `--full`.

### Saving the outcome to a file

PC:

```powershell
python tests\run_tests.py -v | Tee-Object test-results.txt
```

From the PC, both Pis into one file:

```powershell
& { foreach ($h in "One","Two") { "=== RoboCore-$h"; ssh radiomanalpha@RoboCore-$h.local "cd ~/RoboCore && git pull -q && .venv/bin/python tests/run_tests.py" } } *>&1 | Tee-Object pi-test-results.txt
```

(`test-results.txt` and `pi-test-results.txt` land in the repo folder;
don't commit them.) Send the file, or paste the FAIL lines, to Claude if
something fails.

### What the suites cover

| Suite | Cases | Covers |
|---|---|---|
| `test_engine` | 35 (32 regression) | delivery engine: round robin, retries, flood, parking, ACKs (late, early, after a restart), expiry, the 24 h "radio only for people heard here" rule; delivery events and their counters; expiry notices (one per sender naming who it was for, never about a notice, off with `[delivery] expiry_notice no`, deleted counts per person); the airtime budget (the estimate, a person over their budget waits, their own limit, 0 = none, the radio over its budget lets only replies go, back after 10 min) |
| `test_people` | 33 | people group-wide (backlog B3 F2), bots on a fake wire: the merge dry run (who gets whom, what differs, fields set on one side only; full list in `logs/merge-report.txt`; nothing changes), then `group merge yes`: both know the same people, the later change wins, a Pi owner stays an owner on its own bot only, RadioManAlpha and RadioManAlpha_p stay two people; afterwards roles, tags (set and removed), share, receipts and advert names travel; no old ROLE messages inside a group; both changed: the later wins; a new bot gets everyone (change log + its first audit); a hand-changed field made the same by the audit; group owners: the first by a Pi owner, then only by group owners, never the last removed; clock not synced: not shared |
| `test_places` | 100 | where people have been and `where` (spec 26); an advert the radio kept by itself is taken in: grid squares, distance and bearings; `leg` (`N km at D deg X`, miles, metres and yards close by, always a heading; the same spot), ages (5m ago, 3h ago, a date from 2 days); the bot's own place; stays extended within 100 m, new after a move, history (nothing from the bot; from a given viewer), old stays tidied; an advert without a position keeps the last one; **location sharing (26.11)**: off by default (not even owners), `share location everyone|searchteam|off` by the person, by an owner for others, not by a user for others, switching levels, the 23-character tag by `tag`, owners and the Sideband owner get `searchteam`; `where NAME` refused when not shared (their radio not asked), from you first (device and age, grid, lat/long, yours, `(old)` over an hour), no position for you (radio and Sideband hints), close together (metres, heading), miles, old positions with the date, no position for them, the 150-byte cut with a 32-character name; the live fix `NAME now:` from you with the grid (grid and lat/long when you have none); nothing measured from the bot; `where` about yourself (by radio, no position, telemetry without distance); `where bot` / `where One` / a bot without a radio / `[places] bot_<tag>` / a tag beats a person's name; Sideband's location decoded, `where` over Sideband, from the phone that asked, yourself by name; a bot without a radio gives the same answer; the web's ask button (owners, only if shared), Seen (from the signed-in owner, 🔒 not shared, no position: grids and a note), Person (From you, sharing shown, nothing when not shared); `airtime`; the clock alert; the radio-gone alert; database size |
| `test_playback` | 30 | `last` / `days` playback, late-time prefixes |
| `test_audit` | 35 | audit and full sync (backlog B3 F1a), four bots on a fake wire with a test data area: same data = one digest each, nothing more; a record changed by hand (same version) and one deleted: both repaired, both bots pick the same winner; changes still on their way and records past the area's keep aren't compared; a bot restored from a 2-month-old backup is asked to full-sync, gets everything back, numbers its own changes after what the peers hold, and the change log carries on (ADVANCE); a brand-new bot brought up by one full sync; an ADVANCE nobody asked for ignored; a big repair and a failed audit tell the owners; the nightly audit: each pair once; the `sync` status; a new bot comes up to speed by a full sync first, whatever its origin id (no plain audit before it); full sync first (owner, 2026-12-11): 40 days without one, no bot is ready and `sync` says so, every peer says NOT_READY so the lowest origin counts as the good copy (owners told) and the others full-sync from it, 28 days on at audit_hour the monthly full sync |
| `test_changed` | 12 | `--changed` picking suites (a throwaway git repo): a changed command handler runs the suites sending that command; a helper, through its callers; a constant, whoever uses it; a function no suite mentions is listed, not run; import lines alone, docs: nothing; module code or a new file: the suites importing it directly; a module reached through another: only suites naming `module.name`; a seed setting: suites naming it + one quick suite; a schema file: everything; `check_live.sh`: listed |
| `test_clock` | 10 | `clock.py` (backlog B3 F0): synced per NTP (timedatectl, else timesyncd's file) with how long ago; not synced; a date before 2026-12 never trusted; the Windows PC not checked; `ROBOCORE_CLOCK` override; checked at most once a minute |
| `test_contacts` | 41 | the radio's contact list: dropping and re-adding people when it's full |
| `test_members` | 38 | channel members, bans, passwords |
| `test_profiles` | 38 | `me`, `set`, `whois`, sharing; field types (grid, number, choice, multi), web-only fields refused over the mesh, private-by-default fields |
| `test_sync` | 27 | never a bot's own changes sent back to it; the replication core (backlog B3 F1), three bots on a fake wire: nothing goes without a federation group, then it all does; a change reaches every peer, applied once (also when sent twice); an unknown kind kept and passed on, applied once the bot learns it; refused while the clock isn't synced; a bot off for 10 days catches up all 40 changes in order, in batches; the per-peer byte budget per minute; One-Three cut: One's change reaches Three through Two; out of order: `high` waits for the gap; a trimmed log: "needs a full sync" logged, nothing half-sent; a bot in another group gets nothing; the `sync` status |
| `test_settings` | 41 | group settings, profiles and STATREPs (backlog B3 F3, F4, F5), bots on a fake wire: which settings are the group's and which a bot's own; before a group a change waits (marked); changing a marked setting again still saves; once in a group they're shared; the merge dry run reports settings, then both agree (questions too); after it, changes travel however they're made (a command, sqlite by hand): STATREP settings, questions added/changed/deleted, room defaults, profile fields; a bot's own settings stay; both changed: the later wins, also when the peer's arrives before ours was sent; clock not synced: waits, then goes; the audit's settings area; a new bot gets the group's settings; profiles (F4): set FIELD on One reaches every bot (the person made where new), the reply says anyone in the group sees it, visibility and new values travel, clear and forget me remove it everywhere, the audit's profiles area brings back a field a bot never got, the merge covers profiles; STATREPs (F5): `st y` on Two reaches One and Three with its group id, `statreps` on One lists it, a report being answered waits until quiet then goes whole, the question flow stays on the bot asked, expected-reporter changes travel, a web report by someone not signed in travels by name and its deletion too, the audit's statreps area brings lost reports back, the merge covers STATREPs |
| `test_grouprooms` | 52 | rooms, web accounts, heard and places group-wide (backlog B3 F6, F7, F8); at the end every shared key and audit area the same on both bots, two bots on a fake wire with real delivery queues: posts get a group id (origin:number); `group merge` keeps each person's higher room role; in a group M4 proxy rows go and a same-group ROOM_OFFER is ignored; `rset federate` says it's for peers outside; `group merge` joins two same-name rooms (posts in time order, all members); one bot delivers (the one that heard the person last), the author gets no copy; read positions merge, so nothing read via One is replayed by Two and back; a person who moved gets what nobody gave them (catch-up); posts made while cut off merge in time order; leave, password (hash), read-only, bans, `[room:NAME]` settings and new rooms travel; the audit brings back a lost membership; the merge covers rooms and posts; web accounts (F7): an invitation on One is on Two, a password set on One signs in on Two, a change on Two works on One (the old one doesn't), a lock or disable on one bot holds on the other, sessions stay per site, the merge report shows the username, never the hash; heard (F8): One hears someone, Two has it in fed_heard with no HEARD message, the place as via One (share_places yes; off: none sent), group_heard the same on both, the audit brings it back after loss; a newer place reaches the group at once (a newer fix after `[places] share_min`, a move at once) |
| `test_health` | 50 | the morning health report (spec 28): a reboot from robomenu is a note, not a problem; reading the backup log (backup, integrity, copies, Mega, failures), apt's list (security, notable), audit lines; each problem the headline flags (service down, disk, RAM, heat, throttling, clock, reboot, updates, audit, no backup, failed copy, stuck messages, errors, a stale check); the report's text (all OK, per bot, the group, ASCII, short; a missing bot, copies that differ); `[health]`/`[report]` are group settings; a real `--collect` and `--send` (to `[report] to`, else the owner's address; an unknown name refused) |
| `test_robomenu` | 41 | the owner's menu on each Pi (`robomenu.py`): a compare and a full sync line for every other bot in `NODES` (none for itself, tags in any case), a group peer missing from `NODES` named; jobs that change things ask first; every job logged to `logs/robomenu.log`, the last run per job read back, a 'no' not run or logged; a cron job's own command run (exact tag, commented-out ignored); a sync request through `[console] sync` answered by the listener's `console_step` as `sync ...` would, the menu getting the reply, no listener: said, the request taken back |
| `test_load` | 18 | **full tier only** (backlog B3 F9): three bots, 100 people, a busy week (people heard, roles, profiles, STATREPs, room posts and deliveries, settings, web accounts) on a fake wire; bytes per day written down (about 1.7 MB a day for 100 people); everything the same on all three, area by area; no errors logged; then Two wiped and rebuilt (new database, same address): joins by itself, the change log held back until its one full sync, holds exactly what the others hold (a post made while it was down too), changes flow both ways afterwards, the next nightly audit is clean. The owner's runbook: docs/rebuild-a-bot.md. About 45 s |
| `test_stats` | 16 | usage counters (log DB v3): `stats_daily` by day/kind/transport/name, the command word on command events (`(text)` for free text, never arguments), unlogged channels counted, LXMF commands, the v3 backfill of older events |
| `test_statrep` | 74 | STATREP: who sees where (never the exact spot over the mesh), `me` with the current STATREP, `st`/`ok`, the step-by-step conversation (required two, `stop`, `-`, `back`, timeout, guests, rooms), `same`, by number, `statreps`/`statrep NAME`/`missing` (one person per line: several per radio message within max_reply bytes, one LXMF message with the same lines: letter, age, name, words), tags, the owner's STATREP call and its reminders; `statreps` by radio: a coloured ball for the letter, LXMF keeps G/Y/R |
| `test_statalerts` | 20 | STATREP alerts to the `statreps` room (spec 27): Y/R posted once by the bot that got the report (radio, Sideband, web; not a report synced from a peer), greens not, repeats yes; a ball for MeshCore members and the letter for Sideband members; the room made when missing, not reopened when closed; closed or missing: owners told |
| `test_relay` | 30 | `@name` relays, `re`, receipts, away notes, splitting long relays into parts, the hourly limit |
| `test_rooms` | 51 | rooms: join, post, catch-up, mute, read-only, invite, passwords, summaries, splitting long posts |
| `test_lxmf` | 78 | messages left 'sending' by a stopped lxmf_bot go out again at its start (and any over 10 min, every 10 min); group owners over LXMF (F2): owners here but not of this bot's hardware (reboot, peer, contacts...), the first named by a Pi owner, then only by group owners, `group leave` stays with Pi owners; Sideband/LXMF: commands, the queue between the bots, direct-only sends, parking and resuming on announce |
| `test_web` | 281 | a role set on the web goes in the group change log (F2); web accounts and pages (W3-W7, X1); the last audit with each peer on System; the federation group on System (shown, started, refused with peers, owners only, logged): from outside through a tunnel (no Sign in / STATREP links where they'd be refused; loopback + `CF-Connecting-IP` is outside only with `[web] tunnel` on; a LAN visitor's forged header is ignored; every page has an audience; off / public / members; owner pages only on the admin host; `[web] outside_detail` (on by default): the matrix pages on the public address for signed-in owners and the `statrep` tag only, never owner pages, off = home only; anonymous STATREPs from outside off by default, with a daily cap; wrong passwords from outside limited per address and name without locking the account at home; 7-day trust; Secure cookies and HSTS; Settings can't open the tunnel); recorded channel/room history for owners (only logged ones; never RAM-only channel text or unlogged room catch-up posts; search), recording on/off (needs "they've been told", from now on, audited); owners delete web spam (confirm box, web names only, logged); STATREPs without signing in (a known name, callsign or username is asked to sign in and nothing is saved, without saying whose it is; a new name is saved web/not verified, reused, on the board, not on Reports in or mesh lookups; 6 an hour per device; owners link a web name to a person); owner pages of W7 (owners only; Seen: people by advert/DM/Sideband, never DMed, repeaters apart; Traffic: per-day counts, Sideband↔radio relays, SVG charts with no JavaScript; Channels and rooms; System: check_live.sh output as tiles; Settings: change one, owners locked, logged; Audit: who changed what, filter, no codes); owner pages (the board for anyone; matrix, Reports in, enter for someone, review only for owners and the `statrep` tag; matrix filters, CSV, print; open/end a STATREP call; not expected; People, Person, roles from the web told to peer bots, welcome DM, block signs out, owners unchanged; tags; web account invite/reset/off; Fields: reword, retire, limits, logged); STATREP on the web (the required two, bad choices, answers kept when not saved, saved via web with where-from, replaces a mesh conversation, history with every answer, start from the last, same as last time, an open STATREP call shown and thanked); the profile page (every field by section, who sees each, checkboxes and choices, a bad field shown again while the rest save, web-only fields allowed on the web but not over the mesh, private values never logged, sharing), Me with the profile and current STATREP; `webinvite` / `web` / `web reset` / `webcode`, setup from an invite (and what it says for an unknown name, no invitation, a wrong code), passwords (scrypt, rules, lockout after 5), codes (once, 5 tries, expiry, voided by a newer one), trusted browsers, sessions (12 h idle, blocked people out), reset signs out everywhere, codes never in a log and blanked in the queue, the pages through Flask's test client (LAN only, CSRF, cookies, sign-in with a code, a trusted browser, setup, reset). Needs `flask` (in requirements.txt); without it the page cases are skipped with a NOTE |
| `test_news` | 74 | the landing page and news (spec 25): posts newest first, pinned on top, an expired post in older news, members-only hidden from the public; bad titles, texts and dates refused; text escaped, only https:// links, paragraphs; info pages (address rules, members only, order) and the intro (default until written); every change in the audit with who. `news` / `news N` by radio (guests: no members-only, every message fits, a long post in parts) and one LXMF message; help lists it. Pages (Flask test client): landing (intro, news, counts, info links), `/bot`, `/news`, a post, info pages, 404 for members-only when signed out; signed in sees them; the owners' News page (owners only, add / change / delete posts, pages, intro, CSRF, a bad post keeps the form); from the public address: landing, news and info open, the owners' page doesn't. Three bots on a fake wire: a post, an info page and the intro reach every bot; changes and deletes travel |
| `test_webcodes` | 34 | web codes across the group (owner's ask 2026-12-11): the code DM's route (Sideband from here, this radio, or the bot that heard them last; a bot without a radio always hands MeshCore people over; nobody heard them: not sent, the owner gets the code); a setup code made on Zero sets up an account on Two's pages and then stops working on One and Zero; a handed-over code DM expires with the code, a late one is dropped; sign-in codes aren't shared; no code left in the bots' queues after tidy, or in any log. Three bots on a fake wire ; owner notices (group news, clock) from a bot without a radio go to the bot that heard the owner, marked `[Zero] ...`, or nowhere, never queued for a radio it doesn't have |
| `test_webtalk` | 90 | talk from the web (spec 22.13, T1-T4). Rooms and channels newest first, with a button for oldest first; the post box above the posts. Join / leave: Talk offers rooms I'm not in; a join form with the password, no post box; wrong password refused, right one in; the password blanked after the run and never logged; leave needs I'm sure; joining again catches up on the radio; invite-only: no form, and a forced join refused; only join/leave, unknown room 404. Channel pages: Talk lists channels (private ones only for members), an unlogged channel read from the listener's memory and a logged one from the log, as `last`; codes masked, the answer deleted once shown, lines not in the listener's log; `playback no` applies; no box (and POST refused) while web posts are off; the box's byte limit leaves room for the name; posting goes on the air; unknown or someone else's private channel 404. Room pages (Flask test client, the listener running requests in the background): Talk needs signing in and a user role, lists my rooms (owners: all, marked if not a member), Talk in the nav; a room's page shows posts only to members, a post box, the result after posting, the text escaped, CSRF, readers get no box, the web hourly cap, refusals shown; owners switch web posts per channel (audited; users can't; unknown channel 404). The listener side: web requests run as mesh posts; room posts marked `(web)` to members, stored as the person's own, played back by `last`, with a number in the reply; the mesh's own refusals (not a member, unknown room, ban, read-only); guests, blocked people and disabled web accounts refused; long posts in numbered parts; channels off until `[channel:X] web_post yes`, the right slot in any case, `Name (web): text` on air, 130 bytes with the name, per-channel gap, per-person gap and hourly cap, private channels for members only, Sideband people may post, no radio / radio refuses = failed, logged as an out event, one-time codes never in the log; queue: running back to queued after a restart, rows deleted after a day |
| `test_federation` | 110 | two bots side by side, and a third: federation groups (start with a peer, the peer joins by itself with the same random id, change/leave refused while peered, a bot in another group refused at both ends with both owners told once, only HELLOs pass, a bot that left its group joins on peering); places shared with HEARD (via One/Two, never echoed back, Sideband people too, `peer places` off stops both ways, per-peer setting over `[federation] share_places`); peering, heartbeat, roles, who-heard-whom, relays through the other bot, handover of waiting messages, the visiting bot's copy of a shared room for the web (new and catch-up posts kept, playback replies not, newest 50 only, shown only to people it passed posts to), shared rooms (join, post, mute, catch-up, `last`, admin, summaries), expiry |

Times: about 2 minutes on the PC and on a Pi Zero 2 W. `test_engine`,
`test_relay` and `test_rooms` take ~30 s each (they wait on simulated
retry timers).

### If the PC run fails but the Pi passes (or the other way)

The PC has an older `meshcore` library (2.2.9) than the Pis (2.3.24),
and possibly a different Python. A failure on only one machine is worth
reporting with both outputs.

---

## 2. Live check: is the running bot healthy?

From the PC:

```powershell
ssh radiomanalpha@RoboCore-One.local "bash ~/RoboCore/check_live.sh"
```

```powershell
ssh radiomanalpha@RoboCore-Two.local "bash ~/RoboCore/check_live.sh"
```

Or on the Pi: `bash ~/RoboCore/check_live.sh`

It checks, read-only:

- **Code:** which commit is running and whether a fetched update hasn't
  been pulled.
- **Services:** `robocore-listener`, `robocore-lxmf`, `rnsd` (and
  `robocore-web`, once `install_web.sh` has put it on that Pi) running,
  and since when.
- **Radio:** plugged in, and the listener's latest connect line.
  RoboCore-Two warns "no radio" until its radio arrives; that's expected.
- **Federation:** each peer bot up or DOWN (seen within 3 heartbeats, 30
  min), and how many messages to peers are waiting.
- **Queue:** messages queued, in flight or parked; people parked; anything
  stuck in flight over 10 minutes; LXMF rows not moving.
- **Errors:** error or traceback lines in `listener.log` and `lxmf.log` in
  the last 24 hours.
- **Outside** (only on a Pi with `cloudflared` or `[web] tunnel` set, i.e.
  RoboCore-One): `cloudflared` running and connected to Cloudflare, its
  memory and what's left, `[web] outside` and whether an admin host is
  set. A PROBLEM if `cloudflared` runs while `[web] tunnel` isn't yes
  (internet visitors would count as home). Guide: cloudflare-setup.md.
- **Backups:** the newest backup is under 26 hours old and its check said
  `integrity ok`.
- **Pi:** power (throttling), disk use, load, uptime, **clock** (synced over the internet by NTP, and how long ago; a WARN if not).

Each line is `ok`, `WARN` (worth a look) or `PROBLEM` (needs fixing),
and each WARN or PROBLEM says what to try. The last line counts them;
`0 problem(s)` means healthy.

Both Pis, saved to a file:

```powershell
& { foreach ($h in "One","Two") { ssh radiomanalpha@RoboCore-$h.local "bash ~/RoboCore/check_live.sh" } } *>&1 | Tee-Object pi-health.txt
```

---

## 3. Setup check

```powershell
ssh radiomanalpha@RoboCore-Two.local "bash ~/RoboCore/check_setup.sh"
```

Checks the Pi's setup against [new-pi-setup.md](new-pi-setup.md): OS,
user and groups, packages, venv, databases, services enabled, sudo rules,
cron jobs, logrotate, Reticulum. Each MISSING line says how to fix it.
Run it after setting up or changing a Pi, not every day.

---

## Everything at once

All checks on both Pis, plus the PC suites, into one file (from the repo
folder on the PC):

```powershell
& { "=== PC"; python tests\run_tests.py; foreach ($h in "One","Two") { "=== RoboCore-$h tests"; ssh radiomanalpha@RoboCore-$h.local "cd ~/RoboCore && git pull -q && .venv/bin/python tests/run_tests.py"; "=== RoboCore-$h live"; ssh radiomanalpha@RoboCore-$h.local "bash ~/RoboCore/check_live.sh" } } *>&1 | Tee-Object all-checks.txt
```

About 6 minutes (regression tier; add `--full` to the three `run_tests.py` commands for everything). Look for `FAIL`, `PROBLEM` and the total lines.

---

## What the checks can't tell you

- **Real radio behaviour:** ACKs over the air, range, floods, adverts.
  The suites use a simulated radio. Use the on-air list in
  [owner-tests.md](owner-tests.md).
- **Sideband/Reticulum over the internet:** the suites fake the LXMF link
  between the bots. The live check shows whether the peers are seeing
  each other right now.
- **Things that happen once a day** (the 03:30 backup, the 12 h advert):
  the live check reads their latest results.

## Adding a test

**Keep this guide current:** when tests are added, removed or changed,
update the counts and the suite table above (and anything about
`check_live.sh`) in the same change. CLAUDE.md has this as a standing rule.

Each suite is a plain script in `tests/` that prints `PASS name` /
`FAIL name` per case and ends with `N/M passed`; the runner picks up any
new `tests/test_*.py` by itself. See [HANDOFF.md](../HANDOFF.md) §3 for
the fake radio.
