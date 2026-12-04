"""Seam quality: for each overlapping pair of content tiles, NCC of high-pass texture in the overlap
at the stitched positions. 1.0 = perfect agreement; misregistration drives it toward 0."""
import json, sys
import cv2, numpy as np
scandir, pos_json = sys.argv[1], sys.argv[2]
P = json.load(open(pos_json)); pos = np.array(P["positions"]); W, H = P["tile_size"]
recs = {json.loads(l)["i"]: json.loads(l) for l in open(f"{scandir}/tiles.jsonl")}
DS = 4
cache = {}
def hp(k):
    if k not in cache:
        g = cv2.imread(f"{scandir}/{P['files'][k]}", cv2.IMREAD_GRAYSCALE)
        g = cv2.resize(g, (W // DS, H // DS), interpolation=cv2.INTER_AREA).astype(np.float32)
        cache[k] = cv2.GaussianBlur(g, (0, 0), 0.8) - cv2.GaussianBlur(g, (0, 0), 4)
    return cache[k]
scores = []
n = len(pos)
for i in range(n):
    for j in range(i + 1, n):
        if not (recs[i]["content"] and recs[j]["content"]):
            continue
        d = ((pos[j] - pos[i]) / DS).round().astype(int)
        w, h = W // DS, H // DS
        x0, x1, y0, y1 = max(0, d[0]), min(w, w + d[0]), max(0, d[1]), min(h, h + d[1])
        if x1 - x0 < 30 or y1 - y0 < 30:
            continue
        a = hp(i)[y0:y1, x0:x1]; b = hp(j)[y0 - d[1]:y1 - d[1], x0 - d[0]:x1 - d[0]]
        if a.std() < 1.5 or b.std() < 1.5:
            continue
        scores.append((float(np.corrcoef(a.ravel(), b.ravel())[0, 1]), i, j))
s = np.array([x[0] for x in scores])
print(f"{len(s)} content seams: median NCC {np.median(s):.2f}, 10th pct {np.percentile(s, 10):.2f}, "
      f"seams below 0.3: {(s < 0.3).sum()}")
for v, i, j in sorted(scores)[:5]:
    print(f"  worst: tiles {i}-{j} NCC {v:.2f}")
