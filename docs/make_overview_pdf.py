#!/usr/bin/env python3
"""Build docs/RoboCore-overview.pdf: the system overview (system-overview.md)
as a printable handout, with a picture of two bots on two Pis, MeshCore and
LXMF crossing between them, and the commands for the three ways to talk:
a message to one person, a shared room, a channel; and the web pages
(STATREPs, profiles, Talk, the owners' pages), at home or through a Cloudflare Tunnel.

    python docs/make_overview_pdf.py

Needs reportlab (pip install reportlab), on the PC. Keep it in step with
system-overview.md when federation, rooms or relays change.
"""
from __future__ import annotations

import time
from pathlib import Path

from reportlab.graphics.shapes import Drawing, Ellipse, Line, Polygon, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (CondPageBreak, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate,
                                Spacer, Table, TableStyle)

HERE = Path(__file__).resolve().parent
OUT = HERE / "RoboCore-overview.pdf"
W = 7.3 * inch  # usable width

MESH = colors.HexColor("#c56a12")   # MeshCore / LoRa
LXMF = colors.HexColor("#2b6cb0")   # LXMF to a person
FED = colors.HexColor("#7b3fa0")    # bot to bot
INK = colors.HexColor("#1f2933")
GREY = colors.HexColor("#6b7785")
PI_BG = colors.HexColor("#eef2f7")
NET_BG = colors.HexColor("#e6f0fb")
HEAD = colors.HexColor("#1d3557")
WEB = colors.HexColor("#2f855a")    # the web pages (home network)

ss = getSampleStyleSheet()
H1 = ParagraphStyle("H1", parent=ss["Heading1"], textColor=HEAD, fontSize=17, spaceBefore=6, spaceAfter=6)
H2 = ParagraphStyle("H2", parent=ss["Heading2"], textColor=HEAD, fontSize=13, spaceBefore=10, spaceAfter=4)
BODY = ParagraphStyle("B", parent=ss["BodyText"], fontSize=9.5, leading=12.5, spaceAfter=4)
SMALL = ParagraphStyle("S", parent=BODY, fontSize=8, leading=10, textColor=GREY)
CELL = ParagraphStyle("C", parent=BODY, fontSize=8.5, leading=10.5, spaceAfter=0)
CELLB = ParagraphStyle("CB", parent=CELL, fontName="Helvetica-Bold")
TITLE = ParagraphStyle("T", parent=H1, fontSize=26, alignment=TA_CENTER, spaceAfter=4)
SUB = ParagraphStyle("Sub", parent=BODY, alignment=TA_CENTER, textColor=GREY, fontSize=11)


def c(t: str) -> str:
    """Inline command text."""
    return f"<font face='Courier'>{t}</font>"


def col(t: str, colour) -> str:
    return f"<font color='{colour.hexval().replace('0x', '#')}'><b>{t}</b></font>"


# ------------------------------------------------------------------ drawing helpers
def box(d, x, y, w, h, text, fill=colors.white, stroke=INK, size=8, bold=False, fc=INK, sub=None):
    d.add(Rect(x, y, w, h, rx=5, ry=5, fillColor=fill, strokeColor=stroke, strokeWidth=0.8))
    font = "Helvetica-Bold" if bold else "Helvetica"
    if sub:
        d.add(String(x + w / 2, y + h / 2 + 1.5, text, fontName=font, fontSize=size, fillColor=fc, textAnchor="middle"))
        d.add(String(x + w / 2, y + h / 2 - 7.5, sub, fontName="Helvetica", fontSize=size - 1.5, fillColor=GREY,
                     textAnchor="middle"))
    else:
        d.add(String(x + w / 2, y + h / 2 - size / 3, text, fontName=font, fontSize=size, fillColor=fc,
                     textAnchor="middle"))


def arrow(d, x1, y1, x2, y2, colour, width=1.4, dash=None, both=False, head=6):
    d.add(Line(x1, y1, x2, y2, strokeColor=colour, strokeWidth=width, strokeDashArray=dash))

    def tip(xa, ya, xb, yb):
        import math
        a = math.atan2(yb - ya, xb - xa)
        p = [xb, yb,
             xb - head * math.cos(a - 0.4), yb - head * math.sin(a - 0.4),
             xb - head * math.cos(a + 0.4), yb - head * math.sin(a + 0.4)]
        d.add(Polygon(p, fillColor=colour, strokeColor=colour, strokeWidth=0.5))
    tip(x1, y1, x2, y2)
    if both:
        tip(x2, y2, x1, y1)


def text(d, x, y, t, size=7.5, colour=INK, anchor="middle", font="Helvetica"):
    d.add(String(x, y, t, fontName=font, fontSize=size, fillColor=colour, textAnchor=anchor))


