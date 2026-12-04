"""Crop the full-res mosaic by analysis-px (DS=8) coordinates, with an analysis-px grid."""
import sys
import cv2, numpy as np, pyvips
src, out, ax0, ay0, ax1, ay1 = sys.argv[1], sys.argv[2], *map(int, sys.argv[3:7])
scale = float(sys.argv[7]) if len(sys.argv) > 7 else 0.5
DS = 8
im = pyvips.Image.new_from_file(src)
x0, y0, w, h = ax0 * DS, ay0 * DS, (ax1 - ax0) * DS, (ay1 - ay0) * DS
c = im.crop(x0, y0, w, h).resize(scale)
a = cv2.cvtColor(np.ndarray(buffer=c.write_to_memory(), dtype=np.uint8, shape=[c.height, c.width, 3]), cv2.COLOR_RGB2BGR)
step = 50
for gx in range((ax0 // step + 1) * step, ax1, step):
    X = int((gx - ax0) * DS * scale); cv2.line(a, (X, 0), (X, a.shape[0]), (190, 190, 190), 1)
    cv2.putText(a, str(gx), (X + 2, 14), 0, 0.45, (60, 60, 60), 1, cv2.LINE_AA)
for gy in range((ay0 // step + 1) * step, ay1, step):
    Y = int((gy - ay0) * DS * scale); cv2.line(a, (0, Y), (a.shape[1], Y), (190, 190, 190), 1)
    cv2.putText(a, str(gy), (2, Y - 3), 0, 0.45, (60, 60, 60), 1, cv2.LINE_AA)
cv2.imwrite(out, a, [cv2.IMWRITE_JPEG_QUALITY, 92])
print(a.shape)
