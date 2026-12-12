"""Show each stage of the video pipeline as a picture, to study how it works.

Every picture is made with the same code the videos use (sample_relay.py),
one stage at a time, and saved in video/out/pipeline/:

  01_paper.png        the background sheet: colour, grain, vignette, lines
  02_ruler_vs_pen.png a plain line vs the Pen's wobbly stroke (same points)
  03_boil.png         the same drawing in three frames in a row: the wobble changes
  04_draw_on.png      a radio drawn on: p = 0.25, 0.5, 0.75, 1
  05_easing.png       prog(): the slow-fast-slow curve every move uses
  06_supersample.png  drawn at 1x vs drawn at 2x and shrunk (zoomed in)
  07_frame.png        one finished frame of the sample video
  demo.mp4            3 s of frames joined by ffmpeg (if ffmpeg is installed)

Run:   python video/pipeline_demo.py
Guide: docs/video-pipeline.md
"""
from __future__ import annotations

import math
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sample_relay as S  # noqa: E402

OUT = S.OUT / "pipeline"


def blank(w=640, h=360):
    """A small 2x canvas cut from the paper (so pieces draw on it like a frame)."""
    paper = S.make_paper()
    return paper.crop((0, 0, w * S.SS, h * S.SS))


def finish(img, w=640, h=360):
    """The last step of every frame: shrink from 2x, sharpen a little."""
    return img.resize((w, h), Image.LANCZOS).filter(ImageFilter.UnsharpMask(radius=1, percent=40, threshold=2))


def label(img, text):
    d = ImageDraw.Draw(img)
    d.text((12, 8), text, font=ImageFont.truetype(S.FONT, 24), fill=S.INK)
    return img


def row(images, gap=12):
    w = sum(i.width for i in images) + gap * (len(images) - 1)
    out = Image.new("RGB", (w, max(i.height for i in images)), (255, 255, 255))
    x = 0
    for i in images:
        out.paste(i, (x, 0))
        x += i.width + gap
    return out


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)

    # 1: the paper, as made once per video
    S.make_paper().resize((S.W, S.H), Image.LANCZOS).save(OUT / "01_paper.png")

    # 2: ruler line vs pen stroke, same three points
    pts = [(60, 90), (330, 60), (580, 120)]
    img = blank()
    d = ImageDraw.Draw(img)
    d.line([(x * S.SS, y * S.SS) for x, y in pts], fill=S.INK, width=3 * S.SS)
    pen = S.Pen(img, frame=0)
    pen.stroke([(x, y + 100) for x, y in pts], "line")                   # as in the videos (amp 2.2)
    pen.stroke([(x, y + 200) for x, y in pts], "line", amp=9, color=S.RED)  # same, wobble x4 to see it
    img = label(finish(img), "ruler line / Pen.stroke / Pen.stroke amp=9 (red)")
    img.save(OUT / "02_ruler_vs_pen.png")

    # 3: boil: the same box and text in frames 0, 1, 2
    frames = []
    for f in range(3):
        img = blank(300, 200)
        pen = S.Pen(img, frame=f)
        pen.rrect(40, 50, 220, 100, 16, "box", color=S.BLUE)
        pen.text("same box", 150, 100, 30, "t", color=S.BLUE)
        frames.append(label(finish(img, 300, 200), f"frame {f}"))
    row(frames).save(OUT / "03_boil.png")

    # 4: drawn on: the radio at four stages
    stages = []
    for p in (0.25, 0.5, 0.75, 1.0):
        img = blank(200, 240)
        S.radio(S.Pen(img, frame=0), 100, 140, "r", p)
        stages.append(label(finish(img, 200, 240), f"p = {p}"))
    row(stages).save(OUT / "04_draw_on.png")

    # 5: the easing curve prog(t, 0, 1) against a straight line
    img = Image.new("RGB", (420, 320), S.PAPER)
    d = ImageDraw.Draw(img)
    x0, y0, w, h = 50, 270, 330, 220
    d.rectangle([x0, y0 - h, x0 + w, y0], outline=(200, 200, 200))
    d.line([(x0, y0), (x0 + w, y0 - h)], fill=S.GREY, width=2)
    d.line([(x0 + w * k / 100, y0 - h * S.prog(k / 100, 0, 1)) for k in range(101)], fill=S.RED, width=3)
    f = ImageFont.truetype(S.FONT, 22)
    d.text((x0, 12), "prog(t, a, b): red; straight line: grey", font=f, fill=S.INK)
    d.text((x0, y0 + 10), "time a -> b", font=f, fill=S.INK)
    img.save(OUT / "05_easing.png")

    # 6: supersampling: one curve drawn at 1x, and at 2x then shrunk (both zoomed 4x)
    def curve(scale):
        im = Image.new("RGB", (160 * scale, 80 * scale), S.PAPER)
        dd = ImageDraw.Draw(im)
        dd.line([(scale * (10 + k * 1.4), scale * (40 + 25 * math.sin(k / 12))) for k in range(101)],
                fill=S.INK, width=3 * scale)
        return im if scale == 1 else im.resize((160, 80), Image.LANCZOS)
    a = label(curve(1).resize((640, 320), Image.NEAREST), "drawn at 1x (jagged)")
    b = label(curve(2).resize((640, 320), Image.NEAREST), "drawn at 2x, shrunk (smooth)")
    row([a, b]).save(OUT / "06_supersample.png")

    # 7: one whole frame of the sample
    paper = S.make_paper()
    S.draw_frame(100, paper).save(OUT / "07_frame.png")

    # 8: frames -> MP4, the same ffmpeg call the videos use
    frames_dir = OUT / "frames"
    frames_dir.mkdir(exist_ok=True)
    for f in range(S.FPS * 3):            # 3 s from 3.0 s on: the message hops
        S.draw_frame(36 + f, paper).save(frames_dir / f"frame_{f:04d}.png")
    ff = shutil.which("ffmpeg")
    if ff:
        cmd = [ff, "-y", "-loglevel", "error", "-framerate", str(S.FPS), "-i", str(frames_dir / "frame_%04d.png"),
               "-vf", "fps=30", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18",
               "-movflags", "+faststart", str(OUT / "demo.mp4")]
        subprocess.run(cmd, check=True)
        print("ffmpeg:", " ".join(Path(c).name if c == ff else c for c in cmd))
    else:
        print("ffmpeg not found: no demo.mp4")
    print(f"pictures in {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
