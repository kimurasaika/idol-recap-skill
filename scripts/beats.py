# Beat times of the music window (start .. start+length) -> <out>/beats.json
import os, json, subprocess
import numpy as np
from common import cli, path

SR, HOP = 22050, 512


def onset_beats(y):
    """numpy fallback: spectral-flux onsets, autocorrelation tempo, then best phase with local snapping."""
    n = 2048
    S = np.array([np.abs(np.fft.rfft(y[i:i + n] * np.hanning(n))) for i in range(0, len(y) - n, HOP)])
    f = np.maximum(np.diff(np.log1p(S), axis=0), 0).sum(1)
    f = np.maximum(f - np.convolve(f, np.ones(16) / 16, 'same'), 0)
    fr = SR / HOP
    ac = np.correlate(f, f, 'full')[len(f) - 1:]
    lo, hi = int(fr * 60 / 190), int(fr * 60 / 80)
    k = lo + int(np.argmax(ac[lo:hi]))
    a, b, c = ac[k - 1:k + 2]
    per = k + 0.5 * (a - c) / (a - 2 * b + c)
    ph = max(np.arange(0, per), key=lambda p: f[np.arange(p, len(f) - 1, per).astype(int)].sum())
    out = []; t = ph
    while t < len(f):
        i = int(round(t)); s = max(0, i - 3); w = f[s:i + 4]
        if len(w) and w.max() > 0: t += 0.5 * (s + int(w.argmax()) - t)
        out.append((t + 1) / fr + n / 2 / SR); t += per
    return out


C, a = cli('beat times of the music window', ('--method', dict(choices=['auto', 'librosa', 'numpy'], default='auto')))
m = C['music']; L = C['length']
raw = subprocess.run(['ffmpeg', '-v', 'error', '-ss', str(m['start']), '-t', str(L + 2), '-i', path(C, m['file']),
                      '-ac', '1', '-ar', str(SR), '-f', 'f32le', '-'], capture_output=True, check=True,
                     stdin=subprocess.DEVNULL).stdout
y = np.frombuffer(raw, np.float32)
if len(y) < SR * L: raise SystemExit('music is shorter than start + length')
method = a.method
if method == 'auto':
    try: import librosa; method = 'librosa'
    except ImportError: method = 'numpy'
if method == 'librosa':
    import librosa
    _, bt = librosa.beat.beat_track(y=y.copy(), sr=SR, hop_length=HOP, units='time', tightness=400)
    bt = list(bt)
    per = float(np.median(np.diff(bt)))
    while bt[0] - per > 0: bt.insert(0, bt[0] - per)     # the tracker trims weak leading/trailing beats
    while bt[-1] + per < L: bt.append(bt[-1] + per)
else:
    bt = onset_beats(y)
    per = float(np.median(np.diff(bt)))
    while bt[0] - per > 0: bt.insert(0, bt[0] - per)
bt = [round(float(t), 2) for t in bt if t < L]
o = os.path.join(C['out'], 'beats.json')
json.dump(dict(key=[m['file'], m['start'], L], method=method, beats=bt), open(o, 'w'))
print(method, len(bt), 'beats, %.1f BPM ->' % (60 / per), o)
