# Real-world tests: the master list

Everything here passes the automated tests (`python tests/run_tests.py`, `--full` for every case:
fake radios, throwaway databases) but **still has to be tried for real**:
on the air, from Sideband, in a browser, or across a restart. This is the
one list of those. When something new is built and only tested by the
suites, it gets a row here; when a row is done, tick it and tell the
assistant, who records it in HANDOFF.md and SESSION_NOTES.md.

## At a glance

| § | Area | Needs | State (2026-12-10) |
|---|---|---|---|
| 0–1 | Start, `allow` a second person | you + **Bob** (a 2nd MeshCore radio) | not done |
| 2 | Relays, away and back, receipts | you + Bob | parking and playback seen on air with you alone; with Bob not done |
| 2 | Long relays and room posts in parts (Sideband ⇄ MeshCore) | you (radio + Sideband) | not done |
| 3 | Rooms with a second person | you + Bob | rooms seen on air with your radio + Sideband (lxtest); with Bob not done |
| 4 | Channel membership, Geeks, `verify` | you + Bob, Geeks on both | not done |
| 5, 5b | Playback, profiles, `unpark`, contacts | you (Bob for one row) | partly (`last`, `describe`, `info` done) |
| 6 | Restarts, power cut, backups | you + the assistant | backups running nightly; power cut not done |
| 7 | STATREPs over the mesh and the call | you (+ Bob) | not done (web STATREPs verified) |
| 8 | Web pages at home | you | sign-in, profile, STATREP, owner pages done; a few owner actions not |
| 9 | Web pages from the internet | you, phone off Wi-Fi | sign-in and owner pages done; a member account and limits not |
| 10 | Talk on the web | you (+ Bob) | room post and #test post done; join/leave, shared-room copy not |
| 11 | Federation, Sideband via Two | you (Sideband) | peers, shared room, relays held and delivered across bots, receipts done; follow-ups not |
| 12 | RoboCore-Two's radio arrives | you + Two's radio (+ Bob) | waiting for the radio |
| 13 | The home network link and recovery | you + the assistant | link verified; fall-back not |
| 14 | Places, airtime, expiry notices, radio-gone alert | you (+ Bob) | advert positions done; the rest not |
| 15 | `where` from you, location sharing (spec 26) | you (radio + Sideband) | built 2026-12-12; not tried on air |
| 16 | `statreps` with coloured balls by radio | you (radio + Sideband) | built 2026-12-12; not tried on air |
| 17 | STATREP alerts to the `statreps` room (spec 27) | you (radio + Sideband) | built 2026-12-12; not tried on air |
| 18 | Morning health report on Sideband (spec 28) | you (Sideband) | built 2026-12-13; sample sent |

How to use this list:

- Send exactly what's in **Send**, from whoever is named.
- Check against **Expect**. The wording can differ slightly; what matters
  is the meaning.
- Tick the box, or note what happened instead. A note like "nothing came"
  or "got X instead" with the time is enough: the assistant can find it
  in the logs (`./show_history.py -d 1`, `./show_queue.py --done 20`).
- "Off" means radio off or out of range for the time given; "back" means
  switch it on and send an **advert** from the app.

Times: a parked person is noticed after about 90 s without ACKs (30 s
retry, 30 s flood, 30 s give up). Wait 2 minutes after switching a radio
off before sending to it.

---

## 0. Before you start (you, alone)

| ✓ | Send | Expect |
|---|---|---|
| [ ] | `ping` | `pong (...)` |
| [ ] | `queue` | `Queue empty: nothing waiting.` or a short list; nobody stuck |
| [ ] | `rooms` | `No rooms yet.` |