def big_picture() -> Drawing:
    w, h = W, 400
    d = Drawing(w, h)
    pw, px1 = 170, 8
    px2 = w - pw - 8
    # internet / Reticulum band between the Pis
    d.add(Rect(px1 + pw + 10, 112, px2 - px1 - pw - 20, 178, rx=14, ry=14, fillColor=NET_BG,
               strokeColor=colors.HexColor("#b8cfe8"), strokeWidth=0.8))
    text(d, w / 2, 274, "Internet (Reticulum)", 9, LXMF, font="Helvetica-Bold")
    for i, (px, name) in enumerate(((px1, "RoboCore-One"), (px2, "RoboCore-Two"))):
        d.add(Rect(px, 100, pw, 200, rx=8, ry=8, fillColor=PI_BG, strokeColor=HEAD, strokeWidth=1.2))
        text(d, px + pw / 2, 286, name + "  (Pi Zero 2 W)", 9, HEAD, font="Helvetica-Bold")
        bx, bw = px + 12, pw - 24
        box(d, bx, 246, bw, 28, "rnsd", sub="Reticulum: LXMF in and out", stroke=LXMF)
        box(d, bx, 210, bw, 28, "robocore-lxmf", sub="the bot's LXMF address", stroke=LXMF)
        box(d, bx, 174, bw, 28, "robocore.db", sub="people, rooms, queues (lxmf_queue)", fill=colors.HexColor("#fbfbf4"))
        box(d, bx, 138, bw, 28, "robocore-listener", sub="commands, rooms, relays, delivery", bold=True)
        box(d, bx, 106, bw, 26, "MeshCore radio (USB)" + ("" if i == 0 else " *"), stroke=MESH)
    # bot to bot
    arrow(d, px1 + pw - 12, 260, px2 + 12, 260, FED, width=2.4, both=True, head=8)
    text(d, w / 2, 248, "bot to bot: LXMF robocore/1", 8, FED, font="Helvetica-Bold")
    text(d, w / 2, 237, "one group: people, rooms, STATREPs,", 7.5, FED)
    text(d, w / 2, 227, "settings, web logins, who heard whom.", 7.5, FED)
    text(d, w / 2, 217, "Waits if the other bot is down.", 7.5, FED)
    text(d, w / 2, 195, "Each Pi has its own database;", 7.5, GREY)
    text(d, w / 2, 185, "the listener and robocore-lxmf", 7.5, GREY)
    text(d, w / 2, 175, "meet in it (lxmf_queue).", 7.5, GREY)
    # Bob on Sideband
    box(d, w / 2 - 75, 352, 150, 36, "Bob: Sideband phone", sub="an LXMF person, reachable from any bot",
        stroke=LXMF, size=9, bold=True)
    arrow(d, w / 2 + 40, 352, px2 + 14, 300, LXMF, both=True)
    text(d, w / 2 + 78, 324, "LXMF (his usual bot)", 7.5, LXMF, anchor="start")
    arrow(d, w / 2 - 40, 352, px1 + pw - 14, 300, LXMF, dash=[3, 2], both=True)
    text(d, w / 2 - 78, 324, "LXMF (any bot can reach him)", 7.5, LXMF, anchor="end")
    # the two meshes
    for cx, who, mesh in ((px1 + pw / 2, "Ann", "One's MeshCore mesh (LoRa)"),
                          (px2 + pw / 2, "Carol", "Two's MeshCore mesh (LoRa)")):
        d.add(Ellipse(cx, 46, 104, 42, fillColor=colors.HexColor("#fdf3e8"), strokeColor=MESH,
                      strokeWidth=1, strokeDashArray=[4, 3]))
        text(d, cx + 22, 64, mesh, 7.5, MESH, font="Helvetica-Bold")
        arrow(d, cx - 52, 106, cx - 52, 57, MESH, both=True)
        box(d, cx - 88, 30, 72, 26, who, sub="MeshCore radio", stroke=MESH, size=8.5, bold=True)
        box(d, cx + 2, 30, 82, 26, "channel #test", sub="broadcast, stays here", stroke=MESH,
            fill=colors.HexColor("#fff9f2"))
        text(d, cx - 46, 92, "DMs (LoRa)", 7, MESH, anchor="start")
    text(d, w / 2, 52, "Channels don't cross", 8, colors.HexColor("#b03030"), font="Helvetica-Bold")
    text(d, w / 2, 41, "between bots (not built).", 7.5, colors.HexColor("#b03030"))
    text(d, w / 2, 30, "Use a shared room.", 7.5, colors.HexColor("#b03030"))
    return d


