#!/usr/bin/env python3
"""Build docs/RoboCore-commands.pdf: every command `help` can list, what it
does, who may use it, and examples.

    python docs/make_command_reference.py

Needs reportlab (pip install reportlab), on the PC. It imports listener.py
(with a throwaway ROBOCORE_DATA) and stops with an error if a command has
no entry here, so the PDF can't silently fall behind: when you add or
change a command, add/fix its entry in CMDS and rebuild.
"""
from __future__ import annotations

import contextlib
import io
import os
import re
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
os.environ["ROBOCORE_DATA"] = tempfile.mkdtemp(prefix="robocore-doc-")
with contextlib.redirect_stdout(io.StringIO()):
    import listener as L  # noqa: E402

from reportlab.lib import colors  # noqa: E402
from reportlab.lib.enums import TA_CENTER  # noqa: E402
from reportlab.lib.pagesizes import letter  # noqa: E402
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet  # noqa: E402
from reportlab.lib.units import inch  # noqa: E402
from reportlab.platypus import (CondPageBreak, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate,  # noqa: E402
                                Spacer, Table, TableStyle)

OUT = HERE / "RoboCore-commands.pdf"

# ---------------------------------------------------------------- who may use what
seed = (ROOT / "db" / "seed_config.sql").read_text(encoding="utf-8")
USER_DEFAULT = {w.strip() for w in re.search(r"'user_commands',\s*'([^']*)'", seed).group(1).split(",")}
GUEST = set(L.PUBLIC_COMMANDS) | set(L.STATREP_COMMANDS) | set(L.WEB_COMMANDS)
USER = USER_DEFAULT | GUEST


def who(cmd: str) -> str:
    if cmd in GUEST:
        return "Everyone"
    if cmd in USER:
        return "Users"
    return "Owner"


# ---------------------------------------------------------------- the commands
# group, syntax, what it does, examples [(you, bot)], notes
G_BASIC, G_CHAN, G_MSG, G_ROOM, G_PROF, G_PLAY, G_SR = (
    "1. Basics", "2. Channels", "3. Messaging people through the bot", "4. Rooms",
    "5. Your profile", "6. Channel history (playback)", "7. STATREP (status reports)")
G_OPEOPLE, G_OCHAN, G_OROOM, G_OBOT, G_OFED = (
    "8. Owner: people and permissions", "9. Owner: channels", "10. Owner: running rooms",
    "11. Owner: the bot and its radio", "12. Owner: other RoboCores (federation)")

