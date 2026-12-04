"""Build and measure reviewed strands from waypoint annotations.

Usage: build_strands.py MOSAIC.tif PREFIX STRANDS.json [UM_PER_PX_FULLRES]

STRANDS.json: [{"name": "...", "pts": [[x, y], ...], "ends": ["tip"|"cut"|"hidden", ...],
                "note": "..."}, ...]
Points are analysis px (DS from PREFIX_features.npz), placed by eye at the visible tips and on
either side of every crossing. Between consecutive points the path follows the ridge map
(minimum-cost route), so it sits on the fibre centre rather than on the clicked points.
An end marked "hidden" runs under other fibres or out of view: that length is a lower bound.
"""
import csv
import json
import sys

import cv2
import numpy as np
import pyvips
from scipy import ndimage as ndi
from skimage.graph import route_through_array

from cylfit import fit_diameter

src, prefix, ann_path = sys.argv[1], sys.argv[2], sys.argv[3]
UM_FULL = float(sys.argv[4]) if len(sys.argv) > 4 else 0.0896
F = np.load(prefix + "_features.npz")
best, best_r, support, covered = F["best"], F["best_r"], F["support"], F["covered"]
rgb = F["rgb"]
DS = int(F["DS"])
UM = UM_FULL * DS
g_bg, r_bg, bg_sd = float(F["g_bg"]), float(F["r_bg"]), float(F["bg_sd"])
H, W = best.shape
strands = json.load(open(ann_path))

ridge = np.clip(best / np.percentile(best[support], 90), 0, 1)
cost = 1.0 + 30.0 * (1 - ridge) + 300.0 * (~support)

full = pyvips.Image.new_from_file(src)
if full.bands > 3:
    full = full.extract_band(0, n=3)
fW, fH = full.width, full.height
full_np = np.ndarray(buffer=full.write_to_memory(), dtype=np.uint8, shape=[fH, fW, 3])


def route(p, q, pad=40):
    """Minimum-cost path from p to q (x, y) through a padded window; returns (N, 2) yx."""
    (x0, y0), (x1, y1) = p, q
    bx0, by0 = int(max(0, min(x0, x1) - pad)), int(max(0, min(y0, y1) - pad))
    bx1, by1 = int(min(W, max(x0, x1) + pad + 1)), int(min(H, max(y0, y1) + pad + 1))
    sub = cost[by0:by1, bx0:bx1]
    path, _ = route_through_array(sub, (int(y0) - by0, int(x0) - bx0), (int(y1) - by0, int(x1) - bx0),
                                  fully_connected=True, geometric=True)
    return np.array(path, float) + [by0, bx0]


