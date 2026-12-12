"""A STATREP across three bots: Ken sends it, Chris reads it by radio, Fred on the web.

The same three places and bots as room_three_bots.py: Ken (Sideband/LXMF)
at Zero (no radio), Chris (MeshCore radio) at One, Fred at Two, here with a
laptop. Ken sends `st y power out` to Zero; Zero saves STATREP #57 (yellow);
STATREPs are group-wide, so every bot has it; Chris sends `statreps` to One
and gets `Y 2m  Ken: power out`; Fred opens Two's web Board and sees the
same. "The end".

10 s at the start to take in the layout, 10 s of "The end" at the end.
Same look as sample_relay.py (docs/video-style.md, docs/video-pipeline.md).

Run:   python video/make_video.py statrep_three_bots [--at 20,55 | --sheet 8 | --draft]
Out:   video/out/statrep_three_bots.mp4, video/out/statrep_three_bots_captions.txt
"""
from __future__ import annotations

import random
import sys
from pathlib import Path

from PIL import Image, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sample_relay import (BLUE, GREEN, GREY, INK, SS, W, H, FPS, Pen, make_paper, prog,  # noqa: E402,F401
                          radio)
from relay_two_bots import bot, msg, note, phone, tick, travel  # noqa: E402
from room_three_bots import CHRIS, FRED, KEN, LOW_LANE, MID, ONE, TOP_LANE, TWO, ZERO, lane  # noqa: E402,F401

NAME = "statrep_three_bots"
SECONDS = 88
AMBER = (200, 150, 30)        # STATREP yellow (Y = some problems)
WORDS = "power out"
SEND = f"st y {WORDS}"
SAVED = f'Saved STATREP #57: Y "{WORDS}"'
LINE = f"Y 2m  Ken: {WORDS}"
PANEL = (835, 30, 415, 225)   # Fred's browser, shown big: x, y, w, h


def laptop(pen: Pen, cx, cy, key, p=1.0, color=INK):
    """A laptop: screen (hatched when on) over a keyboard base."""
    pen.rect(cx - 55, cy - 58, 110, 72, (key, "scr"), prog(p, 0, 0.45), color=color, width=3)
    pen.fill_hatch(cx - 51, cy - 54, 102, 64, (key, "h"), prog(p, 0.45, 0.7), color=(120, 170, 210))
    pen.stroke([(cx - 68, cy + 30), (cx + 68, cy + 30), (cx + 55, cy + 14), (cx - 55, cy + 14), (cx - 68, cy + 30)],
               (key, "base"), prog(p, 0.65, 1.0), color=color, width=3)


def sr_tag(pen: Pen, cx, cy, key, p):
    """A small amber tag on a bot: it has Ken's STATREP."""
    if p <= 0:
        return
    pen.rrect(cx - 50, cy - 88, 100, 30, 10, (key, "tag"), prog(p, 0, 0.6), color=AMBER, width=2.4)
    pen.text("Ken: Y", cx, cy - 74, 22, (key, "tagt"), prog(p, 0.4, 1.0), color=AMBER)


def board(pen: Pen, t, key="web"):
    """Fred's browser, big: Two's web Board with Ken's line."""
    x, y, w, h = PANEL
    p = prog(t, 54.5, 56.0)
    pen.rrect(x, y, w, h, 12, (key, "win"), p, width=2.8)
    pen.stroke([(x, y + 40), (x + w, y + 40)], (key, "bar"), prog(t, 55.6, 56.2), width=2.2)
    for i in range(3):
        pen.circle(x + 22 + i * 20, y + 20, 6, (key, "dot", i), prog(t, 55.8, 56.4), width=2)
    pen.text("RoboCore-Two:  Board", x + 90, y + 20, 22, (key, "url"), prog(t, 56.0, 57.2), anchor="lm")
    pen.text("STATREPs:  R0  Y1  G0", x + 24, y + 80, 26, (key, "cnt"), prog(t, 62.0, 63.5), anchor="lm")
    q = prog(t, 64.0, 65.0)
    if q > 0:
        pen.circle(x + 40, y + 140, 14, (key, "ball"), q, color=AMBER, width=3)
        pen.fill_hatch(x + 30, y + 130, 20, 20, (key, "ballh"), q, color=AMBER, gap=5)
    pen.text(f"Ken   2m   {WORDS}", x + 68, y + 140, 28, (key, "row"), prog(t, 64.6, 66.6), anchor="lm")
    pen.text("(anyone can open the Board)", x + 24, y + 195, 20, (key, "note"), prog(t, 67.0, 68.5), color=GREY,
             anchor="lm")
    # zoom lines from the laptop's screen to the big window
    zq = prog(t, 54.0, 55.0)
    pen.stroke([(FRED[0] - 55, FRED[1] - 58), (x, y + h)], (key, "z1"), zq, color=GREY, width=1.8, dash=2)
    pen.stroke([(FRED[0] + 55, FRED[1] - 58), (x + w, y + h)], (key, "z2"), zq, color=GREY, width=1.8, dash=2)


