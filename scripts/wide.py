# Horizontal recap of many events from one JSON config: <name>.mp4 (1920x1080 60fps), --preview <name>_720p.mp4,
# --4k <name>_4k.mp4, --dry-run (validate only), --only 3,5 (render just those shots, for checking). See ../SKILL.md.
import os, sys, json, math, random, hashlib, subprocess, argparse, ctypes
from concurrent.futures import ThreadPoolExecutor

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
import wide_text                                       # noqa: E402  (first: sets PATH before Pillow loads)
from common import ROOT, FPS, BT709, path, beat_list   # noqa: E402
import numpy as np                                     # noqa: E402
from PIL import Image, ImageDraw, ImageOps, ImageFilter           # noqa: E402

LOW = getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)
PANELS = dict(full=1, duo=2, trio=3, blur=1, photo=1, strip=1, pile=0)            # pile: any number of pictures
TOP = {'name', 'out_dir', 'project_root', 'length', 'music', 'beats', 'shots', 'captions', 'lyrics', 'fade_out', 'workers'}
DRAW = 1                                                # raise when photo_frames or pile_frames draw differently: part of the cache key
SHOT = {'beats', 'sec', 'layout', 'src', 'push', 'in', 'note', 'h', 'grow', 'w', 'ly', 'hold', 'size', 'seed', 'open'}
SRC = {'clip', 'photo', 't', 'c', 'z', 'fit'}
MATRIX = 'out_color_matrix=bt709:out_range=tv'


def run(cmd, **kw):
    kw.setdefault('stdin', subprocess.DEVNULL)
    return subprocess.run(cmd, check=True, creationflags=LOW, **kw)


def low_priority():
    if os.name == 'nt':
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = ctypes.c_void_p; k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        k.SetPriorityClass(k.GetCurrentProcess(), LOW)


def load(f):
    C = json.load(open(f, encoding='utf-8'))
    bad = set(C) - TOP
    if bad: sys.exit(f'config: unknown keys {sorted(bad)}')
    for k in ('name', 'out_dir', 'length', 'music', 'shots'):
        if not C.get(k): sys.exit(f'config: "{k}" is required')
    C['root'] = os.path.abspath(C.get('project_root') or ROOT)
    C['out'] = path(C, C['out_dir']); os.makedirs(C['out'], exist_ok=True)
    C['music'].setdefault('start', 0)
    return C


def beats(C):
    """Beat times: "beats" from the config, or <out>/beats.json (made by beats.py when missing)."""
    if not C.get('beats'):
        f = os.path.join(C['out'], 'beats.json')
        key = [C['music']['file'], C['music']['start'], C['length']]
        if not os.path.exists(f) or json.load(open(f))['key'] != key:
            t = os.path.join(C['out'], '_beats_cfg.json')
            json.dump(dict(name=C['name'], out_dir=C['out'], project_root=C['root'],
                           music=C['music'], length=C['length']), open(t, 'w', encoding='utf-8'))
            run([sys.executable, '-B', os.path.join(HERE, 'beats.py'), t])
    return beat_list(dict(C, beats=C.get('beats')))


def timeline(C):
    """[(start, end)] in seconds, one per shot. A "beats" shot ends n beats after the beat nearest its start."""
    L = C['length']; B = None; cur = 0.0; out = []
    for i, s in enumerate(C['shots']):
        if ('beats' in s) == ('sec' in s): sys.exit(f'shot {i}: give exactly one of "beats" or "sec"')
        if 'sec' in s: end = cur + s['sec']
        else:
            if B is None:
                B = beats(C); per = float(np.median(np.diff(B)))
                B = B + [B[-1] + per * k for k in range(1, 400)]     # past the end only to report overruns
            j = min(range(len(B)), key=lambda j: abs(B[j] - cur)) + s['beats']
            end = B[min(j, len(B) - 1)]
        if round(end * FPS) <= round(cur * FPS): sys.exit(f'shot {i}: has no frames')
        out.append((cur, end)); cur = end
    d = cur - L
    if abs(d) > .5 / FPS:
        sys.exit(f'shots do not fill the timeline: they end at {cur:.3f} s, "length" is {L} s -> '
                 f'{abs(d):.3f} s {"too long" if d > 0 else "short"} ({len(C["shots"])} shots)')
    return out


PROBE = {}