CMDS = {
    # ---------- basics
    "help": (G_BASIC, "help",
             "Lists the commands <b>you</b> can use (it depends on your role), then short usage hints "
             "for the ones that take something. Over Sideband/LXMF it lists only what works there.",
             [("help", "Commands: info, help, st, ok, statrep, statreps. e.g. st g|y|r a few words, ...")],
             "A long list comes as several DMs."),
    "info": (G_BASIC, "info  |  info CHANNEL",
             "Without a name: every channel the bot is in and whether it's logged. With a name: that "
             "channel's description and logging. Also works for a room name.",
             [("info", "Public logged: yes, #test logged: yes, Geeks logged: yes"),
              ("info #test", "#test: testing anything | logged: yes, text kept")],
             "In a channel, anyone can post <font face='Courier'>!info</font> or "
             "<font face='Courier'>!help</font>; the bot answers there (once per channel per 5 minutes)."),
    "ping": (G_BASIC, "ping",
             "Is the bot alive and can it hear you? Answers pong, with the signal (SNR) and hop count "
             "of your message when the radio reports them.",
             [("ping", "pong (snr 9.5dB, 2 hops)")], ""),
    "temp": (G_BASIC, "temp", "The Raspberry Pi's CPU temperature.",
             [("temp", "CPU 41.3C")], ""),
    "status": (G_BASIC, "status",
               "A health report: uptime, load, free memory, disk use, CPU temperature, power-throttle "
               "flags, the radio's battery voltage and messages handled.",
               [("status", "up 16h14m | load 0.40 | mem 156M | disk 4% | CPU 41.3C | thr 0x0 | radio 4.32V | ...")],
               ""),
    "where": (G_BASIC, "where | where NAME | where bot | where TAG",
              "where: what the bot knows of your own position (which device, when), then your radio's live "
              "position (telemetry) in a second DM. where NAME: their newest position, distance and heading "
              "from you, if they share it with you; then their radio is asked for a live fix. where bot / "
              "where TAG (One, Two...): a bot's radio position from you. Nothing is measured from a bot.",
              [("where", "You: radio advert 12-11 19:02 | JN55ab 45.05000,10.05000 | asking your radio..."),
               ("where Bob", "Bob: 2.3 km at 205 deg SW | radio 12m ago | JN55ab 45.05000,10.05000 | you: phone 3m ago | asking their radio..."),
               ("(then)", "Bob now: 2.4 km at 207 deg SW | JN55ab | alt 262m | batt 4.13V"),
               ("where bot", "One: 0.4 km at 92 deg E | radio 2h ago | JN55ab 45.05000,10.05000 | you: phone 3m ago")],
              "Your position: your radio's adverts or telemetry, or Sideband's telemetry (location), whichever "
              "is newest for the device you asked from. Under 1 km in metres ('30 m at 268 deg W'), always with the heading. "
              "Distances in km or miles (<font face='Courier'>[places] units</font>, group-wide). "
              "Locations are private: <font face='Courier'>where NAME</font> works only if they "
              "<font face='Courier'>share location everyone</font>, or <font face='Courier'>searchteam</font> and you have "
              "the searchteam tag (owners do). Not shared: 'Bob doesn't share their location with you.'"),
    "channels": (G_BASIC, "channels", "The radio's channel slots and what's in each.",
                 [("channels", "Channels (4/8 slots): 0=Public, 1=#test, 2=Geeks, 3=#ares")], ""),
    "stop": (G_PLAY, "stop",
             "Cancels the rest of a playback (<font face='Courier'>last</font> / "
             "<font face='Courier'>days</font>) that's still being sent to you. In a STATREP "
             "conversation it finishes the report instead (see statrep).",
             [("stop", "Stopped: 4 message(s) not sent.")], ""),

    # ---------- channels
    "join": (G_CHAN, "join CHANNEL [password]  |  join ROOM [password]",
             "Become a member of a channel or a room. Public and hashtag channels: just join. A private "
             "channel needs its password, or use <font face='Courier'>verify</font>. For rooms see "
             "section 4; a shared room on another bot is <font face='Courier'>join NAME@Bot</font>.",
             [("join #test", "You're a member of #test."),
              ("join lobby", "You're in lobby (5 members). Post: >lobby text, or use lobby to post plain text."),
              ("join lxtest@Two", "lxtest@Two is at Two: asked it to add you; its answer follows.")],
             "Membership matters for private channels (playback) and rooms (you get the posts)."),
    "leave": (G_CHAN, "leave CHANNEL  |  leave ROOM",
              "Stop being a member. Leaving a room stops its posts; join again later and you're caught up.",
              [("leave lobby", "You left lobby.")], ""),
    "verify": (G_CHAN, "verify CHANNEL",
               "Prove you can read a private channel without its password: the bot DMs you a code, you post "
               "<font face='Courier'>!verify 1234</font> in that channel within 10 minutes, and you're a member.",
               [("verify Geeks", "Post !verify 4821 in Geeks within 10 minutes.")],
               "MeshCore only."),

    # ---------- messaging
    "relay": (G_MSG, "@NAME text",
              "Send a message to someone through the bot. They get "
              "<font face='Courier'>[You] text</font> from the bot, even if they're near the other "
              "RoboCore or on Sideband. If they're away the bot keeps it and tells you; it's delivered "
              "when they're heard again.",
              [("@bob net starts at 7", "(nothing if delivered at once)"),
               ("@carol are you on?", "Carol is away: kept, sent when she's heard (up to 7 days).")],
              "Up to 100 messages an hour per person (a rolling hour). Long text is split into parts."),
    "re": (G_MSG, "re text", "Answer whoever last relayed a message to you, without typing their name.",
           [("re yes, see you then", "(sent to the last person who wrote you)")], ""),
    "receipts": (G_MSG, "receipts on|off",
                 "On: you're told about every relay delivered. Off (the default): you hear only when "
                 "someone's away, and again when it gets through.",
                 [("receipts on", "Receipts on: you hear about every relay delivered. receipts on|off")], ""),

    # ---------- rooms
    "rooms": (G_ROOM, "rooms",
              "The rooms you can join. <font face='Courier'>*</font> = you're in it, numbers = members, "
              "<font face='Courier'>pw</font> = needs a password, <font face='Courier'>NAME@Bot</font> = "
              "a shared room that lives on another RoboCore.",
              [("rooms", "Rooms: lxtest * (2), lxtest@Two. * = yours. join NAME")],
              "Copy a room's name exactly as shown: lxtest and lxtest@Two are different rooms."),
    "post": (G_ROOM, ">ROOM text",
             "Post one message to a room you're in. Every member gets it as their own DM, in order, "
             "even if they were away.",
             [(">lobby net starts at 7", "(members get: [lobby] You: net starts at 7)"),
              (">lxtest@Two hello", "(posted in Two's lxtest)")],
             "If some members were held or are away you get a short summary, e.g. lobby #42: 4/5 delivered (Dan held)."),
    "use": (G_ROOM, "use ROOM  |  use -  |  use",
            "Make plain text go to a room, so you don't have to type >ROOM each time. Commands still "
            "work. <font face='Courier'>use -</font> stops; <font face='Courier'>use</font> alone says "
            "which room you're in.",
            [("use lobby", "Plain text now posts to lobby (commands still work). use - to stop."),
             ("hello all", "(posted to lobby)"), ("use -", "Plain text is a command again.")], ""),
    "who": (G_ROOM, "who ROOM",
            "Who's in a room: <font face='Courier'>(owner)</font>, <font face='Courier'>(reader)</font> = "
            "read only, <font face='Courier'>(away)</font> = the bot is holding posts for them, "
            "<font face='Courier'>(muted)</font>.",
            [("who lobby", "lobby (3): Ann (owner), Bob, Dan (away)")], "Members only."),
    "mute": (G_ROOM, "mute ROOM 2h  |  mute ROOM off",
             "No posts from a room for a while (30m, 2h, 1d, 1w). <font face='Courier'>last ROOM</font> "
             "shows what you missed.",
             [("mute lobby 2h", "lobby muted for 2h. mute lobby off to end it.")], ""),

    # ---------- profile
    "web": (G_PROF, "web  |  web reset",
            "Your account on the bot's web pages (home network only). After an owner invited you "
            "(<font face='Courier'>webinvite</font>), <b>web</b> sends a fresh setup code by DM; once your "
            "account is set up it says your username and where to sign in. <b>web reset</b> sends a code "
            "for a new password (the reset page; every browser is signed out).",
            [("web", "(a DM: Web account: code 482913 (24 h). Open http://RoboCore-One.local:8080/setup)"),
             ("web", "Web account bob: sign in at http://RoboCore-One.local:8080 (home network). ..."),
             ("web reset", "(a DM: Web password reset: code 731... (1 h). Open .../reset)")],
            "Signing in also sends a code by DM, unless you ticked \"trust this browser\" (30 days). "
            "Anyone may send web; it only helps people an owner invited."),
    "me": (G_PROF, "me",
           "Your profile: role, the fields you've set (and which are private), your rooms and channels, "
           "whether you're listed to other bots, and your current STATREP.",
           [("me", "You: Bob, user | call KA0XYZ | loc Lawrence KS | rooms lobby | share off | You: G 2h ago \"all fine\"")],
           ""),
    "fields": (G_PROF, "fields  |  fields FIELD",
               "The profile fields, by section. <font face='Courier'>*</font> marks fields set on the web "
               "only (phone, email, address, medical needs, emergency contact), so they never go over the "
               "air. With a field name: what it takes.",
               [("fields", "Identity: name call tactical license ... * = web only"),
                ("fields bands", "bands: several of 2m, 70cm, HF, ... (set bands 2m,70cm)")], ""),
    "set": (G_PROF, "set FIELD value",
            "Set one of your profile fields. Each field is checked (grid square, numbers, choices).",
            [("set call KA0XYZ", "Saved call: KA0XYZ - anyone here can see it (whois). vis call private to hide it."),
             ("set grid em28pv", "Saved grid: EM28pv - only you and the owner see it.")],
            "Grid square, lat/long, what3words and address are private by default."),
    "clear": (G_PROF, "clear FIELD  |  clear all", "Remove one field, or all of them.",
              [("clear note", "Cleared note.")], ""),
    "vis": (G_PROF, "vis FIELD private|local|shared",
            "Who sees a field: private = you and the owners; local = anyone using this bot; shared = also "
            "people on other RoboCores (if you <font face='Courier'>share on</font>).",
            [("vis loc private", "loc is now private.")], ""),
    "share": (G_PROF, "share on|off | share location everyone|searchteam|off",
              "List you (your shared fields) to the other RoboCore bots, or stop.",
              [("share on", "Shared with other RoboCores: your shared fields."),
               ("share location searchteam", "Location sharing: searchteam. The search team can find you with where."),
               ("share location", "Location sharing: off. share location everyone|searchteam|off (who may use where on you)")],
              "Off by default. <font face='Courier'>share location everyone|searchteam|off</font>: who may find "
              "you with <font face='Courier'>where</font> (off = nobody, owners included; searchteam = people with the "
              "searchteam tag; everyone = any user). Also on the web Profile page. Owners: "
              "<font face='Courier'>share location NAME everyone|searchteam|off</font> (for now, for testing)."),
    "whois": (G_PROF, "whois NAME",
              "Someone's visible profile and when the bot last heard them. Private fields are hidden "
              "(owners see them with <font face='Courier'>user NAME</font>).",
              [("whois bob", "Bob (b0b0b0b0): call KA0XYZ | heard 2m ago")], ""),
    "forget": (G_PROF, "forget me  |  forget me yes",
               "Delete your profile, alias and memberships. It asks first; "
               "<font face='Courier'>forget me yes</font> does it. Your role and the message log stay.",
               [("forget me", "This deletes your profile... send forget me yes to go ahead.")], ""),

    # ---------- playback
    "last": (G_PLAY, "last CHANNEL [N|all]  |  last ROOM [N]",
             "Replay the last N messages (default 10) of a channel or room, by DM, oldest first, every "
             "message whether you saw it or not. <font face='Courier'>all</font> or more than 100 goes back "
             "up to 500.",
             [("last #test", "#test: last 10 of 37, oldest first, 3 msgs ~9s"),
              ("last lobby 20", "lobby: last 20 of 57, oldest first, 4 msgs")],
             "Private channels play back only to owners and members. Non-owners get 4 playbacks an hour."),
    "days": (G_PLAY, "days CHANNEL D [all]  |  days ROOM D",
             "Replay the last D days (up to 14; newest 100 unless you add all).",
             [("days Public 2", "Public: 63 of 63 from the last 2 days, oldest first, 9 msgs")], ""),

    # ---------- STATREP
    "st": (G_SR, "st g|y|r a few words  |  st",
           "Send a quick STATREP in one DM: a colour (G = all OK, Y = some problems, R = need help) and a "
           "few words (up to 60 characters). <font face='Courier'>st</font> alone shows your current one.",
           [("st y power out, on generator", "Saved STATREP #57: Y \"power out, on generator\""),
            ("st", "You: Y 2h ago \"power out, on generator\" (#57)")],
           "Anyone may send STATREPs, guests too."),
    "ok": (G_SR, "ok [a few words]", "The same as <font face='Courier'>st g</font>: all fine.",
           [("ok", "Saved STATREP #58: G \"OK\"")], ""),
    "statrep": (G_SR, "statrep  |  statrep same  |  statrep 1y 4r 5g  |  statrep me  |  statrep NAME [n]  |  statrep call [new|off]",
                "<b>statrep</b> alone: a step-by-step report. The bot asks the two required questions "
                "(colour, a few words) and saves it; then optional ones (household, power, water, food, "
                "home, phone, internet, roads, fuel, medical, needs, can help, notes). Answer with a "
                "letter or a few words; <font face='Courier'>-</font> skips, "
                "<font face='Courier'>back</font> goes back, <font face='Courier'>stop</font> finishes "
                "(what you answered is kept). <b>same</b>: send your last report again. "
                "<b>1y 4r 5g</b>: answers by question number. <b>me</b>: your report with all details. "
                "<b>NAME</b>: someone's current status (the last n with a number). "
                "<b>call</b> (owner): open a 24-hour STATREP call; see below.",
                [("statrep", "STATREP 1/2 (required). Overall, how are you? G=all OK Y=problems R=need help (stop cancels)"),
                 ("y", "STATREP 2/2 (required). In a few words?"),
                 ("power out", "Saved STATREP #59: Y \"power out\". More detail next; stop to finish... 3/15. Everyone in the household OK?"),
                 ("stop", "Done: STATREP #59 with 2 of 15 answered."),
                 ("statrep ann", "Ann: G 1h ago \"fine thanks\""),
                 ("statrep call", "STATREP call open for 24h. Anyone who DMs the bot without a report gets one reminder.")],
                "Everyone sees colours and few words. Owners and people tagged <b>statrep</b> also see the "
                "details and a <i>Where:</i> line (town, grid square); the exact lat/long never goes over the "
                "air. During a call, anyone (owners too) who DMs the bot without a report since the call gets "
                "one reminder; after 24 hours it lapses for everyone. "
                "<font face='Courier'>statrep call new</font> restarts it, "
                "<font face='Courier'>statrep call off</font> ends it. If you don't answer for 30 minutes "
                "the step-by-step report stops."),
    "statreps": (G_SR, "statreps  |  statreps all  |  statreps missing",
                 "Everyone's current STATREPs (last 7 days): counts of red, yellow and green, then the reds "
                 "and yellows with their few words. <b>all</b> lists the greens too. <b>missing</b> (owners and "
                 "the statrep tag): who hasn't reported (since the call, if one is open). In a federation group "
                 "it covers reports filed on every bot of the group. One person per line: by radio two or three "
                 "lines in each message; over Sideband (LXMF) the whole list in one message. Each line: the "
                 "colour, how long ago, then the name and the words. By radio the colour is a ball (red, "
                 "yellow or green); Sideband shows no coloured emoji, so there it is the letter R, Y or G.",
                 [("statreps", "STATREPs (7d): R1 Y2 G5 none3 / (red ball) 2h  Bob: tree on house / "
                               "(yellow ball) 1d  Ann: no water"),
                  ("statreps (Sideband)", "STATREPs (7d): R1 Y2 G5 none3 / R 2h  Bob: tree on house / "
                                         "Y 1d  Ann: no water"),
                  ("statreps missing", "Not since the call: / Carol (last 8d) / Dan (never)")],
                 "In the examples, / is a new line."),
    "news": (G_SR, "news  |  news N",
             "The group's news headlines (the same as the web landing page), numbered, pinned first, one per "
             "line. <b>news 2</b> sends that post's text (in several messages if it is long; one over Sideband). "
             "Posts marked members only show to users and owners, not guests. Owners write news on the web "
             "(Owner, News and info); it is the same on every bot of the group.",
             [("news", "News (2): news N for one / 1 Net Tue 7pm (pinned) / 2 Storm watch"),
              ("news 1", "Net Tue 7pm (12-11) / Weekly net on the repeater. / All welcome.")],
             "In the examples, / is a new line."),

    # ---------- owner: people
    "allow": (G_OPEOPLE, "allow NAME",
              "Let someone use the bot (role user, with the standard user commands). Rights follow them "
              "to the other RoboCores.",
              [("allow bob", "Bob (b0b0b0b0) allowed: ping, temp, status, where, channels, join, ...")], ""),
    "deny": (G_OPEOPLE, "deny NAME", "Back to guest (info, help and STATREPs only).",
             [("deny bob", "Bob is a guest again.")], ""),
    "block": (G_OPEOPLE, "block NAME", "Ignore someone completely.",
              [("block spammer", "spammer is blocked: ignored from now on.")], ""),
    "perms": (G_OPEOPLE, "perms NAME  |  perms NAME cmd,cmd  |  perms NAME default",
              "Show or set one person's own command list (they also get help). "
              "<font face='Courier'>default</font> goes back to the standard user list. Allows them.",
              [("perms bob ping,status,me", "Bob can use: ping, status, me, help")], ""),
    "airtime": (G_OBOT, "airtime  |  airtime NAME  |  airtime NAME seconds  |  airtime NAME default",
                "Transmit time in the last 10 minutes: the radio's against its budget "
                "(<font face='Courier'>[delivery] airtime_s_per_10min</font>, 60 s) and who it went to. "
                "Each person also has a budget for what's sent to them (default 20 s, "
                "<font face='Courier'>airtime_person_s_per_10min</font>); set one person's own "
                "(0 = no limit) or go back to the default. Over a budget, replies still go; "
                "relays, room posts and playback wait.",
                [("airtime", "Airtime last 10 min: 12.4s of 60s; each person 20s. To: Bob 6.2s, Ann 3.1s"),
                 ("airtime bob 40", "Bob: 6.2s sent to them in 10 min; limit 40s (their own)")], ""),
    "users": (G_OPEOPLE, "users",
              "Who is allowed and who is blocked; <font face='Courier'>*</font> = has their own command list.",
              [("users", "Allowed: Ann, Bob*, Carol | Blocked: spammer")], ""),
    "user": (G_OPEOPLE, "user NAME",
             "Everything about someone, private fields too: role, profile, rooms, channels, last heard.",
             [("user bob", "Bob (b0b0b0b0) user | call KA0XYZ | grid EM28 (private) | heard 2m ago")], ""),
    "setinfo": (G_OPEOPLE, "setinfo NAME FIELD value", "Set a profile field for someone; - clears it.",
                [("setinfo bob loc Lawrence KS", "Bob: loc set.")], ""),
    "tag": (G_OPEOPLE, "tag NAME TAG",
            "Give someone a tag. The tag <b>statrep</b> lets them see full STATREPs and "
            "<font face='Courier'>statreps missing</font> (e.g. net control).",
            [("tag ann statrep", "Ann tagged statrep.")], ""),
    "untag": (G_OPEOPLE, "untag NAME TAG", "Remove a tag.", [("untag ann statrep", "Ann: statrep removed.")], ""),
    "tags": (G_OPEOPLE, "tags", "Every tag and who has it.", [("tags", "statrep: Ann, Dan")], ""),
    "webinvite": (G_OPEOPLE, "webinvite NAME",
                  "Give someone a web account. The bot DMs <b>them</b> a setup code (24 h) and the address of "
                  "the setup page, where they pick a username and password: over Sideband for LXMF people, "
                  "by radio for MeshCore people (a bot without a radio asks the bot that heard them last). "
                  "You see the code too, to give it to them yourself if the DM can't reach them. The code "
                  "works on every bot of the group, once. Invite yourself the same way.",
                  [("webinvite bob", "Invited Bob: code 123456 (24 h) sent by radio."),
                   ("webinvite pat_p", "Invited Pat_p: code 123456 (24 h) sent over Sideband (LXMF).")],
                  "Nobody can make an account without an invite."),
    "webcode": (G_OPEOPLE, "webcode NAME",
                "A one-off sign-in code for someone whose own code can't reach them (radio out of range, "
                "no radio at hand). The code comes to <b>you</b>; give it to them by voice. It works for 10 "
                "minutes, once.",
                [("webcode bob", "Sign-in code 123456 for Bob (10 min). Give it to them by voice.")],
                "Codes never appear in the bot's logs."),

    # ---------- owner: channels
    "addchan": (G_OCHAN, "addchan #name",
                "Put a hashtag channel on the radio (its key comes from the name). Private channels are "
                "added on the Pi with add_channel.py.",
                [("addchan #ares", "Added #ares in slot 3.")], ""),
    "delchan": (G_OCHAN, "delchan #name", "Take a hashtag channel off the radio.",
                [("delchan #ares", "Removed #ares.")], ""),
    "describe": (G_OCHAN, "describe CHANNEL [text|-]",
                 "Show, set or remove a channel's description (what info and !info say).",
                 [("describe #test testing anything", "#test: description set.")], ""),
    "members": (G_OCHAN, "members CHANNEL  |  members ROOM", "Who's a member, and how they got in.",
                [("members Geeks", "Geeks (3): Ann (pw), Bob (verify), Carol (owner)")], ""),
    "member": (G_OCHAN, "member add|del CHANNEL NAME  |  member add ROOM NAME [reader]",
               "Add or remove a member of a channel or room; reader = read only (rooms).",
               [("member add Geeks bob", "Bob is now a member of Geeks.")], ""),
    "chanpw": (G_OCHAN, "chanpw CHANNEL password  |  chanpw CHANNEL -",
               "Set or remove the password people use to join a channel (as a member of the bot's list).",
               [("chanpw Geeks s3cret", "Geeks: join password set.")], ""),
    "ban": (G_OCHAN, "ban NAME CHANNEL|all [7d] [why]",
            "Bar someone from a channel (or everything); 30m, 12h, 7d, 2w for a limited time.",
            [("ban spammer all 7d flooding", "spammer banned from all for 7d.")], ""),
    "unban": (G_OCHAN, "unban NAME [CHANNEL]", "Lift a ban (all their bans without a channel).",
              [("unban spammer", "spammer: 1 ban lifted.")], ""),
    "bans": (G_OCHAN, "bans", "Every ban, with how long it has left.",
             [("bans", "Bans: spammer all (6d left, flooding)")], ""),

    # ---------- owner: rooms
    "radd": (G_OROOM, "radd ROOM",
             "Make a room on this bot (a-z, 0-9, _ and -, up to 20 characters), or reopen a closed one. "
             "You're its owner.",
             [("radd lxtest", "Room lxtest created; you're its owner. Post: >lxtest hello. Lock it: rpw lxtest <password>, ...")],
             "A room lives on the bot you send radd to. RoboCore-Two has no radio yet: make its rooms from Sideband."),
    "rdel": (G_OROOM, "rdel ROOM", "Close a room (members and the last 500 posts are kept; radd reopens it).",
             [("rdel lxtest", "lxtest closed.")], ""),
    "rpw": (G_OROOM, "rpw ROOM password  |  rpw ROOM -", "Lock a room with a password, or unlock it.",
            [("rpw club s3cret", "club: password set.")], ""),
    "rset": (G_OROOM, "rset ROOM invite|readonly on|off  |  rset ROOM federate yes|no",
             "invite on: only owners can add members. readonly on: announcements (owners post). "
             "In a federation group every room is on every bot already (posts, members, passwords, bans, "
             "settings). federate yes: share the room with RoboCores outside the group (it shows there as "
             "ROOM@ThisBot); no makes it local again.",
             [("rset news readonly on", "news is read-only: only its owners post."),
              ("rset lxtest federate yes", "lxtest: federated; offered to 1 peer bot(s). Their people join with join lxtest.")],
             "Room owners can also use rset, rpw, kick and member on a shared room from another bot."),
    "kick": (G_OROOM, "kick NAME ROOM", "Remove someone from a room.",
             [("kick bob club", "Bob removed from club.")], ""),

    # ---------- owner: bot and radio
    "advert": (G_OBOT, "advert", "Send a flood advert now (at most one every 5 minutes).",
               [("advert", "Flood advert sent.")], ""),
    "reboot": (G_OBOT, "reboot", "Reboot the Pi. It DMs \"rebooted\" when it's back (about 1-2 minutes).",
               [("reboot", "Rebooting...")], ""),
    "queue": (G_OBOT, "queue", "DMs waiting to go out, per person, and who is parked (not answering).",
              [("queue", "Queue: Bob 2 (parked 3h), Carol 1")], ""),
    "unpark": (G_OBOT, "unpark NAME", "Send a parked person's waiting messages now, without waiting to hear them.",
               [("unpark bob", "Bob unparked: 2 message(s) going out.")], ""),
    "contacts": (G_OBOT, "contacts  |  contacts tidy  |  contacts drop|add NAME  |  contacts keep [NAME|-NAME]",
                 "The radio's contact list: how full, how many kept, who would be dropped next. tidy makes "
                 "room now; drop takes someone off the radio (the bot still knows them); add puts them back; "
                 "keep never drops someone (keep -NAME undoes, keep alone lists).",
                 [("contacts", "Contacts 92/160, 10 kept free. Next to go: RptrX (repeater, 30d quiet), ...")], ""),

    # ---------- owner: federation
    "group": (G_OFED, "group  |  group owners  |  group owner add|del NAME  |  group merge [yes]  |  group set NAME  |  group leave",
              "This bot's federation group: a name people see plus a random id the bots compare. "
              "A bot with no group joins its peer's group by itself when they peer; a bot in another group is "
              "refused at both ends (only HELLOs pass) and both owners are told why. "
              "<font face='Courier'>group set</font> starts a group (its peers with no group join it); "
              "changing or leaving is refused while the bot has peers. Also on the web System page.",
              [("group", "Group RoboCore-Fed0 (id 3f9a1c2e). Peers: Two ok."),
               ("group set Other", "This bot is in group RoboCore-Fed0 with peers Two. peer del them first, then group set Other."),
               ("group owner add Ken", "Ken is now a group owner (an owner on every bot in the group)."),
               ("group merge", "Asked Two for their people; the report follows in a minute (full list: logs/merge-report.txt). Nothing changes until: group merge yes")],
              "People (roles, tags, share, receipts, names) are shared by every bot of the group. A group owner is an owner "
              "on every bot of it, except for one bot's hardware (reboot, radio, channels, contacts, peers, its queue): "
              "that stays with each bot's own owners, who also put a bot in a group or take it out. The first group owner "
              "is named by a bot's own owner; after that only group owners name or remove them (never the last one). "
              "<font face='Courier'>group merge</font> (when bots that ran apart join up): a dry run of what each "
              "would get, people and group settings; <font face='Courier'>group merge yes</font> does it. Group settings "
              "(STATREP questions and settings, profile fields, room defaults, ...) are the same on every bot."),
    "sync": (G_OFED, "sync [audit [PEER] | full [PEER]]",
             "The group-wide change log: how far this bot holds each bot's changes, whether each peer "
             "in the group has them all, the last audit with each and this bot's last full sync. Bots catch up "
             "by themselves, check each other every night and do a full sync each month; a bot with no full "
             "sync in [federation] full_sync_days (30) does no nightly audits until it has one (a new or "
             "rebuilt bot does it first, with the change log held back meanwhile). audit: check now that a "
             "peer (or every peer) holds the same group data, and repair what differs. full: bring this bot "
             "up from PEER (no PEER: the first in the group), e.g. after a restore (docs/rebuild-a-bot.md).",
             [("sync", "Changes held: One #12, Two #8 (20 in the log). Peers: Two has all. Audits: full sync 12-11; Two ok 12-11 04:00."),
              ("sync audit Two", "Audit with Two started; `sync` shows the result."),
              ("sync full", "Full sync from One started; `sync` shows the result."),
              ("sync full Two", "Full sync from Two started; `sync` shows the result.")], ""),
    "peers": (G_OFED, "peers", "The other RoboCore bots: up or DOWN, last seen, anything waiting for them.",
              [("peers", "Peers: Two up (seen 1m ago)")], ""),
    "peer": (G_OFED, "peer add TAG ADDRESS  |  peer del TAG  |  peer places TAG on|off",
             "Add or remove another RoboCore by its LXMF address (both bots must add each other). "
             "<font face='Courier'>peer places</font>: whether people's positions go to (and are taken from) "
             "that peer with its HEARD reports; on by default (<font face='Courier'>[federation] share_places</font>).",
             [("peer add Three 4bfe...", "Peer Three added; saying hello."),
              ("peer places Three off", "Places shared with Three: off. None sent, none taken from them ...")], ""),
}

