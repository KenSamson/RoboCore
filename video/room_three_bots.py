"""A room across three bots: Ken (LXMF, at Zero), Chris (MeshCore, at One),
Fred (MeshCore, at Two), each at a different place.

Ken makes the room `geeks` (radd geeks) on Zero; the room is on every bot of
the group; Ken adds Chris and Fred (member add geeks NAME: they needn't join
or switch to the room); Ken sends `use geeks`, then plain `hi all`; Zero
makes a copy for each member and sends it to the bot that hears them (One
for Chris, Two for Fred), which delivers it by radio. Each gets
`[geeks] Ken: hi all` (who, and which room) as their own message. "The end".

Slow on purpose (the owner talks over it): 10 s at the start and the end.
Same look as sample_relay.py (docs/video-style.md).

Run:   python video/room_three_bots.py              (frames + MP4 + caption sheet)
       python video/room_three_bots.py --at 20,55    (frames at those seconds, PNGs)
Out:   video/out/room_three_bots.mp4, video/out/room_three_bots_captions.txt
"""
from __future__ import annotations

import argparse
import random
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sample_relay import BLUE, GREEN, GREY, INK, OUT, SS, W, H, FPS, Pen, make_paper, prog, radio  # noqa: E402
from relay_two_bots import bot, msg, note, phone, tick, travel  # noqa: E402

NAME = "room_three_bots"
SECONDS = 114
ROOM = "geeks"
POST = "hi all"

# ---------- where everyone is ----------
KEN, ZERO = (300, 190), (640, 190)                 # place 1, top
CHRIS, ONE = (150, 460), (420, 460)                # place 2, bottom left
TWO, FRED = (860, 460), (1130, 460)                # place 3, bottom right
TOP_LANE = 75                                      # messages above Ken and Zero
LOW_LANE = 346                                     # messages above the bottom row
MID = (640, LOW_LANE)                              # where Zero's copies start


def lane(p):
    if p == ZERO:            # land left of Zero's room tag
        return (ZERO[0] - 120, TOP_LANE)
    return (p[0], TOP_LANE if p[1] < 300 else LOW_LANE)


def room_tag(pen: Pen, cx, cy, key, p):
    """A small green tag on a bot: it has the room."""
    if p <= 0:
        return
    pen.rrect(cx - 44, cy - 88, 88, 30, 10, (key, "tag"), prog(p, 0, 0.6), color=GREEN, width=2.4)
    pen.text(ROOM, cx, cy - 74, 24, (key, "tagt"), prog(p, 0.4, 1.0), color=GREEN)


CAPTIONS = [  # (from, to, text): also the timing sheet for the voice-over
    (0.3, 10.0, "Ken, Chris and Fred: three places, three bots"),
    (10.0, 18.0, f"Ken makes a room: he sends  radd {ROOM}  to Zero"),
    (18.0, 24.0, f"Zero: Room {ROOM} created"),
    (24.0, 30.0, "The room is on every bot in the group"),
    (30.0, 38.0, "Ken adds Chris and Fred to it"),
    (38.0, 44.0, "They don't have to join, or be in the room"),
    (44.0, 50.0, f"Ken sends  use {ROOM} : plain text now goes to the room"),
    (50.0, 58.0, f"Ken types  {POST}"),
    (58.0, 64.0, "Zero knows who hears Chris, and who hears Fred"),
    (64.0, 72.0, "A copy for Chris goes to One..."),
    (72.0, 80.0, "...and One sends it to Chris by radio"),
    (80.0, 88.0, "A copy for Fred goes to Two..."),
    (88.0, 96.0, "...and Two sends it to Fred by radio"),
    (96.0, 104.0, "Each sees who it's from, and which room"),
    (104.0, 114.0, "The end"),
]


