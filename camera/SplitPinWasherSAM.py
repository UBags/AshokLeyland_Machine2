"""
SplitPinWasherSAM - the washer radii, the crop size and the circle / profile fits for the split pin check v5.

Production copy (CHANGES 459) of test/machine2_dryrun/Study_Washer_SAM.py: the functions and values that
Study_SplitPin_Steps_NoColour_v5's split pin check uses, word for word (the helpers v5 and v2 call; v5 makes the washer mask itself, so analyse / processPicture are not used). Used through camera/SplitPinV5.py
(CheckSplitPinAndWasher.checkSplitPinAndWasher since CHANGES 459).
"""
import math

import cv2
import numpy as np
from camera.VisionConfig import vFloat, vInt

NB = 360
T = np.deg2rad(np.arange(NB) + 0.5)
CROP_HALF = vInt("vision.splitpinandwasher.crop.half", 120)                       # SAM sees a 240 x 240 crop round the estimated centre
# starting values (sandbox colour study of 2026-11-21: washer outline r 45.5-46.2 DOST / 44.3-44.8 DOSTPLUS, nut r
# about 28 / 31); printed and re-measured here
R_WASHER_DOST = vFloat("vision.dost.splitpinandwasher.washer.radius", 46.0)
R_WASHER_DOSTPLUS = vFloat("vision.dostplus.splitpinandwasher.washer.radius", 44.6)
R_NUT_DOST = vFloat("vision.dost.splitpinandwasher.nut.radius", 28.0)
R_NUT_DOSTPLUS = vFloat("vision.dostplus.splitpinandwasher.nut.radius", 30.0)
R_WASHER = {"DOST": R_WASHER_DOST, "DOSTPLUS": R_WASHER_DOSTPLUS}
R_NUT = {"DOST": R_NUT_DOST, "DOSTPLUS": R_NUT_DOSTPLUS}


def refreshDerived() -> None:
    """R_WASHER / R_NUT from the values now in force (a vision key re-read live; SplitPinV5.measure calls this)."""
    R_WASHER.update(DOST=R_WASHER_DOST, DOSTPLUS=R_WASHER_DOSTPLUS)
    R_NUT.update(DOST=R_NUT_DOST, DOSTPLUS=R_NUT_DOSTPLUS)


# ---------------------------------------------------------------------------------------------------- geometry
def polarOutermost(mask, cx, cy, rlo, rhi):
    P = cv2.warpPolar(mask.astype(np.uint8) * 255, (int(rhi) + 2, NB), (cx, cy), int(rhi) + 2,
                      cv2.WARP_POLAR_LINEAR | cv2.INTER_NEAREST) > 127
    rout = np.full(NB, np.nan); rin = np.full(NB, np.nan)
    for a in range(NB):
        idx = np.flatnonzero(P[a, int(rlo):int(rhi)])
        if idx.size:
            rin[a] = rlo + idx[0]; rout[a] = rlo + idx[-1]
    return rin, rout


def robustFit(r, harmonics, iters=8, k=2.0):
    X = np.column_stack([np.ones(NB)] + [f(h * T) for h in harmonics for f in (np.cos, np.sin)])
    ok = np.isfinite(r); w = ok.copy()
    coef = None
    for _ in range(iters):
        if w.sum() < X.shape[1] + 10:
            return None, w, None
        coef, *_ = np.linalg.lstsq(X[w], r[w], rcond=None)
        res = r - X @ coef
        s = 1.4826 * np.median(np.abs(res[w])) + 0.4
        w = ok & (np.abs(res) <= k * s)
    names = ["c"] + [f"{p}{h}" for h in harmonics for p in "ab"]
    return X @ coef, w, dict(zip(names, coef))


def circleFit(xs, ys):
    A = np.column_stack([xs, ys, np.ones_like(xs)])
    b = xs ** 2 + ys ** 2
    c, *_ = np.linalg.lstsq(A, b, rcond=None)
    cx, cy = c[0] / 2, c[1] / 2
    r = math.sqrt(max(c[2] + cx ** 2 + cy ** 2, 0))
    res = np.hypot(xs - cx, ys - cy) - r
    return cx, cy, r, float(np.std(res))
