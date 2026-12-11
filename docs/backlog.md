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
| **F1** | **Replication core** (schema v19): `changes` (origin, seq, at, kind, key, body), per-origin high-water marks, apply-once; CHANGES (batches) and the vector in HELLO; catch-up from any peer for any origin, oldest first, byte budget per peer; only same-group peers. A test kind only, no real data yet. | tests: 3 bots; one off for 10 days catches up; a One-Three link down while both reach Two; duplicates ignored; budget respected; a peer in another group gets nothing |
| **F1a** | **Audit and full sync** (owner, 2026-12-11; spec 23.2a): change log trimmed to `[federation] log_keep_days` (~30); "too far behind" detected; per-area digests, 256 buckets, (key, version) diff, both-ways repair with the 23.3 rules; full sync for a new bot; nightly digest audit + weekly bucket audit, quiet unless a repair fails or is big; `sync audit [PEER]`, `sync full PEER`; web System shows the last audit per area and peer. | tests: a bot restored from a 2-month-old backup; a brand-new bot brought up; a record changed by hand (same version) caught and fixed; posts past their keep not compared; in-flight changes not flagged |
| **F2** | **People and owners:** users by key, name/alias, `share`, `receipts`, roles (replaces ROLE/ROLES), tags; the **group owner** role (first ones set by hand on start; only a group owner names another); Pi owners stay `[bot] allowed_senders`. **One-time merge** of One and Two (match by key or LXMF address; never by id; RadioManAlpha and RadioManAlpha_p stay two people). | a role/tag set on One shows on Two; a group owner can use owner commands on both bots; merge dry-run report first, owner OKs it |
| **F3** | **Group settings:** a list of which `config` topics are group-wide (statrep, profile fields, room defaults, places/STATREP sharing) vs per bot; group-wide ones replicate (last change wins) and the web Settings page shows which is which. | set a STATREP question on One, asked on Two |
| **F4** | **Profiles:** `user_info` per field (last change wins), `profile_fields`. | `set FIELD` on One, `whois` on Two |
| **F5** | **STATREPs:** filed STATREPs replicate whole (`origin:seq` id); `statreps`, `statrep NAME`, the web matrix and reports see everyone's; `statrep call`, expected reporters group-wide; question sessions stay local. | file on Two from Sideband, `statrep RadioManAlpha_p` on One (the 2026-12-11 case) |
| **F6** | **Rooms, group-wide:** posts with `origin:seq` ids in time order; read positions as per-origin highs, merged by max; membership, bans, passwords, flags; exactly one bot delivers to a person (route()); migrate today's fedrooms once; retire ROOM_OFFER/CMD/DELIVER. | post via One and via Two while their link is cut, reconnect: both see both in order; read on One, `last` on Two shows nothing twice; load check with a few hundred posts |
| **F7** | **Web accounts:** account row replicates (hash, state, lock); sessions/trusted/codes stay per site. | log in on One's pages and on Two's with the same password; a password change on one works on the other |
| **F8** | **Heard and places onto the layer;** retire HEARD; `share_places` becomes a group setting (with the per-peer switch kept if still wanted). | `where` on Two after an advert heard by One |
| **F9** | **Load and docs:** simulate 100 people and a busy week (bytes per day, catch-up of a new bot, time on a Pi Zero); system-overview and the overview PDF, user guide, HANDOFF, federation-build log, owner-tests rows. | numbers written down; owner-tests rows ticked on the air |

Open while building (decide when we get there): how long tombstones are
kept; post retention per room for catch-up of a new bot; whether a Pi
owner can veto a group setting on their own bot.

---

## B4. Tests for what changed — asked 2026-12-11

**Why:** F0 touched the clock, the listener's status and check_live, but
every suite ran (owner: "there are many areas that we did not touch").

**Build:** `python tests/run_tests.py --changed` runs only the suites
that cover the files changed since the last commit on `main` (or since
`--since REF`): each suite lists the modules it exercises (read from its
imports, plus a `COVERS = [...]` line where that isn't enough, e.g.
web pages, `check_live.sh`, seed settings); a change to a module runs
every suite that covers it; a change to a shared core (robodb, db/
schema, delivery, the runner) runs everything. It prints which suites it
picked and why. The regression/full tiers still apply inside them.
**Rule meanwhile** (CLAUDE.md): while building, run the suites for the
area touched (`run_tests.py clock places`); the whole regression tier
before a deploy that touches shared code; `--full` per B2's rule.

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
- **Radio and phone stay two people** (owner's decision, 2026-12-11):
  RadioManAlpha and RadioManAlpha_p are separate on purpose. Don't link
  them unless the owner asks.
- **Federation weak spots** (2026-12-10): sliding window, order of
  messages after a failed send, a load test.
- **Combined "held" note** (offered 2026-12-10, not chosen): one note
  when several relays to a parked person are delivered.
- **Explainer / training videos** (2026-12-10): `video/sample_relay.py`
  has a 15-second sample; the look to keep is written down in
  [video-style.md](video-style.md) (owner liked it, 2026-12-11). More later.
- **Cloud backups to Mega**: [cloud-backup-plan.md](cloud-backup-plan.md).
- **Spec §22** web screens/profiles not yet built: see the spec.

## Done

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