def web_picture() -> Drawing:
    """A browser on the home network, robocore-web next to the listener on
    one Pi, and the sign-in code going out by DM."""
    w, h = W, 196
    d = Drawing(w, h)
    # the home network
    d.add(Rect(4, 8, 330, h - 14, rx=14, ry=14, fillColor=colors.HexColor("#eef8f1"),
               strokeColor=colors.HexColor("#a8d5b8"), strokeWidth=0.8))
    text(d, 14, h - 22, "Home network, or the internet through a Cloudflare Tunnel", 8.5, WEB, anchor="start", font="Helvetica-Bold")
    box(d, 16, 104, 120, 52, "Browser", sub="phone, tablet, laptop", stroke=WEB, size=10, bold=True)
    text(d, 76, 92, "RoboCore-One.local:8080", 7, GREY)
    # the Pi
    px, pw = 176, 146
    d.add(Rect(px, 18, pw, 150, rx=8, ry=8, fillColor=PI_BG, strokeColor=HEAD, strokeWidth=1.2))
    text(d, px + pw / 2, 156, "RoboCore-One", 9, HEAD, font="Helvetica-Bold")
    bx, bw = px + 10, pw - 20
    box(d, bx, 114, bw, 30, "robocore-web", sub="Flask + Gunicorn, port 8080", stroke=WEB, bold=True)
    box(d, bx, 74, bw, 30, "robocore.db", sub="accounts, profiles, STATREPs", fill=colors.HexColor("#fbfbf4"))
    box(d, bx, 34, bw, 30, "robocore-listener", sub="owns the radio; sends codes, posts", bold=True)
    arrow(d, 136, 130, bx - 2, 130, WEB, width=2, both=True)
    label_on(d, 157, 138, "HTTP", WEB, 7)
    arrow(d, px + pw / 2, 114, px + pw / 2, 104, GREY, width=1, both=True)
    arrow(d, px + pw / 2, 74, px + pw / 2, 64, GREY, width=1)
    text(d, px + pw / 2 + 4, 66.5, "code DM queued", 6.5, GREY, anchor="start")
    # out over the air / internet
    box(d, 372, 104, 150, 40, "Your radio or Sideband", sub="gets a 6-digit sign-in code", stroke=MESH, bold=True)
    arrow(d, px + pw, 49, 446, 104, MESH, width=1.6)
    label_on(d, 410, 66, "DM (LoRa or LXMF)", MESH, 7)
    text(d, w - 4, 176, "The web never touches the radio,", 7.5, GREY, anchor="end")
    text(d, w - 4, 166, "only the listener sends.", 7.5, GREY, anchor="end")
    text(d, w - 4, 36, "Codes never reach a log;", 7.5, GREY, anchor="end")
    text(d, w - 4, 26, "passwords are stored only as hashes.", 7.5, GREY, anchor="end")
    return d


def label_on(d, x, y, label, colour, size=7.6):
    """A label centred at x on a white patch; `code` parts in Courier-Bold."""
    parts = [(("Courier-Bold" if i % 2 else "Helvetica"), t) for i, t in enumerate(label.split("`")) if t]
    widths = [stringWidth(t, f, size) for f, t in parts]
    total = sum(widths)
    d.add(Rect(x - total / 2 - 3, y - 2.5, total + 6, size + 3, fillColor=colors.white, strokeColor=None))
    cx = x - total / 2
    for (f, t), wd in zip(parts, widths):
        text(d, cx, y, t, size, colour, anchor="start", font=f)
        cx += wd


# ------------------------------------------------------------------ sequence strips
LANES = [("Ann", "MeshCore radio", MESH), ("RoboCore-One", "near Ann", HEAD),
         ("RoboCore-Two", "Bob's usual bot", HEAD), ("Bob", "Sideband (LXMF)", LXMF)]
COLOUR = {"m": MESH, "l": LXMF, "f": FED}


def strip(steps) -> Drawing:
    """steps: (from, to, label, kind m/l/f) or ('note', lane, label)."""
    step_h, top = 23, 40
    h = top + step_h * len(steps) + 10
    d = Drawing(W, h)
    xs = [W * (i + 0.5) / len(LANES) for i in range(len(LANES))]
    for x, (name, sub, colour) in zip(xs, LANES):
        box(d, x - 62, h - 34, 124, 30, name, sub=sub, stroke=colour, bold=True, size=8.5)
        d.add(Line(x, h - 34, x, 4, strokeColor=colors.HexColor("#c5ccd6"), strokeWidth=0.8,
                   strokeDashArray=[2, 2]))
    y = h - top - 8
    for s in steps:
        if s[0] == "note":
            _, lane, label = s
            tw = len(label) * 3.9 + 14
            d.add(Rect(xs[lane] - tw / 2, y - 4, tw, 15, rx=3, ry=3, fillColor=colors.HexColor("#fffbe6"),
                       strokeColor=colors.HexColor("#e0c860"), strokeWidth=0.6))
            text(d, xs[lane], y + 0.5, label, 7.3, INK)
        else:
            a, b, label, kind = s
            colour = COLOUR[kind]
            x1, x2 = xs[a], xs[b]
            off = 4 if x2 > x1 else -4
            arrow(d, x1 + off, y - 2, x2 - off, y - 2, colour, dash=[4, 2] if kind == "f" else None)
            label_on(d, (x1 + x2) / 2, y + 2.5, label, colour)
        y -= step_h
    return d