# one line each for the summary table
SHORT = {
    'help': 'List the commands you can use',
    'info': "Channels and whether they're logged; one channel's description",
    'ping': 'Alive check, with your signal and hops',
    'temp': "The Pi's CPU temperature",
    'status': 'Health report',
    'where': 'Your position; where NAME / where bot: from you to them',
    'channels': "The radio's channel slots",
    'stop': 'Cancel the rest of a playback',
    'join': 'Join a channel or a room',
    'leave': 'Leave a channel or a room',
    'verify': 'Join a private channel by posting a code in it',
    'relay': 'Message someone through the bot',
    're': 'Answer whoever last relayed to you',
    'receipts': 'Be told about every relay delivered, or only problems',
    'rooms': 'List rooms (NAME@Bot = shared from another bot)',
    'post': 'Post one message to a room',
    'use': 'Plain text goes to a room',
    'who': "Who's in a room",
    'mute': "Pause a room's posts for a while",
    'me': 'Your profile, rooms and current STATREP',
    'fields': 'The profile fields and what each takes',
    'set': 'Set a profile field',
    'clear': 'Remove one field or all',
    'vis': 'Who sees a field',
    'share': 'List you to the other RoboCores; share location: who may find you',
    'whois': "Someone's visible profile",
    'forget': 'Delete your profile',
    'last': 'Replay the last N messages of a channel or room',
    'days': 'Replay the last D days of a channel or room',
    'st': 'Quick STATREP: colour and a few words',
    'ok': 'STATREP: all fine (st g)',
    'statrep': "Step-by-step STATREP; view one; owner's STATREP call",
    'statreps': "Everyone's STATREPs; who's missing",
    'news': 'The group\'s news headlines, or one post',
    'allow': 'Let someone use the bot',
    'deny': 'Back to guest',
    'block': 'Ignore someone',
    'perms': "Someone's own command list",
    'airtime': 'Transmit time used, budgets; set one person\'s',
    'users': "Who's allowed and blocked",
    'user': 'Everything about someone',
    'setinfo': 'Set a field for someone',
    'tag': 'Give someone a tag (statrep = full STATREPs)',
    'untag': 'Remove a tag',
    'tags': 'List tags',
    'web': 'Your web account: a setup or reset code by DM',
    'webinvite': 'Give someone a web account',
    'webcode': 'A one-off web sign-in code to pass on by voice',
    'addchan': 'Put a hashtag channel on the radio',
    'delchan': 'Take a hashtag channel off',
    'describe': "Show or set a channel's description",
    'members': 'Members of a channel or room',
    'member': 'Add or remove a member',
    'chanpw': "Set a channel's join password",
    'ban': 'Bar someone from a channel or everything',
    'unban': 'Lift bans',
    'bans': 'List bans',
    'radd': 'Make or reopen a room',
    'rdel': 'Close a room',
    'rpw': 'Room password',
    'rset': 'Room settings: invite, read-only, shared',
    'kick': 'Remove someone from a room',
    'advert': 'Flood advert now',
    'reboot': 'Reboot the Pi',
    'queue': 'DMs waiting, and who is parked',
    'unpark': "Send a parked person's messages now",
    'contacts': "The radio's contact list",
    'group': 'Federation group: owners, merge, start, leave',
    'sync': 'Group-wide changes: held, lacking',
    'peers': 'The other RoboCores: up or down',
    'peer': 'Add or remove another RoboCore; share places',
}

