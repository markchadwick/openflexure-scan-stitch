"""Blend per-tile height maps into one mosaic height map using the stitched tile positions.

Usage: blend_height.py FSDIR POSITIONS.json OUTPREFIX [DS]
Heights are absolute stage z, so tiles agree where they overlap; the spread between tiles in the
overlaps is reported as a consistency check.
"""
import json
import sys

import cv2
import numpy as np

fsdir, pos_json, outprefix = sys.argv[1:4]
DS = int(sys.argv[4]) if len(sys.argv) > 4 else 4
P = json.load(open(pos_json))
pos = np.array(P["positions"], float) / DS
W, H = P["tile_size"]
w, h = W // DS, H // DS
MW, MH = int(pos[:, 0].max()) + w + 1, int(pos[:, 1].max()) + h + 1
acc = np.zeros((MH, MW), np.float64)
wsum = np.zeros((MH, MW), np.float64)
acc2 = np.zeros((MH, MW), np.float64)
cnt = np.zeros((MH, MW), np.int16)
wy = np.minimum(np.arange(h), np.arange(h)[::-1]) + 1.0
wx = np.minimum(np.arange(w), np.arange(w)[::-1]) + 1.0
feather = np.outer(wy, wx)
for k, f in enumerate(P["files"]):
    i = int(f.split("_")[1].split(".")[0])
    hz = np.load(f"{fsdir}/height_{i:04d}.npy")
    cf = np.load(f"{fsdir}/conf_{i:04d}.npy")
    # downsample: median of valid heights in each DSxDS block, confidence as the block mean
    hb = hz[: h * DS, : w * DS].reshape(h, DS, w, DS).transpose(0, 2, 1, 3).reshape(h, w, DS * DS)
    with np.errstate(all="ignore"):
        hm = np.nanmedian(hb, axis=2)
    cb = cf[: h * DS, : w * DS].reshape(h, DS, w, DS).mean((1, 3))
    valid = np.isfinite(hm)
    wt = np.where(valid, feather * np.clip(cb - 1, 0, None), 0)
    x0, y0 = int(round(pos[k, 0])), int(round(pos[k, 1]))
    sl = (slice(y0, y0 + h), slice(x0, x0 + w))
    acc[sl] += np.where(valid, hm, 0) * wt
    wsum[sl] += wt
    acc2[sl] += np.where(valid, hm, 0) ** 2 * wt
    cnt[sl] += valid.astype(np.int16)
with np.errstate(all="ignore"):
    height = np.where(wsum > 0, acc / wsum, np.nan).astype(np.float32)
    spread = np.sqrt(np.clip(acc2 / wsum - (acc / wsum) ** 2, 0, None))
ov = (cnt >= 2) & (wsum > 0)
print(f"height mosaic {MW}x{MH} (1/{DS} scale), {100 * np.isfinite(height).mean():.0f}% with a height; "
      f"in tile overlaps the tiles agree to median {np.nanmedian(spread[ov]):.0f} z-steps "
      f"(90th pct {np.nanpercentile(spread[ov], 90):.0f})")
np.save(outprefix + "_height.npy", height)
lo, hi = np.nanpercentile(height, 2), np.nanpercentile(height, 98)
print(f"depth range (2-98 pct): {lo:.0f} .. {hi:.0f} = {hi - lo:.0f} z-steps")
json.dump({"ds": DS, "z_lo": float(lo), "z_hi": float(hi)}, open(outprefix + "_height.json", "w"))
