"""Full-resolution tiled scan of a list of stage positions.

Usage: scan.py OUTDIR TILES.json
TILES.json: {"z0": int, "tiles": [[x, y], ...]} in acquisition order.
Each tile -> OUTDIR/tile_XXXX.jpg (full-res) and a line in OUTDIR/tiles.jsonl with the
actual stage position after focusing. Resumable: tiles already in tiles.jsonl are skipped.
"""
import json
import os
import sys
import time

import numpy as np

from ofm import Microscope, has_content, stain_autofocus

outdir, tiles_path = sys.argv[1], sys.argv[2]
FOCUS = sys.argv[3] if len(sys.argv) > 3 else "builtin"  # "builtin" | "stain"
os.makedirs(outdir, exist_ok=True)
plan = json.load(open(tiles_path))
log_path = os.path.join(outdir, "tiles.jsonl")
done = {}
if os.path.exists(log_path):
    for line in open(log_path):
        r = json.loads(line)
        done[r["i"]] = r

m = Microscope()
os.makedirs(outdir, exist_ok=True)
m.save_calibration(outdir)
PLAN_SAT = plan.get("content_sat", 50)
AF_DZ = 2000
MAX_JUMP = plan.get("max_jump", 1500)  # reject autofocus results this far from the neighbourhood estimate


def z_estimate(x, y):
    """Median z of already-focused tiles within ~1.5 fields, else the plan z0."""
    near = [r["pos"][2] for r in done.values()
            if r["focused"] and abs(r["pos"][0] - x) < 4500 and abs(r["pos"][1] - y) < 3200]
    return int(np.median(near)) if near else plan["z0"]


t_start = time.time()
for i, (x, y) in enumerate(plan["tiles"]):
    if i in done:
        continue
    z_est = z_estimate(x, y)
    m.move(x=x, y=y, z=z_est)
    time.sleep(0.3)
    m.snapshot()
    content = has_content(m.snapshot(), sat=PLAN_SAT, frac=0.005)
    focused = False
    if content:
        if FOCUS == "stain":
            z, _, interior = stain_autofocus(m, z_est)
            if not interior:  # peak at sweep edge: search again centred there
                z, _, interior = stain_autofocus(m, z)
        else:
            m.fast_autofocus(AF_DZ)
            z = m.position[2]
        if abs(z - z_est) > MAX_JUMP:
            m.move(z=z_est)
        else:
            focused = True
    time.sleep(0.3)
    pos = m.position.tolist()
    img_path = os.path.join(outdir, f"tile_{i:04d}.jpg")
    jpeg, meta = m.capture_jpeg()
    open(img_path, "wb").write(jpeg)
    rec = {"i": i, "file": os.path.basename(img_path), "pos": pos, "planned": [x, y],
           "content": content, "focused": focused}
    done[i] = rec
    with open(log_path, "a") as f:
        f.write(json.dumps(rec) + "\n")
    n_left = sum(1 for j in range(len(plan["tiles"])) if j not in done)
    el = time.time() - t_start
    print(f"{i} {pos} content={content} focused={focused} left={n_left} elapsed={el:.0f}s", flush=True)