# ---------------------------------------------------------------- check against the code
missing = [c for c in L.COMMANDS if c not in CMDS or c not in SHORT]
extra = [c for c in CMDS if c not in L.COMMANDS]
if missing or extra:
    sys.exit(f"Out of date: no entry for {missing}; entries for unknown commands {extra}")

# ---------------------------------------------------------------- the PDF
NAVY, TEAL = colors.HexColor("#1f3a5f"), colors.HexColor("#2a7f8f")
BADGE = {"Everyone": colors.HexColor("#2e7d32"), "Users": colors.HexColor("#1565c0"),
         "Owner": colors.HexColor("#8e3b1f")}
ss = getSampleStyleSheet()
S = {
    "title": ParagraphStyle("t", parent=ss["Title"], textColor=NAVY, fontSize=26, leading=30),
    "sub": ParagraphStyle("s", parent=ss["Normal"], alignment=TA_CENTER, fontSize=11, textColor=colors.grey),
    "h1": ParagraphStyle("h1", parent=ss["Heading1"], textColor=NAVY, fontSize=16, spaceBefore=6, spaceAfter=6),
    "body": ParagraphStyle("b", parent=ss["Normal"], fontSize=9.5, leading=12.5),
    "small": ParagraphStyle("sm", parent=ss["Normal"], fontSize=8.5, leading=11, textColor=colors.HexColor("#444444")),
    "cmd": ParagraphStyle("c", parent=ss["Normal"], fontName="Helvetica-Bold", fontSize=12.5, textColor=NAVY),
    "syn": ParagraphStyle("y", parent=ss["Normal"], fontName="Courier", fontSize=9, leading=11.5, textColor=TEAL),
    "ex": ParagraphStyle("e", parent=ss["Normal"], fontName="Courier", fontSize=8.3, leading=10.5),
    "cell": ParagraphStyle("cl", parent=ss["Normal"], fontSize=8.5, leading=10.5),
    "cellc": ParagraphStyle("cc", parent=ss["Normal"], fontName="Courier", fontSize=8.5, leading=10.5),
}


