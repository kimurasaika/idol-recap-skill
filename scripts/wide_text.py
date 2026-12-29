# Text layer of the wide recap: event captions and LRC lyrics drawn with PIL, one cropped RGBA PNG per item.
import os, re, json, hashlib, unicodedata

# Pillow shapes Thai correctly only with libraqm, which needs a fribidi DLL on PATH (Krita ships one).
for d in (os.environ.get('FRIBIDI_DIR'), r'C:\Program Files\Krita (x64)\bin'):
    if d and os.path.isdir(d): os.environ['PATH'] += os.pathsep + d
from PIL import Image, ImageDraw, ImageFont, ImageFilter, features
from fontTools.ttLib import TTFont

FONT_DIR = os.path.join(os.environ.get('RECAP_FONTS', 'C:/Windows/Fonts'), '')      # the font files named below must be here
LYRIC_FONTS = ['yumindb.ttf', 'LeelawUI.ttf', 'NotoSerifJP-VF.ttf', 'segoeui.ttf', 'seguisym.ttf', 'msyh.ttc']
CAPTION_FONTS = ['yumin.ttf', 'LeelawUI.ttf', 'NotoSansJP-VF.ttf', 'segoeui.ttf', 'seguisym.ttf', 'msyh.ttc']
CMAP, FONTS = {}, {}


def font(name, size):
    if (name, size) not in FONTS: FONTS[name, size] = ImageFont.truetype(FONT_DIR + name, size)
    return FONTS[name, size]


def has(name, text):
    if name not in CMAP:
        f = FONT_DIR + name
        CMAP[name] = set(TTFont(f, fontNumber=0, lazy=True).getBestCmap()) if os.path.exists(f) else set()
    return all(ord(c) in CMAP[name] for c in text)


def thai(s):
    return any('\u0e00' <= c <= '\u0e7f' for c in s)


def clusters(text):
    """Base character plus its combining marks, so a mark is never drawn or split on its own."""
    out = []
    for c in text:
        if out and (unicodedata.category(c).startswith('M') or c in '\u200d\ufe0f\u0e33'): out[-1] += c
        else: out.append(c)
    return out


def pick(chain, cl):
    return next((f for f in chain if has(f, cl)), None)


def missing(text, chain):
    return sorted({c for c in clusters(text) if not c.isspace() and not pick(chain, c)})


def pieces(text, chain):
    """[(font file, string)] to draw one after another: Thai runs stay whole (shaping), the rest per cluster."""
    out = []
    for cl in clusters(text):
        f = pick(chain, cl) or chain[0]
        if out and thai(cl) and thai(out[-1][1]) and out[-1][0] == f: out[-1] = (f, out[-1][1] + cl)
        else: out.append((f, cl))
    return out


def width(text, chain, size, gap):
    P = pieces(text, chain)
    return sum(font(f, size).getlength(s) for f, s in P) + gap * max(0, len(P) - 1)


def draw(d, x, y, text, chain, size, gap, **kw):
    for f, s in pieces(text, chain):
        d.text((x, y), s, font=font(f, size), anchor='ls', **kw); x += font(f, size).getlength(s) + gap


def split_rows(text, size, gap, maxw):
    """One row if it fits, else two rows broken at the space (or cluster) nearest the middle; shrink as a last resort."""
    rows = [text]
    if width(text, LYRIC_FONTS, size, gap) > maxw:
        cl = clusters(text)
        cuts = [i for i, c in enumerate(cl) if c.isspace()] or range(1, len(cl))
        i = min(cuts, key=lambda i: max(width(''.join(cl[:i]), LYRIC_FONTS, size, gap),
                                        width(''.join(cl[i:]), LYRIC_FONTS, size, gap)))
        rows = [''.join(cl[:i]).strip(), ''.join(cl[i:]).strip()]
    w = max(width(r, LYRIC_FONTS, size, gap) for r in rows)
    return rows, min(1.0, maxw / w)


def shadowed(W, H, size, paint):
    """paint(draw, fill, stroke_width) on a canvas, over a wide soft shadow and a tight dark edge."""
    im = Image.new('RGBA', (W, H)); sh = Image.new('L', (W, H)); st = max(1, round(size * .018))
    paint(ImageDraw.Draw(sh), 255, st * 6); paint(ImageDraw.Draw(im), (255, 255, 255, 255), st)
    for blur, k in ((size * .4, 1.3), (size * .09, .75)):
        b = Image.new('RGBA', (W, H)); b.putalpha(sh.filter(ImageFilter.GaussianBlur(blur)).point(lambda v: min(255, int(v * k))))
        im = Image.alpha_composite(b, im)
    return im


