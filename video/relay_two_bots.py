"""Ken on Sideband (LXMF) sends to Fred on a MeshCore radio, through two bots.

Part 1: Ken -> RoboCore-Two (LXMF) -> RoboCore-One (bot to bot) -> Fred's radio
(LoRa); Fred's radio ACKs; "Delivered" goes back One -> Two -> Ken.
Part 2: the same, but Fred's radio is off: One tries, Fred is parked, the
message waits at One (up to 7 days), Ken is told; days go by; Fred's radio
adverts, One sends at once, "Delivered (was held)" goes back to Ken.

Slow on purpose (the owner talks over it): 10 s at the start and the end,
every hop about 6 s. Same look as sample_relay.py (docs/video-style.md):
this script reuses its paper, pen and pieces.

Run:   python video/relay_two_bots.py                 (frames + MP4 + caption sheet)
       python video/relay_two_bots.py --frames 0,240,900   (just those frames, PNGs)
       python video/relay_two_bots.py --at 20,95       (frames at those seconds)
Out:   video/out/relay_two_bots.mp4, video/out/relay_two_bots_captions.txt
"""
from __future__ import annotations

import argparse
import math
import random
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sample_relay import (BLUE, GREEN, GREY, H, INK, OUT, RED, SS, W, FPS, Pen, bubble, hop, lerp,  # noqa: E402
                          make_paper, prog, radio, rings)

NAME = "relay_two_bots"
SECONDS = 139
FRED_NET = "MeshCore"      # the label for Fred's side (change here if needed)

# ---------- the cast positions ----------
KEN, TWO, ONE, FRED = (130, 320), (430, 320), (790, 320), (1150, 320)
UP = 130                               # messages travel this far above the row
BOX = (790, 520)                       # the "waiting" box under One


def up(p):
    return (p[0], p[1] - UP)


def phone(pen: Pen, cx, cy, key, p=1.0, color=INK):
    """A phone (Ken's Sideband): tall rounded body, screen, home button."""
    pen.rrect(cx - 30, cy - 54, 60, 108, 12, (key, "body"), prog(p, 0, 0.5), color=color)
    pen.rect(cx - 22, cy - 42, 44, 66, (key, "scr"), prog(p, 0.5, 0.75), color=color, width=2.2)
    pen.fill_hatch(cx - 20, cy - 40, 40, 62, (key, "hatch"), prog(p, 0.75, 1.0), color=(120, 170, 210))
    pen.circle(cx, cy + 40, 6, (key, "btn"), prog(p, 0.8, 1.0), color=color, width=2.2)


def bot(pen: Pen, cx, cy, key, p=1.0, lora=True, side=1):
    """A RoboCore Pi; with lora=False no radio on it (RoboCore-Two).
    side=-1 puts the radio on the left."""
    pen.rect(cx - 85, cy - 50, 170, 100, (key, "board"), prog(p, 0, 0.4), color=GREEN, width=3.2)
    pen.rect(cx - 28, cy - 23, 56, 46, (key, "chip"), prog(p, 0.4, 0.6), width=2.6)
    pen.fill_hatch(cx - 26, cy - 21, 52, 42, (key, "chiph"), prog(p, 0.6, 0.75), color=(110, 110, 120), gap=11)
    pins = [[(cx - 75 + i * 14, cy - 42), (cx - 75 + i * 14, cy - 36)] for i in range(11)]
    for i, pin in enumerate(pins[:int(11 * prog(p, 0.6, 0.85))]):
        pen.stroke(pin, (key, "pin", i), 1, width=2.4, amp=0.5)
    if lora:
        s = side
        pen.stroke([(cx + 85 * s, cy - 10), (cx + 105 * s, cy - 10)], (key, "usb"), prog(p, 0.7, 0.8), width=2.4)
        pen.rect(min(cx + 105 * s, cx + 139 * s), cy - 26, 34, 32, (key, "lora"), prog(p, 0.75, 0.9), width=2.4)
        pen.stroke([(cx + 127 * s, cy - 26), (cx + 131 * s, cy - 70)], (key, "lant"), prog(p, 0.85, 1.0), width=3.5)


def note(pen: Pen, x, y, text, key, p=1.0, color=GREEN):
    """A note bubble (no tail), kept inside the frame."""
    w = 26 + 15 * len(text)
    x = min(max(x, w / 2 + 14), W - w / 2 - 14)
    bubble(pen, x, y, text, key, p, color=color, w=w, tail=False)


def msg(pen: Pen, x, y, text, key, p=1.0):
    w = 26 + 15 * len(text)
    x = min(max(x, w / 2 + 14), W - w / 2 - 14)
    bubble(pen, x, y, text, key, p, w=w)


