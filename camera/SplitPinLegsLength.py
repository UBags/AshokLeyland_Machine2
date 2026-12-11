"""
SplitPinLegsLength - the split pin washer's inner edge (ring) for the split pin check v5.

Production copy (CHANGES 459) of test/machine2_dryrun/_legs_length.py: the functions and values that
Study_SplitPin_Steps_NoColour_v5's split pin check uses, word for word (ring() and its values). Used through camera/SplitPinV5.py
(CheckSplitPinAndWasher.checkSplitPinAndWasher since CHANGES 459).
"""
import cv2
import numpy as np
from camera.VisionConfig import vBool, vFloat, vInt

NB = 360
# the washer ring (Uddi, 2026-11-21 11:06): width from the outline's outermost limits (tips) and from its innermost
# limits (valleys); Otsu on the inside of the outline, lowered; the inner edge searched round the estimate
RING_WIDTH_FROM_TIPS = vFloat("vision.splitpinandwasher.v5.ring.ring.width.from.tips", 19.0)         # px
RING_WIDTH_FROM_VALLEYS = vFloat("vision.splitpinandwasher.v5.ring.ring.width.from.valleys", 11.0)      # px
OTSU_ADJUST = vInt("vision.splitpinandwasher.v5.ring.otsu.adjust", 0)                     # added to Otsu's threshold (the window's dropdown, -50 .. +50; CHANGES 187, 188)
CLOSE_KERNEL = vInt("vision.splitpinandwasher.v5.ring.close.kernel", 4)                    # px, circular closing of the binarised (light) picture after Otsu (dropdown 3 / 5 / 7 / 9; CHANGES 188)
INNER_SEARCH = vFloat("vision.splitpinandwasher.v5.ring.inner.search", 4.0)                  # px either side of the estimated inner edge
INNER_STEP = vFloat("vision.splitpinandwasher.v5.ring.inner.step", 0.5)                    # px between the circles tried
DARK_COLUMN_SHARE = vFloat("vision.splitpinandwasher.v5.ring.dark.column.share", 0.25)
# further refinement of the inner edge (Uddi, 2026-11-21 18:42; CHANGES 197): from the inner edge found, the grey values
# on the circle are split into dark / light by Otsu (on those values), the dark-light changes counted; the radius grows
# by 1 px until a circle has a long unbroken run of light (the washer itself, past the dark notches next to the nut)
REFINE_INNER = vBool("vision.splitpinandwasher.v5.ring.refine.inner", False)                # the window's "Further refine inner boundary of washer" check box
REFINE_INNER_STEPS = vInt("vision.splitpinandwasher.v5.ring.refine.inner.steps", 12)             # px, how far out it looks at most
REFINE_LIGHT_RUN = vFloat("vision.splitpinandwasher.v5.ring.refine.light.run", 0.25)             # share of the circle the longest light run must reach
REFINE_SAMPLES = vInt("vision.splitpinandwasher.v5.ring.refine.samples", 720)                # points on each circle            # a degree of the flat ring counts as dark when this share of its pixels is dark
CLOSE_KERNEL_2 = vInt("vision.splitpinandwasher.v5.ring.close.kernel.2", 4)                  # px, the second circular closing (dropdown 3 / 4; CHANGES 191)


