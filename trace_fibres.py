"""Trace and measure individual fibres in a stitched mosaic using multi-scale ridges.

Usage: trace_fibres.py MOSAIC.tif OUTPREFIX [UM_PER_PX_FULLRES]

Fibres are translucent, so where they overlap their stain absorbance adds and each keeps its
own centre ridge. Thresholding + skeletonising merges a tangle into one blob; ridges do not.

  1. absorbance A = -log(G / G_background) at 1/DS scale (pink stain absorbs green)
  2. multi-scale Hessian ridge strength (scale-normalised), keep best scale per pixel
  3. centrelines: non-max suppression across the ridge + hysteresis; drop ridges lying on a
     fibre's edge (refraction lines) rather than its core
  4. break centrelines into simple segments (skan), drop short debris
  5. link segment ends across crossings / focus gaps when collinear and of similar width
  6. per fibre: length along the smoothed centreline (+ tip correction at free ends);
     width from full-res perpendicular absorbance profiles with clear background both sides
"""
import csv
import json
import sys
from collections import defaultdict

import cv2
import numpy as np
import pyvips
from scipy import ndimage as ndi
from skan import Skeleton
from skimage.filters import apply_hysteresis_threshold
from skimage.morphology import remove_small_objects, skeletonize

src, outprefix = sys.argv[1], sys.argv[2]
UM_FULL = float(sys.argv[3]) if len(sys.argv) > 3 else 0.0896
DS = 8
UM = UM_FULL * DS
RADII_UM = [3, 4.5, 6.5, 9, 12.5, 17, 23, 31]  # fibre radii probed (widths ~6-62 um)
SAMPLE_UM = 20.0
RIDGE_PCT = (15, 40)  # hysteresis on ridge strength, percentiles within the fibre mask
TIP_R = 2.0  # centreline shortfall at a free tip, in radii (calibrated on synthetic)
RIDGE_R_BIAS = 1.8  # scale-selected radius / true radius, calibrated on synthetic cylinders

full = pyvips.Image.new_from_file(src)
if full.bands > 3:
    full = full.extract_band(0, n=3)
fW, fH = full.width, full.height
small = full.resize(1 / DS, kernel="linear")
rgb = np.ndarray(buffer=small.write_to_memory(), dtype=np.uint8, shape=[small.height, small.width, 3])
H, W = rgb.shape[:2]
print(f"analysis image {W}x{H} at {UM:.3f} um/px")