def width_profile(pt, tangent, half_len_px):
    """Full-res width (px) at pt (full-res yx) from a perpendicular stain profile; None if the
    background is not clear on both sides (another fibre adjacent) or no clean edges."""
    nrm = np.array([-tangent[1], tangent[0]])
    L = int(half_len_px)
    y0, x0 = int(pt[0]) - L - 12, int(pt[1]) - L - 12
    y1, x1 = int(pt[0]) + L + 13, int(pt[1]) + L + 13
    if y0 < 0 or x0 < 0 or y1 > fH or x1 > fW:
        return None
    g = full_np[y0:y1, x0:x1, 1].astype(np.float32)
    r = full_np[y0:y1, x0:x1, 0].astype(np.float32)
    a = np.clip(-np.log((g + 1) / (g_bg + 1)) + np.log((r + 1) / (r_bg + 1)), 0, None)
    a = cv2.GaussianBlur(a, (0, 0), 1.5)
    t = np.arange(-L, L + 1, 0.5)
    prof = np.zeros_like(t)
    for off in np.linspace(-8, 8, 9):
        yy = pt[0] - y0 + nrm[0] * t + tangent[0] * off
        xx = pt[1] - x0 + nrm[1] * t + tangent[1] * off
        prof += ndi.map_coordinates(a, [yy, xx], order=1)
    prof /= 9
    n = len(prof)
    lb, rb = np.median(prof[: n // 10]), np.median(prof[-n // 10:])
    if max(lb, rb) > 3 * max(bg_sd, 0.01) + 0.02:
        return None
    bg = 0.5 * (lb + rb)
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

    lft, rgt = sub(left - 1, left), sub(right, right + 1)
    hm = (rgt - lft) * 0.5  # half-max width in px (t is sampled every 0.5 px)
    # fibres are cylinders: absorbance follows chord length, so half-max reads ~0.86 x the
    # diameter. Fit a blurred cylinder instead (validated on synthetic cylinders, cylfit.py).
    fit = fit_diameter(t, prof, r0=hm / 2 / 0.87, c0=t[int(round(0.5 * (lft + rgt)))])
    ok = fit is not None and fit[1] <= 0.15
    return (fit[0] if ok else None), hm


def snap(pt, radius=10):
    """Move an interior waypoint onto the nearest ridge centre (a click is rarely dead centre)."""
    x, y = int(pt[0]), int(pt[1])
    y0, y1, x0, x1 = max(0, y - radius), min(H, y + radius + 1), max(0, x - radius), min(W, x + radius + 1)
    win = np.where(support[y0:y1, x0:x1], best[y0:y1, x0:x1], 0)
    if win.max() <= 0:
        return pt
    iy, ix = np.unravel_index(win.argmax(), win.shape)
    return [x0 + ix, y0 + iy]


results = []
for k, st in enumerate(strands, 1):
    if st.get("snap", True):
        pts = [st["pts"][0]] + [snap(p) for p in st["pts"][1:-1]] + ([st["pts"][-1]] if len(st["pts"]) > 1 else [])
    else:
        pts = st["pts"]
    pad = st.get("pad", 40)  # narrow corridor keeps a thin fibre off a stronger neighbour
    parts = [route(pts[i], pts[i + 1], pad) for i in range(len(pts) - 1)] if len(pts) > 1 else [np.array([pts[0][::-1]], float)]
    poly = np.vstack([p if i == 0 else p[1:] for i, p in enumerate(parts)])
    smooth = ndi.gaussian_filter1d(poly, 2, axis=0, mode="nearest") if len(poly) > 5 else poly
    smooth[0], smooth[-1] = poly[0], poly[-1]  # keep the tips where they were placed
    length = float(np.linalg.norm(np.diff(smooth[::2] if len(smooth) > 4 else smooth, axis=0), axis=1).sum())
    if len(smooth) > 4 and (len(smooth) - 1) % 2:
        length += float(np.linalg.norm(smooth[-1] - smooth[-2]))
    rr = best_r[poly[:, 0].astype(int).clip(0, H - 1), poly[:, 1].astype(int).clip(0, W - 1)]
    r_med = float(np.median(rr[rr > 0])) if (rr > 0).any() else 10.0
    seg = np.linalg.norm(np.diff(poly, axis=0), axis=1)
    cum = np.r_[0, np.cumsum(seg)]
    widths, widths_hm, sample_xy = [], [], []
    for s_at in np.arange(1.5 * r_med, cum[-1] - 1.5 * r_med, 15 / UM):
        i = int(np.clip(np.searchsorted(cum, s_at), 3, len(poly) - 4))
        tan = poly[i + 3] - poly[i - 3]
        tan = tan / (np.linalg.norm(tan) + 1e-9)
        w = width_profile(poly[i] * DS, tan, 2.5 * r_med * DS + 20)
        if w is not None:
            widths_hm.append(w[1] * UM_FULL)
        if w is not None and w[0] is not None:
            widths.append(w[0] * UM_FULL)
            sample_xy.append([round(float(poly[i][1]) * DS), round(float(poly[i][0]) * DS),
                              round(float(tan[1]), 3), round(float(tan[0]), 3)])
    widths = np.array(widths)
    width_method = "cylinder fit"
    if len(widths) < 3 and len(widths_hm) >= 1:
        # profile not cylinder-like (medulla, overlap): fall back to half-max x 1/0.87, approximate
        widths = np.array(widths_hm) / 0.87
        width_method = "half-max corrected (approx.)"
    ends = st.get("ends", ["tip", "tip"])
    results.append({
        "id": k,
        "name": st.get("name", str(k)),
        "length_um": round(length * UM, 1),
        "length_is_lower_bound": "hidden" in ends,
        "ends": ends,
        "width_um_median": round(float(np.median(widths)), 2) if len(widths) else None,
        "width_um_mean": round(float(np.mean(widths)), 2) if len(widths) else None,
        "width_um_q25": round(float(np.percentile(widths, 25)), 2) if len(widths) else None,
        "width_um_q75": round(float(np.percentile(widths, 75)), 2) if len(widths) else None,
        "width_samples": int(len(widths)),
        "width_method": width_method,
        "medullated": bool(st.get("medullated", False)),
        "note": st.get("note", ""),
        "polyline_fullres_xy": [[round(float(x) * DS), round(float(y) * DS)]
                                for y, x in smooth[:: max(1, len(smooth) // 250)]] +
                               [[round(float(smooth[-1][1]) * DS), round(float(smooth[-1][0]) * DS)]],
        "widths_um": [round(float(w), 2) for w in widths],
        "width_um_halfmax_median": round(float(np.median(widths_hm)), 2) if len(widths_hm) else None,
        "width_samples_xy_tangent": sample_xy,
    })
    r = results[-1]
    print(f"{k:3d} {r['name']:>10}: L={r['length_um']:7.1f}um{'+' if r['length_is_lower_bound'] else ' '} "
          f"w={r['width_um_median']} (n={r['width_samples']})")

json.dump({"um_per_px_fullres": UM_FULL, "analysis_downsample": DS, "mosaic_size_px": [fW, fH],
           "strands": results}, open(prefix + "_strands.json", "w"), indent=1)
with open(prefix + "_strands.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["id", "name", "length_um", "length_is_lower_bound", "width_um_median", "width_um_mean",
                "width_um_q25", "width_um_q75", "width_samples", "medullated", "note"])
    for r in results:
        w.writerow([r["id"], r["name"], r["length_um"], r["length_is_lower_bound"], r["width_um_median"],
                    r["width_um_mean"], r["width_um_q25"], r["width_um_q75"], r["width_samples"],
                    r["medullated"], r["note"]])

ov = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR).copy()
ov = cv2.addWeighted(ov, 0.8, np.full_like(ov, 255), 0.2, 0)
rng = np.random.default_rng(11)
for r in results:
    col = tuple(int(c) for c in rng.integers(0, 160, 3))
    pts = (np.array(r["polyline_fullres_xy"]) / DS).astype(np.int32)
    cv2.polylines(ov, [pts], False, col, 3, cv2.LINE_AA)
    for e in (pts[0], pts[-1]):
        cv2.circle(ov, tuple(int(v) for v in e), 6, col, -1)
    mid = pts[len(pts) // 2]
    for th, c in ((6, (255, 255, 255)), (2, col)):
        cv2.putText(ov, str(r["id"]), (int(mid[0]) + 8, int(mid[1]) - 8), cv2.FONT_HERSHEY_SIMPLEX, 1.0, c, th,
                    cv2.LINE_AA)
cv2.imwrite(prefix + "_strands_overlay.jpg", ov, [cv2.IMWRITE_JPEG_QUALITY, 90])
print(f"{len(results)} strands")