def ring(g: dict, axis=None, otsuAdjust=None, closeKernel=None, closeKernel2=None) -> dict:
    """(a) - (g): the washer ring between its fitted outline and its inner edge, the dark share in it and the dark
    length along it. dict(found, reason, centroid, rTips, rValleys, rEstimate, rInner, otsu, threshold, jumps,
    ringMask, light, darkShare, darkShareLegs, darkLength, darkLengthLegs, polar)."""
    out = dict(found=False, reason="", ringMask=None)
    crop = g["crop"]; fo = g["fo"]
    cx0, cy0 = (float(v) for v in g["cc"])
    h, w = crop.shape[:2]
    # (b) the outline as a polygon round the centre used, its centroid
    t = np.deg2rad(np.arange(NB) + 0.5)
    good = np.isfinite(fo)
    if good.sum() < 90:
        out["reason"] = "outline too short"
        return out
    pts = np.column_stack([cx0 + fo[good] * np.cos(t[good]), cy0 + fo[good] * np.sin(t[good])]).astype(np.float32)
    mo = cv2.moments(pts)
    if mo["m00"] == 0:
        out["reason"] = "outline has no area"
        return out
    cx, cy = mo["m10"] / mo["m00"], mo["m01"] / mo["m00"]
    outerMask = np.zeros((h, w), np.uint8)
    cv2.fillPoly(outerMask, [np.round(pts).astype(np.int32)], 1)
    outerMask = outerMask.astype(bool)
    # (c) the outline's limits round the centroid; inner edge estimate = the mean of the two widths
    rr = np.hypot(pts[:, 0] - cx, pts[:, 1] - cy)
    rTips, rValleys = float(np.percentile(rr, 98)), float(np.percentile(rr, 2))
    rEst = ((rTips - RING_WIDTH_FROM_TIPS) + (rValleys - RING_WIDTH_FROM_VALLEYS)) / 2
    # (d) Otsu inside the outline, + the adjustment (OTSU_ADJUST, the window's dropdown)
    grey = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    otsu, _ = cv2.threshold(grey[outerMask].reshape(-1, 1), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    adjust = OTSU_ADJUST if otsuAdjust is None else otsuAdjust
    thr = float(otsu) + float(adjust)
    light = (grey > thr) & outerMask
    # closing with a circular kernel: small dark gaps in the light washer (shadows, scallop valleys) closed
    k = int(CLOSE_KERNEL if closeKernel is None else closeKernel)
    if k > 1:
        light = cv2.morphologyEx(light.astype(np.uint8), cv2.MORPH_CLOSE,
                                 cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))).astype(bool) & outerMask
    # then a second circular closing (CHANGES 189; its kernel from a dropdown since 191)
    k2 = int(CLOSE_KERNEL_2 if closeKernel2 is None else closeKernel2)
    if k2 > 1:
        light = cv2.morphologyEx(light.astype(np.uint8), cv2.MORPH_CLOSE,
                                 cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k2, k2))).astype(bool) & outerMask
    # (d') circles round the estimate: the light share on each; the inner edge = the circle whose share jumps most
    # above the mean of the two next smaller circles
    yy, xx = np.mgrid[:h, :w]
    d = np.hypot(xx - cx, yy - cy)
    radii = np.arange(rEst - INNER_SEARCH - 2 * INNER_STEP, rEst + INNER_SEARCH + INNER_STEP / 2, INNER_STEP)
    share = []
    for r in radii:
        on = (np.abs(d - r) <= INNER_STEP / 2 + 0.25) & outerMask
        share.append(float(light[on].mean()) if on.any() else 0.0)
    jumps = [(share[i] - (share[i - 1] + share[i - 2]) / 2, float(radii[i])) for i in range(2, len(radii))]
    jump, rInner = max(jumps)
    # (e') further refinement of the inner edge (REFINE_INNER)
    refineLog = []
    rFirst = rInner
    if REFINE_INNER:
        tt = np.linspace(0, 2 * np.pi, REFINE_SAMPLES, endpoint=False)
        chosen = None
        for step in range(0, REFINE_INNER_STEPS + 1):
            rr_ = rInner + step
            xs_ = np.clip(np.round(cx + rr_ * np.cos(tt)).astype(int), 0, w - 1)
            ys_ = np.clip(np.round(cy + rr_ * np.sin(tt)).astype(int), 0, h - 1)
            vals = grey[ys_, xs_].astype(np.uint8)
            onOutline = outerMask[ys_, xs_]
            if onOutline.mean() < 0.5:                          # past the outline: stop
                break
            t_, _ = cv2.threshold(vals.reshape(-1, 1), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            lit = vals > t_
            changes = int(np.count_nonzero(lit != np.roll(lit, 1)))
            # the longest circular run of light
            if lit.all():
                run = len(lit)
            elif not lit.any():
                run = 0
            else:
                k0 = int(np.argmin(lit))                        # start just after a dark sample
                seq = np.roll(lit, -k0)
                best = cur = 0
                for v in seq:
                    cur = cur + 1 if v else 0
                    best = max(best, cur)
                run = best
            share = run / float(len(lit))
            refineLog.append((round(float(rr_), 1), int(t_), changes, round(share, 3)))
            if share >= REFINE_LIGHT_RUN:
                chosen = rr_
                break
        if chosen is not None:
            rInner = float(chosen)
    # (e) the ring: inside the outline, outside the inner edge
    ringMask = outerMask & (d >= rInner)
    out.update(rInnerJump=rFirst, refineLog=refineLog, refined=REFINE_INNER and rInner != rFirst)
    out.update(found=True, centroid=(cx, cy), rTips=rTips, rValleys=rValleys, rEstimate=rEst, rInner=rInner,
               jump=jump, otsu=float(otsu), adjust=float(adjust), threshold=thr, close=k, close2=k2, ringMask=ringMask, light=light,
               dark=ringMask & ~light)
    # (f) the dark share in the ring (and on the legs half)
    dark = ringMask & ~light
    ang = np.degrees(np.arctan2(yy - cy, xx - cx)) % 360
    out["darkShare"] = float(dark.sum() / max(int(ringMask.sum()), 1))
    if axis is not None:
        rel = np.abs(((ang - axis) + 180) % 360 - 180)
        half = ringMask & (rel <= 90)
        out["darkShareLegs"] = float((dark & half).sum() / max(int(half.sum()), 1))
    # (g) the ring laid flat (one column per degree, from the legs axis if known): a degree is dark when at least
    # DARK_COLUMN_SHARE of its ring pixels are dark; the dark length = dark degrees / 360 (legs half: / 180)
    start = 0.0 if axis is None else (axis + 180) % 360
    col = ((ang - start) % 360).astype(int)
    nRing = np.bincount(col[ringMask], minlength=360).astype(float)
    nDark = np.bincount(col[dark], minlength=360).astype(float)
    darkCol = (nRing > 0) & (nDark >= DARK_COLUMN_SHARE * np.maximum(nRing, 1))
    out["darkLength"] = float(darkCol.sum() / 360.0)
    out["polar"] = darkCol
    if axis is not None:
        out["darkLengthLegs"] = float(darkCol[90:270].sum() / 180.0)      # columns 90 - 270 = the legs half
    return out