RELAY = [
    (1, 2, "group: One's radio heard Ann", "f"),
    (3, 2, "`@Ann are you on?`", "l"),
    ("note", 2, "Ann was heard by One: send it there"),
    (2, 1, "the message, for Ann (waits if One is down)", "f"),
    (1, 0, "`[Bob] are you on?`", "m"),
    (0, 1, "`re yes, 7pm`", "m"),
    (1, 3, "`[Ann] yes, 7pm`  (One sends it to Bob itself)", "l"),
]
ROOM = [
    ("note", 2, "owner: radd net (on Two)"),
    (2, 1, "room net (the group's: every bot has it)", "f"),
    (0, 1, "`join net`", "m"),
    (1, 2, "Ann is a member (shared)", "f"),
    (1, 0, "`You're in net...`", "m"),
    (0, 1, "`use net`", "m"),
    (0, 1, "`hello all`  (plain text)", "m"),
    (1, 2, "post (shared)", "f"),
    (2, 3, "`[net] Ann: hello all`", "l"),
    (3, 2, "`>net hi Ann`", "l"),
    (2, 1, "post (shared)", "f"),
    ("note", 1, "One heard Ann last: One delivers"),
    (1, 0, "`[net] Bob: hi Ann`", "m"),
]
CHANNEL = [
    ("note", 1, "Ann posts in #test in her app: a broadcast, not a DM"),
    (0, 1, "`anyone on?`  (on #test)", "m"),
    ("note", 1, "logged, if #test is logged"),
    ("note", 2, "Two never sees it: channels stay on their mesh"),
    (3, 1, "`last #test 20`", "l"),
    (1, 3, "`#test: last 20 of 37...`  (one LXMF message)", "l"),
]


# ------------------------------------------------------------------ tables
def table(rows, widths, head=True, zebra=True):
    data = [[Paragraph(str(x), CELLB if (head and i == 0) else CELL) for x in r] for i, r in enumerate(rows)]
    t = Table(data, colWidths=widths, repeatRows=1 if head else 0)
    st = [("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c5ccd6")),
          ("VALIGN", (0, 0), (-1, -1), "TOP"),
          ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    if head:
        st.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#dde5ef")))
    if zebra:
        for i in range(1 + head, len(rows), 2):
            st.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#f6f8fb")))
    t.setStyle(TableStyle(st))
    return t


def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(GREY)
    canvas.drawString(0.6 * inch, 0.45 * inch, "RoboCore system overview")
    canvas.drawRightString(letter[0] - 0.6 * inch, 0.45 * inch, f"page {doc.page}")
    canvas.restoreState()