# --- 1. absorbance ------------------------------------------------------------------------
covered = cv2.erode((rgb.max(2) > 0).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
G = rgb[..., 1].astype(np.float32)
R = rgb[..., 0].astype(np.float32)
g_bg = np.percentile(G[covered], 75)  # most of the slide is background
r_bg = np.percentile(R[covered], 75)
# stain-specific absorbance: the pink stain absorbs green but little red; grey dust and
# defocus haze absorb all channels equally and cancel out
A_g = -np.log(np.clip(G + 1, 1, None) / (g_bg + 1))
A_r = -np.log(np.clip(R + 1, 1, None) / (r_bg + 1))
A = np.where(covered, np.clip(A_g - A_r, 0, None), 0).astype(np.float32)
bg_sd = 1.4826 * np.median(np.abs(A[covered] - np.median(A[covered])))
print(f"background G={g_bg:.0f}, absorbance noise sd={bg_sd:.4f}")

# fibre support mask (generous): hysteresis on lightly smoothed absorbance
As = cv2.GaussianBlur(A, (0, 0), 1.5)
lo, hi = max(6 * bg_sd, 0.03), max(12 * bg_sd, 0.08)
support = apply_hysteresis_threshold(As, lo, hi)
support = remove_small_objects(support, max_size=int((10 / UM) * (60 / UM)))
dist_in = ndi.distance_transform_edt(support)
print(f"support mask thresholds lo={lo:.3f} hi={hi:.3f}; {support.mean() * 100:.1f}% of image")

# --- 2. multi-scale ridges ------------------------------------------------------------------
best = np.zeros((H, W), np.float32)
best_r = np.zeros((H, W), np.float32)
nrm_y = np.zeros((H, W), np.float32)
nrm_x = np.zeros((H, W), np.float32)
for r_um in RADII_UM:
    r = r_um / UM
    s = max(0.6 * r, 1.0)  # gaussian scale that best matches a cylinder of radius r
    g = cv2.GaussianBlur(A, (0, 0), s)
    gyy = cv2.Sobel(g, cv2.CV_32F, 0, 2, ksize=3) / 4  # crude 2nd derivatives (scaled sobel)
    gxx = cv2.Sobel(g, cv2.CV_32F, 2, 0, ksize=3) / 4
    gxy = cv2.Sobel(g, cv2.CV_32F, 1, 1, ksize=3) / 4
    tr, det_d = gxx + gyy, np.sqrt((gxx - gyy) ** 2 + 4 * gxy ** 2)
    l1 = 0.5 * (tr - det_d)  # most negative eigenvalue: curvature across a bright ridge
    l2 = 0.5 * (tr + det_d)
    resp = (s ** 2) * np.clip(-l1, 0, None) * np.clip(1 - np.abs(l2) / (np.abs(l1) + 1e-9), 0, 1)
    upd = resp > best
    # eigenvector for l1: (gxy, l1 - gxx) in (x, y) order
    vx, vy = gxy, l1 - gxx
    nn = np.sqrt(vx ** 2 + vy ** 2) + 1e-12
    best[upd] = resp[upd]
    best_r[upd] = r
    nrm_x[upd] = (vx / nn)[upd]
    nrm_y[upd] = (vy / nn)[upd]
    print(f"  radius {r_um:5.1f} um: max response {resp.max():.3f}")
best_r /= RIDGE_R_BIAS

# --- 3. centrelines ---------------------------------------------------------------------------
yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
nb1 = cv2.remap(best, xx + nrm_x, yy + nrm_y, cv2.INTER_LINEAR)
nb2 = cv2.remap(best, xx - nrm_x, yy - nrm_y, cv2.INTER_LINEAR)
nms = (best >= nb1) & (best >= nb2) & support
core = dist_in >= np.maximum(0.8 * best_r, 1.5)  # on a fibre core, not its edge line
r_lo = np.percentile(best[support], RIDGE_PCT[0])
r_hi = np.percentile(best[support], RIDGE_PCT[1])
cand = nms & core
cl = apply_hysteresis_threshold(np.where(cand, best, 0), r_lo, r_hi)
cl = cv2.dilate(cl.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0  # bridge 1-px NMS breaks
cl &= support
cl = skeletonize(cl)
print(f"centreline pixels {cl.sum()}  (ridge thresholds {r_lo:.3f}/{r_hi:.3f})")

# --- 4. simple segments -----------------------------------------------------------------------
sk = Skeleton(cl)
deg = sk.degrees
coords = sk.coordinates
segs = []
for p in range(sk.n_paths):
    idx = sk.path(p)
    keep = deg[idx] <= 2  # drop junction pixels so every segment is a simple curve
    pts = coords[idx][keep]
    if len(pts) < 3:
        continue
    seg_len = np.linalg.norm(np.diff(pts, axis=0), axis=1).sum()
    rr = best_r[pts[:, 0].astype(int), pts[:, 1].astype(int)]
    r_med = float(np.median(rr))
    if seg_len < max(2.0 * r_med, 8 / UM):
        continue
    segs.append({"pts": pts.astype(np.float32), "r": r_med, "len": float(seg_len)})
print(f"{len(segs)} centreline segments")
np.savez_compressed(outprefix + "_features.npz", best=best, best_r=best_r, support=support,
                    covered=covered, A=A, rgb=rgb, g_bg=g_bg, r_bg=r_bg, bg_sd=bg_sd, UM=UM, DS=DS)
json.dump([{"id": i, "pts_yx": s_["pts"].round(1).tolist(), "r": s_["r"], "len": s_["len"]}
           for i, s_ in enumerate(segs)], open(outprefix + "_segments.json", "w"))


def end_geom(seg, at_start):
    """(end point, outward unit direction) from a line fit over the last ~3 radii."""
    pts = seg["pts"] if not at_start else seg["pts"][::-1]  # pts[-1] is the end
    cum = np.r_[0, np.cumsum(np.linalg.norm(np.diff(pts[::-1], axis=0), axis=1))]
    n = max(4, int(np.searchsorted(cum, max(3 * seg["r"], 6))))
    q = pts[-n:]
    c = q.mean(0)
    _, _, vt = np.linalg.svd(q - c)
    d = vt[0]
    if d @ (q[-1] - q[0]) < 0:
        d = -d
    return pts[-1], d


# --- 5. link segment ends -----------------------------------------------------------------------
ends = [(i, s) for i in range(len(segs)) for s in (True, False)]
geom = {e: end_geom(segs[e[0]], e[1]) for e in ends}
pts_arr = np.array([geom[e][0] for e in ends])
cands = []
for a_i, a in enumerate(ends):
    pa, da = geom[a]
    ra = segs[a[0]]["r"] * RIDGE_R_BIAS  # linking tolerances were validated in ridge-scale units
    reach = max(4.0 * ra, 25 / UM)
    near = np.where(np.linalg.norm(pts_arr - pa, axis=1) < reach * 2.5)[0]
    for b_i in near:
        b = ends[b_i]
        if b_i <= a_i or b[0] == a[0]:
            continue
        pb, db = geom[b]
        rb = segs[b[0]]["r"] * RIDGE_R_BIAS
        gap_v = pb - pa
        gap = float(np.linalg.norm(gap_v))
        rmax = max(ra, rb)
        if gap > max(4.0 * rmax, 25 / UM) * 2.5:
            continue
        straight = -float(da @ db)  # ends face each other -> directions opposite
        if straight < np.cos(np.radians(30)):
            continue
        if gap > 1e-6:  # the gap must run along both directions (no sideways jumps)
            u = gap_v / gap
            if float(u @ da) < np.cos(np.radians(30)) or float(-u @ db) < np.cos(np.radians(30)):
                continue
        lat = 0.5 * (abs(gap_v[0] * da[1] - gap_v[1] * da[0]) + abs(gap_v[0] * db[1] - gap_v[1] * db[0]))
        if lat > 1.0 * rmax:
            continue
        ratio = max(ra, rb) / max(min(ra, rb), 1e-6)
        if ratio > 1.6:
            continue
        score = gap / rmax + 8 * (1 - straight) + 2 * (ratio - 1) + lat / rmax
        cands.append((score, a, b))
cands.sort()
link = {}
for score, a, b in cands:
    if a in link or b in link:
        continue
    link[a] = b
    link[b] = a
print(f"{len(link) // 2} links between segments")

visited = set()
chains = []
for i in range(len(segs)):
    for s in (True, False):
        if i in visited or (i, s) in link:
            continue
        chain = []
        cur, enter_start = i, s  # enter segment cur from its start end if enter_start
        while cur is not None and cur not in visited:
            visited.add(cur)
            chain.append((cur, enter_start))
            nxt = link.get((cur, not enter_start))
            if nxt is None:
                break
            cur, enter_start = nxt[0], nxt[1]
        chains.append(chain)
for i in range(len(segs)):  # closed loops (rare)
    if i not in visited:
        chain, cur, enter_start = [], i, True
        while cur is not None and cur not in visited:
            visited.add(cur)
            chain.append((cur, enter_start))
            nxt = link.get((cur, not enter_start))
            cur, enter_start = (nxt[0], nxt[1]) if nxt else (None, None)
        chains.append(chain)

# --- 6. measure ------------------------------------------------------------------------------------
full_np = np.ndarray(buffer=full.write_to_memory(), dtype=np.uint8, shape=[fH, fW, 3])
g_bg_full = g_bg


def width_profile(pt, tangent, half_len_px):
    """Width (full-res px) from a perpendicular absorbance profile through pt (full-res yx).
    Rejects samples whose background on either side is not clear (another fibre adjacent)."""
    nrm = np.array([-tangent[1], tangent[0]])
    L = int(half_len_px)
    y0, x0 = int(pt[0]) - L - 12, int(pt[1]) - L - 12
    y1, x1 = int(pt[0]) + L + 13, int(pt[1]) + L + 13
    if y0 < 0 or x0 < 0 or y1 > fH or x1 > fW:
        return None
    g = full_np[y0:y1, x0:x1, 1].astype(np.float32)
    rr_ = full_np[y0:y1, x0:x1, 0].astype(np.float32)
    a = np.clip(-np.log((g + 1) / (g_bg_full + 1)) + np.log((rr_ + 1) / (r_bg + 1)), 0, None)
    a = cv2.GaussianBlur(a, (0, 0), 1.5)
    t = np.arange(-L, L + 1, 0.5)
    prof = np.zeros_like(t)
    for off in np.linspace(-8, 8, 9):
        yy_ = pt[0] - y0 + nrm[0] * t + tangent[0] * off
        xx_ = pt[1] - x0 + nrm[1] * t + tangent[1] * off
        prof += ndi.map_coordinates(a, [yy_, xx_], order=1)
    prof /= 9
    n = len(prof)
    left_bg = np.median(prof[: n // 10])
    right_bg = np.median(prof[-n // 10:])
    if max(left_bg, right_bg) > 3 * max(bg_sd, 0.01) + 0.02:
        return None  # not clear background on both sides
    bg = 0.5 * (left_bg + right_bg)
    core = np.percentile(prof[n // 3: 2 * n // 3], 70)
    if core - bg < 0.04:
        return None
    half = bg + 0.5 * (core - bg)
    c = n // 2
    if prof[c] <= half:
        return None
    left = c
    while left > 0 and prof[left - 1] > half:
        left -= 1
    right = c
    while right < n - 1 and prof[right + 1] > half:
        right += 1
    if left == 0 or right == n - 1:
        return None

    def sub(i, j):
        return i + (half - prof[i]) / (prof[j] - prof[i] + 1e-9) * (j - i)

    return (sub(right, right + 1) - sub(left - 1, left)) * 0.5


def touches_edge(pt, r):
    y, x = int(pt[0]), int(pt[1])
    m = int(3 * max(r, 3))
    y0, y1, x0, x1 = max(0, y - m), min(H, y + m + 1), max(0, x - m), min(W, x + m + 1)
    return y - m < 0 or x - m < 0 or y + m >= H or x + m >= W or not covered[y0:y1, x0:x1].all()


results = []
for chain in chains:
    parts = []
    for si, enter_start in chain:
        p = segs[si]["pts"]
        parts.append(p if enter_start else p[::-1])
    poly = np.vstack(parts)
    r_med = float(np.median(np.concatenate([np.full(len(segs[si]["pts"]), segs[si]["r"]) for si, _ in chain])))
    smooth = ndi.gaussian_filter1d(poly.astype(float), 2, axis=0, mode="nearest")
    smooth = np.vstack([smooth[::2], smooth[-1:]])
    centre_len = float(np.linalg.norm(np.diff(smooth, axis=0), axis=1).sum())
    # chain ends are free tips unless they stop at another fibre (support continues ahead)
    free = []
    for pt, d in ((poly[0], poly[0] - poly[min(5, len(poly) - 1)]), (poly[-1], poly[-1] - poly[max(-6, -len(poly))])):
        d = d / (np.linalg.norm(d) + 1e-9)
        ahead = pt + d * 4.0 * r_med
        y, x = int(np.clip(ahead[0], 0, H - 1)), int(np.clip(ahead[1], 0, W - 1))
        free.append(not support[y, x])
    length = centre_len + TIP_R * r_med * sum(free)  # centreline stops short of a free tip
    if length * UM < 60:
        continue
    seg_lengths = np.linalg.norm(np.diff(poly, axis=0), axis=1)
    cum = np.r_[0, np.cumsum(seg_lengths)]
    widths = []
    for s_at in np.arange(2 * r_med, cum[-1] - 2 * r_med, SAMPLE_UM / UM):
        k = int(np.clip(np.searchsorted(cum, s_at), 3, len(poly) - 4))
        tan = poly[k + 3] - poly[k - 3]
        tan = tan / (np.linalg.norm(tan) + 1e-9)
        w = width_profile(poly[k] * DS, tan, 2.2 * r_med * DS + 20)
        if w is not None:
            widths.append(w * UM_FULL)
    widths = np.array(widths)
    results.append({
        "length_um": round(length * UM, 1),
        "width_um_median": round(float(np.median(widths)), 2) if len(widths) else None,
        "width_um_iqr": [round(float(np.percentile(widths, 25)), 2),
                         round(float(np.percentile(widths, 75)), 2)] if len(widths) else None,
        "width_samples": int(len(widths)),
        "width_um_ridge_estimate": round(2 * r_med * UM, 1),
        "segments": len(chain),
        "free_ends": int(sum(free)),
        "truncated_by_scan_edge": bool(touches_edge(poly[0], r_med) or touches_edge(poly[-1], r_med)),
        "polyline_fullres_xy": [[round(float(x) * DS), round(float(y) * DS)]
                                for y, x in poly[:: max(1, len(poly) // 300)]] +
                               [[round(float(poly[-1][1]) * DS), round(float(poly[-1][0]) * DS)]],
        "widths_um": [round(float(w), 2) for w in widths],
    })

results.sort(key=lambda r: (np.mean([p[1] for p in r["polyline_fullres_xy"]]) // 6000,
                            np.mean([p[0] for p in r["polyline_fullres_xy"]])))
for i, r in enumerate(results, 1):
    r["id"] = i
    print(f"fibre {i}: L={r['length_um']}um w={r['width_um_median']}um (ridge {r['width_um_ridge_estimate']}) "
          f"n={r['width_samples']} segs={r['segments']} free_ends={r['free_ends']}")

meta = {"um_per_px_fullres": UM_FULL, "analysis_downsample": DS, "mosaic_size_px": [fW, fH],
        "background_g": float(g_bg), "absorbance_noise_sd": float(bg_sd), "fibres": results}
json.dump(meta, open(outprefix + "_fibres.json", "w"), indent=1)
with open(outprefix + "_fibres.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["id", "length_um", "width_um_median", "width_um_q25", "width_um_q75", "width_samples",
                "free_ends", "truncated_by_scan_edge"])
    for r in results:
        q = r["width_um_iqr"] or [None, None]
        w.writerow([r["id"], r["length_um"], r["width_um_median"], q[0], q[1], r["width_samples"],
                    r["free_ends"], r["truncated_by_scan_edge"]])

ov = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR).copy()
rng = np.random.default_rng(3)
for r in results:
    col = tuple(int(c) for c in rng.integers(20, 200, 3))
    pts = (np.array(r["polyline_fullres_xy"]) / DS).astype(np.int32)
    cv2.polylines(ov, [pts], False, col, 2, cv2.LINE_AA)
    for e in (pts[0], pts[-1]):
        cv2.circle(ov, tuple(int(v) for v in e), 4, col, -1)
    mid = pts[len(pts) // 2]
    cv2.putText(ov, str(r["id"]), (int(mid[0]) + 6, int(mid[1]) - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.9,
                (255, 255, 255), 5, cv2.LINE_AA)
    cv2.putText(ov, str(r["id"]), (int(mid[0]) + 6, int(mid[1]) - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.9,
                col, 2, cv2.LINE_AA)
cv2.imwrite(outprefix + "_overlay.jpg", ov, [cv2.IMWRITE_JPEG_QUALITY, 90])
dbg = np.dstack([support.astype(np.uint8) * 60, np.clip(best / (r_hi + 1e-9) * 120, 0, 255).astype(np.uint8),
                 cl.astype(np.uint8) * 255])
cv2.imwrite(outprefix + "_debug.jpg", dbg)
print(f"{len(results)} fibres")
