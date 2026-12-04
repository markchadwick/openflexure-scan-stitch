"""Coverage QA: stained areas not explained by any strand, plus a review overlay."""
import json, sys
import cv2, numpy as np
prefix = sys.argv[1]
F = np.load(prefix + "_features.npz"); support = F["support"]; UM = float(F["UM"]); DS = int(F["DS"])
S = json.load(open(prefix + "_strands.json"))["strands"]
cov = np.zeros(support.shape, np.uint8)
for s in S:
    p = (np.array(s["polyline_fullres_xy"]) / DS).astype(np.int32)
    w = s["width_um_median"] or 20
    cv2.polylines(cov, [p], False, 1, int(w / UM * 1.3) + 8)
resid = support & (cov == 0)
n, lab, st, _ = cv2.connectedComponentsWithStats(resid.astype(np.uint8))
big = sorted([st[i] for i in range(1, n) if st[i, 4] > 600], key=lambda s: -s[4])
print(f"coverage of stained area: {100 * (support & (cov > 0)).sum() / support.sum():.1f}%; uncovered blobs >600px: {len(big)}")
for s in big[:20]:
    print("  x%d-%d y%d-%d area %d" % (s[0], s[0] + s[2], s[1], s[1] + s[3], s[4]))
ov = cv2.imread(prefix + "_strands_overlay.jpg"); ov[resid] = (0, 200, 255)
h, w = ov.shape[:2]
cv2.imwrite(prefix + "_strands_qa.jpg", cv2.resize(ov, (w * 2000 // h, 2000), interpolation=cv2.INTER_AREA))
for s in S:
    if s["width_um_median"] is None or s["width_samples"] < 5:
        print(f"  check width: {s['name']} w={s['width_um_median']} n={s['width_samples']}")
