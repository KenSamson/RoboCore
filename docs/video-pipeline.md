# The video pipeline: from Python code to an MP4

How the hand-drawn explainer videos are made, step by step, so you can
study it and make your own. The *look* (colours, sizes, the cast) is in
[video-style.md](video-style.md); this page is the *machinery*.

## The short version

```
scene script (Python)                      e.g. video/room_three_bots.py
   |  for every frame number f = 0, 1, 2 ... (12 per second)
   v
draw_frame(f, paper)                       works out t = f / 12 seconds, then:
   1. crop the paper at a small random offset (the sheet "breathes")
   2. draw every piece that is on screen at time t, with a Pen
      that wobbles each line differently in every frame ("boil")
   3. shrink from 2x to 1280x720, sharpen a little
   v
frame_0000.png, frame_0001.png, ...        one PNG per drawing
   v
ffmpeg                                     joins them into H.264 at 30 fps
   v
video.mp4  +  captions.txt                 the captions are your voice-over timing
```

There is no animation program and no timeline editor: **every frame is
drawn from scratch by a function of time.** To know what is on screen at
58.3 s, the code asks "where is each thing at t = 58.3?" and draws it.
That is why you can render any single frame on its own, in any order.

## Try it

Everything runs on the PC (Python with Pillow and numpy, and ffmpeg;
install once: `pip install pillow numpy` and
`winget install Gyan.FFmpeg.Essentials`).

```powershell
python video/pipeline_demo.py
```

Writes one picture per stage to `video/out/pipeline/`, using the real
video code. Look at them alongside the sections below:

| File | Stage |
|---|---|
| `01_paper.png` | the background sheet |
| `02_ruler_vs_pen.png` | a plain line vs the Pen's wobbly stroke |
| `03_boil.png` | the same box in frames 0, 1, 2: the wobble changes |
| `04_draw_on.png` | a radio drawn on: p = 0.25, 0.5, 0.75, 1 |
| `05_easing.png` | the slow-fast-slow curve every move uses |
| `06_supersample.png` | drawn at 1x vs drawn at 2x and shrunk |
| `07_frame.png` | one finished frame |
| `demo.mp4` | 3 s of frames joined by ffmpeg |

```powershell
python video/make_video.py
```

Lists the video scripts. Then, for any of them (here `room_three_bots`):

| Command | Gives | Time |
|---|---|---|
| `python video/make_video.py room_three_bots --at 20,55` | the frames at 20 s and 55 s, in `video/out/room_three_bots/` | seconds |
| `python video/make_video.py room_three_bots --sheet 8` | a contact sheet, one frame every 8 s: the whole story on one page | ~10 s |
| `python video/make_video.py room_three_bots --draft` | the whole video at half size and 6 fps: check the timing with your voice | ~1-2 min |
| `python video/make_video.py room_three_bots` | the full render: MP4 and caption sheet in `video/out/` | ~8 min for 2 min |

Each script also runs on its own (`python video/room_three_bots.py`,
`--at 20,55`); `make_video.py` just does the same for all of them.

## Where the code is

| File | What's in it |
|---|---|
| `video/sample_relay.py` | the **engine**: `make_paper()`, the `Pen` class, `prog()`, `hop()`, `lerp()`, and the first cast (`radio`, `pi_box`, `bubble`, `rings`); plus the 15 s sample scene |
| `video/relay_two_bots.py` | more cast (`phone`, `bot` with or without a radio, `note`, `msg`, `tick`, `red_x`) and `travel()`; the LXMF-to-MeshCore scene |
| `video/room_three_bots.py` | the rooms scene; reuses both of the above |
| `video/make_video.py` | the one-command preview / sheet / draft / render tool |
| `video/pipeline_demo.py` | the stage pictures above |

## Stage by stage

### 1. The paper (`make_paper`)

Made **once** per video, as a numpy array of floats:

1. Fill with the paper colour (246, 241, 228).
2. Add **grain**: random noise at quarter size, scaled up (soft blotches,
   like fibres), plus fine per-pixel noise.
3. Multiply by a **vignette**: 1 in the middle, 0.9 in the corners.
4. Draw the faint blue ruled lines and the pink margin.

It is made 40 px bigger than the frame (at 2x). Each frame **crops** it
at a random offset of 0-6 px, seeded by the frame number, so the sheet
shifts slightly, like a camera over a desk, and the same frame always
gets the same offset.

### 2. The Pen: wobble and boil (`Pen.wobble`, `Pen.stroke`)

A line from A to B is never drawn straight:

1. It is cut into points about 6 px apart.
2. Each point is pushed sideways by **two mixed sine waves** (amplitude
   ~2.2 px), and the whole stroke is shifted by up to ±1.2 px.
3. The waves' phases and speeds come from a random generator seeded with
   `(frame, key)`.