CAPTIONS = [  # (from, to, text): also the timing sheet for the voice-over
    (0.3, 10.0, "Ken, Chris and Fred: three places, three bots"),
    (10.0, 18.0, f"Ken sends his STATREP:  {SEND}"),
    (18.0, 24.0, "Zero saves it: STATREP #57, yellow"),
    (24.0, 32.0, "STATREPs are shared: every bot has it"),
    (32.0, 40.0, "Chris asks One by radio:  statreps"),
    (40.0, 48.0, "One answers from the same reports"),
    (48.0, 54.0, "Chris sees: Ken is yellow, power out"),
    (54.0, 62.0, "Fred opens RoboCore-Two's web pages"),
    (62.0, 70.0, "The Board: everyone's colour and few words"),
    (70.0, 78.0, "One report, three ways: Sideband, radio, web"),
    (78.0, 88.0, "The end"),
]


def draw_frame(frame: int, paper: Image.Image) -> Image.Image:
    t = frame / FPS
    r = random.Random(frame)
    dx, dy = r.randint(0, 6) * SS, r.randint(0, 6) * SS
    img = paper.crop((dx, dy, dx + W * SS, dy + H * SS))
    pen = Pen(img, frame)

    # ---- the cast (drawn on over the first ~8 s, then held for the layout) ----
    phone(pen, *KEN, "ken", prog(t, 0.4, 1.6))
    pen.text("Ken", KEN[0], KEN[1] + 80, 34, "lken", prog(t, 1.4, 1.9))
    pen.text("LXMF (Sideband)", KEN[0], KEN[1] + 99, 24, "sken", prog(t, 1.8, 2.5), color=BLUE)
    bot(pen, *ZERO, "zero", prog(t, 1.2, 2.8), lora=False)
    pen.text("RoboCore-Zero", ZERO[0], ZERO[1] + 85, 34, "lzero", prog(t, 2.6, 3.2))
    pen.text("no radio", ZERO[0], ZERO[1] + 112, 24, "szero", prog(t, 3.0, 3.5), color=GREY)
    pen.text("Place 1", 110, KEN[1], 26, "p1", prog(t, 3.2, 3.8), color=GREY)

    radio(pen, *CHRIS, "chris", prog(t, 2.6, 3.8))
    pen.text("Chris", CHRIS[0], CHRIS[1] + 85, 34, "lchris", prog(t, 3.6, 4.1))
    pen.text("MeshCore radio", CHRIS[0], CHRIS[1] + 110, 24, "schris", prog(t, 4.0, 4.6))
    bot(pen, *ONE, "one", prog(t, 3.2, 4.8), side=-1)
    pen.text("RoboCore-One", ONE[0], ONE[1] + 85, 34, "lone", prog(t, 4.6, 5.2))
    pen.text("MeshCore radio", ONE[0], ONE[1] + 110, 24, "sone", prog(t, 5.0, 5.5), color=GREEN)
    pen.text("Place 2", (CHRIS[0] + ONE[0]) / 2, 600, 26, "p2", prog(t, 5.2, 5.8), color=GREY)

    bot(pen, *TWO, "two", prog(t, 4.0, 5.6), side=-1)
    pen.text("RoboCore-Two", TWO[0], TWO[1] + 85, 34, "ltwo", prog(t, 5.4, 6.0))
    pen.text("MeshCore radio, web", TWO[0], TWO[1] + 110, 24, "stwo", prog(t, 5.8, 6.3), color=GREEN)
    laptop(pen, *FRED, "fred", prog(t, 4.6, 5.8))
    pen.text("Fred", FRED[0], FRED[1] + 85, 34, "lfred", prog(t, 5.6, 6.1))
    pen.text("web browser", FRED[0], FRED[1] + 110, 24, "sfred", prog(t, 6.0, 6.6))
    pen.text("Place 3", (TWO[0] + FRED[0]) / 2, 600, 26, "p3", prog(t, 6.2, 6.8), color=GREY)

    # the links: LXMF, bot to bot, LoRa, web
    pen.stroke([(KEN[0] + 45, KEN[1]), (ZERO[0] - 95, ZERO[1])], "kz", prog(t, 6.2, 6.8), color=GREY, width=2, dash=3)
    pen.text("LXMF", (KEN[0] + ZERO[0]) / 2 - 10, KEN[1] - 22, 24, "kzl", prog(t, 6.6, 7.0), color=BLUE)
    pen.stroke([(ZERO[0] - 70, ZERO[1] + 125), (ONE[0] + 60, ONE[1] - 95)], "zo", prog(t, 6.6, 7.2), color=GREY,
               width=2, dash=3)
    pen.stroke([(ZERO[0] + 70, ZERO[1] + 125), (TWO[0] - 60, TWO[1] - 95)], "zt", prog(t, 6.8, 7.4), color=GREY,
               width=2, dash=3)
    pen.text("bot to bot", ZERO[0], 420, 22, "btb", prog(t, 7.2, 7.8), color=GREEN)
    pen.stroke([(CHRIS[0] + 45, CHRIS[1]), (ONE[0] - 150, ONE[1])], "co", prog(t, 7.0, 7.5), color=GREY, width=2,
               dash=3)
    pen.text("LoRa", (CHRIS[0] + ONE[0]) / 2 - 20, CHRIS[1] + 25, 22, "col", prog(t, 7.3, 7.7), color=GREY)
    pen.stroke([(TWO[0] + 88, TWO[1]), (FRED[0] - 70, FRED[1])], "tf", prog(t, 7.2, 7.7), color=GREY, width=2,
               dash=3)
    pen.text("web", (TWO[0] + FRED[0]) / 2 + 10, TWO[1] + 25, 22, "tfl", prog(t, 7.5, 7.9), color=BLUE)

    # ---- Ken sends his STATREP ----
    if 10.0 <= t < 12.0:
        msg(pen, *lane(KEN), SEND, "send", prog(t, 10.0, 12.0))
    pos = travel(t, [(12.0, 18.0, lane(KEN), lane(ZERO), 15)])
    if pos:
        msg(pen, *pos, SEND, "send", 1)
    pos = travel(t, [(18.0, 24.0, lane(ZERO), lane(KEN), 15)])
    if pos:
        note(pen, *pos, SAVED, "saved", prog(t, 18.0, 18.6))
    if 24.0 <= t < 32.0:
        note(pen, *lane(KEN), SAVED, "saved", 1)

    # ---- every bot has it ----
    sr_tag(pen, *ZERO, "tz", prog(t, 19.0, 20.2))
    sr_tag(pen, *ONE, "to", prog(t, 25.5, 26.7))
    sr_tag(pen, *TWO, "tt", prog(t, 27.5, 28.7))
    for t0, to, key in ((24.0, ONE, "d1"), (26.0, TWO, "d2")):      # a dot runs down each bot-to-bot line
        q = prog(t, t0, t0 + 1.6)
        if 0 < q < 1:
            a = (ZERO[0] - 70 if to == ONE else ZERO[0] + 70, ZERO[1] + 125)
            b = (to[0] + 60 if to == ONE else to[0] - 60, to[1] - 95)
            x, y = a[0] + (b[0] - a[0]) * q, a[1] + (b[1] - a[1]) * q
            pen.circle(x, y, 7, (key, "dot"), 1, color=AMBER, width=4)

    # ---- Chris asks by radio ----
    if 32.0 <= t < 33.5:
        msg(pen, *lane(CHRIS), "statreps", "ask", prog(t, 32.0, 33.5))
    pos = travel(t, [(33.5, 40.0, lane(CHRIS), lane(ONE), 30)])
    if pos:
        msg(pen, *pos, "statreps", "ask", 1)
    pos = travel(t, [(40.0, 47.0, lane(ONE), lane(CHRIS), 30)])
    if pos:
        note(pen, *pos, LINE, "ans", prog(t, 40.0, 40.8), color=BLUE)
    if t >= 47.0:
        note(pen, *lane(CHRIS), LINE, "ans", 1, color=BLUE)
        tick(pen, 340, LOW_LANE + 5, "tickc", prog(t, 47.3, 48.0))

    # ---- Fred on the web ----
    if t >= 54.0:
        board(pen, t)
    if t >= 66.0:
        tick(pen, PANEL[0] + PANEL[2] - 55, PANEL[1] + 140, "tickf", prog(t, 66.5, 67.2))

    # ---- caption strip ----
    for a, b, s in CAPTIONS:
        if a <= t < b:
            size = 56 if s == "The end" else 40
            half = min(560, (13 if size == 56 else 9) * len(s) + 20)
            pen.text(s, W / 2, 650, size, ("cap", a), prog(t, a, a + (1.2 if size == 56 else 0.6)))
            pen.stroke([(W / 2 - half, 682), (W / 2 + half, 680)], ("capl", a), prog(t, a + 0.3, a + 0.9),
                       color=(200, 120, 90), width=2.2)

    img = img.resize((W, H), Image.LANCZOS)
    return img.filter(ImageFilter.UnsharpMask(radius=1, percent=40, threshold=2))