def probe(p):
    """(width, height as displayed, duration)"""
    if p not in PROBE:
        j = json.loads(run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                            'stream=width,height:stream_side_data=rotation:format=duration', '-of', 'json', p],
                           capture_output=True).stdout)
        s = j['streams'][0]; rot = next((d['rotation'] for d in s.get('side_data_list', []) if 'rotation' in d), 0)
        w, h = (s['height'], s['width']) if abs(int(rot)) % 180 == 90 else (s['width'], s['height'])
        PROBE[p] = (w, h, float(j['format']['duration']))
    return PROBE[p]


def even(v):
    return int(round(v / 2)) * 2


def panels(layout, W, w=1.0):
    """(panel width, gap between panels); "w" = total width of duo/trio as a fraction, the rest is black margin."""
    n = PANELS[layout]
    if n == 1: return W, 0
    gap = even(6 * W / 1920); pw = int((W * w - gap * (n - 1)) // n) // 2 * 2
    return pw, gap if w < 1 else (W - pw * n) // (n - 1)


def strip_size(s, x, sw, sh, H):
    """One upright panel: (crop, panel width, panel height) at its largest; the crop keeps the source's shape."""
    crop = region(sw, sh, sw / sh, x); ph = even(max(s.get('grow') or [s.get('h', 1.0)]) * H)
    return crop, even(ph * crop[0] / crop[1]), ph


def region(sw, sh, aspect, x):
    """Crop (w, h, left, top) of the given aspect: width = "z" x frame width, centred on "c", kept inside the frame."""
    cw = min(sw * x.get('z', 1.0), sh * aspect); cw, ch = even(cw), even(min(cw / aspect, sh))
    cx, cy = x.get('c', (.5, .5))
    return cw, ch, even(min(max(cx * sw - cw / 2, 0), sw - cw)), even(min(max(cy * sh - ch / 2, 0), sh - ch))


def photo_file(C, p):
    """HEIC is a tiled grid that ffmpeg decodes only without filters: convert to jpg first."""
    if not p.lower().endswith(('.heic', '.heif')): return p
    o = os.path.join(C['out'], 'heic', hashlib.md5(p.encode()).hexdigest()[:8] + '.jpg')
    if not os.path.exists(o):
        os.makedirs(os.path.dirname(o), exist_ok=True)
        run(['ffmpeg', '-v', 'error', '-y', '-i', p, '-frames:v', '1', '-q:v', '2', o])
    return o


def open_photo(C, x):
    im = ImageOps.exif_transpose(Image.open(photo_file(C, path(C, x['photo'])))).convert('RGB')
    return im, x.get('fit', 'blur' if im.width < im.height else 'crop')


def validate(C, T, W, H):
    """Check files, times, crops and text; return the upscale warnings."""
    err, warn = [], []
    if not os.path.exists(path(C, C['music']['file'])): err.append(f'music not found: {C["music"]["file"]}')
    for i, s in enumerate(C['shots'][:-1]):
        if s.get('open') and s.get('src'):
            u, v = s['src'][-1], C['shots'][i + 1]
            if v.get('layout', 'full') != 'full' or v.get('in') or any(u.get(k) != v['src'][0].get(k) for k in ('clip', 't', 'c')) or u.get('z', 1) != v['src'][0].get('z', 1):
                err.append(f'shot {i}: "open" needs the next shot to be full, without "in", with the clip, t, c and z of the last card')
            room = (T[i][1] - T[i][0]) * (1 - (1 - s.get('hold', .1)) * (len(s['src']) - 1) / len(s['src'])) - 7 / FPS
            if s['open'] > room: err.append(f'shot {i}: "open" {s["open"]} s, but only {room:.2f} s are left after the last card')
    for i, (s, (a, b)) in enumerate(zip(C['shots'], T)):
        lay = s.get('layout', 'full'); src = s.get('src', []); d = (round(b * FPS) - round(a * FPS)) / FPS; tag = f'shot {i}'
        if set(s) - SHOT: err.append(f'{tag}: unknown keys {sorted(set(s) - SHOT)}')
        if lay not in PANELS: err.append(f'{tag}: unknown layout "{lay}"'); continue
        if s.get('in', 'cut') not in ('cut', 'fade', 'flash'): err.append(f'{tag}: "in" must be cut, fade or flash')
        if 'open' in s and (lay != 'pile' or not 0 < s['open'] < d): err.append(f'{tag}: "open" is for pile only, in seconds')
        if s.get('push') and lay not in ('full', 'photo'): err.append(f'{tag}: "push" is for full and photo only')
        if len(src) != PANELS[lay] and not (lay == 'pile' and src): err.append(f'{tag}: {lay} needs {PANELS[lay]} entries in "src", has {len(src)}'); continue
        if ('h' in s or 'grow' in s) and lay != 'strip': err.append(f'{tag}: "h" and "grow" are for strip only')
        if 'w' in s and lay not in ('duo', 'trio'): err.append(f'{tag}: "w" is for duo and trio only')
        sizes = s.get('grow') or [s.get('h', 1.0)]
        if not all(0 < v <= 1 for v in sizes + [s.get('w', 1.0)]) or ('grow' in s and len(sizes) != 2):
            err.append(f'{tag}: "h", "w" and "grow": [start, end] take fractions in (0,1]'); continue
        for x in src:
            key = 'photo' if lay == 'photo' or (lay == 'pile' and 'photo' in x) else 'clip'
            if set(x) - SRC: err.append(f'{tag}: unknown keys {sorted(set(x) - SRC)}')
            if key not in x or not os.path.isfile(path(C, x[key])): err.append(f'{tag}: {key} not found: {x.get(key)}'); continue
            if not 0 < x.get('z', 1) <= 1 or not all(0 <= v <= 1 for v in x.get('c', (.5, .5))):
                err.append(f'{tag}: "z" must be in (0,1], "c" two numbers in 0..1'); continue
            if lay == 'pile':
                if key == 'clip' and not 0 <= x.get('t', -1) < probe(path(C, x['clip']))[2]: err.append(f'{tag}: bad t in {x}')
                continue
            if lay == 'photo':
                im, fit = open_photo(C, x)
                got = W / region(*im.size, W / H, x)[0] if fit == 'crop' else min(W / im.width, H / im.height)
            else:
                sw, sh, dur = probe(path(C, x['clip'])); t = x.get('t')
                if t is None or t < 0 or t + d > dur + .02:
                    err.append(f'{tag}: t={t} + {d:.2f} s is outside {x["clip"]} ({dur:.2f} s)'); continue
                if lay == 'blur': got = H / sh
                elif lay == 'strip':
                    crop, pw, _ = strip_size(s, x, sw, sh, H); got = pw / crop[0]
                    if pw > W: err.append(f'{tag}: strip is wider than the frame')
                else:
                    pw = panels(lay, W, s.get('w', 1.0))[0]; got = pw / region(sw, sh, pw / H, x)[0]
            got *= 1 + s.get('push', .06 if lay == 'photo' else 0)
            if got > 1.8: warn.append(f'{tag} ({lay}): upscaled {got:.2f}x ({os.path.basename(x[key])})')
    for c in C.get('captions', []):
        if not 0 <= c.get('start', -1) < c.get('end', 0) <= C['length'] + .02: err.append(f'caption times outside the video: {c}')
    lrc = C.get('lyrics') and path(C, C['lyrics']['lrc'])
    if lrc and not os.path.exists(lrc): err.append(f'lrc not found: {lrc}'); lrc = None
    X = wide_text.items(dict(C, lyrics=C.get('lyrics') if lrc else None), lrc)
    for it in X:
        chain = wide_text.LYRIC_FONTS if it['kind'] == 'lyric' else wide_text.CAPTION_FONTS
        m = wide_text.missing(it.get('date', '') + it['text'] + it.get('sub', ''), chain)
        if m: err.append(f'no font has {m} (text: {it["text"]})')
        if wide_text.thai(it['text'] + it.get('sub', '')) and not wide_text.features.check('raqm'):
            err.append('Thai text needs libraqm: set FRIBIDI_DIR to a folder with a fribidi DLL (Krita/bin has one)')
    if err: sys.exit('config errors:\n  ' + '\n  '.join(dict.fromkeys(err)))
    return warn, X


def push_filter(push, n):
    """Sub-pixel push-in (scale/crop would step in whole pixels and shake)."""
    k = f'(1-1/(1+{push}*on/{max(1, n - 1)}))/2'
    return (f"perspective=x0='W*{k}':y0='H*{k}':x1='W-W*{k}':y1='H*{k}':x2='W*{k}':y2='H-H*{k}':"
            f"x3='W-W*{k}':y3='H-H*{k}':sense=source:eval=frame:interpolation=cubic")


def graph(C, s, W, H, n):
    """ffmpeg inputs and filter graph (ending in [v0]) of a video shot."""
    lay = s.get('layout', 'full'); inp = []; g = []
    for x in s['src']: inp += ['-threads', '4', '-ss', f'{x["t"]:.3f}', '-i', path(C, x['clip'])]
    hold = f'fps={FPS},tpad=stop=30:stop_mode=clone'
    if lay == 'blur':
        g = [f'[0:v]{hold},split[a][b]',
             f'[a]scale=480:270:force_original_aspect_ratio=increase,crop=480:270,gblur=sigma=9,'
             f"lutyuv=y='16+(val-16)*0.45',scale={W}:{H}:{MATRIX}[bg]",
             f'[b]scale=-2:{H}:flags=lanczos:{MATRIX}[fg]', f'[bg][fg]overlay=(W-w)/2:0,setsar=1[v0]']
    elif lay == 'strip':
        x = s['src'][0]; sw, sh, _ = probe(path(C, x['clip'])); crop, pw, ph = strip_size(s, x, sw, sh, H)
        f = [hold, 'crop=%d:%d:%d:%d' % crop, f'scale={pw}:{ph}:flags=lanczos:{MATRIX}', 'setsar=1',
             f'pad={W}:{H + 4}:(ow-iw)/2:(oh-ih)/2:black']            # black rim: what the growth samples outside
        if s.get('grow'):
            h0, h1 = s['grow']; k = f'({max(h0, h1)}/({h0}+({h1}-{h0})*on/{max(1, n - 1)}))'
            f.append(f"perspective=x0='W/2*(1-{k})':y0='H/2*(1-{k})':x1='W/2*(1+{k})':y1='H/2*(1-{k})':"
                     f"x2='W/2*(1-{k})':y2='H/2*(1+{k})':x3='W/2*(1+{k})':y3='H/2*(1+{k})':"
                     'sense=source:eval=frame:interpolation=cubic')
        g = [f'[0:v]{",".join(f)},crop={W}:{H}:0:2[v0]']
    else:
        pw, gap = panels(lay, W, s.get('w', 1.0)); N = PANELS[lay]
        for i, x in enumerate(s['src']):
            sw, sh, _ = probe(path(C, x['clip'])); f = [hold, 'crop=%d:%d:%d:%d' % region(sw, sh, pw / H, x)]
            if s.get('push'): f.append(push_filter(s['push'], n))
            f += [f'scale={pw}:{H}:flags=lanczos:{MATRIX}', 'setsar=1']
            if i < N - 1: f.append(f'pad={pw + gap}:{H}:0:0:black')
            g.append(f'[{i}:v]{",".join(f)}[{"v0" if N == 1 else f"p{i}"}]')
        if N > 1: g.append(''.join(f'[p{i}]' for i in range(N)) + f'hstack=inputs={N},pad={W}:{H}:(ow-iw)/2:0:black[v0]')
    return inp, ';'.join(g)


def photo_frames(C, s, W, H, n):
    x = s['src'][0]; im, fit = open_photo(C, x); push = s.get('push', .06)
    if fit == 'crop':
        cw, ch, left, top = region(*im.size, W / H, x); part = im.crop((left, top, left + cw, top + ch))
        bg = None; fw, fh = W, H
    else:
        part = im; k = min(W / im.width, H / im.height); fw, fh = even(im.width * k), even(im.height * k)
        bg = ImageOps.fit(im, (480, 270)).filter(ImageFilter.GaussianBlur(9)).point(lambda v: int(v * .45)).resize((W, H), Image.BICUBIC)
    r = fw * (1 + push) / part.width                          # pre-shrink once: faster and less shimmer
    if r < 1: part = part.resize((round(part.width * r), round(part.height * r)), Image.LANCZOS)
    w, h = part.size
    for f in range(n):
        z = 1 + push * f / max(1, n - 1); a, b = w * (1 - 1 / z) / 2, h * (1 - 1 / z) / 2
        fr = part.resize((fw, fh), Image.BICUBIC, box=(a, b, w - a, h - b))
        if bg: full = bg.copy(); full.paste(fr, ((W - fw) // 2, (H - fh) // 2)); fr = full
        yield fr.tobytes()


def still(C, x):
    """One picture of a pile: a photo, or the frame of a clip at "t" (kept as jpg in <out>/stills)."""
    if 'photo' in x: return open_photo(C, x)[0]
    p = path(C, x['clip']); o = os.path.join(C['out'], 'stills', digest([stamp(p), x['t']]) + '.jpg')
    if not os.path.exists(o):
        os.makedirs(os.path.dirname(o), exist_ok=True)
        run(['ffmpeg', '-v', 'error', '-y', '-ss', str(x['t']), '-i', p, '-frames:v', '1', '-q:v', '2', o])
    return Image.open(o).convert('RGB')


def pile_frames(C, s, W, H, n):
    """Instant-film cards dropped on black one after another; the last "hold" fraction only shows the full pile.
    Each card lands on the free-est of a few seeded random places, turned a little.
    "open": seconds at the end in which the last card straightens and grows until its picture fills the screen; give the
    last card the clip, t, c and z of the next full shot, so that the photo starts to move at the cut."""
    rnd = random.Random(s.get('seed', 1)); size = s.get('size', .5); src = s['src']; canvas = Image.new('RGB', (W, H))
    ch = even(H * size); cw = even(ch * 54 / 86); m = round(cw * .07); pw, ph = cw - 2 * m, round(ch * .76)
    first = [round(i * n * (1 - s.get('hold', .1)) / len(src)) for i in range(len(src))]; done = []; f = 0
    for i, x in enumerate(src):
        im = still(C, x); a, b, left, top = region(*im.size, pw / ph, x)
        card = Image.new('RGB', (cw, ch), (246, 245, 240))
        card.paste(im.crop((left, top, left + a, top + b)).resize((pw, ph), Image.LANCZOS), (m, m))
        big = Image.new('RGBA', (cw + 4, ch + 4)); big.paste(card, (2, 2))
        spots = [(rnd.uniform(cw * .42, W - cw * .42), rnd.uniform(ch * .42, H - ch * .42)) for _ in range(24)]
        old = done[-10:]                                       # stay away from the newest cards, so each is seen
        cx, cy = max(spots, key=lambda p: min([((p[0] - q[0]) ** 2 + ((p[1] - q[1]) * 1.2) ** 2) * (1 + .15 * k)
                                               for k, q in enumerate(reversed(old))] or [0]))
        done.append((cx, cy)); ang = rnd.uniform(-9, 9); end = first[i + 1] if i + 1 < len(src) else n; pop = 7
        shadow = Image.new('RGBA', big.size, (0, 0, 0, 0)); shadow.paste((0, 0, 0, 150), (2, 2, cw + 2, ch + 2))
        pad = round(ch * .06); sh = Image.new('RGBA', (cw + 4 + 2 * pad, ch + 4 + 2 * pad)); sh.paste(shadow, (pad, pad))
        sh = sh.filter(ImageFilter.GaussianBlur(pad / 2.5)); sh.alpha_composite(big, (pad, pad))

        def put(k):
            t = 1 - (1 - min(1, (k + 1) / pop)) ** 3; z = 1.16 - .16 * t
            c = sh.resize((round(sh.width * z), round(sh.height * z)), Image.BICUBIC).rotate(ang * (2 - t), Image.BICUBIC, True)
            if t < 1: c.putalpha(c.getchannel('A').point(lambda v: int(v * min(1, .35 + t))))
            out = canvas.copy(); out.paste(c, (round(cx - c.width / 2), round(cy - c.height / 2)), c); return out
        grow = min(round(s.get('open', 0) * FPS), end - f - pop) if i == len(src) - 1 else 0
        for k in range(end - f - grow):
            if k < pop: fr = put(k).tobytes()
            yield fr
        if grow > 0:
            wa, wb, wl, wt = region(*im.size, W / H, x); ox, oy = 0, m + ph / 2 - ch / 2      # window centre in the card
            for k in range(grow):
                t = (k + 1) / grow; t = t * t * (3 - 2 * t); mix = lambda p, q: p + (q - p) * t
                w, h = mix(pw, W), mix(ph, H); e = m * (1 - t) * w / pw; foot = (ch - ph - 2 * m) * (1 - t) * w / pw
                # crop: centre and width move from the card's to the full shot's, height follows the window's shape
                a2 = mix(a, wa); b2 = a2 * h / w; b2 = min(b2, im.height); mx = mix(left + a / 2, wl + wa / 2); my = mix(top + b / 2, wt + wb / 2)
                x0 = min(max(mx - a2 / 2, 0), im.width - a2); y0 = min(max(my - b2 / 2, 0), im.height - b2)
                q = Image.new('RGBA', (round(w + 2 * e), round(h + 2 * e + foot)), (246, 245, 240, 255))
                q.paste(im.resize((round(w), round(h)), Image.BICUBIC, box=(x0, y0, x0 + a2, y0 + b2)), (round(e), round(e)))
                an = ang * (1 - t); q = q.rotate(an, Image.BICUBIC, True) if abs(an) > .01 else q
                r = math.radians(an); px, py = cx + oy * math.sin(r), cy + oy * math.cos(r)   # keep the picture's centre in place
                gx, gy = mix(px, W / 2), mix(py, H / 2); dy = foot / 2
                out = Image.eval(canvas, lambda v: int(v * (1 - .75 * t)))
                out.paste(q, (round(gx + dy * math.sin(r) - q.width / 2), round(gy + dy * math.cos(r) - q.height / 2)), q)
                yield out.tobytes()
            return
        canvas = put(pop); f = end


def stamp(p):
    s = os.stat(p); return [p, s.st_size, int(s.st_mtime)]


def digest(x):
    return hashlib.md5(json.dumps(x, sort_keys=True).encode()).hexdigest()[:16]


def segment(C, s, n, W, H, enc, tmp, name_only=False):
    """Picture of one shot without text, cached by its settings."""
    lay = s.get('layout', 'full'); kind = s.get('in', 'cut'); post = []
    if kind == 'fade': post.append(f'fade=t=in:s=0:n={min(n, 18)}')
    if kind == 'flash': post.append(f'fade=t=in:s=0:n={min(n, 9)}:color=white')
    post.append('format=yuv420p')
    stamps = [stamp(path(C, x['photo'] if 'photo' in x else x['clip'])) for x in s['src']]
    drawn = lay in ('photo', 'pile')
    if drawn:
        job = [DRAW, W, H, n, s['src'], s.get('push', .06), post, enc, stamps]
        if lay == 'pile': job += ['pile', s.get('hold', .1), s.get('size', .5), s.get('seed', 1)] + ([s['open']] if s.get('open') else [])
    else:
        inp, g = graph(C, s, W, H, n)
        job = [inp, f'{g};[v0]{",".join(post)}[v]', n, enc, stamps]
    o = os.path.join(tmp, f'sh_{digest(job)}.mp4'); part = o + '.part.mp4'
    if name_only or os.path.exists(o): return o
    if drawn:
        p = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}',
                              '-r', str(FPS), '-i', '-', '-vf', ','.join([f'scale={MATRIX}'] + post), *enc, part],
                             stdin=subprocess.PIPE, creationflags=LOW)
        for fr in (pile_frames if lay == 'pile' else photo_frames)(C, s, W, H, n): p.stdin.write(fr)
        p.stdin.close()
        if p.wait(): sys.exit('photo shot: ffmpeg failed')
    else:
        run(['ffmpeg', '-v', 'error', '-y', *job[0], '-filter_complex', job[1], '-map', '[v]', '-frames:v', str(n), *enc, part])
    os.replace(part, o)
    return o