def draw_frame(frame: int, paper: Image.Image) -> Image.Image:
    t = frame / FPS
    r = random.Random(frame)
    dx, dy = r.randint(0, 6) * SS, r.randint(0, 6) * SS
    img = paper.crop((dx, dy, dx + W * SS, dy + H * SS))
    pen = Pen(img, frame)

    # ---- the cast (drawn on over the first ~7 s, then held) ----
    phone(pen, *KEN, "ken", prog(t, 0.4, 1.6))
    pen.text("Ken", KEN[0], KEN[1] + 85, 34, "lken", prog(t, 1.4, 1.9))
    pen.text("LXMF (Sideband)", KEN[0], KEN[1] + 105, 24, "sken", prog(t, 1.8, 2.5), color=BLUE)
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

    bot(pen, *TWO, "two", prog(t, 4.0, 5.6))
    pen.text("RoboCore-Two", TWO[0], TWO[1] + 85, 34, "ltwo", prog(t, 5.4, 6.0))
    pen.text("MeshCore radio", TWO[0], TWO[1] + 110, 24, "stwo", prog(t, 5.8, 6.3), color=GREEN)
    radio(pen, *FRED, "fred", prog(t, 4.6, 5.8))
    pen.text("Fred", FRED[0], FRED[1] + 85, 34, "lfred", prog(t, 5.6, 6.1))
    pen.text("MeshCore radio", FRED[0], FRED[1] + 110, 24, "sfred", prog(t, 6.0, 6.6))
    pen.text("Place 3", (TWO[0] + FRED[0]) / 2, 600, 26, "p3", prog(t, 6.2, 6.8), color=GREY)

    # the links: LXMF, bot to bot (over the internet), LoRa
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
    pen.stroke([(TWO[0] + 150, TWO[1]), (FRED[0] - 45, FRED[1])], "tf", prog(t, 7.2, 7.7), color=GREY, width=2,
               dash=3)
    pen.text("LoRa", (TWO[0] + FRED[0]) / 2 + 20, TWO[1] + 25, 22, "tfl", prog(t, 7.5, 7.9), color=GREY)

    # ---- the room is made ----
    if 10.0 <= t < 12.0:
        msg(pen, *lane(KEN), f"radd {ROOM}", "radd", prog(t, 10.0, 12.0))
    pos = travel(t, [(12.0, 18.0, lane(KEN), lane(ZERO), 15)])
    if pos:
        msg(pen, *pos, f"radd {ROOM}", "radd", 1)
    pos = travel(t, [(18.0, 24.0, lane(ZERO), lane(KEN), 15)])
    if pos:
        note(pen, *pos, f"Room {ROOM} created", "made", prog(t, 18.0, 18.6))
    if 24.0 <= t < 30.0:
        note(pen, *lane(KEN), f"Room {ROOM} created", "made", 1)
    room_tag(pen, *ZERO, "tz", prog(t, 24.0, 25.2))
    room_tag(pen, *ONE, "to", prog(t, 25.4, 26.6))
    room_tag(pen, *TWO, "tt", prog(t, 26.8, 28.0))

    # ---- Ken adds Chris and Fred ----
    for t0, who, key in ((30.0, "Chris", "ac"), (34.0, "Fred", "af")):
        cmd = f"member add {ROOM} {who}"
        if t0 <= t < t0 + 1.0:
            msg(pen, *lane(KEN), cmd, key, prog(t, t0, t0 + 1.0))
        pos = travel(t, [(t0 + 1.0, t0 + 4.0, lane(KEN), lane(ZERO), 15)])
        if pos:
            msg(pen, *pos, cmd, key, 1)
    if t >= 34.0:   # the members, the same on every bot: it's one room
        names = "+ Chris, Fred" if t >= 38.0 else "+ Chris"
        for at, key in ((ZERO, "mz"), (ONE, "mo"), (TWO, "mt")):
            pen.text(names, at[0] + 55, at[1] - 74, 22, (key, names), prog(t, 34.0, 35.0) if t < 38.0
                     else prog(t, 38.0, 39.0), color=GREEN, anchor="lm")

    # ---- Ken: use geeks, then plain text ----
    if 44.0 <= t < 45.0:
        msg(pen, *lane(KEN), f"use {ROOM}", "use", prog(t, 44.0, 45.0))
    pos = travel(t, [(45.0, 50.0, lane(KEN), lane(ZERO), 15)])
    if pos:
        msg(pen, *pos, f"use {ROOM}", "use", 1)
    if 50.0 <= t < 52.0:
        msg(pen, *lane(KEN), POST, "post", prog(t, 50.0, 52.0))
    pos = travel(t, [(52.0, 58.0, lane(KEN), lane(ZERO), 15)])
    if pos:
        msg(pen, *pos, POST, "post", 1)
    if 58.0 <= t < 64.0:
        msg(pen, *lane(ZERO), POST, "post", 1)
        note(pen, 1000, TOP_LANE, "Chris: by One   Fred: by Two", "who", prog(t, 58.3, 59.8), color=INK)

    # ---- a copy for each member, one after the other ----
    dm = f"[{ROOM}] Ken: {POST}"
    for t0, bot_at, person, key in ((64.0, ONE, CHRIS, "c"), (80.0, TWO, FRED, "f")):
        if t0 <= t < t0 + 2.0:
            msg(pen, *MID, dm, ("copy", key), prog(t, t0, t0 + 2.0))
        pos = travel(t, [(t0 + 2.0, t0 + 8.0, MID, lane(bot_at), 0), (t0 + 8.0, t0 + 14.0, lane(bot_at), lane(person), 40)])
        if pos:
            msg(pen, *pos, dm, ("copy", key), 1)
        if t >= t0 + 14.0:
            msg(pen, *lane(person), dm, ("copy", key), 1)
            tx = 340 if key == "c" else 905      # beside the bubble, inside the frame
            tick(pen, tx, LOW_LANE + 5, ("tick", key), prog(t, t0 + 14.3, t0 + 15.0))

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


def caption_sheet() -> str:
    def mmss(s):
        return f"{int(s // 60)}:{s % 60:04.1f}"
    return "\n".join(f"{mmss(a)} - {mmss(b)}  {s}" for a, b, s in CAPTIONS) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--at", help="only the frames at these seconds, e.g. 20,55 (PNGs, no video)")
    args = ap.parse_args()
    frames_dir = OUT / f"frames_{NAME}"
    frames_dir.mkdir(parents=True, exist_ok=True)
    paper = make_paper()
    if args.at:
        todo = [round(float(x) * FPS) for x in args.at.split(",")]
        for f in todo:
            draw_frame(f, paper).save(frames_dir / f"frame_{f:04d}.png")
        print(f"{len(todo)} frame(s) in {frames_dir}")
        return 0
    for old in frames_dir.glob("frame_*.png"):
        old.unlink()
    for f in range(FPS * SECONDS):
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