def travel(t, legs):
    """Where something is at time t along legs [(t0, t1, a, b, height)], or None."""
    for t0, t1, a, b, hgt in legs:
        if t0 <= t < t1:
            return hop(a, b, prog(t, t0, t1), hgt)
    return None


def tick(pen: Pen, x, y, key, p):
    pen.stroke([(x, y), (x + 12, y + 15), (x + 38, y - 25)], key, p, color=GREEN, width=5)


def red_x(pen: Pen, cx, cy, key, p):
    pen.stroke([(cx - 16, cy - 16), (cx + 16, cy + 16)], (key, 1), p * 2, color=RED, width=4)
    pen.stroke([(cx + 16, cy - 16), (cx - 16, cy + 16)], (key, 2), p * 2 - 1, color=RED, width=4)


CAPTIONS = [  # (from, to, text): also the timing sheet for the voice-over
    (0.3, 10.0, f"Ken (LXMF) to Fred ({FRED_NET}), through two bots"),
    (10.0, 14.0, "Ken types  @Fred hi  in Sideband"),
    (14.0, 20.0, "It goes to RoboCore-Two over LXMF"),
    (20.0, 24.0, "Two knows Fred's radio is heard by One"),
    (24.0, 30.0, "Two hands it to One, bot to bot"),
    (30.0, 36.0, "One sends it to Fred by radio (LoRa)"),
    (36.0, 40.0, "Fred's radio gets  [Ken] hi"),
    (40.0, 42.0, "Fred's radio says it got it"),
    (42.0, 50.0, "Ken is told: Delivered (receipts on)"),
    (50.0, 56.0, "Delivered."),
    (56.0, 60.0, "Now: Fred's radio is off"),
    (60.0, 64.0, "Ken sends another one"),
    (64.0, 70.0, "To Two over LXMF..."),
    (70.0, 76.0, "...and on to One"),
    (76.0, 84.0, "One tries... and again... no answer"),
    (84.0, 88.0, "Fred is parked: the message waits at One"),
    (88.0, 96.0, "Ken is told: Fred is away, it waits"),
    (96.0, 108.0, "Days can go by... up to 7"),
    (108.0, 112.0, "Fred's radio is back: it sends an advert"),
    (112.0, 118.0, "One hears it and sends at once"),
    (118.0, 121.0, "Fred gets it"),
    (121.0, 129.0, "Ken is told: Delivered (was held)"),
    (129.0, 139.0, "Not back in 7 days? It expires, and Ken is told."),
]