Have Bob advert so the bot hears him (he shows in the bot's contacts).

## 1. Letting Bob in

| ✓ | Who | Send | Expect |
|---|---|---|---|
| [ ] | Bob | `ping` | nothing: he's a guest. `info` *does* get an answer |
| [ ] | you | `allow Bob` | **two** DMs: `Bob (xxxxxxxx) allowed: ping, temp, ... me, fields` then `set, clear, ... stop, help` |
| [ ] | Bob | (wait ~5 s) | `Hi Bob, you can now use RoboCore-One. Send help for commands, info for channels.` |
| [ ] | Bob | `help` | his command list and usage hints (two or three DMs) |
| [ ] | you | `perms Bob` | his list |

## 2. Relay: messaging through the bot

| ✓ | Who | Send | Expect |
|---|---|---|---|
| [ ] | you | `@Bob hello from the bot` | you: **no reply** (just the ✓). Bob: `[RadioManAlpha] hello from the bot` |
| [ ] | Bob | `re got it` | you: `[Bob] got it` |
| [ ] | Bob | `@RadioManAlpha second test` | you: `[Bob] second test` |
| [ ] | you | `@Nobody hi` | `I don't know 'Nobody'...` |
| [ ] | you | `receipts on`, then `@Bob with receipt` | Bob gets it; you get `Delivered to Bob 4:12p: with receipt` |
| [ ] | you | `receipts off` | `Receipts off.` |

**Away and back** (the important one):

| ✓ | Who | Do / send | Expect |
|---|---|---|---|
| [ ] | Bob | radio **off**; wait 2 min | |
| [ ] | you | `@Bob first while away` | after ~90 s: `Bob is away: your message waits and goes when they're heard (up to 7 days).` |
| [ ] | you | `@Bob second while away` | **no** second "away" note |
| [ ] | you | `queue` | Bob listed as parked with 2 waiting |
| [ ] | Bob | wait **6+ minutes**, radio **on**, send an **advert** (not a DM) | Bob gets both, in order, each starting with the time you sent it: `12/9 4:20p [RadioManAlpha] first while away` |
| [ ] | you | | `Delivered to Bob 4:27p (was held): first while away` |

This also proves an **advert** resumes delivery (only DMs had been tried)
and the **late time prefix** on air.

**Long relays, Sideband → MeshCore** (to test later; built 2026-12-09 21:30,
passes the fake-radio tests, not yet seen on air):

| ✓ | Who | Send | Expect |
|---|---|---|---|
| [ ] | you, in Sideband | `@RadioManAlpha` + 3–4 sentences (~300–500 characters) | on the MeshCore radio: `[RadioManAlpha_p] ... (1/3)`, `(2/3)`, `(3/3)` in order, no words lost or cut mid-word |
| [ ] | you, in Sideband | `receipts on`, then another long `@RadioManAlpha ...` | Sideband gets **one** `Delivered to RadioManAlpha ... (N parts): <start of the message>` |
| [ ] | you, in Sideband | `@RadioManAlpha` + ~700 characters | `Too long: ... at most 4 parts ... Not sent.` |
| [ ] | you, MeshCore | `@RadioManAlpha_p` + a full-length DM | arrives in Sideband as **one** message (no parts to LXMF people) |
| [ ] | you | Sideband **off** (or out of reach), then `@RadioManAlpha_p hi` from MeshCore; wait ~2 min; Sideband on, let it announce | after the announce, Sideband gets `12/9 ... [RadioManAlpha] hi`; you get the held/delivered notes (direct only, nothing via the node) |
| [ ] | you, in Sideband | `>lxtest` + 3–4 sentences (room with your MeshCore radio in it) | MeshCore radio: `[lxtest] RadioManAlpha_p: ... (1/3)` … `(3/3)` in order; `last lxtest 5` shows them as separate posts |

## 3. Rooms

| ✓ | Who | Send | Expect |
|---|---|---|---|
| [ ] | you | `radd lobby` | `Room lobby created; you're its owner...` |
| [ ] | Bob | `rooms` | `Rooms: lobby (1). * = yours. join NAME` |
| [ ] | Bob | `join lobby` | `You're in lobby (2 members)...` |
| [ ] | Bob | `>lobby hello room` | Bob: no reply. You: `[lobby] Bob: hello room` |
| [ ] | you | `>lobby hi Bob` | Bob: `[lobby] RadioManAlpha: hi Bob` |
| [ ] | Bob | `use lobby`, then `just typing` | you: `[lobby] Bob: just typing` |
| [ ] | Bob | `ping` | `pong...` (commands still work) |
| [ ] | Bob | `use -` | `No current room...` |
| [ ] | Bob | `who lobby` | `lobby (2): RadioManAlpha (owner), Bob` |
| [ ] | Bob | `last lobby 5` | a header, then the posts with times, `end of lobby (n)` |

**Away and back:**

| ✓ | Who | Do / send | Expect |
|---|---|---|---|
| [ ] | Bob | radio **off**; wait 2 min | |
| [ ] | you | `>lobby while you were out` | after ~90 s: `lobby #n: 0/1 delivered (Bob held)` |
| [ ] | Bob | radio **on**, advert | `[lobby] RadioManAlpha: while you were out` (with time if > 5 min) |

**Leave and catch up:**

| ✓ | Who | Send | Expect |
|---|---|---|---|
| [ ] | Bob | `leave lobby` | `You left lobby...` |
| [ ] | you | `>lobby missed one` and `>lobby missed two` | Bob gets **nothing** |
| [ ] | Bob | `join lobby` | `You're in lobby ... 2 missed post(s) coming.` then both posts in order |

**Locks and owner tools:**

| ✓ | Who | Send | Expect |
|---|---|---|---|
| [ ] | you | `rpw lobby test1234` | `lobby: password set...` |
| [ ] | you | `kick Bob lobby` | `Bob removed from lobby.` |
| [ ] | Bob | `join lobby` / `join lobby wrong` / `join lobby test1234` | needs password / `Wrong password` / in |
| [ ] | you | `ban Bob lobby 1h testing` | `Bob banned from lobby until ...` |
| [ ] | Bob | `>lobby hi` and `join lobby test1234` | refused: not in lobby / `You're banned from lobby until ... (testing).` |
| [ ] | you | `unban Bob lobby` | `Bob: 1 ban(s) lifted.` |
| [ ] | you | `rdel lobby`, then `radd lobby` | closed / `Room lobby reopened (n members).` |

## 4. Channel membership and Geeks

Needs Geeks on both phones (user guide §1–2: scan the QR from the PC).

| ✓ | Who | Send / post | Expect |
|---|---|---|---|
| [ ] | you | post `!info` **in Geeks** | the bot answers **in Geeks**: `Geeks: ... logged: yes` |
| [ ] | Bob | `last Geeks 5` | refused: Geeks is private, playback is for members |
| [ ] | Bob | `verify Geeks` | `Post this in Geeks within 10 min: !verify 1234 ...` |
| [ ] | Bob | post `!verify 1234` **in Geeks** (his code) | Bob gets a DM: `Verified: you're a member of Geeks.` |
| [ ] | Bob | `last Geeks 5` | now works |
| [ ] | you | `members Geeks` | `Geeks (1): Bob (verified)` |
| [ ] | you | `chanpw Geeks test1234`; Bob `leave Geeks`; Bob `join Geeks test1234` | password set / left / member again |
| [ ] | you | `chanpw Geeks -` | password removed |

## 5. Playback, profiles, queue (you alone is fine)

| ✓ | Send | Expect |
|---|---|---|
| [ ] | `days #test 2` | header, lines, `end of #test (n)` |
| [ ] | `last #test all`, then quickly `stop` | `Stopped: n playback message(s) cancelled.`; the rest don't arrive |
| [ ] | `fields`, `set call KA0XXX`, `me`, `clear call` | field list / saved / shows it / cleared |
| [ ] | `whois Bob` | Bob's name and what he's set as visible (`local`/`shared`), and when he was last heard |
| [ ] | Bob off 2 min; you `@Bob x`; you `unpark Bob` | `Bob resumed: 1 message(s) to send` (it parks again if he's still off) |

## 5b. Contact management (you; Bob for the last row)

| ✓ | Send | Expect |
|---|---|---|
| [ ] | `contacts` | `Contacts n/160, k kept, aim 10 free.` and `Nobody to drop.` or a short "Next out" list |
| [ ] | `contacts keep Bob`, `contacts keep`, `contacts keep -Bob` | `Bob pinned...` / `Kept by you: Bob` / `Bob unpinned...` |
| [ ] | `contacts drop Bob` | `Bob dropped from the radio. Note: user, so it comes back when I message them.` |
| [ ] | then `@Bob back on?` | Bob gets `[RadioManAlpha] back on?`; `contacts` shows him on the radio again (the log says `contacts: added Bob (needed to send)`) |

## 6. Robustness (owner + the assistant)

| ✓ | Do | Expect |
|---|---|---|
| [ ] | Bob off; you `@Bob across a restart`; wait for the away note; ask the assistant to **restart the listener**; Bob on + advert | Bob still gets it, and you get the delivered note |
| [ ] | Ask the assistant to restart while a DM is **in flight** (just after you send `last #test 20`) | the replay carries on after the restart, nothing doubled |
| [ ] | Full power cut of the Pi (pull the plug ~1 min, back on) | bot comes back by itself; `ping` works; the radio clock is right (`status`); `rnsd` is running; `journalctl -b -1` shows the boot before the cut |
| [ ] | Nightly backup (cron, 03:30) — nothing to send; ask the assistant to check the next morning | a new folder in `~/RoboCore/backups/` each morning, `integrity ok` in `logs/backup.log` |

---

When you've done a section, tell the assistant which boxes failed (or "all
fine"). It checks the logs, fixes what's needed, ticks the rows here and
marks the section verified in HANDOFF §7.

## 7. STATREPs over the mesh (W1/W2; web STATREPs are verified)

| ✓ | Who | Send / do | Expect |
|---|---|---|---|
| [ ] | you | `st g all fine` | saved; `me` ends with it; the Board shows you green |
| [ ] | you | `statrep` (the conversation), answer two questions, then `done` | saved with those answers; the web's My STATREPs shows them |
| [ ] | you | `ok` | "same as last time" saved |
| [ ] | Bob | `st y power out` | saved; the Board: yellow, "power out" |
| [ ] | you | `statreps`, `statrep Bob`, `statreps missing` | the list / Bob's full report (you're owner) / who hasn't reported |
| [ ] | you | open a STATREP call (web: Reports in, or the mesh command) for 1 h | everyone with a radio or Sideband gets the call DM; reminders as set; Reports in fills up |
| [ ] | you | end the call | "ended"; no more reminders |

## 8. Web pages at home (most verified 2026-12-10)

| ✓ | Do | Expect |
|---|---|---|
| [ ] | Owner → Channels and rooms: ⏺️ record a channel that isn't logged (tick "they've been told"), post in it, 📜 open it | the new post is there, older ones aren't; stop recording hides nothing already kept |
| [ ] | Owner → Settings: change a harmless one (e.g. `[web] room_posts_per_hour` 60 → 50) | "Saved", Audit shows it with your name; set it back |
| [ ] | Owner → Person (Bob): change a role or a tag | Bob is told over the mesh; Two gets the role; Audit shows it |
| [ ] | Owner → Fields: reword a field's label | the profile form and `fields` over the mesh use the new words |
| [ ] | Review: delete a test web-only STATREP (confirm box) | gone; real people's reports have no delete |
| [ ] | `web reset` over the mesh, then reset the password on the page | old password stops working, every browser is signed out |

## 9. Web pages from the internet (Cloudflare; verified with your owner account)

Phone **off Wi-Fi**, so it really comes from outside.

| ✓ | Do | Expect |
|---|---|---|
| [ ] | Bob (or a test account): `webinvite Bob`, set up, sign in on the public hostname | works; Me, STATREP, Talk open; Owner pages say "From home only" |
| [ ] | 6 wrong passwords in a row from outside | refused after 5 for 15 min; at home the account still works |
| [ ] | Owners' hostname from a browser not signed in to Cloudflare | Cloudflare asks for its one-time PIN / passkey first |
| [ ] | Ask the assistant to reboot RoboCore-One | `cloudflared` comes back by itself; both hostnames answer again |

## 10. Talk on the web (built 2026-12-10)

| ✓ | Who | Do | Expect |
|---|---|---|---|
| [x] | you | post to a room from 💬 Talk | other members get `[room] RadioManAlpha (web): ...`; your own radio gets none (by design) |
| [x] | you | 🌐 allow web posts on #test, post from Talk → #test | heard on the air (`RoboCore-One: RadioManAlpha (web): ...`) |
| [ ] | Bob | web account; Talk → a room he's in; post | you get `[room] Bob (web): ...` on the radio |
| [ ] | you | Talk → ➕ Other rooms → a room with a password: Join (wrong, then right) | "Wrong password", then "You're in"; posts start coming |
| [ ] | you | 🚪 Leave (tick I'm sure); someone posts; Join again | nothing while out; then "1 missed post(s) coming" and it arrives |
| [ ] | you | Talk → lxtest@Two: Join / Leave | "Asked Two ..."; Two's answer comes over the mesh |
| [ ] | Bob | (MeshCore, reached through One) in lxtest@Two; someone posts there | Bob gets it from One, **and** Talk → lxtest@Two shows it to Bob (One keeps the last 50) |
| [ ] | you | Talk → a channel that isn't logged | its recent lines, as `last` gives them; a private one only if you're a member |
| [ ] | you | two channel posts from the web within a minute | the second is refused: "Wait N s between channel posts" |

## 11. Federation, Sideband via Two (built 2026-12-10, test later)

Needs a shared room at One (`rset fedtest federate yes`) and someone who
talks to it through RoboCore-Two (Sideband to Two works now; MeshCore
through Two needs its radio).

| | Do | Expect |
|---|---|---|
| [ ] | From Two: `mute fedtest 1h`, then someone posts in fedtest on One | no post for you; `mute fedtest off` brings them back |
| [ ] | From Two: `leave fedtest`; two posts on One; `join fedtest` | "2 missed post(s) coming", then both posts, through Two |
| [ ] | From Two: `last fedtest 5` | the posts, oldest first, then "end of fedtest"; `stop` on Two cancels the rest |
| [ ] | From Two as a plain member: `rset fedtest readonly on` | "Only fedtest's owners can change it" |
| [ ] | From Two as fedtest's owner: `rset fedtest readonly on`, then `off` | done, the answer comes through Two |
| [ ] | Post in fedtest on One with a member near Two who is off (needs Two's radio) | a second summary: `fedtest #n via Two: 0/1 delivered (NAME held)` |
| [ ] | Someone parked on One, then heard by Two (advert near Two; needs Two's radio) | their waiting relay comes from Two, with its original time; your receipt comes back |
| [x] | Sideband (via Two) `@RadioManAlpha ...` with your MeshCore radio off, three more, then radio on + advert | parked after 94 s, one "away" note back through Two; all four delivered in order on the advert; `Delivered ... (was held)` for the first only (the later three had no note: they were queued after the park). Verified 2026-12-10 22:40-22:45 |
| [x] | Sideband (via Two) `receipts on`, then `@RadioManAlpha ...` with the radio on | `Delivered to RadioManAlpha 10:46p: ...` back on Sideband in ~5 s (the setting travels with the relay to One). Verified 2026-12-10 22:46 |

## 12. When RoboCore-Two's radio arrives

First: plug it in (the listener connects by itself), then with the
assistant `setup_radio.py --name RoboCore-Two ...` (listener stopped)
and its channels. Then:

| ✓ | Who | Do | Expect |
|---|---|---|---|
| [ ] | you | `ping` to RoboCore-Two over MeshCore | `pong`; `check_setup.sh` on Two: nothing missing |
| [ ] | you | near Two only (out of One's range, or One's radio unplugged): `@Bob hi` from One's side | goes out from Two's radio; `peers` shows HEARD working |
| [ ] | Bob | in a room on One, near Two only; someone posts | delivered by Two's radio (One's log: `1 member(s) via Two`) |
| [ ] | Bob | **the handover**: heard by One, then walks out of One's range, someone posts (One parks him after ~90 s), then Bob adverts near Two | One's log: `waiting message(s) for Bob handed to Two`; Bob gets the post from Two with its original time |
| [ ] | you | the same with an `@` relay and receipts on | the relay comes from Two; your receipt comes back |
| [ ] | anyone | a channel both bots hear | each bot hears it by itself; nothing is forwarded between them |

## 13. The home network link and recovery

| ✓ | Do | Expect |
|---|---|---|
| [x] | One listens on wlan0:4242, Two connects | `rnpath` 1 hop each way (2026-12-10) |
| [ ] | Restart rnsd on One (the assistant) | Two reconnects by itself within a minute; `peers` up both ways |
| [ ] | Unplug the router's internet for 10 minutes; a federated room post meanwhile | still goes One ⇄ Two over the home link |
| [ ] | Reboot RoboCore-Two | its link to One comes back by itself; the 03:35 backup copy still lands on Two the next night |

## 14. Places, airtime, expiry notices, radio-gone alert

Built 2026-12-10; only the suites have tried them.

| ✓ | Who | Do | Expect |
|---|---|---|---|
| [x] | you | phone app: share position in adverts; send a flood advert; open **📡 Seen** | your row has **📍 Last place** with a grid square, km and direction. Verified 2026-12-10 22:53: three adverts, one stay (3×), 0.5 km from One |
| [ ] | you | advert again from the same spot, then from 1 km away | **Person → 📍 Places**: the first stay's count goes up, then a second row with how far you moved |
| [ ] | you | turn position sharing off, advert again | Seen still shows the last place (not wiped) |
| [ ] | you | `where Bob` (Bob allows telemetry for RoboCore-One) | his last place at once, then `Bob Telemetry: ...`; a telemetry row on his Places |
| [ ] | you | `where Bob` (Bob doesn't allow telemetry) | `Bob: no telemetry reply (their radio must allow ...)` |
| [ ] | you | **📡 Ask their radio now** on Bob's page, reload after 20 s | the position appears |
| [ ] | you | `airtime` after some traffic | seconds used of 60, who it went to |
| [ ] | you | `last 50` from a busy channel | the first ~35 come at once, the rest a few minutes later (your 20 s budget); `airtime RadioManAlpha 0` then lifts it |
| [ ] | the assistant | unplug One's radio for 12 minutes | Sideband: `RoboCore-One: the radio has been gone 10 min ...`; plug in: `... the radio is back after 12 min.` |
| [ ] | you | `@Bob` while Bob stays off for a week (or the assistant shortens `[delivery] ttl_days`) | you get `1 message not delivered in 7 days, deleted: to Bob`; **Traffic → 🗑️** shows it |
| [ ] | you | `status` | includes `db NNM` |
| [ ] | you | Sideband (telemetry on): any message, then `where` | `You: phone 0m ago | grid lat,long` (spec 26: no distance); One's/Two's lxmf.log: `position from ...'s Sideband kept` |
| [ ] | you | Sideband: `where RadioManAlpha` (after `share location searchteam` from your radio) | see section 15 |
| [x] | you | `group merge` to One (after the update) | "Asked Two for their people..." then a report DM: who each gets, what differs; then I read `logs/merge-report.txt` with you |
| [x] | you | `group merge yes` to One (after reading the report) | "Merging: ..."; then `sync`: Audits Two ok/repaired; `users` on Two lists One's people |
| [x] | you | `group merge` to One again (after the update) | report ends "Settings: N differ, M on one side only"; I read `logs/merge-report.txt` with you, then `group merge yes` |
| [ ] | you | web Settings on One: change `[statrep] current_days`; then `statreps` on Two (or I check Two's config) | marked 🌐 group; Two has the new value within seconds |
| [ ] | you | `set FIELD VALUE` (e.g. `set city Testville`) to One, then `me` or `whois RadioManAlpha` to Two | reply on One: "anyone in group RoboCore-Fed0 can see it"; Two shows the field within seconds |
| [x] | you | `group merge` to One (after the F5 update), then `group merge yes` | report lists One's STATREPs as "only on One"; after yes, `statreps` on Two shows them |
| [ ] | you | file a STATREP on Two from Sideband (`st y testing`), wait half a minute, then `statrep RadioManAlpha_p` to One | One shows the report filed on Two |
| [x] | you | `group merge` to One (after the F6 update), then `group merge yes`; then `rooms` and `last lxtest` on One and on Two | report lists the two lxtest rooms' posts and members as one side only; after yes both bots show one lxtest with all 14 posts in time order and all members |
| [ ] | you | `>lxtest hello` to One, then `>lxtest hi` to Two (RadioManAlpha_p over Sideband) | each arrives once on the other account; `who lxtest` the same on both |
| [ ] | you | read lxtest via One, then `last lxtest 3` on Two | nothing you already got is sent again unasked |
| [ ] | you | once Two (or Zero) has robocore-web: sign in on its pages with your One web password; change the password there, sign in on One's with the new one | same account on both; a new browser still asks for a code on each site |
| [ ] | you | after someone is heard by One's radio (an advert or DM), send `where NAME` to Two | Two names One as where they were heard, with the place if they share one |
| [ ] | you | the morning after the F9 deploy: `sync` on One and on Two | each shows "full sync MM-DD" and every peer ok (One and Two count from their last audit at the upgrade, then renew monthly) |
| [x] | assistant | when Zero is set up: follow docs/rebuild-a-bot.md path C, then `sync` on Zero | done 2026-12-11: joined the group, full sync from One in a minute; `group_digest.py` the same as One's in every area |
| [ ] | you | Zero by LXMF from Sideband: `ping`, then `sync` and `rooms` | it answers (its address is new: add it in Sideband from its announce); `sync` shows "full sync 12-11" |
| [ ] | you | phone **off Wi-Fi**: open Zero's public address (`zero.` on your domain) and sign in | Home says RoboCore-Zero; your usual password; the code comes over LXMF/mesh from Zero (Zero has no radio: LXMF only for now) |
| [ ] | you | Mega in your browser: folder `RoboCore` | only scrambled names inside (three folders, one per bot); the two crypt passwords are in your password manager |
| [ ] | you | the morning after: ask the assistant for `grep cloud logs/backup.log` on Zero | three "ok" lines from 04:00 |
| [ ] | you | `webinvite` someone known only over Sideband, from your radio | your reply shows the code and "sent over Sideband (LXMF)"; their Sideband gets the code and a `https://` link that works away from home |
| [ ] | you | `webinvite` a MeshCore person **on Two or Zero** (no radio there) | your reply says "sent by radio through One"; their radio gets the DM from RoboCore-One |
| [ ] | you | use a setup code on a **different** bot's pages than the one that sent it | the account is set up; the same code then fails on the other bots |
| [ ] | you | web people page, invite someone | the green note shows the code and how it went |
| [ ] | you | phone off Wi-Fi: `two.` on your domain, sign in; then `two-admin.` | as for Zero: Home says RoboCore-Two; `two-admin.` asks Cloudflare's emailed code first |
| [x] | you | `sudo bash ~/RoboCore/systemd/install_security.sh` on One and on Two (done 2026-12-11, checked) | "unattended-upgrades on" and "passwordauthentication no"; the assistant's SSH still works |
| [ ] | you | Two's pages at home: `http://RoboCore-Two.local:8080/`, sign in | Home says RoboCore-Two; your usual password; a new browser asks for a code |
| [ ] | you | Zero's owner address (`zero-admin.`) | Cloudflare's emailed code first, then the bot's sign-in; the Owner pages open |
| [ ] | you | after the room fix deploy: `group_digest.py` on One, Two and Zero (ask the assistant) | all three identical; One and Two no longer differ in "rooms" |
| [ ] | you | `allow NAME` on One, then `user NAME` on Two | Two shows them allowed (people are group-wide) |
| [ ] | you | `group owner add RadioManAlpha` on One, then `group` on Two | "Group owners: RadioManAlpha" on both |
| [ ] | you | `sync audit` to One, then `sync` | `Audit with Two started...`, then `... Audits: Two ok MM-DD HH:MM.` (no data areas yet: digests only) |
| [ ] | you | web System page after an audit | under Two: "Last audit (same group data?): all: ✅ ok ..." |
| [ ] | you | `sync` to One and to Two (after the update) | `Changes held: none yet (0 in the log). Peers: Two has all.` (no data kinds use it until F2) |
| [ ] | you | `check_live.sh` on One and Two | `ok clock synced N min ago (NTP)` |
| [ ] | you | (optional) take One off the internet for 12+ min, then back | if timesyncd loses sync: your radio gets "clock not synced for 10 min", then "Clock synced again" (a short cut may not lose sync at all) |
| [x] | you | `group` to One and to Two (radio or Sideband) | both: `Group RoboCore-Fed0 (id ...)`, same id, peer `ok` |
| [x] | you | web System page on One | "in group RoboCore-Fed0", Two ✅ RoboCore-Fed0, no change form (peers exist) |
| [x] | you | Sideband to **Two**: `where RadioManAlpha` (your radio is heard only by One) | your radio's place `via One` (within 30 min of One hearing you), `N km away at D degrees` from your phone |
| [ ] | you | `peer places Two off` on One, advert from your radio, wait 30 min, `where RadioManAlpha` to Two | Two still shows the older place (none new taken); `peer places Two on` again |
| [x] | you | `statreps all` from Sideband | one message: the counts, then one person per line, each line `Y 2h  Name: words`, the same as by radio (dots, tabs and padded columns tried first: Sideband's font spoils them) |
| [ ] | you | `statreps all` by radio | each person on their own line, two or three per message, nothing cut off |
| [ ] | you | tag someone `statrep` (not an owner); they sign in on the public address (one./two./zero.) from outside | 🧮 STATREPs link; the matrix, Reports in and review open there; owner pages don't; look for anything too sensitive to show outside (`set_config.py web outside_detail no` turns it off) |
| [ ] | you | web Talk: open a room and a channel | newest post at the top; ⬆️ Oldest first flips it, ⬇️ Newest first flips it back |
| [ ] | you | web Owner → 📰 News and info (admin address): write the introduction, two posts (one pinned, one members only, one with an end time) and an info page | 🏠 Home shows them, pinned on top; signed out (or the public `one.` address) the members-only post and page don't show; on Two's and Zero's Home within about a minute |
| [ ] | you | `news`, then `news 1`, by radio and from Sideband | headlines one per line (pinned first); the post's text; members-only posts show for you (owner) |
| [ ] | you | a post with "Also send to a room" | the room's members get `News: title - first words (send news to read it)` |
| [ ] | you | change and delete a post on One | the change and the delete reach Two and Zero; Owner → 🧾 Audit, kind news, lists them with your name |

## 15. `where` from you, location sharing (spec 26, built 2026-12-12)

Only the suites have tried these. Your radio (RadioManAlpha) and your
Sideband (RadioManAlpha_p) are two people: each shares on its own, and
both are owners, so both have the searchteam tag.

| ✓ | Who | Do | Expect |
|---|---|---|---|
| [ ] | you | `tags` (any bot) | RadioManAlpha and RadioManAlpha_p have `searchteam` (added by themselves within a minute of the deploy) |
| [ ] | you | Sideband: `where RadioManAlpha` before sharing anything | `RadioManAlpha doesn't share their location with you.` (even for owners) |
| [ ] | you | radio: `share location searchteam`, then `share location` | `Location sharing: searchteam. ...` both times; web Profile shows "the search team" |
| [ ] | you | Sideband (telemetry on): `where RadioManAlpha` to One | `RadioManAlpha: N.N km at D deg X | radio ... | grid lat,long | you: phone Nm ago | asking their radio...`, then `RadioManAlpha now: ... | grid | alt ... | batt ...` |
| [ ] | you | the same to **Two** and to **Zero** | the same first line (`via One` as their device, or radio); no "can't ask" missing pieces; no distance from any bot |
| [ ] | you | radio and phone side by side: Sideband `where RadioManAlpha` | `NN m at D deg X` (metres, with a heading; was 'within 50 m' until the owner's change) |
| [ ] | you | radio: `where` | `You: radio advert ... | grid lat,long | asking your radio...`, then `Telemetry: lat,long alt ... | batt ...` (no "km from me") |
| [ ] | you | radio: `where bot`, `where Two`, `where Zero`; Sideband: `where One` | One: distance and heading from you; Two and Zero: `no position (no radio)` |
| [ ] | you | `set_config.py places units mi` on One (ask the assistant), then `where RadioManAlpha` on Two | miles (`1.4 mi at ...`), on every bot within a minute; set back to km |
| [ ] | you | web Seen and your Person page, signed in as RadioManAlpha | "Last place" with `N.N km at D deg X` from you; people who don't share show 🔒; Places table "From you" |
| [ ] | you | web Profile: "Who may find me" to everyone, save; `share location` by radio | `everyone` |
| [ ] | you + Bob | Bob (a user) sends `where RadioManAlpha` with your sharing on searchteam, then everyone | first refused, then answered |
| [ ] | you | `share location off` | `where RadioManAlpha` from Sideband refused again |

## 16. `statreps` with coloured balls (built 2026-12-12)

| ✓ | Who | Do | Expect |
|---|---|---|---|
| [ ] | you | radio: `statreps all` (with at least one report of each colour if you can) | each person's line starts with a coloured ball (🔴 🟡 🟢) instead of R/Y/G; the first line `STATREPs (7d): R.. Y.. G..` unchanged; still two or three people per message |
| [ ] | you | Sideband: `statreps all` | the same lines with the letters R/Y/G, no balls, one message |

## 17. STATREP alerts to the `statreps` room (spec 27, built 2026-12-12)

Make sure both of you are in the room first: `who statreps` (any bot);
if not, `member add statreps RadioManAlpha` and `member add statreps RadioManAlpha_p`.

| ✓ | Who | Do | Expect |
|---|---|---|---|
| [ ] | you | Sideband: `st y testing alerts` (to any bot) | Sideband: `Saved STATREP #N...`; then **one** post `[statreps] RoboCore-X: STATREP Y RadioManAlpha_p: testing alerts (#N)` on Sideband, and on the radio the same with a 🟡 ball (only one, not one per bot) |
| [ ] | you | radio: `st r testing red` | the post with 🔴 on the radio, `R` on Sideband |
| [ ] | you | `ok` | nothing posted (greens aren't) |
| [ ] | you | `statrep same` after a yellow | posted again |
| [ ] | you | web: file a yellow STATREP (📝 STATREP) | the post within a few seconds, from the bot whose web page you used |
| [ ] | you | `rdel statreps`, then `st y room closed test`, then `radd statreps` | an owner notice `STATREP alert not posted: room statreps is closed. ...`; the room reopens with its members |

## 18. The morning health report (spec 28, built 2026-12-13)

| ✓ | Do | Expect |
|---|---|---|
| [ ] | read the sample sent when it was built | the report on Sideband: a headline, problems, five lines per bot, the group line; readable in Sideband's font |
| [ ] | wait for 07:20 the next morning | the report arrives by itself |
| [ ] | after Two's updates are installed | Two's "updates waiting" problem gone the next morning |
