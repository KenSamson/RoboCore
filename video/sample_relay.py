"""A 15-second hand-drawn, stop-motion sample: a relay that waits.

Ken sends "@Fred hi" -> RoboCore-One passes it on -> Fred's radio is off, so
the message waits in a box -> Fred's radio comes back (an advert) -> the
message goes, and "Delivered" comes back to Ken.

Look: paper with grain and faint ruled lines, ink lines drawn on stroke by
stroke, every frame slightly redrawn ("boiling" lines), 12 frames a second.

Run:   python video/sample_relay.py            (frames + MP4 if ffmpeg is found)
       python video/sample_relay.py --frames 0,60,120   (just those frames, as PNGs)
Out:   video/out/sample_relay.mp4, frames in video/out/frames/
"""
from __future__ import annotations

import argparse
import math
import random
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1280, 720          # video size
SS = 2                    # drawn at 2x, then shrunk: smooth lines
FPS = 12                  # stop-motion rate
SECONDS = 15
OUT = Path(__file__).resolve().parent / "out"
FONT = "C:/Windows/Fonts/Inkfree.ttf"

INK = (38, 42, 64)
RED = (196, 60, 52)
BLUE = (40, 92, 170)
GREEN = (40, 130, 70)
GREY = (150, 150, 150)
PAPER = (246, 241, 228)


# ---------- timing helpers ----------

def prog(t: float, a: float, b: float) -> float:
    """0 before a, 1 after b, eased in between."""
    if t <= a:
        return 0.0
    if t >= b:
        return 1.0
    x = (t - a) / (b - a)
    return x * x * (3 - 2 * x)


def lerp(a, b, x):
    return a + (b - a) * x


# ---------- the paper ----------

