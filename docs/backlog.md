# RoboCore backlog

Things the owner has asked for or agreed to that aren't built yet. Each
item says why it's wanted, what "done" looks like, and what to decide
first. Newest asks at the top of each section. When an item is built,
move it to "Done" with the commit, and note it in SESSION_NOTES.md.

Bigger designs stay in [robocore-spec.md](robocore-spec.md); this list
points to them.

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
- **Explainer video** (2026-12-10): `video/` (not committed) has a
  15-second sample; more later.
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
