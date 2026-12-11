# RoboCore backlog

Things the owner has asked for or agreed to that aren't built yet. Each
item says why it's wanted, what "done" looks like, and what to decide
first. Newest asks at the top of each section. When an item is built,
move it to "Done" with the commit, and note it in SESSION_NOTES.md.

Bigger designs stay in [robocore-spec.md](robocore-spec.md); this list
points to them.

---

## B1. Federation groups (named) — asked 2026-12-11

**Why:** every bot should know which federation it belongs to. A bot
that already belongs to one group must not be able to join another.
The owner expects to use the group name for more later (shared rooms,
STATREPs and places per group, web pages, naming like `Bob@group`).

**Decided with the owner, 2026-12-11**

- **Name + random id.** The group has a name people see and a random id
  the first bot makes. The handshake compares the id, so two groups
  that pick the same name stay apart. A bot joins by peering with a
  member, never by typing the name alone.
- **Joining is automatic.** A bot with no group that peers with a
  member (both owners have done `peer add`, which is the consent) takes
  the group's name and id, logs it and tells its owner.
- **Changing group is refused while the bot has peers**; the answer
  names the peers to `peer del` first. Setting a group on a bot that
  has none yet is allowed with peers: its peers that have no group
  join it as above (this is how One and Two start).
- **One and Two's group name:** the owner will give it (pending). It
  goes in the bots' settings, not in git.
- Old peers with no group in their HELLO (before the update): One and
  Two get the update together, so no grace period is needed; a peer
  with no group is treated like a new bot (it joins).

**What to build**

1. **Data.** Each bot has one group name, e.g. `[federation] group`
   (settable, logged). Empty = not in a group yet. Rules for the name:
   1-20 letters, digits, `-` or `_`, compared without case. Plus the
   random group id (decided above).
2. **Handshake.** HELLO (and its answer) carries the sender's group
   (name + id).
   - Both bots in the same group: peering goes ahead as now.
   - The new bot has no group yet: it joins the other's group (it takes
     the name and id), logs it and tells its owner (decided: automatic).
   - Different groups: refused at both ends. Each owner is told why
     ("Three is in group X; this bot is in group Y"), and it's logged.
     Nothing is shared: no HEARD, rooms, places, roles.
   - A peer with no group in its HELLO (not updated, or new): treated
     like a new bot (decided: no grace period).
3. **Changing group.** Refused while the bot has peers, naming them
   (decided). Setting a first group with peers is allowed.
4. **Owner pages (web).** Show the group on the federation/peers page,
   with each peer's group and whether it matches. Owners can set it
   there (same rules as the mesh command; logged with who did it).
5. **Mesh/LXMF command.** e.g. `group` (show) and `group set NAME`
   (owner). Add to the command reference PDF.
6. **Tests** (test_federation): same group peers; empty group joins;
   different groups refused at both ends with the right notes; old peer
   with no group; group change with peers refused; web set logged;
   the name rules.
7. **Docs:** federation-build.md (design + log), system-overview §4b,
   user-guide (owners), HANDOFF settings, owner-tests rows (two bots on
   air, then a third bot set to a different group should be refused).
8. **On air:** set One and Two to the same group name; check they stay
   peered after both have the update.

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

- **B2. Test tiers** (asked 2026-12-11, built 2026-12-11): `tests/tier.py`;
  `run_tests.py` runs the regression tier by default, `--full` for
  everything; the total line names the tier and the time, and says what
  was left out. First full-only cases: test_engine 3-4 (~20 s of ACK
  timeouts). Also found that test_places spent 120 s waiting for
  Sideband deliveries that can't go in a test (fixed: 133 s -> 13 s).
  Regression 884 cases ~2 min, full 887 ~2½ min (was ~4½ min). Rule in
  CLAUDE.md step 1; testing-guide "Tiers". Commit: see SESSION_NOTES.