def esc(t: str) -> str:
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def badge(cmd: str) -> str:
    w = who(cmd)
    lx = "" if cmd in L.LXMF_COMMANDS else "  <font color='#777777'>(MeshCore only)</font>"
    return f"<font color='{BADGE[w].hexval().replace('0x', '#')}'><b>{w}</b></font>{lx}"


def entry(cmd: str):
    group, syntax, what, examples, notes = CMDS[cmd]
    head = Table([[Paragraph(cmd, S["cmd"]), Paragraph(badge(cmd), ParagraphStyle(
        "r", parent=S["small"], alignment=2))]], colWidths=[3.5 * inch, 3.5 * inch])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "BOTTOM"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                              ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    parts = [head, Table([[""]], colWidths=[7 * inch], rowHeights=[1.2],
                         style=[("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#d5dde8"))]),
             Spacer(1, 3), Paragraph(esc(syntax), S["syn"]), Spacer(1, 3), Paragraph(what, S["body"])]
    if examples:
        rows = []
        for you, bot in examples:
            rows.append([Paragraph("You:", S["ex"]), Paragraph(esc(you), S["ex"])])
            rows.append([Paragraph("Bot:", S["ex"]), Paragraph(esc(bot), ParagraphStyle(
                "eb", parent=S["ex"], textColor=colors.HexColor("#33475b")))])
        t = Table(rows, colWidths=[0.45 * inch, 6.45 * inch])
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f3f6f9")),
                               ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 1),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 1), ("LEFTPADDING", (0, 0), (-1, -1), 5),
                               ("BOX", (0, 0), (-1, -1), 0.4, colors.HexColor("#d5dde8"))]))
        parts += [Spacer(1, 4), t]
    if notes:
        parts += [Spacer(1, 3), Paragraph(notes, S["small"])]
    parts.append(Spacer(1, 11))
    return KeepTogether(parts)