# The FAQ (also in system-overview.md section 8; keep the two the same).
FAQ = [
    ('How does a bot know who someone is?', "By their cryptographic identity, never their name. Each person's record is keyed by <b>addr</b>: a MeshCore radio's public key (64 hex, Ed25519), or <b>lxmf:</b> plus the LXMF address (32 hex, a hash of their Reticulum identity) for Sideband. Messages on both networks are signed and encrypted with these keys, so copying someone's name doesn't make you them. Federation uses the same keys, so every bot in the group agrees on who is who."),
    ('Does MeshCore have something like the LXMF address?', "Yes: the radio's public key. A direct message carries only its first 6 bytes; the bot looks up the full key in the radio's contacts, which fill in when the person's radio sends an advert. That's why someone brand new is sometimes asked to send an advert first."),
    ('What happens when someone renames their radio or Sideband profile?', 'Nothing changes but the label. The bot updates the name on the same record; role, tags, profile, STATREPs and web account stay with them.'),
    ('Are my radio and my phone one person?', "No: two. RadioManAlpha (radio) and RadioManAlpha_p (Sideband) are separate people in the bot. That's the owner's choice for now (2026-12-11). Linking a radio and a phone into one person is designed (spec §24: messages go to whichever device was heard last) but not built."),
    ('What if someone gets a new phone or radio?', 'The identity lives on the device. A new phone or a Sideband reinstall without restoring its identity, or a radio reflashed with a new key or replaced, shows up as a new person. The old record keeps its history; role, tags and web account have to be moved over by hand.'),
    ("How is a web account linked to someone's radio or Sideband?", "It is born attached; it is never linked afterwards. (1) The person reaches any bot of the group first (a DM, an advert, or a Sideband message such as <b>help</b>); that makes their record, shared with the other bots. (2) An owner sends <b>webinvite NAME</b> (or Invite on the web Person page): the account is made on that record. (3) The setup code goes to that radio or Sideband; typing it in proves they hold the device, then they pick a username and password. (4) Every later sign-in is the password plus a code sent to the same device. <b>webinvite</b> for a name no bot has heard says it doesn't know them."),
    ('What about someone with no radio and no Sideband?', "They can send a STATREP on the web without an account; it shows as <i>Name (web, not verified)</i>, and an owner can link it to the real person on Review once they turn up on the mesh. They can't have a web account until then (accounts without a device: not planned)."),
    ('Who can see the full STATREPs from outside the home?', "Signed-in owners and people tagged <b>statrep</b> (net control), on the bot's public address (<b>[web] outside_detail</b>, on by default). Everyone else sees the board. Owner pages stay on the owners' address."),
    ('What is shared by the whole group, and what belongs to one bot?', "Shared by every bot of the group (change it on any bot, the others follow within about a minute): people, roles and tags, profiles and the profile field list, STATREPs and the STATREP questions, rooms, web accounts, who heard whom, and the group settings. Per bot: its radio and channels, its owners (the Pi's owners), its delivery queue, and its web address and internet settings."),
    ('Which bot should I message?', "Any of them: they give the same answers about the group. A bot without a radio still answers over Sideband; what it has to send to someone's radio it passes to the bot that heard that radio."),
    ("What's the difference between a channel and a room?", "A <b>channel</b> (Public, #test, Geeks) is MeshCore radio only: a name and a key, and a message is <b>one broadcast</b> that any radio in range holding the key hears. Nothing is stored, resent or confirmed. A <b>room</b> is a group the bots keep: each post goes to <b>each member on their own</b>, by MeshCore DM to radio people and by LXMF to Sideband people, and waits up to 15 days for anyone who's away. For a group with Sideband people in it, or people who may be off the air, use a room; for open radio chatter, a channel (one packet, however many listen)."),
    ('Does a channel message reach Sideband people?', "No, never, from any bot. Channels exist only on MeshCore radios; the bots don't copy channel messages to LXMF. Sideband people can read a channel's log afterwards (<b>last #test 20</b>, <b>days #test 1</b>) from a bot that logs that channel, today only One."),
    ('Which radio sends a channel message?', "Usually not a bot at all: when you type in a channel in the MeshCore app, <b>your own radio</b> broadcasts it and repeaters pass it on. A bot that has the channel only hears and logs it. A bot transmits on a channel in just two cases, a post from its web <b>Talk</b> page and an answer to <b>!info</b>, and then always from <b>its own radio</b>, on channels in that radio's slots."),
    ('Are channels shared by the group like rooms are?', 'No. Each bot\'s channels are the slots on its own radio: One having #test doesn\'t give Two or Zero #test. Each bot with a radio needs a channel added itself (<b>addchan #name</b>, or <b>add_channel.py</b> on the Pi for a private one). "Created on a bot" just means "on that bot\'s radio"; any radio holding the key is in the channel.'),
    ('Can a bot without a radio use channels?', 'No. It can\'t join one (<b>addchan</b> needs the radio), and a channel post on its web Talk page fails with "The radio isn\'t connected right now"; it isn\'t handed to a bot that has a radio. It has no channel log either, since it never heard any. Today One is the only bot with a radio, so every channel message a bot sends comes from One.'),
    ('Who sees what in a STATREP?', "Everyone, even signed out: the board, each person's colour, few words and how long ago. Owners and people tagged <b>statrep</b> (net control): every answer, where it was sent from, who hasn't reported. Over the mesh nobody ever gets an exact position. Guests are marked <i>(guest)</i>; a STATREP sent on the web without signing in is marked <i>(web, not verified)</i>."),
    ('Can someone send a STATREP without an account?', 'Yes, on the web: at home always; from outside only while <b>[web] outside_anonymous</b> is on (capped at 30 a day per bot, 6 an hour per device). A name or callsign the bots already know is asked to sign in instead, so nobody can report as someone else. By radio or Sideband anyone can send <b>st g|y|r</b>.'),
    ("Why do the bot's Sideband replies look like its radio replies?", "Sideband shows no tabs and no coloured emoji, in a font where letters have different widths, so columns don't line up. Replies are plain lines, the same on both; over Sideband a long list comes as one message instead of several."),
    ("Where do the bots' notices to owners go?", "To every owner's Sideband, and to an owner's radio by the bot's own radio, or, from a bot without one, through the bot that heard that radio, marked with where it came from (<b>[Zero] ...</b>). A sync only sends a notice when it fails or repairs a lot, so a quiet group sends none."),
    ('How far is someone from me, and who can find me?', "Send <b>where NAME</b>: their newest position, and the distance and heading <b>from you</b> (from the device you asked from: your radio's or your phone's newest position), e.g. 2.3 km at 205 deg SW, with how old each position is. Nothing is measured from a bot; <b>where bot</b> or <b>where One</b> gives a bot's position from you. Your location is <b>private by default</b>: nobody can find you, owners included, until you send <b>share location everyone</b> (any user) or <b>share location searchteam</b> (only people with the <b>searchteam</b> tag; owners have it), or set it on the web Profile page. <b>where</b> about yourself always works. Distances are in km or miles (a group setting)."),
    ('What happens when a bot is off or loses the internet?', "The others carry on. When it's back it catches up by itself (its peers' change logs, then an audit); messages waiting for people wait in the queue. Every bot is backed up nightly to another Pi, and Zero uploads all three, encrypted, to Mega."),
]


