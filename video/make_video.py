"""One command for any video script in video/: preview, contact sheet, render.

A video script is a module with draw_frame(frame, paper), FPS and SECONDS
(and CAPTIONS for the caption sheet). This tool imports it by name and runs
the same steps for each:

  python video/make_video.py                         list the video scripts
  python video/make_video.py room_three_bots --at 20,55
        frames at those seconds -> video/out/<name>/at_<s>.png
  python video/make_video.py room_three_bots --sheet 8
        a contact sheet, one frame every 8 s -> video/out/<name>_sheet.png
  python video/make_video.py room_three_bots --draft
        the whole video at half size and 6 fps (about 8x faster), to check timing
  python video/make_video.py room_three_bots
        the full render: frames, MP4, caption sheet

Guide: docs/video-pipeline.md
"""
from __future__ import annotations

import argparse
import importlib
import shutil
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
sys.path.insert(0, str(HERE))


def scripts() -> list[str]:
    """Video scripts: .py files in video/ with a draw_frame()."""
    return sorted(p.stem for p in HERE.glob("*.py")
                  if p.stem not in ("make_video", "pipeline_demo") and "def draw_frame" in p.read_text(encoding="utf-8"))


def mmss(s: float) -> str:
    return f"{int(s // 60)}:{s % 60:04.1f}"


def caption_sheet(mod) -> str:
    return "".join(f"{mmss(a)} - {mmss(b)}  {s}\n" for a, b, s in getattr(mod, "CAPTIONS", []))


def encode(frames_dir: Path, fps: int, mp4: Path) -> None:
    """Frames (PNG, numbered) -> H.264 MP4 at 30 fps, each drawing held 2-3 frames."""
    ff = shutil.which("ffmpeg")
    if not ff:
        sys.exit("ffmpeg not found: install it (winget install Gyan.FFmpeg.Essentials), then run again.")
    subprocess.run([ff, "-y", "-loglevel", "error", "-framerate", str(fps), "-i", str(frames_dir / "frame_%04d.png"),
                    "-vf", "fps=30", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18",
                    "-movflags", "+faststart", str(mp4)], check=True)


def render(mod, name: str, draft: bool) -> None:
    fps, seconds = mod.FPS, mod.SECONDS
    step = 2 if draft else 1                          # draft: every other drawing (6 fps)
    frames_dir = OUT / f"{name}{'_draft' if draft else ''}_frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    for old in frames_dir.glob("frame_*.png"):
        old.unlink()
    paper = mod.make_paper()
    started = time.time()
    total = fps * seconds
    for n, f in enumerate(range(0, total, step)):
        img = mod.draw_frame(f, paper)
        if draft:
            img = img.resize((img.width // 2, img.height // 2))
        img.save(frames_dir / f"frame_{n:04d}.png")
        if f % (fps * 10) < step:
            print(f"  {f // fps:4d} s of {seconds}  ({time.time() - started:.0f} s so far)", flush=True)
    mp4 = OUT / f"{name}{'_draft' if draft else ''}.mp4"
    encode(frames_dir, fps // step, mp4)
    (OUT / f"{name}_captions.txt").write_text(caption_sheet(mod), encoding="utf-8")
    print(f"video: {mp4}  ({mp4.stat().st_size / 1e6:.1f} MB, {time.time() - started:.0f} s)")
    print(f"captions: {OUT / (name + '_captions.txt')}")


def sheet(mod, name: str, every: float) -> None:
    """One small frame every `every` seconds (1 s in, so captions are written), in a grid."""
    paper = mod.make_paper()
    times = [t for t in frange(1, mod.SECONDS, every)]
    tw, th, cols, gap = 320, 180, 4, 10
    rows = (len(times) + cols - 1) // cols
    out = Image.new("RGB", (cols * (tw + gap), rows * (th + 24 + gap)), (255, 255, 255))
    d = ImageDraw.Draw(out)
    font = ImageFont.truetype("C:/Windows/Fonts/Inkfree.ttf", 18)
    for i, t in enumerate(times):
        img = mod.draw_frame(round(t * mod.FPS), paper).resize((tw, th))
        x, y = (i % cols) * (tw + gap), (i // cols) * (th + 24 + gap)
        out.paste(img, (x, y + 24))
        d.text((x + 6, y + 2), mmss(t), font=font, fill=(38, 42, 64))
    path = OUT / f"{name}_sheet.png"
    out.save(path)
    print(f"contact sheet: {path} ({len(times)} frames)")


def frange(a: float, b: float, step: float):
    t = a
    while t < b:
        yield t
        t += step


def main() -> int:
    ap = argparse.ArgumentParser(description="Preview or render a video script from video/.")
    ap.add_argument("name", nargs="?", help="the script's name, e.g. room_three_bots")
    ap.add_argument("--at", help="only frames at these seconds, e.g. 20,55")
    ap.add_argument("--sheet", type=float, metavar="S", help="contact sheet: one frame every S seconds")
    ap.add_argument("--draft", action="store_true", help="half size, 6 fps: fast, to check timing")
    args = ap.parse_args()
    if not args.name:
        print("video scripts: " + ", ".join(scripts()))
        return 0
    mod = importlib.import_module(args.name)
    OUT.mkdir(exist_ok=True)
    if args.at:
        d = OUT / args.name
        d.mkdir(exist_ok=True)
        paper = mod.make_paper()
        for s in args.at.split(","):
            path = d / f"at_{float(s):06.1f}.png"
            mod.draw_frame(round(float(s) * mod.FPS), paper).save(path)
            print(path)
    elif args.sheet:
        sheet(mod, args.name, args.sheet)
    else:
        render(mod, args.name, args.draft)
    return 0


if __name__ == "__main__":
    sys.exit(main())