def add_text(seg, fa, fb, fade_out, X, C, W, H, enc, tmp):
    """Burn the captions/lyrics that overlap frames fa..fb into a copy of the segment (one overlay per item),
    then fade picture and text out together over the last "fade_out" frames."""
    t0 = fa / FPS; hit = [it for it in X if round(it['start'] * FPS) < fb and round(it['end'] * FPS) > fa]
    if not hit and not fade_out: return seg
    inp, g, last = ['-i', seg], [], '0:v'; desc = []
    for k, it in enumerate(hit, 1):
        o, x, y = wide_text.png(W, H, it, C.get('lyrics'), tmp)
        d = it['end'] - it['start']; off = it['start'] - t0; f = min(it['fade'], d / 2)
        inp += ['-loop', '1', '-framerate', str(FPS), '-t', f'{d:.4f}', '-i', o]
        g.append(f'[{k}:v]format=rgba,fade=t=in:st=0:d={f}:alpha=1,fade=t=out:st={d - f:.4f}:d={f}:alpha=1,'
                 f'setpts=PTS+({off:.4f})/TB[t{k}]')
        g.append(f"[{last}][t{k}]overlay={x}:{y}:eof_action=pass:enable='between(t,{off - .001:.4f},{off + d:.4f})'[o{k}]")
        last = f'o{k}'; desc.append([os.path.basename(o), x, y, round(off, 4), round(d, 4), f])
    m = min(fb - fa, fade_out)
    g.append(f'[{last}]' + (f'fade=t=out:s={fb - fa - m}:n={m}' if m else 'null') + '[v]')
    o = os.path.join(tmp, f'tx_{digest([os.path.basename(seg), desc, m, enc])}.mp4'); part = o + '.part.mp4'
    if os.path.exists(o): return o
    run(['ffmpeg', '-v', 'error', '-y', *inp, '-filter_complex', ';'.join(g), '-map', '[v]',
         '-frames:v', str(fb - fa), *enc, part])
    os.replace(part, o)
    return o


