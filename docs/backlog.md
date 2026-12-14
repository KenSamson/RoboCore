# RoboCore backlog

Things the owner has asked for or agreed to that aren't built yet. Each
item says why it's wanted, what "done" looks like, and what to decide
first. Newest asks at the top of each section. When an item is built,
move it to "Done" with the commit, and note it in SESSION_NOTES.md.

Bigger designs stay in [robocore-spec.md](robocore-spec.md); this list
points to them.

---

## B3. One system per federation group — asked 2026-12-11

**Why:** people drive around and talk to whichever bot is near; nobody
should track which Pi a person "belongs" to. Within a group, people,
profiles, STATREPs, rooms and web logins are shared by every bot.
**Design: [robocore-spec.md §23](robocore-spec.md)** (owner's decisions:
group owners + Pi owners; web logins work on every bot; group-wide
settings; all rooms group-wide, channels for hyper-local; old message
types move onto the new layer). Under 100 people per group.

Each step is its own commit, runs `--full`, is deployed to One and Two
and tried on the air before the next. Steps 1-2 are the foundation; the
rest can be reordered.

| Step | What | Done when |
|---|---|---|
| **F0** | **Clock guard** — **built 2026-12-11**: `clock.py` (`clock_ok()`, NTP via timedatectl / timesyncd's file, never a date before 2026-12), the listener logs changes, `clock NOT synced` in status, owners told after `[bot] clock_alert_min` 10, check_live line. Assumes the internet (spec 23.1a). | test_clock 10, test_places +5; check_live on both Pis |
| **F1** | **Replication core** — **built 2026-12-11**: `fedsync.py`, schema v19 (`changes`, `sync_marks`, `bots.origin_id`); random origin id per bot; SYNC/CHANGES; catch-up from any peer, any origin, oldest first, `[federation] sync_bytes_per_min` 20000; same-group peers only; appliers per kind (held changes applied when a kind is learned); log trimmed after `[federation] log_keep_days` 30, "too far behind" logged; owner `sync`. | test_sync 27 (three bots); on air One -> Two in under a second |
| **F1a** | **Audit and full sync** — **built 2026-12-11**: `fedaudit.py`, schema v20 (`sync_audits`); areas register (F2 on); digest per area → 256 bucket digests → (key, version, hash) lists → both-ways repair, newest (version, hash) wins; settled records only, each area's keep window; full sync + ADVANCE (log carries on), FULL_PLEASE when a peer's log no longer reaches; a restored bot carries on its numbering after what peers hold; nightly at `audit_hour` 4 (weekly bucket audit not needed: the digest covers every record); owners told on failure or > `audit_tell`; `sync audit [PEER]`, `sync full PEER`; System page. | test_audit 27 (four bots): restored 2-month-old backup, brand-new bot, hand-changed record, keep window, in-flight, nightly |
| **F2** | **People and owners** — **built 2026-12-11**: `people.py`, schema v21 (`person_versions`, `users.group_owner`); role, name, alias, share, receipts, gowner, tags per field, last change wins, via the change log (`person.set`) and the audit area "people"; web changes recorded too; group owners (`group owner add|del`, first by a Pi owner, never the last removed; not the PI_ONLY hardware commands); ROLE/ROLES now only outside the group; one-time merge `group merge` (dry-run report, `logs/merge-report.txt`) then `group merge yes`; a never-audited group peer is audited at once. | test_people 29, test_lxmf +11, test_web +1. **Owner: run `group merge` on One, read the report, then `group merge yes`** |
| **F3** | **Group settings** — **built 2026-12-11**: `groupsettings.py`, schema v22 (`setting_versions`, `setting_dirty`, triggers on config/statrep_fields/profile_fields); the list in spec 23.1b; any change (command, web, set_config.py, sqlite) shared; last change wins; audit area "settings"; in the `group merge` report (run `group merge` again: settings that differ are listed); web Settings marks 🌐 group. | test_settings 22. On air: change a STATREP setting on One, see it on Two |
| **F4** | **Profiles** — **built 2026-12-11**: schema v23 triggers on `user_info` (value + visibility per field) through `groupsettings.py`; last change wins; audit area "profiles"; in `group merge`; `forget me` and `clear` remove it everywhere; in a group local/shared = anyone in the group, private stays private (owner to confirm). `profile_fields` came with F3. | test_settings +8 (30). On air: `set FIELD` on One, `whois` on Two |
| **F5** | **STATREPs** — **built 2026-12-11**: schema v24 (`statreps.gid` = origin:number, triggers), through `groupsettings.py`: a filed report travels whole (once quiet 20 s), last change wins; `statreps`, `statrep NAME`, web matrix and reports see everyone's; expected reporters travel; web-only reports by name; deleting spam deletes everywhere; question sessions and reminders stay local; `statrep call` was already a group setting (F3); audit area "statreps"; in `group merge`. Each bot shows its own #N. | test_settings +11 (41). On air: file on Two from Sideband, `statrep RadioManAlpha_p` on One |
| **F6** | **Rooms, group-wide** — **built 2026-12-11**: schema v25, `grouprooms.py` on the group layer: rooms, members, bans, posts (gid origin:number, time order), read positions (per-origin furthest, merged by max), `[room:NAME]` settings; one bot delivers (heard last; else the posting bot); catch-up after a move; M4 proxies removed in a group, ROOM_* kept for peers outside it; `group merge` joins same-name rooms. | test_grouprooms 30. On air: `group merge` (joins the two lxtest rooms), post via One and via Two, read on One then `last lxtest` on Two; load check still to do (F9) |
| **F7** | **Web accounts** — **built 2026-12-11**: schema v26, `groupweb.py`: username, password hash, state, lock, invited_by travel (last change wins); sessions, trusted browsers, codes, fails and last login stay per site; hash never shown or logged. Also fixed: a new bot comes up to speed by a full sync first, whatever its origin id (fedaudit `_first_audits`). | test_grouprooms +7 (38), test_audit +1. On air (needs robocore-web on Two): log in on One's pages and on Two's with the same password; change it on one, use it on the other |
| **F8** | **Heard and places** — **built 2026-12-11**: schema v27, `groupheard.py`: each bot's own heard rows (with its place, if share_places) travel by the group layer, land in fed_heard and positions (via TAG); HEARD retired inside a group, kept for peers outside it. | test_grouprooms +8 (46). On air: someone heard by One shows in `where NAME` on Two |
| **F9** | **Load and docs** — **built 2026-12-11**: `tests/test_load.py` (3 bots, 100 people, a busy week: about 1.7 MB a day between the bots; then a wiped bot rebuilt and checked area by area). Found and fixed: a full sync skipped the last 5 minutes while moving the change log past them; records that came before what they need were dropped (now retried for a day); placeholder rooms were shared and beat the real record; a merge's audit was dropped during a full sync; federation messages from the same second could go out of order. Owner's rule built: no audits without a full sync in 30 days, monthly full sync, a new bot full-syncs first with the change log held back; `sync full` without a peer. Runbook: [rebuild-a-bot.md](rebuild-a-bot.md). Overview and its PDF, command PDF, testing guide, HANDOFF updated. | On air: deploy; next morning `sync` on both shows a full sync and clean audits. Zero's set-up is the runbook's first real use |
| **F10** | **Health check (owner, 2026-12-11; maybe not today)**: a Python module on every bot (`health.py`, run by hand, by a mesh/LXMF command and nightly; a short line to owners only when something is wrong) that checks everything one would look at if "a bot isn't running well". **Database:** `PRAGMA integrity_check` and `foreign_key_check`; orphans where there shouldn't be (deliveries without a message or recipient, room members/posts without a room, read marks of non-members, statreps without a person, web sessions/codes/trusted browsers of missing accounts, profiles without a person, fed_heard/group_heard of unknown bots or people, changes without sync marks); group rows without a version and versions without a row; schema version vs the code; stuck queues (deliveries, lxmf_queue in/out, setting_dirty) older than they should be; log DB growth. **Operating state:** disk space and SD/NVMe wear hints, memory, CPU temperature and throttling (`vcgencmd get_throttled`), clock synced, uptime and restarts, services active (listener, lxmf, rnsd, web), the radio connected, errors and tracebacks in the logs since the last check, backups made last night (and copied), Reticulum up. **Federation:** each peer heard lately, its SYNC recent, change-log gap, last audit and full sync (`full_sync_days`), group the same. Output: OK / WARN / FAIL per item, the details in the log; a page on the web System screen. | a test per check (made-up broken DBs); `check_live.sh` calls it; owner-tests rows |

Open while building (decide when we get there): how long tombstones are
kept; post retention per room for catch-up of a new bot; whether a Pi
owner can veto a group setting on their own bot.

---

## Keep in mind

- **Other kinds of radio** (owner, 2026-12-11): a future bot may have an
  LXMF (Reticulum) radio, e.g. an RNode, or both a MeshCore radio and an
  LXMF one. Unlike MeshCore (one companion device that the listener
  drives over USB), a Reticulum radio is just an interface in `rnsd`'s
  config: Reticulum does the routing, and the LXMF bot doesn't change.
  Things that today mean "the MeshCore radio" and would need a look:
  `had_radio()` / the radio-down alert, `check_live.sh`'s radio check,
  the airtime budget (it counts MeshCore sends only), `where` ("no radio
  here, can't ask"), places' "self" position (from the MeshCore radio),
  and B1's group handshake (should say which radios a bot has).

## Asked, after federation (no hurry)

- **Meshtastic as a third way in** (owner, 2026-12-13): a Meshtastic
  radio on a Pi, so Meshtastic people use the bot like MeshCore and
  Sideband people (commands, rooms, relays, STATREPs, `where`, web,
  federation). **Designed, not built:** spec §29 (owner: "write no real
  python code for spec 29 yet. this is just a full analysis and
  architecture design"). Build order M0-M10 in §29.22. Owner's answers
  in §29.23 (2026-12-13): Zero; the group's own channel, never answer
  on a public one; CLIENT_BASE; coloured balls; owner notices to
  Meshtastic; weekly key export; people stay separate. Still open: USB
  or Wi-Fi radio. Reference
  code on the PC in `C:\Users\ka0pi\Documents\Dev\reference\`
  (§29.24). Hardware: a second radio and antenna placement (owner).

- **Low-traffic mode** (owner, 2026-12-13, "we might have an emergency
  lockdown that gives way lower message allocations to keep traffic
  low"): a group-wide switch (`traffic low|normal`) that cuts radio
  budgets to a quarter and holds non-urgent sends; STATREPs and owners
  always go. Designed in spec §29.25, both radios, not tied to
  Meshtastic. Optional ("might"): ask before building.

- **Location privacy and emergencies** (owner, 2026-12-12, "will think
  about it later"): whether owners should keep being able to turn on
  someone's location sharing (allowed now for debugging, spec 26.11),
  and whether a search-and-rescue / emergency override is wanted.
  Decide before wider use.
- **Web codes for people without a radio** (owner, 2026-12-11): a
  check box on the web sign-in / setup / reset pages, "I don't have a
  radio: my code goes to the helper". The one-time code then goes over
  LXMF to a helper (today RadioManAlpha_p; a group setting such as
  `[web] code_helper`, one or more people), who gives it to the person
  offline (phone, in person). To settle when building: the helper is
  trusted to check who's asking (anyone can tick the box), so the
  message says who it's for and asks them to check; rate limit per
  name; every such code logged with who it went to (the code itself
  masked, `robodb.mask_codes()`); whether owners can turn it off; the
  user guide and owner-tests rows. Works on any bot's pages once F7
  shares accounts.

- **Version 1.0.0** — **done 2026-12-11**: tag `v1.0.0` (commit 5e8143b) and a GitHub release with notes. Next: talk through the Zero set-up (below) before starting it.

- **Off-site backups to the owner's Mega account** — **done 2026-12-11**:
  `cloud_backup.sh` on Zero at 04:00 uploads the newest backup of all
  three bots (encrypted on the Pi, rclone crypt), reads it back byte for
  byte, keeps 30 per bot. First run ok; restore test ok (One's backup
  came back identical to One's local copy, integrity ok). Details and the
  owner's rclone answers: [cloud-backup-plan.md](cloud-backup-plan.md).

- **Set up Zero; main web pages on Zero; web on all three Pis** (owner,
  2026-12-11) — **mostly done 2026-12-11** (assistant, owner out walking,
  go-ahead given): Zero set up per new-pi-setup.md as a bot of the group
  (no radio yet: LXMF only), joined RoboCore-Fed0 and full-synced from One
  in a minute; web pages on Zero; its own Cloudflare tunnel with the two
  names `zero.` and `zero-admin.` (Access: the same `owners` policy as One).
  One's tunnel and names unchanged; both live. Left:
  - ~~Two's web pages and log rotation~~: done 2026-12-11 (owner ran
    `install_web.sh` and `install_service.sh` on Two); home network only.
    Web pages now on all three Pis.
  - Two's own backups: copied to Zero every night since 2026-12-11
    (`~/RoboCore-Two-backups/`, Zero keeps 60). Each Pi's backups now
    live on another Pi: One -> Two, Zero -> Two, Two -> Zero.
  - Zero's radio (when there is one). Zero's backups are copied to Two
    every night since 2026-12-11 (03:35, Two keeps 60).
  - Owner tests (owner-tests.md): sign in on Zero's pages from outside;
    `zero-admin.` with Cloudflare's code; who's the "main" address to
    hand out.
  - Remove Zero's full sudo file when the owner says (One and Two have
    only the narrow rules).

- **Logs in RAM on the SD-card Pis** (owner, 2026-12-11: "a small ramdisk
  ... to prevent the flash from getting worn out"; to think about). One
  and Two run on microSD; Zero is on NVMe and doesn't need it. What
  writes: `logs/*.log` (listener, lxmf, web, messages), the persistent
  journal (capped 200 MB, made persistent on purpose so a crash's last
  minutes survive a reboot), and SQLite (the DBs; WAL). Options: (a)
  `log2ram` or a tmpfs for `logs/` synced to the card every hour and at
  shutdown (loses at most an hour of log on a power cut); (b) journald
  `Storage=volatile` again (loses the crash trail we wanted); (c)
  fewer writes: drop `messages.log` (the DB has it all), lower log
  levels. SQLite stays on the card (it is the data). Check first how much
  is written per day (`/proc/diskstats` or `iostat` over a day) before
  choosing; a good card writing a few MB a day lasts years. 2026-12-11: found and stopped the
  biggest needless writer on One: Pi Connect's screen sharing (WayVNC)
  failing every 5 s on a Pi with no desktop.

- **Web security basics** (owner, 2026-12-11) — **done 2026-12-11** on all three Pis: HSTS (6 months, subdomains, no preload), Always Use HTTPS,
  No-Sniff, and a sign-in rate limit in Cloudflare (all three sites);
  automatic security updates and SSH keys only on Zero
  (`systemd/install_security.sh`, the owner ran it on One and Two;
  checked: key login works, passwords refused, all services up). One had
  ~35 updates waiting; a full `sudo apt full-upgrade` once is worth it. Later: if Two moves away from home, make its web pages
  listen on 127.0.0.1 only (the tunnel still reaches them) so the other
  network's devices can't; remove Zero's full sudo file when the owner says.

## Deferred (owner said "later")

- **STATREPs across bots** (2026-12-11): today a STATREP stays on the
  bot it was filed on, so One can't see one sent to Two. To talk over
  first. Ideas: send it with HEARD to peers (marked `via Two`), a
  per-peer switch like `peer places`, the person's `share` setting
  decides. Could be per group once B1 exists.
- **STATREP label `(guest)` for an LXMF owner** (2026-12-11): an owner
  on Sideband (owner by `[lxmf] owner_address`) is labelled "(guest)" in
  STATREPs because the label reads `users.role`. Only the label is wrong;
  they still see full details. Small fix.
- **Two's Wi-Fi chip hiccups** (2026-12-11): brcmfmac SDIO errors and an mmc 'inhibit bit' at 18:52 and 21:06; recovered by itself. Watch `journalctl -k | grep brcmf` on Two; if it grows or Two drops off Wi-Fi, check its power supply and SD card.
- **Linked identities: one person, several devices** (designed with the owner 2026-12-11; spec §24; **don't build yet**): a person may have a MeshCore radio key, an LXMF address, or both; people with one identity work as today. Sending rule (owner's choice): **last heard**, group-wide, so if they switch devices, messages and notices follow them; parked ones move on a switch. Linking is proven (`link` code from the other device, or an owner on the web); a blocked identity can't link; raising a role needs an owner. Until built, RadioManAlpha and RadioManAlpha_p stay two people: don't link them unless the owner asks.
- **Federation weak spots** (2026-12-10): sliding window, order of
  messages after a failed send, a load test.
- **Combined "held" note** (offered 2026-12-10, not chosen): one note
  when several relays to a parked person are delivered.
- **Explainer / training videos** (2026-12-10): `video/sample_relay.py`
  has a 15-second sample; the look to keep is written down in
  [video-style.md](video-style.md) (owner liked it, 2026-12-11). `video/relay_two_bots.py` (2026-12-12): LXMF to MeshCore across two bots, then parked. `video/room_three_bots.py`: a room across three bots. `video/statrep_three_bots.py`: a STATREP by Sideband, radio and web. More later.
- **Spec §22** web screens/profiles not yet built: see the spec.

## Done

- **Morning health report on Sideband** (owner, 2026-12-13; **built
  2026-12-13**, spec §28): every bot checks itself at 07:05 (services,
  disk, RAM, temperature, updates, backups and copies, audits, errors,
  stuck messages, the group digest); Zero sends the group's report to
  the owner on Sideband at 07:20. Later, maybe: an owner command
  `health` to get it on demand; a weekly trend (disk, swap).

- **STATREP alerts to a room** (owner, 2026-12-12; **built 2026-12-12**,
  spec §27; owner-tests §17;
  designed in **spec §27**: the room is **`statreps`**, which
  exists now and every bot will make sure of, seeded): when a yellow or red STATREP comes in, the bot posts it to
  a chosen room, so its members (e.g. net control, a search team) hear at
  once instead of having to ask `statreps`. Idea: a group setting such as
  `[statrep] alert_room` (empty = off); the post like
  `STATREP Y Ken: power out (#57)`, the colour and few words only (already
  public on the Board; details stay with owners and the `statrep` tag).
  **Owner's decisions:** one post **per yellow or red report** (every one,
  repeats included); posted **only by the bot that first got the report
  from the person**, however it came in (radio, Sideband or web), never by
  the bots it syncs to; a change back to **green is not posted** (people
  can look); **the same during a `statrep call` or at any other time**.
  If the room is **missing** (or closed), the **owners are told** instead
  (an owner notice saying which report couldn't be posted and why).
- **`where` from you to them and location sharing** (spec 26 and 26.11; asked and approved 2026-12-12, built 2026-12-12): distances and headings from the asker, never a bot; `where bot` / `where TAG`; `[places] units` km/mi; private by default, `share location everyone|searchteam|off`, `searchteam` tag (owners always); web Seen/Person from the signed-in owner and only for people who share; Profile choice.
- **Landing page and news** (spec §25; asked and approved 2026-12-11, built 2026-12-12): `/` is the group's front page (intro, news, counts, info pages), the old home is `/bot`, owners write on Owner → 📰 News and info, `news` / `news N` over radio and Sideband, group-wide (schema v28, `news.py`).
- **Owner notices on radio-less bots** (2026-12-11): handed to the bot that heard the owner's radio, marked `[Two] ...`; Sideband owners as before; the 3 stuck ones cleared.

- **B4. Tests for what changed** (asked and built 2026-12-11):
  `run_tests.py --changed` / `--since REF`, `tests/changed.py`: git diff
  against origin/main (uncommitted, unpushed, new files; no file dates or
  hashes: owner agreed git is better); per function, callers followed,
  command words; shared files run everything; uncovered code listed. On
  the F0 commit it picks 6 suites of 15. test_changed 12.

- **B1. Federation groups** (asked and built 2026-12-11): schema v18,
  `group` command, web System, HELLO check, tests (test_federation 110,
  test_web 268). Decisions: name + random id; automatic join; no change
  while peered; One and Two in **RoboCore-Fed0**. Next uses of the group
  (owner): per-group sharing, `Bob@group` names; see federation-build.md.

- **B2. Test tiers** (asked 2026-12-11, built 2026-12-11): `tests/tier.py`;
  `run_tests.py` runs the regression tier by default, `--full` for
  everything; the total line names the tier and the time, and says what
  was left out. First full-only cases: test_engine 3-4 (~20 s of ACK
  timeouts). Also found that test_places spent 120 s waiting for
  Sideband deliveries that can't go in a test (fixed: 133 s -> 13 s).
  Regression 884 cases ~2 min, full 887 ~2½ min (was ~4½ min). Rule in
  CLAUDE.md step 1; testing-guide "Tiers". Commit: see SESSION_NOTES.
