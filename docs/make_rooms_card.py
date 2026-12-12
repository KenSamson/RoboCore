#!/usr/bin/env python3
"""Build docs/RoboCore-rooms-card.pdf: the room commands on one page.

    python docs/make_rooms_card.py

Needs reportlab (pip install reportlab), on the PC. Stops with an error if
the card no longer fits on one page. The full story is in the user guide
section 6 and docs/rooms-quick-guide.md; keep this card in step with them.
"""
from __future__ import annotations

import sys
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

HERE = Path(__file__).resolve().parent
OUT = HERE / "RoboCore-rooms-card.pdf"

INK = colors.HexColor("#262A40")
GREEN = colors.HexColor("#288246")
BLUE = colors.HexColor("#285CAA")
SHADE = colors.HexColor("#EEF2F8")

TITLE = ParagraphStyle("t", fontName="Helvetica-Bold", fontSize=18, leading=22, textColor=INK)
SUB = ParagraphStyle("s", fontName="Helvetica", fontSize=10.5, leading=13.5, textColor=INK)
HEAD = ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=13, leading=16, textColor=GREEN, spaceBefore=10,
                      spaceAfter=3)
CELL = ParagraphStyle("c", fontName="Helvetica", fontSize=10, leading=12.4, textColor=INK)
CMD = ParagraphStyle("m", fontName="Courier-Bold", fontSize=10, leading=12.4, textColor=BLUE)
NOTE = ParagraphStyle("n", fontName="Helvetica-Oblique", fontSize=9.5, leading=12, textColor=INK, spaceBefore=6)


def c(s: str) -> str:
    """Inline command text."""
    return f"<font face='Courier-Bold' color='#285CAA'>{s}</font>"


SECTIONS = [
    ("Make a room (owner)", [
        ("radd geeks", "Create the room <b>geeks</b>; you're its owner. Names: a-z, 0-9, _ or -, up to 20; "
                       "not a channel's name. Also reopens a closed room."),
        ("rdel geeks", "Close it (members and posts are kept; " + c("radd geeks") + " reopens it)."),
    ]),
    ("Put people in it (owner)", [
        ("member add geeks Chris", "Add Chris. He gets every post from then on: no need to join or "
                                   + c("use") + " the room."),
        ("member add geeks Fred reader", "Add as <b>reader</b>: gets posts, can't post. "
                                         "<b>member</b> (default) reads and posts; <b>owner</b> co-owns the room. "
                                         "The same command changes someone's role."),
        ("member del geeks Chris", "Take someone out (also " + c("kick Chris geeks") + ")."),
        ("who geeks", "The members."),
    ]),
    ("Who may join (owner)", [
        ("rset geeks invite on", "Invite-only: only owners add people (" + c("off") + " to open it again)."),
        ("rpw geeks tuesday42", "A password: people join with " + c("join geeks tuesday42") + ". "
                                + c("rpw geeks -") + " removes it."),
        ("rset geeks readonly on", "Only room owners post (an announcements room)."),
        ("ban Chris geeks 7d spam", "Ban (days optional); " + c("unban Chris geeks") + ", " + c("bans") + "."),
    ]),
    ("Post and read (members)", [
        (">geeks hi all", "Post one message to the room."),
        ("use geeks", "From now on your plain text goes to the room. " + c("use -") + " stops; "
                      + c("use") + " alone says which room. Commands still work meanwhile."),
        ("rooms", "The rooms you can join."),
        ("join geeks", "Join one (" + c("join geeks tuesday42") + " if it has a password)."),
        ("leave geeks", "Leave it."),
        ("last geeks 20", "Replay the last 20 posts (" + c("days geeks 2") + ": the last 2 days); "
         + c("stop") + " cancels a replay."),
        ("mute geeks 2h", "Pause the room's posts for 2 hours; " + c("mute geeks off") + " resumes them."),
    ]),
]


def table(rows):
    data = [[Paragraph(cmd.replace("<", "&lt;"), CMD), Paragraph(what, CELL)] for cmd, what in rows]
    t = Table(data, colWidths=[2.6 * inch, 4.7 * inch])
    t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 0), (-1, -1), [colors.white, SHADE]),
        ("LINEBELOW", (0, -1), (-1, -1), 0.5, colors.HexColor("#CDD6E8")),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
    ]))
    return t


def main() -> int:
    pages = []
    doc = SimpleDocTemplate(str(OUT), pagesize=letter, leftMargin=0.6 * inch, rightMargin=0.6 * inch,
                            topMargin=0.5 * inch, bottomMargin=0.5 * inch, title="RoboCore rooms: commands",
                            author="RoboCore")
    story = [
        Paragraph("RoboCore rooms: the commands", TITLE),
        Paragraph("Send these as a DM to any RoboCore bot, by MeshCore radio or Sideband (LXMF). A room is a "
                  "group chat the bot keeps: every member gets every post as their own message, "
                  "<font face='Courier'>[geeks] Ken: hi all</font>, even if they were away when it was sent. "
                  "In a federation group the room is on every bot, so it doesn't matter which bot you talk to.",
                  SUB),
    ]
    for head, rows in SECTIONS:
        story += [Paragraph(head, HEAD), table(rows)]
    story += [
        Paragraph("A quick start: " + c("radd geeks") + ", " + c("member add geeks Chris") + ", "
                  + c("member add geeks Fred") + ", " + c("use geeks") + ", then just type. "
                  "\"Owner\" commands are for the bot's owners, or someone an owner gives them to with "
                  + c("perms") + ". You need to be allowed to use the bot to be in rooms (guests can't). "
                  "Up to 32 members a room by default.", NOTE),
        Spacer(1, 2),
        Paragraph("More: the user guide, section 6, and the rooms quick guide.", NOTE),
    ]
    doc.build(story, onFirstPage=lambda cv, d: pages.append(1), onLaterPages=lambda cv, d: pages.append(1))
    if len(pages) != 1:
        print(f"{OUT} is {len(pages)} pages: make it shorter", file=sys.stderr)
        return 1
    print(f"{OUT} (1 page)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
