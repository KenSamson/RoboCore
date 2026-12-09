# MeshCore Room Server — how it works, and what it means for RoboCore

Research 2026-12-09 from the MeshCore source (`main`, firmware v1.19.0):
`examples/simple_room_server/MyMesh.{h,cpp}`, `src/helpers/ClientACL.h`,
`src/helpers/BaseChatMesh.cpp` (how companions receive room posts) and the
meshcore_py 2.3.24 installed on the Pi.

## What a room server is

A separate firmware (`room_server`) for a radio that acts as a small
store-and-forward message board. It is its own node (advertises as
`ADV_TYPE_ROOM`); a radio is either a companion (like RoboCore-One) or a
room server, not both.

## How it works

**Joining (login).** A member's companion sends an `ANON_REQ` with a
password and its "sync since" timestamp (the last post it has):

| Password sent | Gets |
|---|---|
| admin password | admin (posts + remote CLI) |
| room password (`guest_password`) | read/write member |
| anything else | read-only guest, only if `allow_read_only` is on; otherwise no reply |
| blank | allowed if already in the ACL |

Up to **32 clients** (`MAX_CLIENTS`). Only **admins are saved to flash**
(`saveFilter`), so after a room server reboot ordinary members must log in
again. The app handles login (and a keep-alive while connected).

**Posting.** A member sends an ordinary DM to the room server. The server
**ACKs it** (normal DM ACK, path-return ACK if it came by flood) and stores
it; a resend with the same timestamp is ACKed again but not stored twice.
Read-only guests get no ACK and their post is dropped. Max post length is
151 characters (`160-9`).

**Storage.** The last **32 posts** in a RAM ring buffer (`MAX_UNSYNCED_POSTS`),
each with the author's identity and a timestamp *by the server's clock*.
**Not saved to flash**: a power cycle loses them.

**Delivery to members (the ACK part).** Every 1.2 s the loop takes the next
member round-robin and, if it is idle, pushes the **oldest post it hasn't
had** (newer than its `sync_since`, not written by that member, at least 6 s
old). The push is a DM of type `TXT_TYPE_SIGNED_PLAIN` carrying the author's
4-byte key prefix and the text. The member's companion **ACKs it**
(`BaseChatMesh.cpp`); only then does the server advance that member's
`sync_since` and send the next post. So each member gets every post, **in
order, one at a time, each acknowledged**.

- ACK timeout: direct `4 s + 2 s × (hops + 1)`; flood `12 s`.
- A timeout counts a push failure; after **3 failures** the member is
  skipped until it shows activity again (post, keep-alive, login), then it
  resumes from where it left off — so a member who was away catches up on
  the posts still in the 32-post buffer.
- A member's keep-alive request is answered with an ACK that carries the
  member's **unsynced post count**, and can reset `sync_since`.

**What the author learns.** Only that the *server* got the post (the DM
ACK). The server never tells the author which members received it.

**Admin.** Remote CLI (`TXT_TYPE_CLI_COMMAND`) for admins: name, passwords,
radio settings, adverts, stats; same CommonCLI as repeaters.

## What RoboCore-One / the Pi can do with this

- meshcore_py has `send_login(dst, pwd)` / `send_login_sync` /
  `send_logout`, events `LOGIN_SUCCESS` / `LOGIN_FAILED`, and room posts
  arrive as `CONTACT_MSG_RECV` with `txt_type` 2 and `signature` = the
  author's 4-byte key prefix. The companion firmware ACKs those pushes by
  itself. So **RoboCore-One can be a member of a room server** and see
  every post (with author) in the listener, and post to it.
- RoboCore-One **cannot be** a room server: its companion firmware doesn't
  answer room logins or push posts. That needs a second radio flashed with
  room server firmware.

## Options

### A. Run a real room server (second radio)

- + Native in the MeshCore app (room UI, login, catch-up). Per-member ACKed,
  in-order delivery with retries already done in firmware.
- + Members who were offline catch up automatically (within 32 posts).
- − Extra hardware; posts lost on power cycle; members re-login after its
  reboot; 32 members / 32 posts; no "who got it" report to the author;
  no custom logic (no bot commands, no Reticulum bridge) inside it.
- RoboCore-One could log in as a member to log posts, add bot features,
  and later bridge the room to Reticulum.

### B. Lift the features into the Pi bot (RoboCore-One stays a companion)

Rebuild the useful parts in `listener.py` on top of what exists (ACK
tracking, retries, duplicate filter):

- members + `sync_since` per member, **stored on disk** (survives reboots,
  unlike the room server); join by owner command or a room password DM;
- posts as DMs to RoboCore-One (`g <text>`), stored on disk (more than 32);
- push to each member one post at a time, ACKed, in order, with our
  30 s direct / 60 s flood retries; pause a member after repeated failures
  and resume when we hear from them (DM, or their advert);
- **delivery report to the author** ("3/4 delivered, Bob pending") — the
  one thing the room server doesn't do;
- Reticulum members later (same queue, LXMF delivery instead of a DM).
- − Members see posts as DMs from RoboCore-One (`[Alice] text`), not in a
  room view; airtime is the same order as a room server (one DM + ACK per
  member per post); all code is ours to write and maintain.

### C. Both

Real room server for the native experience; RoboCore-One logs in as a
member to archive posts and bridge them (Reticulum, reports).

## Numbers to remember

Post text ≤ 151 chars · 32 members · 32 posts in RAM · push every 1.2 s ·
post held 6 s before pushing · ACK timeout direct 4 s + 2 s/hop, flood 12 s ·
3 failed pushes → member paused until active.