def make_paper(seed: int = 1) -> Image.Image:
    rng = np.random.default_rng(seed)
    w, h = W * SS + 40, H * SS + 40          # a bit bigger: it shifts per frame
    base = np.ones((h, w, 3), np.float32) * np.array(PAPER, np.float32)
    grain = rng.normal(0, 5, (h // 4, w // 4)).astype(np.float32)
    grain = np.array(Image.fromarray(grain).resize((w, h), Image.BILINEAR))
    base += grain[..., None]
    fine = rng.normal(0, 3, (h, w)).astype(np.float32)
    base += fine[..., None]
    yy, xx = np.mgrid[0:h, 0:w]
    vign = 1 - 0.10 * (((xx - w / 2) / (w / 2)) ** 2 + ((yy - h / 2) / (h / 2)) ** 2)
    base *= vign[..., None]
    img = Image.fromarray(np.clip(base, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(img)
    for y in range(90 * SS, h, 46 * SS):     # faint ruled lines
        d.line([(0, y), (w, y)], fill=(205, 214, 232), width=SS)
    d.line([(110 * SS, 0), (110 * SS, h)], fill=(232, 190, 190), width=SS)  # margin
    return img


# ---------- hand-drawn strokes ----------

class Pen:
    """Draws on a 2x canvas with a wobble that changes every frame."""

    def __init__(self, img: Image.Image, frame: int):
        self.d = ImageDraw.Draw(img)
        self.frame = frame
        self.fonts: dict[int, ImageFont.FreeTypeFont] = {}

    def rng(self, key) -> random.Random:
        return random.Random(hash((self.frame, key)) & 0xFFFFFFFF)

    def wobble(self, pts, key, amp=2.2):
        """Subdivide and wobble a polyline (points in 1x units)."""
        r = self.rng(key)
        out = []
        ph1, ph2 = r.uniform(0, 6.3), r.uniform(0, 6.3)
        f1, f2 = r.uniform(0.05, 0.09), r.uniform(0.11, 0.17)
        sx, sy = r.uniform(-1.2, 1.2), r.uniform(-1.2, 1.2)   # whole stroke shifts a little
        i = 0
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            n = max(2, int(math.hypot(x1 - x0, y1 - y0) / 6))
            for k in range(n):
                x, y = lerp(x0, x1, k / n), lerp(y0, y1, k / n)
                ox = amp * (0.7 * math.sin(i * f1 + ph1) + 0.3 * math.sin(i * f2 + ph2))
                oy = amp * (0.7 * math.cos(i * f1 * 1.3 + ph2) + 0.3 * math.sin(i * f2 * 0.7 + ph1))
                out.append(((x + ox + sx) * SS, (y + oy + sy) * SS))
                i += 1
        x, y = pts[-1]
        out.append(((x + sx) * SS, (y + sy) * SS))
        return out

    def stroke(self, pts, key, p=1.0, color=INK, width=3.0, amp=2.2, dash=0):
        """A wobbly line drawn on up to fraction p of its length."""
        if p <= 0 or len(pts) < 2:
            return
        w = self.wobble(pts, key, amp)
        n = max(2, int(len(w) * min(1.0, p)))
        w = w[:n]
        if dash:
            for i in range(0, len(w) - 1, dash * 2):
                seg = w[i:i + dash + 1]
                if len(seg) > 1:
                    self.d.line(seg, fill=color, width=int(width * SS), joint="curve")
        else:
            self.d.line(w, fill=color, width=int(width * SS), joint="curve")
            r = width * SS / 2
            for (x, y) in (w[0], w[-1]):  # round ends
                self.d.ellipse([x - r, y - r, x + r, y + r], fill=color)

    def rect(self, x, y, w, h, key, p=1.0, **kw):
        """A box drawn as one stroke that overshoots a little at the end."""
        pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y + 4)]
        self.stroke(pts, key, p, **kw)

    def rrect(self, x, y, w, h, rad, key, p=1.0, **kw):
        pts = []
        for cx, cy, a0 in ((x + w - rad, y + rad, -90), (x + w - rad, y + h - rad, 0),
                           (x + rad, y + h - rad, 90), (x + rad, y + rad, 180)):
            for k in range(7):
                a = math.radians(a0 + k * 15)
                pts.append((cx + rad * math.cos(a), cy + rad * math.sin(a)))
        pts.append(pts[0])
        self.stroke(pts, key, p, **kw)

    def circle(self, cx, cy, r, key, p=1.0, a0=-90, sweep=360, **kw):
        n = max(8, int(abs(sweep) / 8))
        pts = [(cx + r * math.cos(math.radians(a0 + sweep * k / n)),
                cy + r * math.sin(math.radians(a0 + sweep * k / n))) for k in range(n + 1)]
        self.stroke(pts, key, p, **kw)

    def fill_hatch(self, x, y, w, h, key, p=1.0, color=INK, gap=9):
        """Quick diagonal hatching inside a box (drawn on with p)."""
        lines = []
        for k in range(int((w + h) / gap)):
            o = k * gap
            a = (x + min(o, w), y + max(0, o - w))
            b = (x + max(0, o - h), y + min(o, h))
            lines.append((a, b))
        for i, (a, b) in enumerate(lines[:int(len(lines) * p)]):
            self.stroke([a, b], (key, i), 1, color=color, width=1.6, amp=0.8)

    def text(self, s, x, y, size, key, p=1.0, color=INK, anchor="mm"):
        """Hand-lettered text, written on letter by letter, jittering a little."""
        if p <= 0:
            return
        f = self.fonts.get(size) or ImageFont.truetype(FONT, size * SS)
        self.fonts[size] = f
        r = self.rng(("t", key))
        shown = s[:max(1, round(len(s) * p))]
        full_w = self.d.textlength(s, font=f)
        # anchor the full string, so it doesn't slide while being written
        if anchor == "mm":
            x0 = x * SS - full_w / 2
        elif anchor == "lm":
            x0 = x * SS
        else:
            x0 = x * SS - full_w
        self.d.text((x0 + r.uniform(-1.5, 1.5) * SS, y * SS + r.uniform(-1.5, 1.5) * SS), shown,
                    font=f, fill=color, anchor="lm")


# ---------- the pieces ----------

def radio(pen: Pen, cx, cy, key, p=1.0, color=INK, screen=True):
    """A handheld radio: body, antenna, screen, two buttons."""
    pen.rrect(cx - 34, cy - 50, 68, 100, 10, (key, "body"), prog(p, 0, 0.5), color=color)
    pen.stroke([(cx + 18, cy - 50), (cx + 22, cy - 100)], (key, "ant"), prog(p, 0.45, 0.65), color=color,
               width=4)
    pen.rect(cx - 22, cy - 36, 44, 30, (key, "scr"), prog(p, 0.6, 0.85), color=color, width=2.2)
    if screen:
        pen.fill_hatch(cx - 20, cy - 34, 40, 26, (key, "hatch"), prog(p, 0.85, 1.0),
                       color=(120, 170, 210) if color == INK else GREY)
    for i, bx in enumerate((cx - 12, cx + 12)):
        pen.circle(bx, cy + 22, 7, (key, "btn", i), prog(p, 0.8, 1.0), color=color, width=2.2)


def pi_box(pen: Pen, cx, cy, key, p=1.0):
    """RoboCore-One: a little board with a chip, pins and the radio on USB."""
    pen.rect(cx - 95, cy - 55, 190, 110, (key, "board"), prog(p, 0, 0.4), color=GREEN, width=3.2)
    pen.rect(cx - 30, cy - 25, 60, 50, (key, "chip"), prog(p, 0.4, 0.6), width=2.6)
    pen.fill_hatch(cx - 28, cy - 23, 56, 46, (key, "chiph"), prog(p, 0.6, 0.75), color=(110, 110, 120), gap=11)
    pins = [[(cx - 85 + i * 14, cy - 47), (cx - 85 + i * 14, cy - 41)] for i in range(13)]
    for i, pin in enumerate(pins[:int(13 * prog(p, 0.6, 0.85))]):
        pen.stroke(pin, (key, "pin", i), 1, width=2.4, amp=0.5)
    # the LoRa radio on top, with its antenna
    pen.stroke([(cx + 95, cy - 10), (cx + 118, cy - 10)], (key, "usb"), prog(p, 0.7, 0.8), width=2.4)
    pen.rect(cx + 118, cy - 26, 34, 32, (key, "lora"), prog(p, 0.75, 0.9), width=2.4)
    pen.stroke([(cx + 140, cy - 26), (cx + 144, cy - 70)], (key, "lant"), prog(p, 0.85, 1.0), width=3.5)


def bubble(pen: Pen, cx, cy, text, key, p=1.0, color=BLUE, w=None, tail=True):
    w = w or 26 + 15 * len(text)
    h = 50
    pen.rrect(cx - w / 2, cy - h / 2, w, h, 16, (key, "b"), prog(p, 0, 0.6), color=color, width=3)
    if tail:
        pen.stroke([(cx - 12, cy + h / 2 - 2), (cx - 22, cy + h / 2 + 18), (cx + 2, cy + h / 2 - 1)],
                   (key, "tail"), prog(p, 0.5, 0.7), color=color, width=3)
    pen.text(text, cx, cy - 2, 30, (key, "txt"), prog(p, 0.6, 1.0), color=color)


def rings(pen: Pen, cx, cy, key, p, color=RED):
    """Advert waves going out from a radio."""
    for i in range(3):
        q = prog(p, i * 0.18, 0.5 + i * 0.18)
        if q > 0:
            r = 30 + i * 26
            pen.circle(cx, cy, r, (key, i), q, a0=-150, sweep=120, color=color, width=2.6)
            pen.circle(cx, cy, r, (key, i, "r"), q, a0=-30 - 120 * q, sweep=120 * q, color=color, width=2.6)


def hop(a, b, x, height=90):
    """A point on an arc from a to b (x 0..1)."""
    return (lerp(a[0], b[0], x), lerp(a[1], b[1], x) - height * math.sin(math.pi * x))


# ---------- the scene ----------

YOU, ONE, BOB = (240, 330), (640, 330), (1050, 330)
BOX = (640, 520)   # the "waiting" box under RoboCore-One

CAPTIONS = [  # (from, to, text) - also the timing sheet for the voice-over
    (0.3, 3.0, "Ken, RoboCore-One, and Fred"),
    (3.0, 6.0, "Ken sends:  @Fred hi"),
    (6.0, 8.6, "Fred's radio is off..."),
    (8.6, 10.6, "...so the message waits"),
    (10.6, 12.4, "Fred's radio is back on!"),
    (12.4, 15.0, "Delivered.  Ken is told."),
]


def draw_frame(frame: int, paper: Image.Image) -> Image.Image:
    t = frame / FPS
    r = random.Random(frame)
    dx, dy = r.randint(0, 6) * SS, r.randint(0, 6) * SS   # the sheet moves a hair each frame
    img = paper.crop((dx, dy, dx + W * SS, dy + H * SS))
    pen = Pen(img, frame)

    # 0-3 s: the cast is drawn
    radio(pen, *YOU, "you", prog(t, 0.2, 1.4))
    pen.text("Ken", YOU[0], YOU[1] + 85, 34, "lyou", prog(t, 1.2, 1.8))
    pi_box(pen, *ONE, "one", prog(t, 0.8, 2.4))
    pen.text("RoboCore-One", ONE[0], ONE[1] + 85, 34, "lone", prog(t, 2.0, 2.7))
    bob_on = t >= 11.0
    radio(pen, *BOB, "bob", prog(t, 1.4, 2.6), color=INK if bob_on else GREY, screen=bob_on)
    pen.text("Fred", BOB[0], BOB[1] + 85, 34, "lbob", prog(t, 2.4, 2.9), color=INK if bob_on else GREY)
    # the links (dashed: radio waves)
    pen.stroke([(YOU[0] + 50, YOU[1]), (ONE[0] - 110, ONE[1])], "l1", prog(t, 2.2, 3.0), color=GREY,
               width=2, dash=3)
    pen.stroke([(ONE[0] + 165, ONE[1]), (BOB[0] - 50, BOB[1])], "l2", prog(t, 2.5, 3.2), color=GREY,
               width=2, dash=3)

    # Fred is asleep while his radio is off
    if 5.6 <= t < 11.0:
        z = prog(t, 5.6, 6.6)
        for i, (zx, zy, s) in enumerate(((BOB[0] + 45, BOB[1] - 60, 26), (BOB[0] + 68, BOB[1] - 88, 32),
                                         (BOB[0] + 95, BOB[1] - 120, 40))):
            if z > i / 3:
                pen.text("z", zx, zy + 4 * math.sin(t * 3 + i), s, ("z", i), 1, color=GREY)

    # 3-6 s: the message hops You -> One
    msg = None
    if 3.0 <= t < 3.8:
        msg = (YOU[0], YOU[1] - 120, prog(t, 3.0, 3.8))          # written above You
    elif 3.8 <= t < 5.6:
        x = prog(t, 3.8, 5.6)
        msg = (*hop((YOU[0], YOU[1] - 120), (ONE[0], ONE[1] - 130), x, 70), 1)
    # 5.6-8.6: One tries Fred, it bounces back
    elif 5.6 <= t < 7.4:
        x = prog(t, 5.6, 7.4)
        x = x * 2 if x < 0.5 else 2 - x * 2                     # out and back
        msg = (*hop((ONE[0], ONE[1] - 130), (BOB[0] - 120, BOB[1] - 130), x * 0.85, 50), 1)
    elif 7.4 <= t < 8.6:
        x = prog(t, 7.4, 8.6)
        msg = (lerp(ONE[0], BOX[0], x), lerp(ONE[1] - 130, BOX[1], x) - 60 * math.sin(math.pi * x), 1)
    elif 8.6 <= t < 12.4:
        msg = (BOX[0], BOX[1] + 2 * math.sin(t * 6), 1)           # waits in the box
    elif 12.4 <= t < 13.6:
        x = prog(t, 12.4, 13.6)
        msg = (*hop(BOX, (BOB[0], BOB[1] - 130), x, 140), 1)
    if msg:
        bubble(pen, msg[0], msg[1], "@Fred hi", "msg", msg[2])

    # the "waiting" box under One
    if t >= 7.2:
        pen.rect(BOX[0] - 120, BOX[1] - 45, 240, 90, "box", prog(t, 7.2, 8.0), color=RED, width=2.6, dash=2)
        pen.text("waits for Fred", BOX[0] + 135, BOX[1] + 40, 26, "boxl", prog(t, 7.8, 8.6), color=RED,
                 anchor="lm")
    # a red "x" when One can't reach Fred
    if 6.4 <= t < 8.2:
        q = prog(t, 6.4, 6.9)
        cx, cy = BOB[0] - 140, BOB[1] - 150
        pen.stroke([(cx - 16, cy - 16), (cx + 16, cy + 16)], "x1", q * 2, color=RED, width=4)
        pen.stroke([(cx + 16, cy - 16), (cx - 16, cy + 16)], "x2", q * 2 - 1, color=RED, width=4)

    # 10.6-12: Fred's radio adverts
    if 10.6 <= t < 12.6:
        rings(pen, BOB[0] + 22, BOB[1] - 100, "adv", prog(t, 10.6, 12.2))

    # 13.6-15: arrives, tick, "Delivered" back to You
    if t >= 13.6:
        bubble(pen, BOB[0], BOB[1] - 130, "@Fred hi", "msg2", 1)
        q = prog(t, 13.6, 14.0)
        pen.stroke([(BOB[0] + 88, BOB[1] - 140), (BOB[0] + 100, BOB[1] - 125), (BOB[0] + 126, BOB[1] - 165)],
                   "tick", q, color=GREEN, width=5)
    if t >= 13.9:
        x = prog(t, 13.9, 14.6)
        bx, by = hop((ONE[0], ONE[1] - 130), (YOU[0] + 20, YOU[1] - 140), x, 60)
        bubble(pen, bx, by, "Delivered to Fred", "dlv", prog(t, 13.9, 14.2), color=GREEN, tail=False)

    # caption strip
    for a, b, s in CAPTIONS:
        if a <= t < b:
            pen.text(s, W / 2, 650, 40, ("cap", a), prog(t, a, a + 0.6))
            pen.stroke([(W / 2 - 230, 678), (W / 2 + 230, 676)], ("capl", a), prog(t, a + 0.3, a + 0.9),
                       color=(200, 120, 90), width=2.2)

    img = img.resize((W, H), Image.LANCZOS)
    return img.filter(ImageFilter.UnsharpMask(radius=1, percent=40, threshold=2))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", help="only these frame numbers, e.g. 0,60,120 (PNGs, no video)")
    args = ap.parse_args()
    frames_dir = OUT / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    paper = make_paper()
    todo = [int(x) for x in args.frames.split(",")] if args.frames else range(FPS * SECONDS)
    for f in todo:
        draw_frame(f, paper).save(frames_dir / f"frame_{f:04d}.png")
    print(f"{len(list(todo))} frame(s) in {frames_dir}")
    if args.frames:
        return 0
    ff = shutil.which("ffmpeg")
    if not ff:
        print("ffmpeg not found: frames only. Install it (winget install Gyan.FFmpeg.Essentials), then run again.")
        return 1
    mp4 = OUT / "sample_relay.mp4"
    subprocess.run([ff, "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", str(frames_dir / "frame_%04d.png"),
                    "-vf", "fps=30", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18",
                    "-movflags", "+faststart", str(mp4)], check=True)
    print(f"video: {mp4}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
