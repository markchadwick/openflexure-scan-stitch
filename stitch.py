"""Stitch a scan.py (or focus_stack.py) tile set into one full-resolution mosaic.

Usage: stitch.py SCANDIR OUTPREFIX     (STITCH_TEXTURE=1 for unstained specimens)

1. flat-field: divide by the median of blank (no-content) tiles -> removes the fixed
   illumination pattern, which would otherwise dominate registration and show as stripes
2. nominal tile positions from stage coords via the camera-stage calibration
   (SCANDIR/calibration.json, else read from the microscope)
3. two-pass NCC of high-pass texture in neighbour overlaps: pass 1 refits the stage->pixel map,
   pass 2 refines; each match weighted by its peak-shape covariance, outliers dropped
   (Mahalanobis), then least-squares positions
4. feather blend at full resolution -> OUTPREFIX.tif (pyramidal BigTIFF) + preview JPEG
"""
import json
import os
import sys

import cv2
import numpy as np

scandir, outprefix = sys.argv[1], sys.argv[2]
recs = [json.loads(l) for l in open(os.path.join(scandir, "tiles.jsonl"))]
recs.sort(key=lambda r: r["i"])
cal_path = os.path.join(scandir, "calibration.json")
if os.path.exists(cal_path):  # written by scan.py / zstack_scan.py
    A = np.array(json.load(open(cal_path))["image_to_stage_displacement"])
else:  # older scan: ask the microscope
    from ofm import Microscope
    A = np.array(Microscope().stage_matrix())
# stage_xy = A @ (row, col) in preview-stream px
Ainv = np.linalg.inv(A)


def load(r):
    return cv2.imread(os.path.join(scandir, r["file"]), cv2.IMREAD_COLOR)


first = load(recs[0])
H, W = first.shape[:2]
f = W / 832.0  # full-res px per stream px

