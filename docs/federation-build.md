# Federation build log (Phase 4)

Started 2026-12-09 ~21:55 on the owner's go ("LXMF it is. start building
federation ... take good notes as you go"). **If you're picking this up
after a pause, read this file top to bottom, then the checklist.**

Rules (owner, spec §10.1): identity shared, radio reachability local;
a bot sends over its radio only to people it heard itself within
`[federation] near_h` (24 h, adverts/DMs/announces); bot ↔ bot over LXMF,
direct only, queued at the sender while a peer is away; roles follow
people to every peer (owners stay per bot); rooms local by default
(`federate yes|no`); channels local unless linked.

## Design as built

**Any number of bots** (owner, 22:05: "we may end up adding a 3rd or more
pi"). Nothing assumes two: every peer is a `bots` row; broadcasts (ROLE,
HEARD, HELLO, heartbeat) go to every peer with trust `peer`; routing picks
the best of all peers; a federated room's home bot sends one copy per peer
bot that has members. Peering is a **full mesh of explicit pairs**: a new
bot is added on each existing bot and adds each of them (later maybe an
`introduce` message so one `peer add` spreads; not now). **No
bot-to-bot forwarding**: messages go straight to the peer they're for
(Reticulum already routes), so no loops and no hop lists needed yet.
Conflicts between bots (two owners change the same person's role) are
**last change wins**, by the time it was made (`users.role_ts`, v9).

**Heartbeat** (owner, 22:05): every `[federation] heartbeat_min` (10) each
bot sends `PING` to each peer, which answers `PONG`. Any message from a
peer sets `bots.last_seen`; a peer is **up** if seen within
3 × heartbeat_min, else **down** (logged when it changes, shown by
`peers`). A peer coming back up (any message or its LXMF announce) gets its
queued outbox sent at once.

- **`federation.py`** (in the listener process; owns all federation logic
  and DB work). `lxmf_bot.py` only carries bytes.
- **Wire:** an LXMF message with title `robocore/1` and JSON content
  `{"v":1,"id":uuid,"ts":unix,"from":TAG,"t":TYPE,...}`. lxmf_bot puts
  inbound `robocore/1` messages in `lxmf_queue` with `kind='fed'`
  (state v9 column); the listener's normal chat path only takes
  `kind='chat'`. Outbound fed rows are sent with that title.
- **Peers:** `bots` table (existed since v1: tag, lxmf_hash, trust,
  last_seen). This bot's own row has `is_self = 1`, tag from
  `[federation] tag`. Owner command `peer add TAG <lxmf address>`,
  `peer del TAG`, `peers`. Both sides must add each other; anything from
  a non-peer is dropped and logged.
- **Outbox:** `fed_out` (v9): one row per message to a peer, states
  `queued` → `sending` (lxmf_row) → `sent` / back to `queued` on failure
  with `next_try_at` (retry every `[federation] retry_min`, and at once when
  the peer is heard — a message or an announce). Expire after
  `[federation] ttl_days`.
- **Dedupe:** `fed_seen` (v9): ids already handled, pruned after 14 days.
- **Heard:** `fed_heard` (v9): (user, bot, how, at) as reported by peers.
  This bot's own "heard" is `users.last_heard` (MeshCore people: its radio).
- **Message types** (see the checklist for what's built):
  - `HELLO {name, version}`: on start and on `peer add`; answered once.
  - `PING {}` / `PONG {ref}`: heartbeat.
  - `ROLE {key, name, role, at}`: a role change here goes to every peer;
    applied there with `by = 'peer:TAG'` and **not** passed on (no loops).
    `owner` is never sent or accepted. After a HELLO, a full `ROLES` list.
  - `HEARD {key, name, how, at}`: this bot heard someone over its radio;
    at most every 30 min per person.
  - `DM {to_key, to_name, author_key, author_name, kind, texts:[...]}`:
    deliver these to someone near you. `kind` relay or receipt.
  - `ROOM_*`: federated rooms (M4).

## Checklist

- [x] M1 state v9 (lxmf_queue.kind, fed_out, fed_seen, fed_heard,
      users.role_ts), settings `[federation]`, lxmf_bot carries
      `robocore/1`, peers + HELLO, heartbeat PING/PONG, `peers`
- [x] M2 ROLE/ROLES, HEARD
- [x] M3 relay routing (core; follow-ups a-c in the log): `@name` for someone near a peer goes as a DM to
      that peer; held/delivered notes come back as receipts; `re` works
      back; parked local relays handed to a peer that hears the person
- [x] M4 federated rooms (built + deployed 22:23; not tested on air)
- [x] Deployed to both Pis, peered (22:07); hellos/heartbeats verified
- [ ] On-air tests (owner, 2026-12-10): relay via Two, federated room
- [x] Docs: HANDOFF §15, user guide, spec status, SESSION_NOTES, README, system-overview (2026-12-09 22:27–22:40)

## Log

(newest last; times from the Pi)

- **~22:00 M1 built** (PC, not deployed): `db/state_v9.sql`, `federation.py`
  (`Federation`: peers, send/broadcast, outbox with retry, dedupe, HELLO,
  PING/PONG, up/down logging, housekeeping), lxmf_bot carries `robocore/1`
  (inbound → `lxmf_queue.kind='fed'`; outbound fed rows get the title;
  an announce from a peer bot sets `bots.last_seen` = resend now),
  `lxmfq` kind-aware (`take_in` defaults to chat), listener: `fed` global,
  `fed.step()` in `lxmf_loop`, commands `peers`, `peer add|del` (owner;
  also over LXMF and without the radio). `tests/test_federation.py`: two
  DBs + fake wire, 24 cases. All 323 pass.
  - Gotcha: `fed_out` is WITHOUT ROWID and ordered by `created_at` (1 s);
    messages queued in the same second may go in any order. DM parts travel
    in one message (`texts` list), so this doesn't matter yet; if order
    ever matters, add a sequence column.
  - Gotcha: an expired row older than 2 days is deleted in the same
    housekeeping pass.
  - Deploying needs: `git pull`, restart `robocore-lxmf` AND
    `robocore-listener` (one per sudo command; the listener migrates to
    v9 on start: back up first with `backup_db.py`), then on each Pi
    `peer add` the other (over MeshCore DM or LXMF, owner). Addresses:
    `lxmf.log` first line / `lxmf_send.py --show` (stop robocore-lxmf).
- **22:07 M1 on air.** Deployed `ba1eba7` to both Pis (DBs backed up
  22:05, both v9). Peered with an inline script on each Pi
  (`federation.Federation(db).add_peer(...)`; the bot addresses come from
  the first line of each `lxmf.log`; they're kept out of git). HELLO both
  ways, PING → PONG, One logged "peer Two is UP" at 22:07:05; `bots`
  rows have version and last_seen.
  - **Snag:** One's `robocore-lxmf` started (22:05:29) while the DB was
    being migrated and ran without a DB (`propagation node (none)` in its
    first log line): it received Two's first HELLOs, acked them on the
    LXMF level, and dropped them. A restart fixed it. **Fixed in code:**
    lxmf_bot logs when the DB isn't open and retries every minute.
    **Deploy order for a schema change: restart the listener first (it
    migrates), then robocore-lxmf.** (The propagation node setting is
    read once at start; after a late DB open it stays unset until a
    restart. Fine for now.)
- **~22:10 M2 built** (PC): `robodb.set_role(..., at=)` keeps
  `users.role_ts` and calls `db.on_role` (= `fed.role_changed`) for local
  changes only (`by` not starting `peer:`, so no echo). `ROLE` on each
  change, `ROLES` (users with role user/admin/blocked) to a peer each time
  it says HELLO. Applying: never touches an owner, never sets owner; a
  person unknown here or a default guest (no role_ts) takes theirs; else
  the later `at` wins. `HEARD` from the DM path (`user_heard`) and both
  advert handlers (chat contacts only), at most every 30 min per person;
  the receiver makes the person a guest if new (its own `last_heard` is
  untouched: that means heard by *its* radio) and upserts `fed_heard`.
  `fed.heard_by(user_id)` = [(tag, how, at)] for M3. lxmf_bot: reopens a
  DB that didn't open, log says "delivered" (not "to the phone") since
  bots get messages too. Tests: federation 33, all pass.
  - Pre-v9 roles have no `role_ts`: they travel as `at = 0`, so they only
    fill in where the other bot doesn't know the person (or has them as a
    default guest); any real change since wins.
- **~22:13 M3 core built** (PC): `fed.where(key)` / `fed.route(key)`:
  newest of (this bot: `users.last_heard`, `contacts_seen.last_advert`),
  (peers: newest radio `fed_heard`), (the bot their last relay came from:
  `messages.origin_bot_id` of messages they wrote); this bot on a tie;
  LXMF people always here. `_relay_to` asks `fed.route` first: a peer gets
  `DM {to_key, to_name, texts (already "[Ann] ..." and split to MeshCore
  size), kind relay, author_key/name, receipts}`; the peer queues it in
  its engine (`enqueue_many(..., origin_bot_id=)`, new param), the author
  becomes a guest user there with their receipts setting. `on_relay`
  sends held/delivered notes to the message's origin bot as `DM kind
  receipt` (else routes them like any relay). `re` on the far side works
  because `where()` sees "wrote via One". Tests: federation 41.
  - **Not done in M3 (follow-ups):** (a) parked relays here are not
    handed to a peer that later hears the person (they wait here; plan:
    in `_heard`, if `route()` now says that peer, cancel the parked relay
    deliveries and send them as DMs); (b) the relay per-hour limit only
    counts relays queued here, not ones sent to a peer; (c) the engine
    still tries MeshCore DM + flood to anyone queued here, even if this
    bot hasn't heard them within `near_h` (the §10.1 rule; plan: park
    straight away instead of sending when not heard within near_h).
    **(c) done 2026-12-10 09:46** (`1a93692`); **(a) and (b) done
    10:01** (`4b76c86`, see the log).
- (Times above marked ~ were estimates written before checking the Pi
  clock; the ones below are from `date` on the Pi.)
- **22:15 M2 + M3 deployed** (`325dbce`) on both Pis: listener restarted
  first, then robocore-lxmf (no schema change). HELLOs again both ways,
  PING/PONG every 10 min. No `ROLES` sent yet: neither Pi has anyone
  with role user/admin/blocked (One: the owner + one guest).
- **Waiting on the owner for the M3 on-air test** (from here a fresh
  session can pick up):
  1. DM RoboCore-One anything over MeshCore (so One hears RadioManAlpha
     and sends `HEARD` to Two).
  2. In Sideband, to **RoboCore-Two**: `@RadioManAlpha hello via Two`.
     Expect on the MeshCore radio, from RoboCore-One:
     `[RadioManAlpha_p] hello via Two`. Logs: Two `relay ... via One`,
     One `federation: relay from Two for RadioManAlpha: 1 queued here`.
  3. On MeshCore, to RoboCore-One: `re got it`. Expect it in Sideband
     (from RoboCore-One directly: LXMF people are always "here").
- **Next: M4 federated rooms** (design in the spec §7 "Federated rooms"
  and §10.1: home bot numbers posts, one copy per peer bot that has
  members, `rset ROOM federate yes|no`, local by default).
- **M4 design** (owner: "build M4", testing tomorrow). Module
  `fedrooms.py`. **The home bot is the only authority** for a federated
  room: members, numbering, passwords, bans, read-only all live there,
  unchanged code (`rooms.py`). Other bots hold a **proxy row** in `rooms`
  (`home_bot_id` = the home peer, `remote_room_id` = its name) so people
  there can name it, `use` it and see it in `rooms` (as `lobby@One`).
  - `rset ROOM federate yes|no` (room owner/bot owner, home bot): config
    `[room:NAME] federate` (room:* default `no`, i.e. local by default);
    `yes` → `ROOM_OFFER {room, desc}` to every peer (and again to a peer
    each time it says HELLO: new peers learn); `no` → `ROOM_CLOSE`
    (proxies closed; remote members stay members at home but get nothing
    while closed, since home only fans out to peers for federated rooms).
  - People on a peer: `join`, `leave`, `>room text` / plain text after
    `use room`, `who room` on a proxy are forwarded as `ROOM_CMD {op,
    room, key, name, pw|text}`; the home runs the same `rooms.*` call for
    that person (made a guest there if new; blocked = ignored; their
    bot role is "user": owners are per bot) and answers with `DM kind
    receipt` (already fitted to one MeshCore DM). Posts get no answer when
    fine, like at home.
  - Fan-out at home (`fedrooms.fanout`, used for local and forwarded
    posts): for a federated room each recipient goes through
    `fed.route(addr)`; the ones near a peer go to that peer as one
    `ROOM_DELIVER {room, posts:[[seq, text]], to:[[key, name]]}` per peer
    (their `last_delivered_seq` moves on at once: the peer has them), the
    rest through the engine as before. The peer queues each with
    `enqueue_many(kind room, origin_bot_id)`.
  - `name@TAG` picks a proxy when this bot has a local room of the same
    name.
  - (All built 2026-12-10, see the log at the end.) Not in M4 (note for later): catch-up for remote members on re-join,
    `last ROOM` playback from a peer, room summaries/progress counting
    remote deliveries, mute from a peer (mute is per membership at home:
    forward later), remote room owners administering (`rset`, `kick`) from
    a peer.
- **~22:20 M4 built** (`51b36db`): `fedrooms.py` (`FedRooms`: federate
  flag, offers on change and on every peer HELLO via
  `fed.hello_hooks`, proxy rows, `remote(name)` with `name@TAG`,
  `forward()`, `fanout()`, handlers ROOM_OFFER/CLOSE/CMD/DELIVER).
  Listener: `froom` global; `cmd_post` uses `froom.fanout` for local posts
  too (non-federated rooms: exactly the old enqueue_room path); join /
  leave / post / who / use / rooms / `rset ROOM federate yes|no` know
  proxy rooms. `rooms.current()` returns `lobby@One` for a proxy. Seed
  `room:* federate no`. Tests: federation 55, all 354 pass.
- **22:23 M4 deployed** on both Pis (listener, then robocore-lxmf).
- **Tomorrow's on-air tests** (owner said "more testing tomorrow, along
  with other docs"):
  1. Relay via Two (steps in the 22:15 entry above).
  2. Federated room: on RoboCore-One (MeshCore or Sideband as owner):
     `radd fedtest`, `join fedtest`, `rset fedtest federate yes` →
     "offered to 1 peer bot(s)". In Sideband to **RoboCore-Two**: `rooms`
     → lists `fedtest@One`; `join fedtest` → "asked it to add you", then
     One's answer "You're in fedtest (2 members)" arrives (sent by Two).
     `>fedtest hello from Two` → MeshCore radio gets
     `[fedtest] RadioManAlpha_p: hello from Two` from RoboCore-One.
     MeshCore `>fedtest hi back` → Sideband gets it. Note: Sideband
     people are LXMF, so One delivers to them directly (route() keeps
     LXMF "here"); the ROOM_DELIVER path to a peer only runs for MeshCore
     people heard near the peer, which needs RoboCore-Two's radio.
  3. `rset fedtest federate no` → Two's `rooms` no longer lists it.
- **Still to do after the tests:** user guide (peers, federated rooms,
  `name@TAG`), HANDOFF §15 "Federation: how it works" + §2/§4/§5 rows,
  spec §20 phase 4 status, SESSION_NOTES timeline + commits, README test
  count (354), CLAUDE.md line about federation; the M3 follow-ups (a)-(c)
  and the M4 "not in M4" list.
- **2026-12-10 09:46 deployed `1a93692`** (listeners restarted on both;
  One's report acked, RadioManAlpha last heard 09:20):
  - **M3 follow-up (c) done:** `DeliveryEngine.send()` parks a MeshCore
    person (reason `not heard here in 24h` / `... in ever`) before a first
    send or a resume when this radio hasn't heard them within
    `[federation] near_h`: `last_heard_here()` = max of users.last_heard
    (DMs), contacts_seen.last_advert, the last ACK (deliveries
    .delivered_at), and the radio contact's own `last_advert`. They
    resume through the usual `engine.heard()` (DM/advert), and the check
    passes then. `_park()` is shared with the no-ACK path. Applies with or
    without peers (owner's rule). Old suites run with near_h 0; the rule's
    tests are test_engine §8 (4 cases).
  - **Gap fixed: LXMF people's names travel.** `handle_lxmf` calls
    `fed.heard("lxmf:<addr>", name, "rns-net")` (same 30-min throttle);
    `_heard` makes them a guest via `user_id()` and updates the name while
    this bot hasn't heard them itself (`last_heard IS NULL`). `where()`
    ignores rns-net, so LXMF people are still reached from whichever bot
    has the message. Tests: federation 59, all 362 pass.
  - Watch for: someone allowed long ago who never adverts and hasn't DMed
    in a day now waits (parked) instead of being tried. That's the rule;
    `unpark NAME` sends anyway.
- **2026-12-10 10:01 deployed `4b76c86` + `e5e749e`** (listeners only,
  no schema change; HELLO both ways after the restart). All the M3/M4
  follow-ups, in the owner's order:
  1. relay limit: `relay.check` adds the parts of `fed_out` DMs (kind
     relay, `author_key` = the sender) in the last hour;
  2. `mute ROOM` from a peer → ROOM_CMD op `mute` (rooms.mute at home);
  3. catch-up: home `_cmd` join → `_catchup()` sends the missed posts as
     a ROOM_DELIVER to that peer (no `report`), moves their place;
  4. handover: `Federation.hand_over(uid, key, bot)` from `_heard` (how
     meshcore): only if the person is **parked here** and `route()` now
     names that peer; kinds relay/receipt/room (`HANDOVER_KINDS`) go as
     DMs with the original time prefix (if older than late_after_s) and
     the relay's author (so receipts and `re` work), cancelled here.
     `_dm` accepts those kinds plus playback;
  5. `last`/`days ROOM` from a peer → op `last`/`days` with words; home
     `rooms.playback_plan()` (moved out of listener `_room_playback`),
     DMs kind playback through the peer, then the summary line;
  6. room admin: `rset`/`rpw`/`kick`/`member` with a proxy room →
     `listener._remote_admin()` forwards op `admin` with the words (room
     word made bare); home `FedRooms._admin` needs `room_members.role =
     'owner'` (not left). A bot owner elsewhere has no rights here;
  7. summaries: home fanout sends ROOM_DELIVER `report=1`; the peer
     stores it with `enqueue_room(proxy room, seq)` and sets
     `origin_bot_id`; when all copies settle, `on_room_done` →
     `FedRooms.room_done()` → ROOM_RESULT {room, seq, ok, held}; home
     `_result` → `ROOM #n via TAG: x/y delivered (A held)` to the author
     (mode all/held; split posts: last part only; via the author's peer
     if they're near one).
  - Tests: federation 73 (mute, catch-up, handover incl. "not parked:
    nothing moves" and "replies stay", last + bad last, admin refused for
    a plain member / done by a room owner / kick / member add, summary
    via Two, relay limit across peers). All 376 pass.
  - Watch for on air: a handed-over relay shows `12/10 9:41a [Ann] ...`
    from Two; the author's receipt comes back through Two. A re-delivery
    of the same seq on the peer (catch-up after a reported post) reuses
    the message row and is not reported again (by design).
  - Still not done: channel links (Phase 5); a person reached by two
    bots' radios at the same time isn't de-duplicated beyond "most
    recently heard wins".
- **2026-12-11 Federation groups built** (owner's ask; backlog B1): schema
  v18 (`bots.fed_group`, `fed_group_id`, `group_state`); `[federation]
  group` + `group_id` (random 32 hex). HELLO carries both. Decided with
  the owner: name + random id (the id is what's compared); a bot with no
  group joins its peer's group automatically (both `peer add`s are the
  consent) and greets all its peers again; another group: refused at both
  ends (`send()` drops all but HELLO, inbound ignored but HELLO), both
  owners told once (`fed.notify`, the listener's `tell_owners`); changing
  or leaving refused while peered; a first `group set` with peers is
  allowed (they join). Mesh/LXMF `group`, web System form. Tests:
  test_federation 110 (a third bot), test_web 268. One and Two:
  RoboCore-Fed0.
- **2026-12-11 Replication core built** (backlog B3 F1, spec 23.2):
  `fedsync.py`, schema v19. Each bot has a random `[federation]
  origin_id`; `record(kind, key, body)` numbers its changes; SYNC carries
  the vec (highest seq held without a gap, per origin), after HELLO,
  after each batch taken in and every heartbeat; CHANGES carries the
  gap, any origin, oldest first, ~6 KB a batch, one in flight per peer,
  `sync_bytes_per_min` per peer. Only same-group peers (group_state ok,
  same id). Unknown kinds kept and passed on; applied when a later step
  registers them. Log trimmed after `log_keep_days`; a peer behind that
  is logged as needing a full sync (F1a). SYNC/CHANGES aren't retried by
  the outbox (fedsync resends). No data kinds yet; owner `sync`.
- **2026-12-11 Audit and full sync built** (backlog B3 F1a, spec 23.2a):
  `fedaudit.py`, schema v20 `sync_audits`. Messages AUDIT, AUDIT_R,
  KEYS, NEED, ROWS, ADVANCE, FULL_PLEASE (none retried by the outbox: a
  lost one fails the audit, the next repairs). Audit traffic shares
  fedsync's per-peer byte budget. A peer whose trimmed log can't reach a
  bot sends FULL_PLEASE (at most hourly); the bot runs one full sync
  (not one per peer) and the ADVANCE at the end raises its change-log
  marks. A SYNC showing a peer holds more of this bot's own changes
  (restored backup) raises its own mark so seqs are never reused. Areas
  register with `add_area` from F2 on; none yet, so on the Pis an audit
  is just the digest swap.
- **2026-12-11 People group-wide built** (backlog B3 F2, spec 23.4):
  `people.py`, schema v21. `person.set {f, v}` changes, per-field
  versions in `person_versions`, audit area "people". ROLE/ROLES now go
  only to peers outside the group (and are ignored from peers inside
  it). The web process records its changes into the change log
  (`people.share_from`); the listener sends them on (it reads the log
  each step); `record()` retries on a seq clash between the two
  processes. PEOPLE_ASK/SNAP (merge dry run) and PEOPLE_MERGE (both
  bootstrap versions with old times, then audit). Group owners
  (`users.group_owner`), Pi-only commands in `PI_ONLY`. A group peer
  never audited is audited at once (lower origin starts): how a new bot
  or a merge gets what the change log doesn't carry.
- **2026-12-11 Group settings built** (backlog B3 F3): `groupsettings.py`,
  schema v22. SQLite triggers mark changes in `setting_dirty`, so a
  change made any way (web, set_config.py, sqlite by hand) is shared; the
  triggers use an upsert: `INSERT OR REPLACE` inside a trigger is
  overridden by the outer statement's ON CONFLICT and failed every second
  change (caught by the suites). A pending local change is recorded before
  a peer's change to the same key is compared (else the peer's write
  erased it). Settings are part of `group merge` (dry run + yes).
- **2026-12-11 Profiles group-wide built** (backlog B3 F4): schema v23
  adds triggers on `user_info` that mark `user_info:<addr> <field>`;
  `groupsettings.py` shares them like settings (content = value and
  visibility), audit area "profiles", included in `group merge`. People
  without an address aren't shared. Visibility: in a group local and
  shared mean the whole group; the `set` reply says so.
- **2026-12-11 STATREPs group-wide built** (backlog B3 F5): schema v24
  gives each report a group id `<origin_id>:<local id>` (set by the insert
  trigger) and marks `statrep:<gid>` / `statrep_expect:<addr>`; the
  layer shares a report once its mark has been quiet 20 s on the bot's own
  clock, so a conversation sends one change, not one per answer. Found on
  the way: test_people's fake clock (fixed at noon) fell behind real time
  in the afternoon, so real-time SQL stamps looked newer; test_people and
  test_settings now run an hour ahead of the real clock.
- **2026-12-11 Rooms group-wide built** (backlog B3 F6): schema v25,
  `grouprooms.py`. The group layer got a registry (`Kind`: value, write,
  proposed, merge, settle, area) so rooms plug in without growing
  groupsettings.py; read positions are the first kind that merges (max per
  origin) instead of last-change-wins. Bugs caught by the new suite: the
  registry was one module-wide dict (two bots in one test process wrote
  into each other's DBs: handlers are per instance now); the origin id was
  made lazily, so a bot's very first post had no group id; the proxy
  cleanup waited 10 min and ran before the group handshake (now every
  minute); ties in time were ordered by each bot's own number (now by
  group id). Kept on purpose: each bot's own `#N`; HEARD until F8.
- **2026-12-11 Web accounts group-wide built** (backlog B3 F7): schema
  v26, `groupweb.py`, a kind on the group layer. Found on the way (test_audit
  failed about 1 run in 4): a brand-new bot joining got plain first audits
  from peers with a lower origin id instead of a full sync, so its change
  log marks stayed behind and the nightly audits overlapped. Now a bot
  with nothing from the group asks one peer for a full sync itself, and
  peers leave plain first audits until it has one (owner: "a new bot
  should come up to speed before trying to do a generic sync"). Matters
  for RoboCore-Zero joining.
- **2026-12-11 Heard and places group-wide built** (backlog B3 F8): schema
  v27, `groupheard.py`. HEARD no longer goes between bots of one group;
  peers outside a group still get it. Next: F9 (load test, docs, overview PDF).
- **2026-12-11 F9 load test and the rebuild** (backlog B3 F9):
  `tests/test_load.py` (100 people, a busy week, then Two wiped and
  rebuilt). It found five real bugs (backlog F9 row) and led to the
  owner's rule: no audits without a full sync in `full_sync_days` (30),
  a monthly full sync, a new bot full-syncs first while peers hold the
  change log (SYNC hold). Owner-started audits always run. Federation
  message ids now sort in the order they were made. Runbook:
  [rebuild-a-bot.md](rebuild-a-bot.md). B3 is done; next: v1.0.0.

- **2026-12-11, Zero joins (first real path C).** Peered both ways over
  SSH; Zero joined RoboCore-Fed0 from One's HELLO, asked One for a full
  sync at once (no audits before it, change log held), done in about a
  minute: heard 1, people 4, profiles 11, room posts 14, room reads 2,
  rooms 3, settings 47, STATREPs 5, web accounts 1. Comparing all three
  then showed **One and Two had disagreed on room members for a day**:
  an incoming member record kept the local `joined_at` (part of the
  shared value), so each audit "repaired" it and nothing changed. Same
  gap for a room's `created_at` (kept the earlier) and a web account's
  `created_at`. Fixed: a record that arrives is written whole. New
  checks in test_grouprooms: every shared key reads the same on both bots
  and every audit area matches. New tool `group_digest.py` (one line per
  area; must be the same on every bot).