def lyric_image(W, H, text, L):
    size = round(L.get('size', 46) * H / 1080); track = L.get('tracking', .32)
    rows, k = split_rows(text, size, track * size, W * .88)
    size = int(size * k); gap = track * size; y = L.get('y', .5) * H

    def paint(d, fill, st):
        for i, r in enumerate(rows):
            x = (W - width(r, LYRIC_FONTS, size, gap)) / 2
            draw(d, x, y + (i - (len(rows) - 1) / 2) * size * 1.7 + size * .35, r, LYRIC_FONTS, size, gap,
                 fill=fill, stroke_width=st, stroke_fill=fill)
    return shadowed(W, H, size, paint)


def caption_image(W, H, date, text, sub=''):
    """Lower-left label: thin bar, date, event name, optional small milestone line under it."""
    k = H / 1080; x = round(W * .035); base = round(H * .915); big, small, tiny = round(34 * k), round(23 * k), round(21 * k)
    tx = x + round(20 * k); y0 = base - round(big * 1.35) - small; y1 = base + round(tiny * 1.9)

    def paint(d, fill, st):
        d.rectangle((x - st // 2, y0, x + max(2, round(3 * k)) + st // 2, y1), fill=fill)
        if date: draw(d, tx, base - (big * 1.35 if text else 0), date, CAPTION_FONTS, small, small * .18, fill=fill,
                      stroke_width=st, stroke_fill=fill)
        if text: draw(d, tx, base, text, CAPTION_FONTS, big, 0, fill=fill, stroke_width=st, stroke_fill=fill)
        if sub: draw(d, tx, base + tiny * 1.6, sub, CAPTION_FONTS, tiny, 0, fill=fill, stroke_width=st, stroke_fill=fill)
    return shadowed(W, H, big, paint)


def read_lrc(p):
    """[(seconds, text)] sorted; empty text clears the screen."""
    out = []
    for line in open(p, encoding='utf-8-sig'):
        m = re.match(r'\s*((?:\[\d+:\d+(?:\.\d+)?\])+)(.*)', line)
        if m: out += [(int(a) * 60 + float(b), m[2].strip()) for a, b in re.findall(r'\[(\d+):(\d+(?:\.\d+)?)\]', m[1])]
    return sorted(out)


def items(C, lrc_path):
    """All text items as dicts with start/end in video seconds."""
    out = [dict(kind='caption', start=c['start'], end=c['end'], date=c.get('date', ''), text=c.get('text', ''), sub=c.get('sub', ''), fade=.5)
           for c in C.get('captions', [])]
    L = C.get('lyrics')
    if L:
        E = read_lrc(lrc_path); shift = L.get('offset', 0) - C['music'].get('start', 0)
        for i, (t, s) in enumerate(E):
            a = t + shift; b = min(E[i + 1][0] + shift if i + 1 < len(E) else 1e9, a + L.get('max', 6))
            a, b = max(0, a), min(b, C['length'])
            if s and b - a > .3: out.append(dict(kind='lyric', start=a, end=b, text=s, fade=.18))
    return out


def png(W, H, it, L, folder):
    """Draw one item, cropped to its pixels -> (path, x, y)."""
    look = [it['kind'], it.get('date'), it['text'], it.get('sub') and [it['sub']], 'bar', L if it['kind'] == 'lyric' else None, W, H, features.check('raqm')]
    o = os.path.join(folder, 'tx_' + hashlib.md5(json.dumps(look, sort_keys=True).encode()).hexdigest()[:12])
    if not os.path.exists(o + '.json'):
        im = lyric_image(W, H, it['text'], L) if it['kind'] == 'lyric' else caption_image(W, H, it['date'], it['text'], it.get('sub', ''))
        x0, y0, x1, y1 = im.getchannel('A').getbbox() or (0, 0, 2, 2)
        x0, y0 = x0 & ~1, y0 & ~1
        im.crop((x0, y0, x1 + (x1 - x0) % 2, y1 + (y1 - y0) % 2)).save(o + '.png')
        json.dump([x0, y0], open(o + '.json', 'w'))
    return (o + '.png', *json.load(open(o + '.json')))
