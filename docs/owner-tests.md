# On-air tests for the owner

Everything below works in the automated tests (`python tests/run_tests.py`,
230 cases against a fake radio) but **has never been tried over the real
mesh**. Each test needs RadioManAlpha ("you"), and most need a **second
person**: a second MeshCore radio and phone, called **Bob** here.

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
fine"). It checks the logs, fixes what's needed, and marks the section
verified in HANDOFF §7.

## Federation follow-ups (built 2026-12-10, test later)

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
