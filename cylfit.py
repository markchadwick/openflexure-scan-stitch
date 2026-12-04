"""Fibre diameter from a perpendicular absorbance profile by fitting a blurred cylinder.

A translucent cylinder of radius r absorbs in proportion to the chord length through it,
A(x) ~ sqrt(r^2 - x^2); the optics add a Gaussian blur. Half-maximum width of that profile is
only ~0.87 x the diameter, so fit the model instead.
"""
import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import least_squares


def model(t, a, c, r, b, s, dt):
    chord = np.sqrt(np.clip(r * r - (t - c) ** 2, 0, None))
    return b + a * gaussian_filter1d(chord, max(s / dt, 0.3), mode="nearest")


def fit_diameter(t, prof, r0, c0=0.0):
    """t: sample positions (px), prof: absorbance. Returns (diameter px, rms residual / amplitude) or None."""
    dt = t[1] - t[0]
    b0 = np.median(np.r_[prof[: len(prof) // 10], prof[-len(prof) // 10:]])
    a0 = max(prof.max() - b0, 1e-3) / max(r0, 1)
    x0 = [a0, c0, r0, b0, 2.0]
    lo = [0, c0 - r0, 0.3 * r0, b0 - 0.2, 0.3]
    hi = [10 * a0 + 1, c0 + r0, 2.5 * r0, b0 + 0.2, 8.0]
    try:
        res = least_squares(lambda p: model(t, *p, dt) - prof, x0, bounds=(lo, hi), x_scale="jac")
    except ValueError:
        return None
    a, c, r, b, s = res.x
    amp = a * r
    rms = np.sqrt(np.mean(res.fun ** 2)) / max(amp, 1e-6)
    return 2 * r, rms
