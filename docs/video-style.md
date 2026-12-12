# Video style: hand-drawn line art on notebook paper

The look of the first explainer sample (`video/sample_relay.py`, 15 s,
"a relay that waits", made 2026-12-10). The owner liked the style, the
colours and the background (2026-12-11), so this page is the recipe for
making training videos that match it. Each video is a short Python
script that draws every frame, plus ffmpeg to make the MP4; your voice
goes over it afterwards.

![Fred's radio is off; the message waits](video-style-waiting.jpg)

![Delivered, and Ken is told](video-style-delivered.jpg)

## The feel in one line

A friendly whiteboard sketch on a sheet of lined notebook paper, drawn
stroke by stroke in front of you, with the slight jitter of stop-motion.
Calm, warm and readable; never slick or glossy.

## The five ingredients

1. **The paper:** warm cream with grain, faint blue ruled lines and a pink
   margin line, a little darker at the edges.
2. **Ink lines that wobble:** every line is a gentle, slightly uneven
   freehand stroke with round ends, never a perfect ruler line.
3. **"Boiling" lines (stop-motion):** every frame redraws every line with
   a new small wobble, and the whole sheet shifts by a hair. The picture
   never sits perfectly still, the way a hand-drawn animation does.
4. **Drawn on, not popped in:** shapes appear as if a pen were drawing
   them (a box is one stroke going round its four sides; text is
   written letter by letter), with eased timing.
5. **Hand lettering:** all text is in a handwriting font, with a slight
   jiggle per frame.

## Colours

| Name | RGB | Hex | Used for |
|---|---|---|---|
| Paper | 246, 241, 228 | `#F6F1E4` | the background |
| Ink | 38, 42, 64 | `#262A40` | outlines, people, captions (a soft navy, not black) |
| Blue | 40, 92, 170 | `#285CAA` | messages (speech bubbles) |
| Green | 40, 130, 70 | `#288246` | the bot (RoboCore board), success, "Delivered", ticks |
| Amber | 200, 150, 30 | `#C8961E` | STATREP yellow (Y = some problems): the tag on a bot, the ball on the Board |
| Red | 196, 60, 52 | `#C43C34` | problems and waiting: the red X, the dashed "waits" box, advert rings |
| Grey | 150, 150, 150 | `#969696` | things that are off or asleep (Fred's radio, the "z z z"), radio links |
| Screen hatch | 120, 170, 210 | `#78AAD2` | a radio's screen when it's on |
| Chip hatch | 110, 110, 120 | `#6E6E78` | the chip on the Pi board |
| Ruled lines | 205, 214, 232 | `#CDD6E8` | the paper's blue lines |
| Margin line | 232, 190, 190 | `#E8BEBE` | the paper's pink margin |
| Caption underline | 200, 120, 90 | `#C8785A` | the terracotta line under each caption |

Rule of thumb: **blue = a message, green = the bot or success, red = a
problem or waiting, grey = off.** Keep to these so every video reads
the same way.

## The paper (background)

- Base colour Paper `#F6F1E4`.
- Grain: two layers of random noise added to the colour. A coarse one
  (strength 5, drawn at quarter size and scaled up, so it's soft and
  blotchy, like paper fibres) and a fine one (strength 3, per pixel).
- Vignette: up to 10 % darker towards the corners.
- Ruled lines every 46 px, starting 90 px from the top, 1 px, `#CDD6E8`.
- A margin line at x = 110 px, `#E8BEBE`.
- The paper is made once, a little bigger than the frame (by 20 px),
  and each frame crops it at a random offset of 0-6 px, so the sheet
  "breathes".

## Lines (the pen)

- Everything is drawn at **2x size and shrunk** to 1280x720 at the end
  (smooth edges), then lightly sharpened (unsharp mask: radius 1, 40 %,
  threshold 2).
- **Wobble:** each line is cut into short pieces (~6 px) and every point
  is nudged by two mixed sine waves (amplitude ~2.2 px), plus the whole
  stroke shifts by up to ±1.2 px. The waves' phases and speeds are
  chosen at random **per frame and per line**: the same line wobbles
  differently every frame (that is the "boil").
- Widths: main outlines 3 px; details 2-2.5 px; antennas 3.5-4 px; the
  red X 4 px; a success tick 5 px; hatching 1.6 px with a smaller wobble.
- Round ends on solid lines (a dot at each end).
- **Dashed lines** (radio links, the "waiting" box): the same wobbly
  stroke drawn in short dashes.
- **Boxes** are one stroke round all four sides that overshoots the
  start a little at the end, as a hand does. Rounded boxes (radios,
  speech bubbles) use corner arcs.
- **Hatching** (fills): quick diagonal lines 9-11 px apart, drawn on
  one by one, never a solid fill.

## Text

- Font: **Ink Free** (`C:/Windows/Fonts/Inkfree.ttf`, comes with
  Windows). Sizes at 1280x720: captions 40, names 34, speech bubbles
  30, small labels 26.
- Written on letter by letter; the string's position is fixed first, so
  it doesn't slide while being written.
- Jiggles ±1.5 px per frame.
- **Caption strip** at the bottom centre (y = 650), Ink colour, with a
  hand-drawn terracotta underline (`#C8785A`, ~460 px wide, slightly
  sloped) that draws on just after the words. One caption at a time;
  the caption list doubles as the **timing sheet for the voice-over**.

## Motion and timing

- **12 frames a second** (stop-motion), written out at 30 fps for
  players; each drawing is held for 2-3 video frames.
- Every appearance is drawn on over 0.5-1.5 s with **ease in/out**
  (smoothstep: slow, faster, slow).
- Things travel on **arcs** (a hop), not straight lines: a message
  bubble flies from one radio to the next in a curve.
- Small life: something that waits bobs gently (±2 px); "z z z" floats
  over something asleep; a failed attempt goes out and comes back;
  a red X appears where it fails.
- Scenes build up: draw the cast first (about 3 s), then the action;
  don't redraw what's already there.
- Pacing: one idea per caption, 2-3 s each; a 15 s piece has about six.

## The cast (reusable drawings)

| Piece | How it's drawn | Colour |
|---|---|---|
| Handheld radio (a person) | rounded body 68x100, antenna, screen box with blue hatching when on, two round buttons | Ink; all grey and no hatching when off |
| RoboCore Pi | green board 190x110 with a row of pins, a hatched chip in the middle, a short USB line to a small LoRa box with its own antenna | Green board, Ink details |
| Message | speech bubble with a tail, text inside | Blue |
| Success note | speech bubble without a tail, plus a green tick | Green |
| Waiting | dashed box with a label beside it | Red |
| Advert | three arcs (radio waves) opening out from an antenna | Red |
| Radio link | dashed line between two things | Grey |
| Off / asleep | the thing in grey, floating "z z z" | Grey |

Names under each piece (34 px). Real people's names in examples are
made up (Ken, Fred); never real call signs or positions.

## Layout

- 1280x720 (16:9). The main row of things at y ≈ 330, spread across the
  width (left ~240, middle ~640, right ~1050); names 85 px below them.
- Things that happen at the bot (like the waiting box) sit below it at
  y ≈ 520.
- Bottom 100 px is kept for the caption.
- Plenty of empty paper: at most 4-5 things on screen.

## Making one

How the code turns into a video, stage by stage, and the one-command
tool (`video/make_video.py`): [video-pipeline.md](video-pipeline.md).

1. Install once: Python with Pillow and numpy (`pip install pillow numpy`)
   and ffmpeg (`winget install Gyan.FFmpeg.Essentials`).
2. Copy `video/sample_relay.py` and change the scene: the positions, the
   `CAPTIONS` list (the timing sheet), and `draw_frame()` (what's drawn
   when). The paper, the pen and the cast pieces stay as they are.
3. Try single frames first, quick:
   `python video/sample_relay.py --frames 0,60,120` (PNGs in
   `video/out/frames/`).
4. Render the whole thing: `python video/sample_relay.py` (about a
   minute for 15 s) gives `video/out/sample_relay.mp4` (H.264, CRF 18,
   ~3 MB).
5. Record the voice-over to the caption timings and lay it under the
   video in any editor (or ffmpeg).

`video/out/` isn't kept in git (only the scripts and this page).

## Videos made so far

| Script | Length | What it shows |
|---|---|---|
| `video/sample_relay.py` | 15 s | the first sample: a relay that waits (one bot) |
| `video/relay_two_bots.py` | 2:19 | Ken on Sideband (LXMF) to Fred on a MeshCore radio through RoboCore-Two and RoboCore-One; then Fred's radio is off, the message waits at One for days and goes when his radio adverts ("Delivered (was held)"). Slow for talking over: 10 s at each end, ~6 s per hop. Reuses the sample's paper, pen and pieces; adds a phone and a bot without a radio. `--at 20,95` renders the frames at those seconds |
| `video/room_three_bots.py` | 1:54 | a room across three bots at three places: Ken (Sideband) at Zero (no radio), Chris (MeshCore) at One, Fred (MeshCore) at Two. Ken sends `radd geeks`, `member add geeks Chris` / `Fred` (they needn't join or `use` it), `use geeks`, then plain `hi all`; Zero sends a copy for each to the bot that hears them; each gets `[geeks] Ken: hi all`. Ends on "The end". `bot(side=-1)` puts a bot's radio on its left |
| `video/statrep_three_bots.py` | 1:28 | a STATREP on the same three bots: Ken (Sideband) sends `st y power out` to Zero, it's saved (#57, yellow) and every bot has it; Chris sends `statreps` to One by radio and gets `Y 2m  Ken: power out`; Fred (laptop) opens Two's web Board. Adds `laptop()`, an amber STATREP tag and a big browser window. 10 s to take in the layout; ends on "The end" |
