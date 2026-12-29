# idol-recap

A [Claude Code](https://claude.com/claude-code) skill that cuts portrait stage clips and photos from many events into one horizontal 16:9 video, on the beat of a song, with lyrics on screen. One JSON file describes the whole video. The scripts also work without Claude.

Layouts: full screen, two or three panels, a single frame that slowly grows, blurred background, photo, and a pile of instant-film cards whose last card opens into the next shot.

## Install
```
git clone https://github.com/kimurasaika/idol-recap-skill .claude/skills/idol-recap
pip install -r .claude/skills/idol-recap/requirements.txt
```
You also need `ffmpeg` and `ffprobe` on PATH, and Python 3.10 or newer.

Fonts: made and tested on Windows 11, with fonts from `C:/Windows/Fonts` (Yu Mincho for Japanese, Leelawadee UI for Thai). On another system set `RECAP_FONTS` to a folder with the files listed at the top of `scripts/wide_text.py`, or change that list. Thai text needs Pillow with libraqm and a fribidi library; set `FRIBIDI_DIR` to its folder if needed.

## Try it without footage
From the cloned folder:
```
python examples/make_demo.py
python scripts/wide.py examples/demo.json --stills
python scripts/wide.py examples/demo.json
```
The result is `demo/out/demo.mp4` (12 s).

See [SKILL.md](SKILL.md) for the steps, the config and editing advice.

## Not included
No footage, photos, songs or lyrics. Use only material that you may use, and follow the filming rules of the venue and the performers.

MIT licence.
