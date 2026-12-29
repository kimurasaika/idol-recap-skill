---
name: idol-recap
description: Cut a horizontal 16:9 recap video of many events (or a whole year) from portrait stage clips and photos, on the beat of one song, with lyrics. Use for "make a recap of the year", "recap of several events", "cut these fancams into one video".
---
# Horizontal recap of several events

One JSON config describes the whole video. Do not write a new renderer: edit the config.
Paths in the config are relative to the project root (the folder that holds `.claude/`, or `project_root`).

## Steps
`S=<this skill>/scripts`

```
python $S/dense.py sheet.jpg clip.mp4:20:32:1   # labelled frames: choose start times by eye
python $S/wide.py CFG.json --dry-run            # files, times, length, fonts, upscaling, repeated moments, screen time per clip
python $S/wide.py CFG.json --stills             # start, middle and end of every shot not rendered yet, real crops: LOOK
python $S/wide.py CFG.json                      # <out_dir>/<name>.mp4, 1920x1080, 60 fps
python $S/wide_sheet.py CFG.json                # contact sheet and sharpness of each shot: LOOK
python $S/wide.py CFG.json --preview            # 720p copy for approval
python $S/wide.py CFG.json --4k                 # only after approval
```
`--only 3,5` limits a render or `--stills` to some shots. Outputs are not overwritten without `--force`: raise `name` for a new version.
Shots are cached by their settings in `<out_dir>/_seg1`, shared by all versions, so a new version renders only what changed.

## Config (working example: `examples/demo.json`)

| key | meaning |
|---|---|
| `name`, `out_dir`, `length` | file stem, output folder, seconds |
| `music` | `{"file", "start"}`: audio you have the right to use |
| `beats` | optional list of beat times; otherwise `beats.py` detects them |
| `shots` | `{"beats": 4}` or `{"sec": 3.5}`, with `layout`, `src`, `push`, `in`, `note` |
| `layout` | `full` (16:9 crop), `duo`/`trio` (2/3 panels), `strip` (one upright panel on black), `blur` (whole portrait over a blurred copy), `photo`, `pile` (instant-film cards dropped one after another) |
| `src` | `[{"clip", "t", "c": [x, y], "z"}]`, one per panel; photo: `[{"photo", "c", "z", "fit": "crop" or "blur"}]` |
| `c`, `z` | crop centre as fractions of the frame; crop width as a fraction of the frame width |
| `push`, `in` | slow push-in (0.04); `cut` (default), `fade`, `flash` |
| `h`, `grow` | strip: panel height as a fraction of the frame, or `[start, end]` for slow growth |
| `size`, `hold`, `seed`, `open` | pile: card height (0.5), last part of the shot with no new card (0.1), another arrangement, seconds in which the last card grows to full screen |
| `w`, `ly` | duo/trio: total width fraction; any shot: height of the lyrics |
| `captions` | `[{"start", "end", "date", "text", "sub"}]` in video seconds |
| `lyrics` | `{"lrc", "offset", "y", "size", "max", "tracking"}`: an LRC file you may use |
| `fade_out`, `workers` | seconds of fade at the end; 1 or 2 segments at a time |

## What makes the cut good
- **One panel at a time.** In duo and trio parts keep the other clips running (same clip, `t` moved on) and change one panel per cut.
- **A frame that grows.** Chain `strip` shots with `grow`, each starting at the size where the last one ended. A jump in size at each cut feels wrong.
- **The photo comes alive.** End a `pile` with `"open": 0.95`; give the last card the same clip, `t`, `c` and `z` as the next `full` shot. For one card per half beat: `hold = 1 - cards / (2 x beats)`.
- **A new picture for each lyric line** in the opening. Two clips in 20 s feel repetitive.
- **Share the time.** Read "most seconds" in `--dry-run` and compare people and events.
- **Look at the end of every shot**, not only the start: turned backs, a head in the foreground, a flash that burns the picture out, hair or chin cut off.
- Lyrics must not cover a mouth: move them with `ly` for that shot.

## Rules
- The person who asked approves the 720p preview before the 4K render, and decides about any upload.
- Source files are read-only.
- Respect the performers and the audience: follow the venue's and the group's filming rules, and leave out faces of people who did not agree.
- Use only music and lyrics that you may use. This tool does not fetch either.
- One heavy job at a time. No `ffmpeg -hwaccel` and no `drawtext`: both were unreliable on the machine where this was made.

## Limits
- Nothing tracks faces: every crop is chosen by eye.
- A 16:9 crop of a 2160 px wide portrait clip is upscaled 1.8x in 4K. `--dry-run` warns above that.
- HEIC photos are converted to JPG first; this path is untested.