def lyric_look(C, s):
    """The lyrics settings for a shot: "ly" overrides the height."""
    return dict(C['lyrics'], y=s['ly']) if C.get('lyrics') and 'ly' in s else C.get('lyrics')


def stills(C, F, W, H, ids):
    """Start, middle and end of shots through the real crops, all panels, without rendering: <name>_stills_N.jpg."""
    w, h = 960, 540; jobs = []
    for i in ids:
        s = C['shots'][i]; n = F[i][1] - F[i][0]
        for q in (.03, .5, .97):
            k = round(q * (n - 1)); x = dict(s, src=[dict(v, t=v['t'] + k / FPS) if 't' in v else v for v in s['src']])
            if s.get('grow'): g0, g1 = s['grow']; x['grow'] = [g0 + (g1 - g0) * k / max(1, n - 1)] * 2
            jobs.append((i, k / FPS, x))

    def one(j):
        i, t, x = j
        if x['layout'] in ('pile', 'photo'): im = Image.new('RGB', (w, h), (40, 40, 40))
        else:
            inp, g = graph(C, x, w, h, 1)
            r = subprocess.run(['ffmpeg', '-v', 'error', *inp, '-filter_complex', g, '-map', '[v0]', '-frames:v', '1', '-f', 'rawvideo',
                                '-pix_fmt', 'rgb24', '-'], capture_output=True, stdin=subprocess.DEVNULL, creationflags=LOW).stdout
            im = Image.frombytes('RGB', (w, h), r) if len(r) == w * h * 3 else Image.new('RGB', (w, h), (120, 0, 0))   # red = no frame
        im = im.resize((640, 360), Image.LANCZOS); d = ImageDraw.Draw(im); a = F[i][0] / FPS + t
        d.text((6, 4), f'#{i} {int(a // 60)}:{a % 60:04.1f} {x["layout"]}', fill='yellow', stroke_width=2, stroke_fill='black', font_size=20); return im
    with ThreadPoolExecutor(3) as ex: I = list(ex.map(one, jobs))
    for b in range(0, len(I), 24):                                         # 8 shots a page
        P = I[b:b + 24]; page = Image.new('RGB', (1920, 360 * ((len(P) + 2) // 3)))
        for k, im in enumerate(P): page.paste(im, (k % 3 * 640, k // 3 * 360))
        o = os.path.join(C['out'], f"{C['name']}_stills_{b // 24 + 1}.jpg"); page.save(o, quality=85); print(o)


def report(C, F):
    """Seconds per clip, and the same moment of a clip used twice (a lane that simply continues is not a repeat)."""
    use, sec = [], {}
    for i, (s, (a, b)) in enumerate(zip(C['shots'], F)):
        for p, x in enumerate(s['src']):
            if 't' not in x or s.get('layout') == 'pile': continue
            d = (b - a) / FPS; use.append((x['clip'], x['t'], x['t'] + d, i, p)); sec[x['clip']] = sec.get(x['clip'], 0) + d / len(s['src'])
    for k, u in enumerate(use):
        for v in use[k + 1:]:
            if u[0] == v[0] and min(u[2], v[2]) - max(u[1], v[1]) > .1: print(f'REPEAT: shots {u[3]} and {v[3]} show the same moment of {os.path.basename(u[0])}')
            elif u[0] == v[0] and u[3] == v[3]: print(f'same clip in two panels of shot {u[3]}: {os.path.basename(u[0])}')
    print('most seconds:', ', '.join(f'{os.path.basename(c)[:34]} {t:.1f}' for c, t in sorted(sec.items(), key=lambda q: -q[1])[:6]))


def frames(p):
    return int(run(['ffprobe', '-v', 'error', '-count_packets', '-select_streams', 'v:0', '-show_entries',
                    'stream=nb_read_packets', '-of', 'csv=p=0', p], capture_output=True).stdout.split()[0])


def main():
    ap = argparse.ArgumentParser(description='render the horizontal recap')
    ap.add_argument('config'); ap.add_argument('--only', help='shot numbers, e.g. 3,5: segments only, no audio')
    for f in ('--4k', '--preview', '--force', '--dry-run', '--stills'): ap.add_argument(f, action='store_true')
    a = ap.parse_args(); k4 = getattr(a, '4k')
    C = load(a.config); low_priority()
    base = os.path.join(C['out'], C['name'])
    if a.preview:
        src, o = base + '.mp4', base + '_720p.mp4'
        if not os.path.exists(src): sys.exit('render the 1080p file first')
        if os.path.exists(o) and not a.force: sys.exit(f'{o} exists (--force to overwrite)')
        run(['ffmpeg', '-v', 'error', '-y', '-i', src, '-vf', 'scale=1280:720:flags=lanczos', '-c:v', 'libx264',
             '-preset', 'medium', '-crf', '20', *BT709, '-c:a', 'copy', '-movflags', '+faststart', o])
        print('ok', o); return
    W, H = (3840, 2160) if k4 else (1920, 1080); L = C['length']
    out = base + ('_4k.mp4' if k4 else '.mp4')
    T = timeline(C); warn, X = validate(C, T, W, H)
    for w in warn: print('warning:', w)
    F = [(round(s * FPS), round(e * FPS)) for s, e in T]
    if a.dry_run:
        for i, (s, (t0, t1)) in enumerate(zip(C['shots'], T)):
            print(f'{i:3}  {t0:7.2f} - {t1:7.2f}  {t1 - t0:5.2f}s  {s.get("layout", "full")}')
        report(C, F)
        print(f'ok: {len(T)} shots, {F[-1][1]} frames, {L} s, {len(X)} text items'); return
    only = [int(v) for v in a.only.split(',')] if a.only else None
    if not only and not a.stills and os.path.exists(out) and not a.force: sys.exit(f'{out} exists (bump "name" for a new version, or --force)')
    tmp = os.path.join(C['out'], f"_seg{2 if k4 else 1}"); os.makedirs(tmp, exist_ok=True)
    enc = ['-c:v', 'libx264', '-preset', 'faster' if k4 else 'veryfast', '-crf', '17', '-threads', '8', *BT709,
           '-video_track_timescale', '15360', '-an']                      # same for every segment: they are stream-copied
    fade = round(C.get('fade_out', 0) * FPS)
    if a.stills:                                                           # default: only the shots that were never rendered
        ids = only or [i for i, s in enumerate(C['shots']) if s.get('layout') != 'pile' and
                       not os.path.exists(segment(C, s, F[i][1] - F[i][0], W, H, enc, tmp, True))]
        print(len(ids), 'shots'); stills(C, F, W, H, ids); return

    def shot(i):
        (fa, fb), s = F[i], C['shots'][i]
        o = segment(C, s, fb - fa, W, H, enc, tmp)
        o = add_text(o, fa, fb, fade if i == len(F) - 1 else 0, X, dict(C, lyrics=lyric_look(C, s)), W, H, enc, tmp)
        if frames(o) != fb - fa: sys.exit(f'shot {i}: {frames(o)} frames instead of {fb - fa} ({o})')
        print('shot', i, 'done', os.path.basename(o), flush=True); return o

    for s in C['shots']:                                                   # draw text before the threads start
        for it in X: wide_text.png(W, H, it, lyric_look(C, s), tmp)
    workers = 1 if k4 else min(2, C.get('workers', 2))
    with ThreadPoolExecutor(workers) as ex: S = list(ex.map(shot, only if only else range(len(F))))
    if only: print('segments:', *S, sep='\n  '); return
    lst = os.path.join(tmp, C['name'] + '.txt')
    open(lst, 'w').write(''.join(f"file '{os.path.basename(s)}'\n" for s in S))
    d = max(.8, C.get('fade_out', 0))
    run(['ffmpeg', '-v', 'error', '-y', '-f', 'concat', '-safe', '0', '-i', lst, '-ss', str(C['music']['start']),
         '-t', str(L), '-i', path(C, C['music']['file']), '-map', '0:v', '-map', '1:a', '-c:v', 'copy',
         '-af', f'afade=in:d=0.05,afade=out:st={L - d}:d={d},loudnorm=I=-14:TP=-1.5', '-ar', '48000',
         '-c:a', 'aac', '-b:a', '256k', '-movflags', '+faststart', out])
    print('ok', len(S), 'shots ->', out)


if __name__ == '__main__':
    main()
