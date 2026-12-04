"""Coarse survey: grid of preview snapshots placed by the stage calibration -> low-res mosaic."""
import json
import sys
import time

import cv2
import numpy as np

from ofm import Microscope

out = sys.argv[1]
nx, ny = int(sys.argv[2]), int(sys.argv[3])
step_x, step_y = int(sys.argv[4]), int(sys.argv[5])
cx, cy = (int(v) for v in sys.argv[6:8]) if len(sys.argv) > 7 else (None, None)

m = Microscope()
cal = m.calibration()["camera_stage_mapping_calibration"]
A = np.array(cal["image_to_stage_displacement"])  # stage_xy = A @ image_xy (stream px)
Ainv = np.linalg.inv(A)
p0 = m.position
cx = p0[0] if cx is None else cx
cy = p0[1] if cy is None else cy
z = p0[2]

SCALE = 0.25
frames = []
for j in range(ny):
    cols = range(nx) if j % 2 == 0 else reversed(range(nx))  # snake
    for i in cols:
        sx = cx + (i - (nx - 1) / 2) * step_x
        sy = cy + (j - (ny - 1) / 2) * step_y
        m.move(x=sx, y=sy, z=z)
        time.sleep(0.4)
        m.snapshot()  # flush a possibly stale frame
        img = m.snapshot()
        frames.append(((sx, sy), cv2.resize(img, None, fx=SCALE, fy=SCALE)))

# image-space centre of each frame (stream px), relative to grid centre
# the calibration is in numpy (row, col) order: stage_xy = A @ (row, col). The view
# centre moves by +(row, col) = Ainv @ stage_d; flip to (x, y) for placement.
pos = np.array([(Ainv @ np.array([sx - cx, sy - cy]))[::-1] for (sx, sy), _ in frames]) * SCALE
h, w = frames[0][1].shape[:2]
mn = pos.min(0) - [w / 2, h / 2]
mx = pos.max(0) + [w / 2, h / 2]
W, H = (mx - mn).astype(int) + 1
canvas = np.full((H, W, 3), 255, np.uint8)
for (p, (_, f)) in zip(pos, frames):
    x0, y0 = (p - mn - [w / 2, h / 2]).astype(int)
    canvas[y0:y0 + h, x0:x0 + w] = f
cv2.imwrite(out, canvas)
json.dump({"centre": [int(cx), int(cy), int(z)], "frames": [[float(a), float(b)] for (a, b), _ in frames],
           "mn": mn.tolist(), "scale": SCALE}, open(out + ".json", "w"))
m.move(x=cx, y=cy, z=z)
print("mosaic", canvas.shape)
