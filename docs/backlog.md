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

**What to build**

1. **Data.** Each bot has one group name, e.g. `[federation] group`
   (settable, logged). Empty = not in a group yet. Rules for the name:
   1-20 letters, digits, `-` or `_`, compared without case.
   - Decide: should the group also have an id that can't be guessed
     (e.g. a random value made when the group is created), so two groups
     that happen to pick the same name aren't confused? Recommended: yes,
     a name for people plus an id made by the first bot.
2. **Handshake.** HELLO (and its answer) carries the sender's group
   (name + id).
   - Both bots in the same group: peering goes ahead as now.
   - The new bot has no group yet: it joins the other's group (it takes
     the name and id) and logs it. Decide: automatic, or does the new
     bot's owner have to confirm first?
   - Different groups: refused at both ends. Each owner is told why
     ("Three is in group X; this bot is in group Y"), and it's logged.
     Nothing is shared: no HEARD, rooms, places, roles.
   - A peer that was peered before this feature (no group in its HELLO):
     treat as the same group until both bots have the update, then
     enforce. Decide how long that grace lasts.
3. **Changing group.** Changing a bot's group while it has peers must
   say what happens (peers in the old group are dropped, or the change
   is refused until `peer del` is done). Recommended: refuse while
   peers exist and say which ones.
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

## B2. Test tiers: regression vs full — asked 2026-12-11

**Why:** the suites (887 cases, 14 suites, ~20 minutes on the PC) are
too slow to run for every small change. Small deploys should run a
quick regression set; the full run happens less often, or when asked.

**What to build**

1. **Tag the cases.** Each case (or each suite section) is marked
   `regression` (fast, covers the main paths and past bugs) or `full`
   (everything else: slow waits, load, edge cases).
   - Decide: tag per case (`ok(..., tier="full")`) or per section/suite.
     Recommended: per section, with a few per-case exceptions; the
     slow sections (waits of seconds, federation load) are `full`.
   - Target: regression under ~3 minutes.
   - Every bug the owner found on air gets a regression case (e.g. the
     2026-12-11 `where RadioManAlpha` on Two answering with
     RadioManAlpha_p).
2. **Runner.** `python tests/run_tests.py` = regression (the default);
   `--full` = everything; keep running one suite by name. The last line
   says which tier ran: `412/412 regression cases passed in 14 suites`.
3. **Automation.** The normal workflow (CLAUDE.md, "code change") runs
   regression before a small deploy; full before a schema change, a
   federation change, a release, or when the owner asks. Write that
   rule into CLAUDE.md and HANDOFF.
4. **Docs:** testing-guide.md (tiers, commands, counts per tier, times,
   table columns per tier), README, HANDOFF.

---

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

(move items here with the commit)