The **key** is a name for that line ("box", ("ken", "body"), ...). The
same key in the same frame gives the same wobble, so a frame can be
redrawn exactly. In the **next** frame the seed changes, so the line
wobbles differently. That is the "boil" of stop-motion, and it is the
reason a still scene never looks frozen. (Pick a new key for every
different line, or two lines will wobble in step.)

Round dots are drawn at both ends, as a felt pen leaves. Dashed lines
are the same stroke drawn in short pieces. `rect`, `rrect` (rounded) and
`circle` just make the point list and call `stroke`; a box is one stroke
round its four sides that overshoots a little, as a hand does.

### 3. Drawn on, not popped in (`p`)

Every drawing function takes **p**, from 0 to 1: how much of it is
drawn. `stroke` draws the first `p` of its points; `text` writes the
first `p` of its letters (the string's position is fixed first, so it
doesn't slide); `fill_hatch` draws the first `p` of its hatch lines.

Composite pieces split their own `p` into parts. The radio, for
example: body for p 0-0.5, antenna 0.45-0.65, screen 0.6-0.85, buttons
0.8-1. So one number animates the whole drawing in a natural order.

### 4. Time and easing (`prog`, `hop`, `travel`)

`prog(t, a, b)` turns the clock into a `p`: 0 before time `a`, 1 after
`b`, and in between a **smoothstep** curve (x² · (3 - 2x)): slow, faster,
slow. Every appearance and every move goes through it, which is why
nothing starts or stops with a jerk.

`hop(a, b, x, height)` gives a point on an **arc** from a to b (a sine
bump), so a message flies in a curve instead of sliding.
`travel(t, legs)` chains hops: "from 12 to 18 s go from Ken to Zero,
from 18 to 24 s from Zero to Ken"; it returns where the thing is at
`t`, or None when it's not moving.

### 5. The scene (`draw_frame`)

A scene script is just `draw_frame(frame, paper)` plus a `CAPTIONS`
list. It reads like a script for the camera:

```python
t = frame / FPS
phone(pen, *KEN, "ken", prog(t, 0.4, 1.6))          # drawn on from 0.4 to 1.6 s, then held
pos = travel(t, [(12.0, 18.0, lane(KEN), lane(ZERO), 15)])
if pos:                                               # only while it is moving
    msg(pen, *pos, "radd geeks", "radd", 1)
```

Things drawn on early stay, because after `b` their `prog` is 1. Things
that should go away are wrapped in `if a <= t < b:`. The order of the
calls is the painting order: later calls draw on top.

`CAPTIONS` is a list of `(from, to, text)`. The caption strip at the
bottom writes the one whose time it is and underlines it; the same list
is written out as `<name>_captions.txt`, the **timing sheet for the
voice-over**.

### 6. Supersampling and finish

Everything is drawn on a **2x canvas** (2560x1440), then shrunk to
1280x720 with a Lanczos filter and lightly sharpened. Shrinking averages
neighbouring pixels, which smooths the edges of lines and letters
(anti-aliasing) without any special drawing code: compare the two
halves of `06_supersample.png`.

### 7. Frames to video (ffmpeg)

The frames are saved as numbered PNGs, then:

```
ffmpeg -framerate 12 -i frame_%04d.png -vf fps=30 -c:v libx264 -pix_fmt yuv420p -crf 18 -movflags +faststart out.mp4
```

| Part | Means |
|---|---|
| `-framerate 12 -i frame_%04d.png` | read the PNGs as a 12 fps video |
| `-vf fps=30` | write 30 fps for players: each drawing is shown 2-3 times (the stop-motion feel) |
| `-c:v libx264` | H.264, plays everywhere |
| `-pix_fmt yuv420p` | the colour format every player understands |
| `-crf 18` | quality (lower = better and bigger; 18 looks clean) |
| `-movflags +faststart` | the index goes first, so it starts playing before it has fully loaded |

The paper's grain changes every frame (it moves with the crop), which
is why these files are larger than a plain cartoon (~20 MB a minute).
`-crf 23` roughly halves that, at a small cost to the grain.

## Making a new video

1. Copy the closest scene (`room_three_bots.py` is the most complete).
2. Set `NAME`, `SECONDS`, the positions, and write the `CAPTIONS` first:
   they are the story and the timing.
3. Write `draw_frame()` to match, one caption at a time.
4. Check with `--at` (single frames) and `--sheet` (the whole story),
   fix overlaps, then `--draft` to check the pace with your voice.
5. Full render; record the voice-over to the caption sheet; lay it
   under the video in any editor.
6. Add a row to "Videos made so far" in [video-style.md](video-style.md).

Rules of thumb from making these:

- Keep **messages above things** (a lane per row) and away from labels;
  leave ~35 px below the top edge for an arc.
- **Captions are short** (under ~50 characters at size 40).
- For talking over, give each hop **~6 s** and **10 s** at the start and end.
- A key per line; two lines with the same key wobble in step.
- `video/out/` is not in git; only the scripts and docs are.