def on_page(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(colors.grey)
    canvas.drawString(0.75 * inch, 0.5 * inch, "RoboCore command reference")
    canvas.drawRightString(7.75 * inch, 0.5 * inch, f"page {doc.page}")
    canvas.restoreState()


def build() -> None:
    story = [Spacer(1, 1.2 * inch), Paragraph("RoboCore", S["title"]),
             Paragraph("Command reference", ParagraphStyle("t2", parent=S["title"], fontSize=18, textColor=TEAL)),
             Spacer(1, 6), Paragraph(f"Every command help can list, with examples. {time.strftime('%B %Y')}.", S["sub"]),
             Spacer(1, 0.5 * inch)]
    intro = [
        "<b>How to use the bot.</b> Send these as a <b>direct message</b> to the bot "
        "(RoboCore-One or RoboCore-Two), from the MeshCore app or from Sideband (LXMF). "
        "Commands are not case-sensitive. Send <font face='Courier'>help</font> to see the ones you can use.",
        "<b>Who may use what.</b> "
        f"<font color='#2e7d32'><b>Everyone</b></font>: anyone, guests included. "
        f"<font color='#1565c0'><b>Users</b></font>: people an owner has let in with "
        "<font face='Courier'>allow</font> (the standard list; an owner can give someone their own list with "
        "<font face='Courier'>perms</font>). "
        f"<font color='#8e3b1f'><b>Owner</b></font>: the bot's owners. Owners can use everything. "
        "<i>(MeshCore only)</i> means it doesn't work over Sideband.",
        "<b>Messages are short.</b> A mesh DM is about 150 characters; long answers come as several DMs. "
        "If your radio is out of reach the bot keeps what it owes you and sends it when it hears you again.",
        "<b>In the examples</b> the bot's answers are shortened and the names made up.",
    ]
    story += [x for p in intro for x in (Paragraph(p, S["body"]), Spacer(1, 6))]

    # quick index
    story += [PageBreak(), Paragraph("All commands at a glance", S["h1"])]
    groups: dict[str, list[str]] = {}
    for c, v in CMDS.items():
        groups.setdefault(v[0], []).append(c)
    order = sorted(groups, key=lambda g: int(g.split(".")[0]))
    rows = [[Paragraph("<b>Command</b>", S["cell"]), Paragraph("<b>Who</b>", S["cell"]),
             Paragraph("<b>What it does</b>", S["cell"])]]
    style = [("LINEBELOW", (0, 0), (-1, 0), 0.8, NAVY), ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("TOPPADDING", (0, 0), (-1, -1), 1.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]
    for g in order:
        rows.append([Paragraph(f"<b>{g}</b>", ParagraphStyle("g", parent=S["cell"], textColor=NAVY)), "", ""])
        style += [("SPAN", (0, len(rows) - 1), (-1, len(rows) - 1)),
                  ("BACKGROUND", (0, len(rows) - 1), (-1, len(rows) - 1), colors.HexColor("#e8eef5"))]
        for c in groups[g]:
            rows.append([Paragraph(esc(CMDS[c][1].split("  |  ")[0]), S["cellc"]), Paragraph(badge(c).split("  ")[0], S["cell"]),
                         Paragraph(esc(SHORT[c]), S["cell"])])
    t = Table(rows, colWidths=[2.1 * inch, 0.75 * inch, 4.15 * inch], repeatRows=1)
    t.setStyle(TableStyle(style))
    story.append(t)

    for g in order:
        story += [CondPageBreak(3 * inch) if g != order[0] else PageBreak(), Spacer(1, 6), Paragraph(g, S["h1"])]
        if g == G_ROOM:
            story += [Paragraph(
                "A room is a group chat the bot keeps: every member gets every post as their own DM, even if "
                "they were away. A shared room lives on one RoboCore and shows on the others as "
                "<font face='Courier'>NAME@Bot</font> (e.g. <font face='Courier'>lxtest@Two</font>); its "
                "posts arrive labelled <font face='Courier'>[lxtest@Two]</font>. If the bot you talk to has "
                "its own room with the same name, the short name means that one.", S["body"]), Spacer(1, 8)]
        if g == G_SR:
            story += [Paragraph(
                "A STATREP is a short status report from home: one colour (<b>G</b> all OK, <b>Y</b> some "
                "problems, <b>R</b> need help), a few words, and as much detail as you want. Reports older "
                "than 7 days drop out of the lists.", S["body"]), Spacer(1, 8)]
        story += [entry(c) for c in groups[g]]

    doc = SimpleDocTemplate(str(OUT), pagesize=letter, leftMargin=0.75 * inch, rightMargin=0.75 * inch,
                            topMargin=0.7 * inch, bottomMargin=0.8 * inch, title="RoboCore command reference",
                            author="RoboCore")
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    print(f"{OUT} ({len(CMDS)} commands)")


if __name__ == "__main__":
    build()
