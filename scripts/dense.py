# Look closely at parts of clips, to choose start times: python dense.py out.jpg clip.mp4:from:to:step ...
import os, sys, subprocess
from concurrent.futures import ThreadPoolExecutor
from PIL import Image, ImageDraw

W, H, N = 150, 267, 12
jobs = []
for a in sys.argv[2:]:
    clip, x, y, step = a.rsplit(':', 3); t = float(x)
    if not os.path.exists(clip): sys.exit(f'no such clip: {clip}')
    while t < float(y): jobs.append((clip, round(t, 2))); t += float(step)
if not jobs: sys.exit(__doc__ or 'usage: dense.py out.jpg clip.mp4:from:to:step ...')


def grab(j):
    r = subprocess.run(['ffmpeg', '-v', 'error', '-threads', '2', '-ss', str(j[1]), '-i', j[0], '-frames:v', '1', '-vf', f'scale={W}:{H}',
                        '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], capture_output=True, stdin=subprocess.DEVNULL).stdout
    return Image.frombytes('RGB', (W, H), r) if len(r) == W * H * 3 else Image.new('RGB', (W, H))


with ThreadPoolExecutor(3) as ex: tiles = list(ex.map(grab, jobs))
page = Image.new('RGB', (W * N, H * ((len(jobs) + N - 1) // N))); d = ImageDraw.Draw(page)
for n, (im, (clip, t)) in enumerate(zip(tiles, jobs)):
    x, y = n % N * W, n // N * H; page.paste(im, (x, y))
    d.text((x + 3, y + 2), f'{os.path.splitext(os.path.basename(clip))[0][-10:]} {t}', fill='yellow', stroke_width=2, stroke_fill='black', font_size=14)
page.save(sys.argv[1], quality=85); print(sys.argv[1])
