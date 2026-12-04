"""Tiled z-stack scan: per tile, find the depth range with in-focus content, then capture a
full-resolution stack across it.

Usage: zstack_scan.py OUTDIR PLAN.json
PLAN.json: {"z0": int, "tiles": [[x, y], ...], "step": 250, "margin": 300}
Writes OUTDIR/tile_XXXX/zYY.jpg and OUTDIR/tiles.jsonl (one line per tile with its z list).
Resumable.
"""
import json
import os
import sys
import time

import cv2
import numpy as np

from ofm import Microscope

outdir, plan_path = sys.argv[1], sys.argv[2]
plan = json.load(open(plan_path))
STEP = plan.get("step", 250)
MARGIN = plan.get("margin", 300)
SWEEP_HALF, SWEEP_STEP, BACKLASH = 4000, 300, 1000
BLANK_SHARPNESS = plan.get("blank_sharpness", 0.4)  # preview-stream Laplacian energy; empty slide ~0.1
os.makedirs(outdir, exist_ok=True)
log = os.path.join(outdir, "tiles.jsonl")
done = {json.loads(l)["i"]: json.loads(l) for l in open(log)} if os.path.exists(log) else {}
m = Microscope()
m.save_calibration(outdir)


def sharpness(img):
    g = cv2.GaussianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32), (0, 0), 1)
    return float((cv2.Laplacian(g, cv2.CV_32F) ** 2).mean())


def content_range(zc):
    """Sweep z (preview stream) and return the contiguous in-focus band around the sharpest depth."""
    zs = np.arange(zc - SWEEP_HALF, zc + SWEEP_HALF + 1, SWEEP_STEP)
    m.move(z=int(zs[0]) - BACKLASH)
    s = []
    for z in zs:
        m.move(z=int(z))
        m.snapshot()
        s.append(sharpness(m.snapshot()))
    s = np.array(s)
    floor = np.median(np.sort(s)[: len(s) // 3])
    thr = floor + 0.12 * (s.max() - floor)
    k = int(s.argmax())
    lo = k
    while lo > 0 and s[lo - 1] > thr:
        lo -= 1
    hi = k
    while hi < len(s) - 1 and s[hi + 1] > thr:
        hi += 1
    return int(zs[lo]), int(zs[hi]), zs.tolist(), s.round(3).tolist()


t0 = time.time()
zc = plan["z0"]
for i, (x, y) in enumerate(plan["tiles"]):
    if i in done:
        zc = int(np.mean(done[i]["z_range"]))
        continue
    m.move(x=x, y=y)
    zlo, zhi, sweep_z, sweep_s = content_range(zc)
    blank = max(sweep_s) < BLANK_SHARPNESS  # nothing comes into focus anywhere: one slice is enough
    zs = [zc] if blank else list(range(zlo - MARGIN, zhi + MARGIN + 1, STEP))
    tdir = os.path.join(outdir, f"tile_{i:04d}")
    os.makedirs(tdir, exist_ok=True)
    m.move(z=zs[0] - BACKLASH)
    actual = []
    for k, z in enumerate(zs):
        m.move(z=z)
        time.sleep(0.2)
        jpeg, _ = m.capture_jpeg()
        open(os.path.join(tdir, f"z{k:02d}.jpg"), "wb").write(jpeg)
        actual.append(int(m.position[2]))
    rec = {"i": i, "pos": [int(x), int(y)], "z": actual, "z_range": [zlo, zhi], "content": not blank,
           "sweep_z": sweep_z, "sweep_s": sweep_s}
    with open(log, "a") as f:
        f.write(json.dumps(rec) + "\n")
    done[i] = rec
    if not blank:
        zc = (zlo + zhi) // 2  # neighbours are at similar depth
    print(f"tile {i}: {len(zs)} slices z {zs[0]}..{zs[-1]} elapsed {time.time() - t0:.0f}s", flush=True)
print("done")
