# Contact sheet of a rendered wide recap: a frame every --every seconds, labelled with time, shot number and layout,
# and a sharpness number per shot (Laplacian variance of its middle frame; red < 60 = look at it).
import os, sys, argparse, subprocess
import wide
import numpy as np, cv2

ap = argparse.ArgumentParser(description='contact sheet of the wide recap')
ap.add_argument('config'); ap.add_argument('--4k', action='store_true'); ap.add_argument('--every', type=float, default=1.0)
a = ap.parse_args()
C = wide.load(a.config); wide.low_priority()
base = os.path.join(C['out'], C['name']) + ('_4k' if getattr(a, '4k') else '')
if not os.path.exists(base + '.mp4'): sys.exit(f'{base}.mp4 not rendered yet')
T = wide.timeline(C)
F = [(round(s * wide.FPS), round(e * wide.FPS)) for s, e in T]
mid = {(fa + fb) // 2: i for i, (fa, fb) in enumerate(F)}
step = max(1, round(a.every * wide.FPS))
p = subprocess.Popen(['ffmpeg', '-v', 'error', '-threads', '4', '-i', base + '.mp4', '-vf', 'scale=960:540:flags=area',
                      '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-'], stdout=subprocess.PIPE, stdin=subprocess.DEVNULL,
                     creationflags=wide.LOW)
tiles, sharp, n = [], {}, 0
while True:
    raw = p.stdout.read(960 * 540 * 3)
    if len(raw) < 960 * 540 * 3: break
    if n in mid or n % step == 0:
        im = np.frombuffer(raw, np.uint8).reshape(540, 960, 3)
        if n in mid: sharp[mid[n]] = cv2.Laplacian(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var()
        if n % step == 0:
            i = next((i for i, (fa, fb) in enumerate(F) if fa <= n < fb), len(F) - 1)
            tiles.append((i, n / wide.FPS, cv2.resize(im, (384, 216), interpolation=cv2.INTER_AREA)))
    n += 1
if p.wait(): sys.exit('ffmpeg failed')
out = []
for i, t, im in tiles:
    for y, s, col in ((16, f'{t:.1f}s #{i} {C["shots"][i].get("layout", "full")}', (0, 255, 255)),
                      (36, f'sharp {sharp.get(i, 0):.0f}', (0, 255, 0) if sharp.get(i, 0) >= 60 else (0, 0, 255))):
        cv2.putText(im, s, (4, y), 0, .5, (0, 0, 0), 3); cv2.putText(im, s, (4, y), 0, .5, col, 1)
    out.append(cv2.copyMakeBorder(im, 0, 3, 0, 3, cv2.BORDER_CONSTANT, value=(40, 40, 40)))
while len(out) % 5: out.append(np.zeros_like(out[0]))
o = base + '_contact.jpg'
cv2.imwrite(o, np.vstack([np.hstack(out[i:i + 5]) for i in range(0, len(out), 5)]), [1, 88])
print(o)
print('frames', n, '| sharpness per shot:', ' '.join(f'#{i}:{v:.0f}' for i, v in sorted(sharp.items())))
