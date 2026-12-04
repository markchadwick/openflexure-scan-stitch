"""Minimal client for the OpenFlexure Microscope server v2 (LabThings) API.

Set OFM_HOST to your microscope's address (default http://microscope.local:5000).
"""
import json
import os
import time

import cv2
import numpy as np
import requests

HOST = os.environ.get("OFM_HOST", "http://microscope.local:5000").rstrip("/")
API = HOST + "/api/v2"


class Microscope:
    def __init__(self, api=API):
        self.api = api
        self.s = requests.Session()

    def _wait(self, action, timeout=600):
        """Poll a LabThings action until it finishes; return its output."""
        href = action["href"]
        t0 = time.time()
        while action["status"] in ("pending", "running"):
            if time.time() - t0 > timeout:
                raise TimeoutError(href)
            time.sleep(0.2)
            action = self.s.get(href).json()
        if action["status"] != "completed":
            raise RuntimeError(f"action {href} ended {action['status']}: {action.get('log')}")
        return action.get("output")

    def action(self, path, payload=None, timeout=600):
        r = self.s.post(self.api + path, json=payload or {})
        r.raise_for_status()
        return self._wait(r.json(), timeout)

    @property
    def position(self):
        p = self.s.get(self.api + "/instrument/state/stage/position").json()
        return np.array([p["x"], p["y"], p["z"]])

    def move(self, x=None, y=None, z=None, absolute=True):
        payload = {"absolute": absolute}
        for k, v in (("x", x), ("y", y), ("z", z)):
            if v is not None:
                payload[k] = int(round(v))
        return self.action("/actions/stage/move/", payload)

    def snapshot(self):
        """Grab a frame from the preview stream (832x624, BGR)."""
        r = self.s.get(self.api + "/streams/snapshot")
        r.raise_for_status()
        return cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_COLOR)

    def fast_autofocus(self, dz=2000):
        return self.action("/extensions/org.openflexure.autofocus/fast_autofocus", {"dz": dz})

    def capture(self, filename=None, tags=(), temporary=True):
        """Full-resolution JPEG capture; returns (image BGR, capture metadata)."""
        payload = {"temporary": temporary, "tags": list(tags)}
        if filename:
            payload["filename"] = filename
        out = self.action("/actions/camera/capture/", payload)
        url = out["links"]["download"]["href"]
        r = self.s.get(url)
        r.raise_for_status()
        img = cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_COLOR)
        return img, out

    def calibration(self):
        return self.s.get(
            self.api + "/extensions/org.openflexure.camera-stage-mapping/get_calibration"
        ).json()

    def stage_matrix(self):
        """2x2 matrix A with stage_xy = A @ (row, col) in preview-stream px (numpy order, not x, y)."""
        return self.calibration()["camera_stage_mapping_calibration"]["image_to_stage_displacement"]

    def save_calibration(self, outdir):
        """Record the camera-stage matrix next to a scan, so stitching needs no microscope."""
        path = os.path.join(outdir, "calibration.json")
        if not os.path.exists(path):
            with open(path, "w") as f:
                json.dump({"image_to_stage_displacement": self.stage_matrix()}, f)

    def capture_jpeg(self, temporary=True):
        """Full-resolution capture; returns (jpeg bytes, capture metadata)."""
        out = self.action("/actions/camera/capture/", {"temporary": temporary})
        r = self.s.get(out["links"]["download"]["href"])
        r.raise_for_status()
        return r.content, out


def has_content(img, sat=50, frac=0.01):
    """True if enough of the frame is coloured specimen rather than pale background."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    return bool((hsv[..., 1] > sat).mean() > frac)


def stain_sharpness(img, sat=35):
    """Laplacian energy over stained (saturated) pixels only; ignores sharp dust on the coverslip."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    mask = cv2.dilate((hsv[..., 1] > sat).astype(np.uint8), np.ones((15, 15), np.uint8)) > 0
    if mask.sum() < 500:
        return 0.0
    g = cv2.GaussianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32), (0, 0), 1)
    return float((cv2.Laplacian(g, cv2.CV_32F)[mask] ** 2).mean())


def stain_autofocus(m, z0, half_range=1500, step=300, backlash=1000):
    """Sweep z upward around z0 scoring stain_sharpness; move to the parabola-fitted peak."""
    zs = np.arange(z0 - half_range, z0 + half_range + 1, step)
    m.move(z=zs[0] - backlash)
    scores = []
    for z in zs:
        m.move(z=z)
        m.snapshot()  # flush stale frame
        scores.append(stain_sharpness(m.snapshot()))
    scores = np.array(scores)
    k = int(scores.argmax())
    z_best = float(zs[k])
    if 0 < k < len(zs) - 1:
        a, b, c = scores[k - 1:k + 2]
        denom = a - 2 * b + c
        if denom < 0:
            z_best += 0.5 * (a - c) / denom * step
    m.move(z=zs[0] - backlash)
    m.move(z=z_best)
    return z_best, scores.tolist(), bool(0 < k < len(zs) - 1)
