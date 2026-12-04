"""Render review crops: analysis image + numbered centreline segments + coordinate grid.

Usage: review_crops.py PREFIX OUTDIR [x0 y0 w h scale]   (coords in analysis px)
Without a region, tiles the area that contains fibre.
"""
import json
import os
import sys

import cv2
import numpy as np

prefix, outdir = sys.argv[1], sys.argv[2]
os.makedirs(outdir, exist_ok=True)
F = np.load(prefix + "_features.npz")
rgb, support = F["rgb"], F["support"]
segs = json.load(open(prefix + "_segments.json"))
H, W = support.shape


def render(x0, y0, w, h, scale=1.0, name=None, strands=None):
    x1, y1 = min(W, x0 + w), min(H, y0 + h)
    img = cv2.cvtColor(rgb[y0:y1, x0:x1], cv2.COLOR_RGB2BGR).copy()
    img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
    # faded so lines and labels read clearly
    img = cv2.addWeighted(img, 0.75, np.full_like(img, 255), 0.25, 0)
    grid = 100 if scale <= 1.5 else 50
    for gx in range((x0 // grid + 1) * grid, x1, grid):
        X = int((gx - x0) * scale)
        cv2.line(img, (X, 0), (X, img.shape[0]), (200, 200, 200), 1)
        cv2.putText(img, str(gx), (X + 2, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (90, 90, 90), 1, cv2.LINE_AA)
    for gy in range((y0 // grid + 1) * grid, y1, grid):
        Y = int((gy - y0) * scale)
        cv2.line(img, (0, Y), (img.shape[1], Y), (200, 200, 200), 1)
        cv2.putText(img, str(gy), (2, Y - 3), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (90, 90, 90), 1, cv2.LINE_AA)
    rng = np.random.default_rng(7)
    cols = [tuple(int(c) for c in rng.integers(0, 170, 3)) for _ in segs]
    labels = []
    for s in segs:
        p = np.array(s["pts_yx"])
        if not ((p[:, 1] >= x0) & (p[:, 1] < x1) & (p[:, 0] >= y0) & (p[:, 0] < y1)).any():
            continue
        q = ((p[:, ::-1] - [x0, y0]) * scale).astype(np.int32)
        cv2.polylines(img, [q], False, cols[s["id"]], 2, cv2.LINE_AA)
        for e in (q[0], q[-1]):
            cv2.circle(img, tuple(int(v) for v in e), 3, cols[s["id"]], -1)
        inside = q[(q[:, 0] >= 0) & (q[:, 0] < img.shape[1]) & (q[:, 1] >= 0) & (q[:, 1] < img.shape[0])]
        m = inside[len(inside) // 2]
        labels.append((s["id"], m, cols[s["id"]]))
    if strands:
        for st in strands:
            q = ((np.array(st["poly_yx"])[:, ::-1] - [x0, y0]) * scale).astype(np.int32)
            cv2.polylines(img, [q], False, (255, 120, 0), 1, cv2.LINE_AA)
    for sid, m, c in labels:
        txt = str(sid)
        (tw, th), _ = cv2.getTextSize(txt, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
        org = (int(m[0]) + 4, int(m[1]) - 4)
        cv2.rectangle(img, (org[0] - 1, org[1] - th - 2), (org[0] + tw + 1, org[1] + 3), (255, 255, 255), -1)
        cv2.putText(img, txt, org, cv2.FONT_HERSHEY_SIMPLEX, 0.5, c, 1, cv2.LINE_AA)
    name = name or f"crop_{x0}_{y0}.jpg"
    cv2.imwrite(os.path.join(outdir, name), img, [cv2.IMWRITE_JPEG_QUALITY, 92])
    return name


if len(sys.argv) > 3:
    x0, y0, w, h = (int(v) for v in sys.argv[3:7])
    sc = float(sys.argv[7]) if len(sys.argv) > 7 else 1.0
    print(render(x0, y0, w, h, sc))
else:
    ys, xs = np.nonzero(support)
    bx0, bx1, by0, by1 = xs.min() - 50, xs.max() + 50, ys.min() - 50, ys.max() + 50
    for y0 in range(max(0, by0), by1, 1000):
        for x0 in range(max(0, bx0), bx1, 1000):
            if support[y0:y0 + 1100, x0:x0 + 1100].sum() > 500:
                print(render(x0, y0, 1100, 1100))
