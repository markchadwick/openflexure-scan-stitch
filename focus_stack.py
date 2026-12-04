"""Focus-stack each tile of a zstack_scan into an all-in-focus image and a height map.

Usage: focus_stack.py SCANDIR OUTDIR
Writes OUTDIR/tile_XXXX.jpg (all-in-focus), OUTDIR/height_XXXX.npy (z in stage steps, NaN where
there is no texture to judge focus), OUTDIR/conf_XXXX.npy, and OUTDIR/tiles.jsonl in the format
stitch.py reads.
"""
import json
import os
import shutil
import sys

import cv2
import numpy as np

scandir, outdir = sys.argv[1], sys.argv[2]
os.makedirs(outdir, exist_ok=True)
recs = [json.loads(l) for l in open(os.path.join(scandir, "tiles.jsonl"))]
if os.path.exists(os.path.join(scandir, "calibration.json")):
    shutil.copy(os.path.join(scandir, "calibration.json"), outdir)
SIGMA_FOCUS = 6.0  # px: neighbourhood over which focus is judged


def highpass(g):
    return cv2.GaussianBlur(g, (0, 0), 1.0) - cv2.GaussianBlur(g, (0, 0), 6.0)


def align(slices):
    """Translate every slice onto the middle one (z moves shift the image slightly).
    Shifts are chained between neighbouring slices, which look alike, then accumulated."""
    n = len(slices)
    ds = 4
    hp = [highpass(cv2.resize(cv2.cvtColor(s, cv2.COLOR_BGR2GRAY).astype(np.float32), None, fx=1 / ds, fy=1 / ds,
                               interpolation=cv2.INTER_AREA)) for s in slices]
    step = [np.zeros(2)]
    for k in range(1, n):
        (dx, dy), _ = cv2.phaseCorrelate(hp[k - 1], hp[k], cv2.createHanningWindow(hp[k].shape[::-1], cv2.CV_32F))
        step.append(np.array([dx, dy]) * ds)
    cum = np.cumsum(step, axis=0)
    cum -= cum[n // 2]
    out = []
    for s, (dx, dy) in zip(slices, cum):
        M = np.float32([[1, 0, -dx], [0, 1, -dy]])
        out.append(cv2.warpAffine(s, M, (s.shape[1], s.shape[0]), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT))
    return out, cum


summary = []
for r in recs:
    i = r["i"]
    tdir = os.path.join(scandir, f"tile_{i:04d}")
    slices = [cv2.imread(os.path.join(tdir, f"z{k:02d}.jpg")) for k in range(len(r["z"]))]
    if len(slices) == 1:  # blank tile: nothing to stack
        cv2.imwrite(os.path.join(outdir, f"tile_{i:04d}.jpg"), slices[0], [cv2.IMWRITE_JPEG_QUALITY, 95])
        np.save(os.path.join(outdir, f"height_{i:04d}.npy"), np.full(slices[0].shape[:2], np.nan, np.float32))
        np.save(os.path.join(outdir, f"conf_{i:04d}.npy"), np.ones(slices[0].shape[:2], np.float32))
        summary.append({"i": i, "file": f"tile_{i:04d}.jpg", "pos": [r["pos"][0], r["pos"][1], int(r["z"][0])],
                        "content": False, "focused": False, "z_min": None, "z_max": None, "textured_frac": 0.0})
        print(f"tile {i}: blank", flush=True)
        continue
    slices, shifts = align(slices)
    zs = np.array(r["z"], float)
    # focus measure: smoothed squared Laplacian of the grey image
    F = []
    for s in slices:
        g = cv2.GaussianBlur(cv2.cvtColor(s, cv2.COLOR_BGR2GRAY).astype(np.float32), (0, 0), 1.0)
        F.append(cv2.GaussianBlur(cv2.Laplacian(g, cv2.CV_32F) ** 2, (0, 0), SIGMA_FOCUS))
    F = np.stack(F)  # (n, H, W)
    n = len(F)
    k = F.argmax(0)
    fmax = np.take_along_axis(F, k[None], 0)[0]
    fmed = np.median(F, 0)
    conf = fmax / (fmed + 1e-6)
    # sub-slice depth: parabola through the peak and its neighbours
    kc = np.clip(k, 1, n - 2)
    a = np.take_along_axis(F, (kc - 1)[None], 0)[0]
    b = np.take_along_axis(F, kc[None], 0)[0]
    c = np.take_along_axis(F, (kc + 1)[None], 0)[0]
    den = a - 2 * b + c
    off = np.where(den < 0, 0.5 * (a - c) / np.where(den == 0, -1, den), 0)
    kf = np.clip(kc + np.clip(off, -1, 1), 0, n - 1)
    kf = np.where((k == 0) | (k == n - 1), k, kf)
    height = np.interp(kf, np.arange(n), zs).astype(np.float32)
    textured = (conf > 1.6) & (fmax > np.percentile(fmax, 20) * 2)
    height[~textured] = np.nan
    # all-in-focus composite: per-pixel weights peaked on the sharpest slices
    Wt = (F / (fmax[None] + 1e-9)) ** 8 + 1e-6  # floor: flat pixels average all slices
    Wt /= Wt.sum(0, keepdims=True)
    comp = np.zeros(slices[0].shape, np.float32)
    for s, w in zip(slices, Wt):
        comp += s.astype(np.float32) * w[..., None]
    comp = np.clip(comp, 0, 255).astype(np.uint8)
    cv2.imwrite(os.path.join(outdir, f"tile_{i:04d}.jpg"), comp, [cv2.IMWRITE_JPEG_QUALITY, 95])
    np.save(os.path.join(outdir, f"height_{i:04d}.npy"), height)
    np.save(os.path.join(outdir, f"conf_{i:04d}.npy"), conf.astype(np.float32))
    summary.append({"i": i, "file": f"tile_{i:04d}.jpg", "pos": [r["pos"][0], r["pos"][1], int(zs.mean())],
                    "content": True, "focused": True, "slice_shift_px": np.abs(shifts).max().round(1).tolist(),
                    "z_min": float(np.nanmin(height)) if textured.any() else None,
                    "z_max": float(np.nanmax(height)) if textured.any() else None,
                    "textured_frac": float(textured.mean())})
    print(f"tile {i}: {n} slices, max slice shift {np.abs(shifts).max():.1f}px, "
          f"textured {100 * textured.mean():.0f}%, depth {summary[-1]['z_min']}..{summary[-1]['z_max']}", flush=True)

with open(os.path.join(outdir, "tiles.jsonl"), "w") as f:
    for s in summary:
        f.write(json.dumps(s) + "\n")
