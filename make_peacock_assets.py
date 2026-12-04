"""Assets for the feather depth page: comparison crops, depth-coloured mosaic, 3D point cloud.

Usage: make_peacock_assets.py OUTDIR
Reads out/pscan (raw stacks), out/pfs (stacked tiles), out/peacock.tif, out/peacock_positions.json,
out/peacock_height.npy.
"""
import json
import os
import struct
import sys

import cv2
import numpy as np
import pyvips

outdir = sys.argv[1]
os.makedirs(outdir, exist_ok=True)
P = json.load(open("out/peacock_positions.json"))
pos = np.array(P["positions"])
W, H = P["tile_size"]
scan = {json.loads(l)["i"]: json.loads(l) for l in open("out/pscan/tiles.jsonl")}
mos = pyvips.Image.new_from_file("out/peacock.tif")
MW, MH = mos.width, mos.height
height = np.load("out/peacock_height.npy")  # 1/4 scale
hDS = 4

# --- single-slice mosaic over the same crop: each tile's slice nearest the global median depth
zmed = float(np.nanmedian(height))
cx, cy, cw, ch = MW // 2 - 1400, MH // 2 - 900, 2800, 1800  # crop in full-res mosaic px
single = np.zeros((ch, cw, 3), np.float32)
wsum = np.zeros((ch, cw), np.float32)
wy = np.minimum(np.arange(H), np.arange(H)[::-1]) + 1.0
wx = np.minimum(np.arange(W), np.arange(W)[::-1]) + 1.0
fe = np.outer(wy, wx) ** 1.5
for k, f in enumerate(P["files"]):
    i = int(f.split("_")[1].split(".")[0])
    x0, y0 = pos[k]
    ox0, oy0 = max(cx, x0), max(cy, y0)
    ox1, oy1 = min(cx + cw, x0 + W), min(cy + ch, y0 + H)
    if ox1 <= ox0 or oy1 <= oy0:
        continue
    zs = np.array(scan[i]["z"])
    kz = int(np.abs(zs - zmed).argmin())
    im = cv2.imread(f"out/pscan/tile_{i:04d}/z{kz:02d}.jpg").astype(np.float32)
    tile = im[oy0 - y0:oy1 - y0, ox0 - x0:ox1 - x0]
    wt = fe[oy0 - y0:oy1 - y0, ox0 - x0:ox1 - x0]
    single[oy0 - cy:oy1 - cy, ox0 - cx:ox1 - cx] += tile * wt[..., None]
    wsum[oy0 - cy:oy1 - cy, ox0 - cx:ox1 - cx] += wt
single = np.clip(single / np.maximum(wsum, 1e-6)[..., None], 0, 255).astype(np.uint8)
# the stitched mosaic is flat-fielded; apply the same normalisation to the raw slice by matching
# each crop's per-channel background (median) so the comparison is about focus, not illumination
comp = np.ndarray(buffer=mos.crop(cx, cy, cw, ch).write_to_memory(), dtype=np.uint8, shape=[ch, cw, 3])
comp = cv2.cvtColor(comp, cv2.COLOR_RGB2BGR)
single = np.clip(single.astype(np.float32) * (np.median(comp.reshape(-1, 3), 0) / np.median(single.reshape(-1, 3), 0)), 0, 255).astype(np.uint8)
S = 0.5
for name, img in (("single", single), ("stacked", comp)):
    cv2.imwrite(os.path.join(outdir, f"cmp_{name}.jpg"), cv2.resize(img, None, fx=S, fy=S, interpolation=cv2.INTER_AREA),
                [cv2.IMWRITE_JPEG_QUALITY, 88])

# --- depth-coloured mosaic (1/4 scale): luminance from the stacked image, hue from depth
bw = mos.resize(1 / hDS, kernel="linear").colourspace("b-w")
lum = np.ndarray(buffer=bw.write_to_memory(), dtype=np.uint8, shape=[bw.height, bw.width, bw.bands])[..., 0]
lum = lum.astype(np.float32) / 255
hh, ww = min(lum.shape[0], height.shape[0]), min(lum.shape[1], height.shape[1])
lum, hgt = lum[:hh, :ww], height[:hh, :ww]
lo, hi = np.nanpercentile(hgt, 2), np.nanpercentile(hgt, 98)
t = np.clip((hgt - lo) / (hi - lo), 0, 1)
# fill small gaps along filaments so colour reads as continuous strands
valid = np.isfinite(t)
tf = np.where(valid, t, 0).astype(np.float32)
wv = cv2.GaussianBlur(valid.astype(np.float32), (0, 0), 3)
tf = cv2.GaussianBlur(tf, (0, 0), 3) / np.maximum(wv, 1e-3)
near = wv > 0.15
cmap = cv2.applyColorMap((tf * 255).astype(np.uint8), cv2.COLORMAP_VIRIDIS).astype(np.float32) / 255
dark = 1 - lum  # filaments are darker than background
alpha = np.clip(near * (0.25 + 2.5 * dark), 0, 1)[..., None]
base = np.dstack([lum] * 3)
dc = base * (1 - alpha) + cmap * alpha * (0.55 + 0.45 * base)
cv2.imwrite(os.path.join(outdir, "depth_colour.jpg"),
            cv2.resize((dc * 255).clip(0, 255).astype(np.uint8), None, fx=0.75, fy=0.75, interpolation=cv2.INTER_AREA),
            [cv2.IMWRITE_JPEG_QUALITY, 88])

# --- 3D point cloud from 1/8 scale heights: x, y in um (nominal), z in steps; uint16 quantised
step = 2  # on top of the 1/4 height grid
hs = hgt[::step, ::step]
ls = lum[::step, ::step]
ys, xs = np.nonzero(np.isfinite(hs))
um_px = 0.0896 * hDS * step
pts_x, pts_y = xs * um_px, ys * um_px
pts_z = hs[ys, xs]
grey = (ls[ys, xs] * 255).astype(np.uint8)
n = len(xs)
xq = np.round(pts_x / pts_x.max() * 65535).astype(np.uint16)
yq = np.round(pts_y / pts_y.max() * 65535).astype(np.uint16)
zq = np.round((np.clip(pts_z, lo, hi) - lo) / (hi - lo) * 65535).astype(np.uint16)
with open(os.path.join(outdir, "points.bin"), "wb") as f:
    f.write(struct.pack("<I", n))
    f.write(np.column_stack([xq, yq, zq]).astype("<u2").tobytes())
    f.write(grey.tobytes())
meta = {"n": int(n), "x_um": float(pts_x.max()), "y_um": float(pts_y.max()), "z_lo": float(lo), "z_hi": float(hi),
        "mosaic_px": [MW, MH], "mosaic_um": [MW * 0.0896, MH * 0.0896], "cmp_crop_um": [cw * 0.0896, ch * 0.0896],
        "tiles": len(P["files"]), "slices": int(sum(len(r["z"]) for r in scan.values()))}
json.dump(meta, open(os.path.join(outdir, "meta.json"), "w"), indent=1)
print(meta)