# --- 1. flat field -------------------------------------------------------------------
blank = [r for r in recs if not r["content"]]
print(f"{len(recs)} tiles, {len(blank)} blank")
# no blank tiles (specimen everywhere): the median over all tiles still recovers the lamp pattern,
# because the specimen sits in a different place in each tile
pool = blank if len(blank) >= 5 else recs
sub = pool[:: max(1, len(pool) // 25)][:25]
flat = np.median(np.stack([cv2.resize(load(r), (W // 4, H // 4)).astype(np.float32) for r in sub]), 0)
flat = cv2.GaussianBlur(flat, (0, 0), 3)
flat = cv2.resize(flat, (W, H), interpolation=cv2.INTER_LINEAR)
flat /= flat.reshape(-1, 3).mean(0)  # keep the overall colour balance of the background
target = np.median(flat.reshape(-1, 3), 0)  # ~1


def corrected(r):
    img = load(r).astype(np.float32) / flat
    return np.clip(img, 0, 255).astype(np.uint8)


# --- 2. nominal positions (top-left corner, full-res px) -------------------------------
stage = np.array([r["pos"][:2] for r in recs], float)
# calibration is in numpy (row, col) order; the view moves by +(row, col) = Ainv @ stage_d
centre = (Ainv @ (stage - stage.mean(0)).T).T[:, ::-1] * f
nominal = centre - [W / 2, H / 2]

# --- 3. pairwise registration ----------------------------------------------------------
# NCC template matching on high-pass texture (cuticle scales, edges) pins down offsets that a
# smooth signal leaves ambiguous along a fibre. A stain signal log(R/G) decides whether an
# overlap contains specimen at all (background and coverslip dust are grey). Each match's
# peak shape gives a 2x2 information matrix, so a pair that only constrains one direction
# (fibres all running one way) only constrains that direction in the global solve.
DS = 2
_hp, _st = {}, {}
TEXTURE_CONTENT = os.environ.get("STITCH_TEXTURE") == "1"


def signals(k):
    if k not in _hp:
        im = cv2.resize(corrected(recs[k]), (W // DS, H // DS), interpolation=cv2.INTER_AREA).astype(np.float32)
        g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
        _hp[k] = cv2.GaussianBlur(g, (0, 0), 1.0) - cv2.GaussianBlur(g, (0, 0), 6.0)
        _st[k] = np.clip(np.log((im[..., 2] + 1) / (im[..., 1] + 1)), 0, None)
    return _hp[k], _st[k]


def ncc_shift(i, j, d, margin):
    """Offset pos_j - pos_i (px at this scale) near d; returns (offset, peak, covariance)."""
    a, _ = signals(i)
    b, bst = signals(j)
    h, w = a.shape
    dx, dy = int(round(d[0])), int(round(d[1]))
    bx0, bx1 = max(0, -dx), min(w, w - dx)
    by0, by1 = max(0, -dy), min(h, h - dy)
    if bx1 - bx0 < 40 or by1 - by0 < 40:
        return None
    sx = int(min(margin, 0.25 * (bx1 - bx0)))
    sy = int(min(margin, 0.25 * (by1 - by0)))
    ty0, ty1, tx0, tx1 = by0 + sy, by1 - sy, bx0 + sx, bx1 - sx
    if TEXTURE_CONTENT:  # unstained specimen: judge content by fine texture instead of colour
        if b[ty0:ty1, tx0:tx1].std() < 1.5:
            return None
    elif bst[ty0:ty1, tx0:tx1].std() < 0.02:  # no specimen in the overlap
        return None
    T = b[ty0:ty1, tx0:tx1]
    cx0, cy0 = max(0, tx0 + dx - margin), max(0, ty0 + dy - margin)
    S = a[cy0:min(h, ty1 + dy + margin), cx0:min(w, tx1 + dx + margin)]
    if S.shape[0] < T.shape[0] or S.shape[1] < T.shape[1]:
        return None
    res = cv2.matchTemplate(S, T, cv2.TM_CCOEFF_NORMED)
    _, peak, _, loc = cv2.minMaxLoc(res)
    near = res > peak - 0.02
    ys, xs = np.nonzero(near)
    wts = res[ys, xs] - (peak - 0.02)
    cov = np.cov(np.vstack([xs, ys]), aweights=wts + 1e-6) if len(xs) > 2 else np.zeros((2, 2))
    off = np.array([cx0 + loc[0] - tx0, cy0 + loc[1] - ty0], float)
    return off, float(peak), cov + np.eye(2) * 0.25


pairs = []
n = len(recs)
for i in range(n):
    for j in range(i + 1, n):
        d = nominal[j] - nominal[i]
        if abs(d[0]) < 0.9 * W and abs(d[1]) < 0.9 * H:
            pairs.append((i, j))
print(len(pairs), "neighbour pairs")
content_pairs = [(i, j) for i, j in pairs if recs[i]["content"] or recs[j]["content"]]

# pass 1: wide search -> refit the stage->pixel map (the stored calibration can be off ~10%)
fit_rows, fit_rhs = [], []
for i, j in content_pairs:
    out = ncc_shift(i, j, (nominal[j] - nominal[i]) / DS, 300 // DS)
    if out and out[1] > 0.2 and np.linalg.eigvalsh(out[2]).max() < (15 / DS) ** 2:
        fit_rows.append(stage[j] - stage[i])
        fit_rhs.append(out[0] * DS)
if len(fit_rows) >= 6:
    X, Y = np.array(fit_rows), np.array(fit_rhs)
    keep = np.ones(len(X), bool)
    for _ in range(3):
        M, *_ = np.linalg.lstsq(X[keep], Y[keep], rcond=None)  # px = dstage @ M
        resid = np.linalg.norm(X @ M - Y, axis=1)
        keep = resid < max(20, 3 * np.median(resid[keep]))
    new_centre = (stage - stage.mean(0)) @ M
    print(f"refit stage->px map from {keep.sum()}/{len(X)} pairs (median resid {np.median(resid[keep]):.1f}px); "
          f"nominal moved by up to {np.abs(new_centre - centre).max():.0f}px")
    nominal = new_centre - [W / 2, H / 2]

# pass 2: narrow search around the refitted prediction
meas = []
for i, j in content_pairs:
    d = nominal[j] - nominal[i]
    out = ncc_shift(i, j, d / DS, 120 // DS)
    if out is None:
        continue
    dd, peak, cov = out
    if peak > 0.15:
        meas.append((i, j, dd * DS, cov * DS * DS))
print(len(meas), "accepted pairwise measurements")


def solve(meas):
    rows, rhs = [], []
    for i, j, dd, cov in meas:
        Lw = np.linalg.cholesky(np.linalg.inv(cov)).T  # whitening: Lw @ residual ~ N(0, I)
        r = np.zeros((2, 2 * n))
        r[:, 2 * j:2 * j + 2] = np.eye(2)
        r[:, 2 * i:2 * i + 2] = -np.eye(2)
        rows.append(Lw @ r)
        rhs.append(Lw @ dd)
    prior = 1 / 60.0  # nominal positions good to ~60 px after the refit
    for k in range(n):
        r = np.zeros((2, 2 * n))
        r[:, 2 * k:2 * k + 2] = np.eye(2) * prior
        rows.append(r)
        rhs.append(nominal[k] * prior)
    sol, *_ = np.linalg.lstsq(np.vstack(rows), np.concatenate(rhs), rcond=None)
    return sol.reshape(n, 2)


def mahal(pos, m):
    i, j, dd, cov = m
    e = (pos[j] - pos[i]) - dd
    return float(np.sqrt(e @ np.linalg.inv(cov) @ e)), float(np.linalg.norm(e))


for it in range(200):
    pos = solve(meas)
    md = np.array([mahal(pos, m) for m in meas])
    print(f"solve {it}: {len(meas)} pairs, residual median {np.median(md[:, 1]):.1f}px, max {md[:, 1].max():.1f}px")
    worst = int(md[:, 0].argmax())
    if md[worst, 0] < 4.0 and md[worst, 1] < 8:
        break
    meas = [m for k, m in enumerate(meas) if k != worst]
pos -= pos.min(0)
linked = {k for i, j, _, _ in meas for k in (i, j)}
unlinked = [r["i"] for r in recs if r["content"] and r["i"] not in linked]
print("content tiles with no kept measurement (placed by stage coords only):", unlinked)

# --- 4. blend ---------------------------------------------------------------------------
pos = np.round(pos).astype(int)
MW, MH = pos[:, 0].max() + W, pos[:, 1].max() + H
print(f"mosaic {MW} x {MH} px")
acc = np.zeros((MH, MW, 3), np.float32)
wsum = np.zeros((MH, MW), np.float32)
wy = np.minimum(np.arange(H), np.arange(H)[::-1]).astype(np.float32) + 1
wx = np.minimum(np.arange(W), np.arange(W)[::-1]).astype(np.float32) + 1
feather = np.outer(wy, wx) ** 1.5  # favour tile centres (sharper, better illuminated)
for k, r in enumerate(recs):
    x0, y0 = pos[k]
    acc[y0:y0 + H, x0:x0 + W] += corrected(r).astype(np.float32) * feather[..., None]
    wsum[y0:y0 + H, x0:x0 + W] += feather
wsum[wsum == 0] = 1
np.divide(acc, wsum[..., None], out=acc)
del wsum
mosaic = np.clip(acc, 0, 255).astype(np.uint8)
del acc

json.dump({"positions": pos.tolist(), "files": [r["file"] for r in recs], "tile_size": [W, H]},
          open(outprefix + "_positions.json", "w"))
cv2.imwrite(outprefix + "_preview.jpg", cv2.resize(mosaic, (MW // 8, MH // 8), interpolation=cv2.INTER_AREA),
            [cv2.IMWRITE_JPEG_QUALITY, 92])
cv2.imwrite(outprefix + "_quarter.jpg", cv2.resize(mosaic, (MW // 4, MH // 4), interpolation=cv2.INTER_AREA),
            [cv2.IMWRITE_JPEG_QUALITY, 92])
import pyvips  # noqa: E402  (only needed for the big write)
img = pyvips.Image.new_from_memory(cv2.cvtColor(mosaic, cv2.COLOR_BGR2RGB).tobytes(), MW, MH, 3, "uchar")
img.tiffsave(outprefix + ".tif", tile=True, pyramid=True, compression="jpeg", Q=95, bigtiff=True)
print("wrote", outprefix + ".tif")
