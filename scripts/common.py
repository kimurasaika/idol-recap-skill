# Shared helpers. Config paths are relative to the project root (or absolute).
# Project root: "project_root" in the config, else the folder that holds .claude/, else the current folder.
import os, sys, json, argparse

HERE = os.path.abspath(__file__).replace('\\', '/')
ROOT = HERE.split('/.claude/')[0] if '/.claude/' in HERE else os.getcwd()
FPS = 60
BT709 = ['-pix_fmt', 'yuv420p', '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-color_range', 'tv']


def path(C, p):
    return os.path.normpath(p if os.path.isabs(p) else os.path.join(C['root'], p))


def cli(doc, *extra):
    ap = argparse.ArgumentParser(description=doc)
    ap.add_argument('config')
    for a, kw in extra: ap.add_argument(a, **kw)
    ns = ap.parse_args()
    C = json.load(open(ns.config, encoding='utf-8'))
    C['root'] = os.path.abspath(C.get('project_root') or ROOT)
    C['out'] = path(C, C['out_dir']); os.makedirs(C['out'], exist_ok=True)
    C['music'].setdefault('start', 0)
    return C, ns


def beat_list(C):
    """Beat times from 0 to length (both included)."""
    L = C['length']
    b = C.get('beats') or json.load(open(os.path.join(C['out'], 'beats.json')))['beats']
    b = [float(x) for x in b if 0 <= x < L - 0.25]
    if b and b[0] < 0.25: b[0] = 0.0
    else: b = [0.0] + b
    return b + [L]
