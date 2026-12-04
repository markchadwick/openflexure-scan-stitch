"""Assemble report assets: overview image, per-strand evidence crops, data JSON.

Usage: build_report.py MOSAIC.tif STRANDS.json OUTDIR
"""
import base64
import json
import os
import sys

import cv2
import numpy as np
import pyvips

src, strands_path, outdir = sys.argv[1:4]
os.makedirs(outdir, exist_ok=True)
D = json.load(open(strands_path))
S = D["strands"]
full = pyvips.Image.new_from_file(src)
if full.bands > 3:
    full = full.extract_band(0, n=3)
fW, fH = full.width, full.height

# crop the overview to the stained area (+ margin) so the strands fill the figure
xs = np.concatenate([np.array(s["polyline_fullres_xy"])[:, 0] for s in S])
ys = np.concatenate([np.array(s["polyline_fullres_xy"])[:, 1] for s in S])
m = 1600
bx0, by0 = int(max(0, xs.min() - m)), int(max(0, ys.min() - m))
bx1, by1 = int(min(fW, xs.max() + m)), int(min(fH, ys.max() + m))
OW = 2200
scale = OW / (bx1 - bx0)
ov = full.crop(bx0, by0, bx1 - bx0, by1 - by0).resize(scale, kernel="lanczos3")
ov.jpegsave(os.path.join(outdir, "overview.jpg"), Q=86, optimize_coding=True, strip=True)
OH = ov.height


def to_ov(p):
    return [round((p[0] - bx0) * scale, 1), round((p[1] - by0) * scale, 1)]


strands_out = []
for s in S:
    poly = np.array(s["polyline_fullres_xy"], float)
    # evidence crop: full resolution around the polyline point nearest the middle of its length
    seg = np.r_[0, np.cumsum(np.linalg.norm(np.diff(poly, axis=0), axis=1))]
    k = int(np.searchsorted(seg, seg[-1] / 2))
    cx, cy = poly[min(k, len(poly) - 1)]
    half = 700  # 1400 full-res px = 125 um square
    x0 = int(np.clip(cx - half, 0, fW - 2 * half))
    y0 = int(np.clip(cy - half, 0, fH - 2 * half))
    c = full.crop(x0, y0, 2 * half, 2 * half).resize(320 / (2 * half), kernel="lanczos3")
    buf = c.jpegsave_buffer(Q=82, strip=True)
    strands_out.append({
        "id": s["id"], "name": s["name"], "length_um": s["length_um"],
        "length_lb": s["length_is_lower_bound"], "ends": s["ends"],
        "w_med": s["width_um_median"], "w_q25": s["width_um_q25"], "w_q75": s["width_um_q75"],
        "n_w": s["width_samples"], "medullated": s["medullated"], "note": s["note"],
        "method": s.get("width_method", ""),
        "path": [to_ov(p) for p in poly[:: max(1, len(poly) // 120)]] + [to_ov(poly[-1])],
        "crop": "data:image/jpeg;base64," + base64.b64encode(buf).decode(),
        "crop_um": round(2 * half * D["um_per_px_fullres"]),
    })

# notes refer to strands by working name; show the published number instead
import re
num = {s["name"]: s["id"] for s in S}
for so in strands_out:
    so["note"] = re.sub(r"\b([STMF]\d+)\b", lambda m_: f"strand {num[m_.group(1)]}" if m_.group(1) in num else m_.group(1), so["note"])
out = {"um_per_px": D["um_per_px_fullres"], "overview": {"w": OW, "h": OH, "um_per_px": D["um_per_px_fullres"] / scale},
       "mosaic_px": [fW, fH], "strands": strands_out}
json.dump(out, open(os.path.join(outdir, "data.json"), "w"))
print(f"overview {OW}x{OH}, {len(strands_out)} strands, data.json {os.path.getsize(os.path.join(outdir, 'data.json')) / 1e6:.1f} MB")

tpl = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "report_template.html")).read()
html = tpl.replace("__DATA__", json.dumps(out).replace("</", "<\\/"))
open(os.path.join(outdir, "index.html"), "w").write(html)
print("wrote", os.path.join(outdir, "index.html"), f"{len(html) / 1e6:.2f} MB")