def draw_frame(frame: int, paper: Image.Image) -> Image.Image:
    t = frame / FPS
    r = random.Random(frame)
    dx, dy = r.randint(0, 6) * SS, r.randint(0, 6) * SS
    img = paper.crop((dx, dy, dx + W * SS, dy + H * SS))
    pen = Pen(img, frame)

    # ---- the cast (drawn on over the first 6 s, then held) ----
    fred_off = 57.0 <= t < 108.5
    fc = GREY if fred_off else INK
    phone(pen, *KEN, "ken", prog(t, 0.4, 1.6))
    pen.text("Ken", KEN[0], KEN[1] + 85, 34, "lken", prog(t, 1.4, 1.9))
    pen.text("LXMF (Sideband)", KEN[0], KEN[1] + 120, 24, "sken", prog(t, 1.8, 2.6), color=BLUE)
    bot(pen, *TWO, "two", prog(t, 1.2, 2.8), lora=False)
    pen.text("RoboCore-Two", TWO[0], TWO[1] + 85, 34, "ltwo", prog(t, 2.6, 3.2))
    pen.text("no radio", TWO[0], TWO[1] + 120, 24, "stwo", prog(t, 3.0, 3.5), color=GREY)
    bot(pen, *ONE, "one", prog(t, 2.2, 3.8))
    pen.text("RoboCore-One", ONE[0], ONE[1] + 85, 34, "lone", prog(t, 3.6, 4.2))
    pen.text("MeshCore radio", ONE[0], ONE[1] + 120, 24, "sone", prog(t, 4.0, 4.6), color=GREEN)
    radio(pen, *FRED, "fred", prog(t, 3.2, 4.6), color=fc, screen=not fred_off)
    pen.text("Fred", FRED[0], FRED[1] + 85, 34, "lfred", prog(t, 4.4, 4.9), color=fc)
    pen.text(f"{FRED_NET} radio", FRED[0], FRED[1] + 120, 24, "sfred", prog(t, 4.8, 5.4), color=fc)
    # the links, each with what it is
    pen.stroke([(KEN[0] + 45, KEN[1]), (TWO[0] - 95, TWO[1])], "k2", prog(t, 4.8, 5.4), color=GREY, width=2, dash=3)
    pen.text("LXMF", (KEN[0] + TWO[0]) / 2 - 15, KEN[1] - 22, 24, "k2l", prog(t, 5.2, 5.6), color=BLUE)
    pen.stroke([(TWO[0] + 95, TWO[1]), (ONE[0] - 95, ONE[1])], "21", prog(t, 5.2, 5.8), color=GREY, width=2, dash=3)
    pen.text("bot to bot", (TWO[0] + ONE[0]) / 2, TWO[1] - 22, 24, "21l", prog(t, 5.6, 6.0), color=GREEN)
    pen.stroke([(ONE[0] + 150, ONE[1]), (FRED[0] - 50, FRED[1])], "1f", prog(t, 5.6, 6.2), color=GREY, width=2,
               dash=3)
    pen.text("LoRa", (ONE[0] + 150 + FRED[0] - 50) / 2, ONE[1] - 22, 24, "1fl", prog(t, 6.0, 6.4), color=GREY)

    # Fred asleep while his radio is off
    if fred_off and t >= 58.0:
        z = prog(t, 58.0, 59.0)
        for i, (zx, zy, s) in enumerate(((FRED[0] + 45, FRED[1] - 60, 26), (FRED[0] + 68, FRED[1] - 88, 32),
                                         (FRED[0] + 95, FRED[1] - 120, 40))):
            if z > i / 3:
                pen.text("z", zx, zy + 4 * math.sin(t * 3 + i), s, ("z", i), 1, color=GREY)

    # ---- part 1: @Fred hi ----
    if 10.0 <= t < 14.0:
        msg(pen, *up(KEN), "@Fred hi", "m1", prog(t, 10.0, 13.0))
    pos = travel(t, [(14.0, 20.0, up(KEN), up(TWO), 70), (24.0, 30.0, up(TWO), up(ONE), 70),
                     (30.0, 36.0, up(ONE), up(FRED), 70)])
    if pos:
        msg(pen, *pos, "@Fred hi", "m1", 1)
    if 20.0 <= t < 24.0:
        msg(pen, *up(TWO), "@Fred hi", "m1", 1)
        note(pen, TWO[0], TWO[1] - UP - 70, "Fred: heard by One", "who", prog(t, 20.3, 21.5), color=INK)
    if 36.0 <= t < 56.0:
        msg(pen, *up(FRED), "[Ken] hi", "m1in", 1)
        tick(pen, FRED[0] + 85, FRED[1] - UP - 5, "tick1", prog(t, 36.4, 37.0))
    if 40.0 <= t < 42.0:   # the ACK back to One
        ax, ay = hop((FRED[0] - 40, FRED[1] - 40), (ONE[0] + 130, ONE[1] - 75), prog(t, 40.0, 42.0), 40)
        pen.text("ack", ax, ay, 28, "ack", 1, color=GREEN)
    pos = travel(t, [(42.0, 46.0, up(ONE), up(TWO), 60), (46.0, 50.0, up(TWO), up(KEN), 60)])
    if pos:
        note(pen, *pos, "Delivered to Fred", "d1", prog(t, 42.0, 42.6))
    if 50.0 <= t < 56.0:
        note(pen, *up(KEN), "Delivered to Fred", "d1", 1)

    # ---- part 2: Fred's radio is off ----
    if 60.0 <= t < 64.0:
        msg(pen, *up(KEN), "@Fred hello again", "m2", prog(t, 60.0, 63.0))
    legs = [(64.0, 70.0, up(KEN), up(TWO), 70), (70.0, 76.0, up(TWO), up(ONE), 70)]
    for t0 in (76.0, 80.0):  # One tries: out towards Fred and back, twice
        if t0 <= t < t0 + 4:
            x = prog(t, t0, t0 + 4)
            x = x * 2 if x < 0.5 else 2 - x * 2
            p0 = hop(up(ONE), (FRED[0] - 140, FRED[1] - UP), x * 0.85, 50)
            msg(pen, *p0, "@Fred hello again", "m2", 1)
            red_x(pen, FRED[0] - 90, FRED[1] - UP - 60, ("x", t0), prog(t, t0 + 1.4, t0 + 2.0))
    legs.append((84.0, 87.0, up(ONE), BOX, 40))
    pos = travel(t, legs)
    if pos:
        msg(pen, *pos, "@Fred hello again", "m2", 1)
    if 87.0 <= t < 112.0:
        msg(pen, BOX[0], BOX[1] + 2 * math.sin(t * 4), "@Fred hello again", "m2", 1)
    if 83.0 <= t < 118.0:   # the waiting box under One
        pen.rect(BOX[0] - 165, BOX[1] - 42, 330, 84, "box", prog(t, 83.0, 84.5), color=RED, width=2.6, dash=2)
        pen.text("waits at One,", BOX[0] - 180, BOX[1] - 14, 26, "boxl1", prog(t, 84.5, 85.5), color=RED, anchor="rm")
        pen.text("up to 7 days", BOX[0] - 180, BOX[1] + 18, 26, "boxl2", prog(t, 85.2, 86.2), color=RED, anchor="rm")
    pos = travel(t, [(88.0, 92.0, up(ONE), up(TWO), 60), (92.0, 96.0, up(TWO), up(KEN), 60)])
    if pos:
        note(pen, *pos, "Fred is away: it waits", "h1", prog(t, 88.0, 88.6), color=RED)
    if 96.0 <= t < 108.0:
        note(pen, *up(KEN), "Fred is away: it waits", "h1", 1, color=RED)
    if 96.0 <= t < 112.0:   # days going by
        day = 1 + min(4, int((t - 97.0) // 2.2)) if t >= 97.0 else 0
        cx, cy = BOX[0] + 250, BOX[1]
        pen.rect(cx - 50, cy - 40, 100, 80, "cal", prog(t, 96.0, 97.0), width=2.6)
        pen.stroke([(cx - 50, cy - 18), (cx + 50, cy - 18)], "calt", prog(t, 96.6, 97.2), color=RED, width=2.6)
        if day:
            pen.text(f"day {day}", cx, cy + 12, 30, ("day", day), prog(t, 96.8 + 2.2 * (day - 1), 97.3 + 2.2 * (day - 1)))
    if 108.0 <= t < 112.0:
        rings(pen, FRED[0] + 22, FRED[1] - 100, "adv", prog(t, 108.4, 111.5))
    pos = travel(t, [(112.0, 118.0, BOX, up(FRED), 150)])
    if pos:
        msg(pen, *pos, "@Fred hello again", "m2", 1)
    if 118.0 <= t:
        msg(pen, *up(FRED), "[Ken] hello again", "m2in", 1)
        tick(pen, FRED[0] - 40, FRED[1] - UP - 70, "tick2", prog(t, 118.4, 119.0))
    pos = travel(t, [(121.0, 125.0, up(ONE), up(TWO), 60), (125.0, 129.0, up(TWO), up(KEN), 60)])
    if pos:
        note(pen, *pos, "Delivered (was held)", "d2", prog(t, 121.0, 121.6))
    if t >= 129.0:
        note(pen, *up(KEN), "Delivered (was held)", "d2", 1)

    # ---- caption strip ----
    for a, b, s in CAPTIONS:
        if a <= t < b:
            half = min(560, 9 * len(s) + 20)
            pen.text(s, W / 2, 650, 40, ("cap", a), prog(t, a, a + 0.6))
            pen.stroke([(W / 2 - half, 678), (W / 2 + half, 676)], ("capl", a), prog(t, a + 0.3, a + 0.9),
                       color=(200, 120, 90), width=2.2)

    img = img.resize((W, H), Image.LANCZOS)
    return img.filter(ImageFilter.UnsharpMask(radius=1, percent=40, threshold=2))


def caption_sheet() -> str:
    def mmss(s):
        return f"{int(s // 60)}:{s % 60:04.1f}"
    return "\n".join(f"{mmss(a)} - {mmss(b)}  {s}" for a, b, s in CAPTIONS) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", help="only these frame numbers, e.g. 0,240,900 (PNGs, no video)")
    ap.add_argument("--at", help="only the frames at these seconds, e.g. 20,95 (PNGs, no video)")
    args = ap.parse_args()
    frames_dir = OUT / f"frames_{NAME}"
    frames_dir.mkdir(parents=True, exist_ok=True)
    paper = make_paper()
    if args.frames or args.at:
        todo = ([int(x) for x in args.frames.split(",")] if args.frames else
                [round(float(x) * FPS) for x in args.at.split(",")])
        for f in todo:
            draw_frame(f, paper).save(frames_dir / f"frame_{f:04d}.png")
        print(f"{len(todo)} frame(s) in {frames_dir}")
        return 0
    for old in frames_dir.glob("frame_*.png"):
        old.unlink()
    n = FPS * SECONDS
    for f in range(n):
        draw_frame(f, paper).save(frames_dir / f"frame_{f:04d}.png")
        if f % (FPS * 10) == 0:
            print(f"  {f // FPS:3d} s of {SECONDS}", flush=True)
    (OUT / f"{NAME}_captions.txt").write_text(caption_sheet(), encoding="utf-8")
    ff = shutil.which("ffmpeg")
    if not ff:
        print("ffmpeg not found: frames only. Install it (winget install Gyan.FFmpeg.Essentials), then run again.")
        return 1
    mp4 = OUT / f"{NAME}.mp4"
    subprocess.run([ff, "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", str(frames_dir / "frame_%04d.png"),
                    "-vf", "fps=30", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18",
                    "-movflags", "+faststart", str(mp4)], check=True)
    print(f"video: {mp4}\ncaptions: {OUT / (NAME + '_captions.txt')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