def build() -> None:
    s = []
    s.append(Paragraph("RoboCore system overview", TITLE))
    s.append(Paragraph("MeshCore and LXMF, two bots on two Pis, and how people on either reach each other",
                       SUB))
    s.append(Spacer(1, 10))
    s.append(big_picture())
    s.append(Spacer(1, 4))
    s.append(Paragraph(
        f"{col('Orange', MESH)}: MeshCore over LoRa (DMs and channels; ~150 bytes a message). "
        f"{col('Blue', LXMF)}: LXMF to a person on Sideband, over the internet. "
        f"{col('Purple', FED)}: bot to bot (federation), also LXMF. "
        "* RoboCore-Two's radio isn't fitted yet; until then it serves LXMF people and its peer.", SMALL))
    s.append(Spacer(1, 6))
    s.append(Paragraph(
        "Each Pi runs the same three services (One also runs the web pages, <b>robocore-web</b>, below). "
        "<b>robocore-listener</b> owns the radio and does all the "
        "work: commands, rights, rooms, relays, the <b>delivery engine</b> (a queue per person that waits "
        "for people who are away) and federation. <b>robocore-lxmf</b> holds the bot's LXMF address. "
        "<b>rnsd</b> is Reticulum. The bots are <b>peers</b> in one <b>federation group</b>: people, rooms, "
        "STATREPs, profiles, settings and web logins are the group's, kept the same on every bot over "
        "LXMF, so to the people using them they act as one.", BODY))

    s.append(PageBreak())
    s.append(Paragraph("Three ways to talk", H1))
    s.append(table([
        ["You want to...", "Use", "Send to your bot", "Crosses to the other bot and network?"],
        ["reach one person, wherever they are", "a message (relay)", c("@NAME text") + ", answer with " + c("re text"),
         "<b>Yes.</b> The bot that heard them last delivers it; it waits up to 7 days if they're away"],
        ["talk as a group, both networks, both bots", "a room",
         c("join net") + ", " + c("use net") + ", then plain text (or " + c(">net text") + ")",
         "<b>Yes.</b> In a federation group every room is on every bot. Everyone gets every post, "
         "even after being away"],
        ["a quick call to radios nearby", "a channel",
         "post in the channel in your MeshCore app; anyone may replay it with " + c("last #test 20"),
         "<b>No.</b> A channel is a radio broadcast on one mesh. Sideband people can only replay it"],
    ], [1.45 * inch, 1.0 * inch, 2.35 * inch, 2.5 * inch]))
    s.append(Spacer(1, 4))
    s.append(Paragraph(
        "First, the bot has to know you: send it anything (" + c("help") + ") and, on MeshCore, an "
        "advert. You start as a <b>guest</b> (" + c("info") + ", " + c("help") + ", STATREPs). An owner "
        "sends " + c("allow YOURNAME") + " and you're a <b>user</b> on both bots. Your MeshCore radio and "
        "your Sideband are two separate people to the bots: each is allowed on its own.", BODY))

    s.append(Paragraph("1. A message to one person", H2))
    s.append(Paragraph(
        "Bob (Sideband, usually talks to Two) writes to Ann (MeshCore radio, near One). Two knows One's "
        "radio heard Ann, so it hands the message to One, which sends it over LoRa. Ann's answer goes "
        "straight back from One to Bob: LXMF people are reached over the internet from any bot.", BODY))
    s.append(strip(RELAY))
    s.append(table([
        ["Send", "Does"],
        [c("@Ann are you on?"), "sends Ann " + c("[Bob] are you on?") + ". The name can be the start of "
         "theirs; it works for MeshCore and Sideband people, on either bot"],
        [c("re yes, 7pm"), "answers whoever last wrote to you, without typing the name"],
        [c("receipts on"), "tells you about every delivery; by default you hear only when someone is away "
         "(\"Ann is away: kept...\") and again when it gets through"],
    ], [1.8 * inch, 5.5 * inch]))
    s.append(Paragraph(
        "If Ann is out of range, One keeps the message and sends it when its radio hears her again (an "
        "advert or a DM), with the time it was sent; Bob is told both times. Sideband people are sent "
        "to directly; if the phone is off, the message waits until it announces or writes to a bot.", SMALL))

    s.append(CondPageBreak(5 * inch))
    s.append(Paragraph("2. A room", H2))
    s.append(Paragraph(
        "In a federation group a room is the group's: made on any bot, it's on every bot, with the same "
        "members, posts, passwords, bans and read positions. Here an owner made <b>net</b> on Two (from "
        "Sideband); Ann joins through One, Bob is on Two, and it's <b>net</b> on both. Exactly one bot "
        "sends each post to each person: the one that heard them last. (A peer <i>outside</i> the group "
        "sees only rooms shared with " + c("rset ROOM federate yes") + ", listed as net@Two.)", BODY))
    s.append(strip(ROOM))
    s.append(table([
        ["Who", "Sends", "Does"],
        ["owner (on any bot)", c("radd net"), "makes the room; every bot of the group has it"],
        ["anyone allowed", c("rooms"), "lists rooms"],
        ["", c("join net"), "joins (add the password if it has one), on any bot"],
        ["", c("use net"), "plain text now posts to the room; commands still work; " + c("use -") + " stops"],
        ["", c(">net text"), "posts one message without " + c("use")],
        ["", c("who net") + ", " + c("last net 20") + ", " + c("mute net 2h") + ", " + c("leave net"),
         "members, catch up, quiet for a while, leave; what you read on one bot isn't sent again by another"],
    ], [1.45 * inch, 2.45 * inch, 3.4 * inch]))
    s.append(Paragraph(
        "Each member's copy waits for them separately, so one person being away never holds up the rest.",
        SMALL))

    s.append(CondPageBreak(4 * inch))
    s.append(Paragraph("3. A channel", H2))
    s.append(Paragraph(
        "A MeshCore channel (Public, #test, a private one) is a broadcast on one radio mesh: every radio "
        "in range that has the channel hears it, the bot included, and nothing waits for anyone. The bot "
        "logs it (if the channel is logged), so people on either network can replay it by DM. Channels "
        "are <b>not</b> passed between bots (a channel link is designed, spec §9, but not built). "
        "To talk across bots and networks, use a room.", BODY))
    s.append(strip(CHANNEL))
    s.append(table([
        ["Send", "Does"],
        ["(in the channel, in your MeshCore app)", "talks to every radio on that mesh that has the channel"],
        [c("channels") + ", " + c("info #test"), "the bot's channels and whether each is logged"],
        [c("join #test") + ", " + c("join Geeks password"), "membership; a private channel needs its password "
         "(or " + c("verify Geeks") + " on MeshCore)"],
        [c("last #test 20") + ", " + c("days #test 2"), "replays it by DM; over Sideband it comes as one message. "
         "Private channels replay only to members"],
        [c("!info") + " / " + c("!help") + " (posted in a channel)", "the bot answers in the channel"],
    ], [2.4 * inch, 4.9 * inch]))

    s.append(CondPageBreak(3.5 * inch))
    s.append(Spacer(1, 8))
    s.append(Paragraph("How it fits together", H1))
    s.append(Paragraph("Two kinds of people", H2))
    s.append(table([
        ["", "MeshCore person (Ann)", "LXMF person (Bob)"],
        ["Identity", "radio public key", "LXMF address (Sideband, MeshChat)"],
        ["Reaches a bot by", "LoRa DM to that bot's radio", "LXMF over the internet, to any bot"],
        ["Near a bot means", "that bot's radio heard them in the last 24 h", "nothing: any bot can reach them"],
        ["Message size", "~150 bytes; long text comes in parts (1/3)...", "no limit; playback comes as one message"],
        ["Commands", "all", "all but " + c("where") + ", " + c("verify")],
    ], [1.3 * inch, 3.0 * inch, 3.0 * inch]))

    s.append(Paragraph("Waiting for people who are away", H2))
    s.append(Paragraph(
        "Everything a bot sends to a person (relays, room posts, playback, notes) goes through its delivery "
        "engine: one queue per person, in order, each message acknowledged. MeshCore: a DM, a resend, a "
        "flood; no ACK and the person is <b>parked</b> until the radio hears them again. The radio is only "
        "tried for people it heard in the last 24 h. LXMF: sent directly (never left at a propagation "
        "node); a failed send parks the person until their app announces or they write. Held messages "
        "keep for 7 days (room posts 15) and arrive with the time they were sent.", BODY))

    s.append(KeepTogether([Paragraph("What the bots share", H2), table([
        ["Shared", "How"],
        ["People", "roles, names, aliases, tags, profiles; the latest change wins. Pi owners stay per bot; "
         "group owners are owners on every bot"],
        ["Who is near whom", "each bot's \"my radio heard Ann at 22:05\" (at most every 30 min a person), with "
         "the place if places are shared; Sideband people's names too, so " + c("@Bob") + " works everywhere"],
        ["Relays", c("@name") + " goes to the bot that heard that person most recently; notes and "
         + c("re") + " come back"],
        ["Rooms", "every room, member, post, ban and read position, on every bot of the group"],
        ["STATREPs, settings, web logins", "the group's: one password works on every bot's pages"],
        ["Channels", "not shared"],
        ["Channels' keys, message logs, delivery queues, radio", "each bot keeps its own"],
    ], [1.6 * inch, 5.7 * inch])]))
    s.append(Paragraph(
        "The rule behind it: <b>identity is shared, reachability is local.</b> A bot uses its radio only "
        "for people its radio heard; no bot floods the mesh for someone who isn't near it.", BODY))
    s.append(Paragraph(
        "<b>Keeping them the same.</b> Each change goes to the other bots at once (the change log; it waits "
        "while a bot is down). Each night every pair of bots checks it holds the same data and repairs what "
        "differs (audit); once a month each bot copies everything from another (full sync). A new or "
        "rebuilt bot does a full sync before anything else: see rebuild-a-bot.md.", BODY))
    s.append(Paragraph(
        "<b>Moving between bots.</b> The bot that heard you last sends to you. If One holds a post for you "
        "and gives up for now (no ACK for about 90 s, you're <i>parked</i>), and later Two's radio hears you, "
        "Two tells One and One hands everything waiting for you to Two (room posts, @ messages, receipts; "
        "oldest first, with their original times). Nothing waits on One for you to come back. Command "
        "answers and playbacks aren't handed over; channels never are (a channel post is one broadcast "
        "every radio in range hears by itself).", BODY))

    s.append(Paragraph("Status", H2))
    s.append(table([
        ["MeshCore commands, rooms, relays, waiting for people", "built, verified on air"],
        ["LXMF commands; LXMF people in rooms and relays; MeshCore to LXMF and back", "built, verified on air"],
        ["Federation: peers, heartbeat, up/down", "built, verified on air (One and Two)"],
        ["One system per group: people, profiles, STATREPs, settings, rooms, web logins, who heard whom",
         "built 2026-12-11, merged on air (One and Two); tested with 100 people and a rebuilt bot"],
        ["Rooms across the two bots, MeshCore on One and Sideband on Two", "built, verified on air "
         "(2026-12-10, both directions; the group's rooms 2026-12-11)"],
        ["Relays through the other bot's radio to its MeshCore people", "built and tested; needs "
         "RoboCore-Two's radio to try on air"],
        ["Web pages: sign-in by mesh code, profiles, STATREPs (also without signing in), owners' pages",
         "built, verified (RoboCore-One, 2026-12-10)"],
        ["Web pages from the internet (Cloudflare Tunnel; owners' pages behind Cloudflare Access)",
         "built, verified from a phone off Wi-Fi"],
        ["Talk on the web: read and post to rooms and channels, join and leave rooms",
         "built; room and channel posts verified on air"],
        ["One and Two linked directly over the home network", "built, verified (1 hop each way)"],
        ["Handing waiting messages to the bot that heard you", "built and tested; needs RoboCore-Two's radio"],
        ["Channel links between bots", "not built (spec §9)"],
    ], [4.4 * inch, 2.9 * inch], head=False))
    s.append(PageBreak())
    s.append(Paragraph("The web pages", H1))
    s.append(Paragraph(
        "RoboCore-One also has web pages, for STATREPs (status reports), profiles and running the bot. "
        "Open <b>http://RoboCore-One.local:8080</b> on the home network, or the bot's web address from "
        "anywhere (through a Cloudflare Tunnel; the owners' pages also need a Cloudflare sign-in). "
        "They work on a phone, need no app, and look the same in light and dark.", BODY))
    s.append(web_picture())
    s.append(Spacer(1, 4))
    s.append(Paragraph(
        "<b>Signing in</b>: an owner sends " + c("webinvite NAME") + " over the mesh; the bot DMs that person "
        "a setup code and they pick a username and password. After that: password, then a code by DM (a "
        "trusted browser skips the code for 30 days). Lost password: DM the bot " + c("web reset") + ".", BODY))
    s.append(table([
        ["Who", "Page", "What it's for"],
        ["anyone, no sign-in", "Board",
         "everyone's current colour (green, yellow, red) and few words, red first, with counts"],
        ["", "Send a STATREP", "the form; signed out it asks for a name or callsign. A name the bot already "
         "knows is asked to sign in; any other is saved as <i>web, not verified</i>"],
        ["signed in", "Me, Profile", "my STATREP, my profile by section with who sees each field (private, "
         "local, shared), rooms, channels, password, signed-in browsers"],
        ["", "Send a STATREP, My STATREPs", "big G/Y/R buttons and a few words; the optional questions folded "
         "below; same as last time; every report I've sent"],
        ["users and owners", "Talk", "rooms and channels: read them as " + c("last") + " gives them, post "
         "(" + c("[room] Name (web): text") + "; channels only where an owner allowed it, on the air), join "
         "and leave rooms; shared rooms on the other bot show the last 50 posts passed on to you"],
        ["owners and the " + c("statrep") + " tag", "STATREPs: Matrix", "one row per person, a coloured ball "
         "per category; filters; CSV and a printable copy"],
        ["", "Reports in", "who has and hasn't reported; enter one taken by voice; owners open and end a "
         "STATREP call"],
        ["", "Review", "every report in full; link a <i>web, not verified</i> name to the real person"],
        ["owners", "People, Person", "everyone, their profile, tags, allow / guest / block, web account"],
        ["", "Seen, Traffic and usage", "everyone heard and how; messages per day, relays between Sideband "
         "and the radio, commands, ACK rate, busiest hours (charts)"],
        ["", "Channels and rooms", "members and counts; what was <b>recorded</b> in logged ones (never the "
         "unrecorded ones); record on/off"],
        ["", "System, Settings, Audit, Fields", "the health checks as tiles; the settings; who changed "
         "what; reword or retire profile fields and STATREP questions; delete web spam on Review"],
    ], [1.35 * inch, 1.75 * inch, 4.2 * inch]))
    s.append(Paragraph(
        "Everything an owner does on the web follows the same rules as the mesh commands (owners can't be "
        "changed, roles go to the other bot) and is logged with their name. A STATREP is the same report "
        "whether it came by radio (" + c("st y power out") + "), Sideband or the web.", SMALL))

    s.append(Paragraph("FAQ", H1))
    for q, a in FAQ:
        s.append(KeepTogether([Paragraph("<b>" + q + "</b>", BODY), Paragraph(a, BODY), Spacer(1, 3)]))

    s.append(Spacer(1, 8))
    s.append(Paragraph(
        f"Built {time.strftime('%Y-%m-%d')} by docs/make_overview_pdf.py from the design in "
        "docs/system-overview.md. Every command: RoboCore-commands.pdf. Rooms in one page: "
        "rooms-quick-guide.md. The web pages for users: user-guide.md, section 7b.", SMALL))

    doc = SimpleDocTemplate(str(OUT), pagesize=letter, leftMargin=0.6 * inch, rightMargin=0.6 * inch,
                            topMargin=0.55 * inch, bottomMargin=0.7 * inch, title="RoboCore system overview",
                            author="RoboCore")
    doc.build(s, onFirstPage=footer, onLaterPages=footer)
    print(f"wrote {OUT}")


if __name__ == "__main__":
    build()
