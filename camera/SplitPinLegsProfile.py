"""
SplitPinLegsProfile - the scallop outline refined, the rough legs and the polar helpers for the split pin check v5.

Production copy (CHANGES 459) of test/machine2_dryrun/_legs_profile.py: the functions and values that
Study_SplitPin_Steps_NoColour_v5's split pin check uses, word for word (the functions v2's geometry calls). Used through camera/SplitPinV5.py
(CheckSplitPinAndWasher.checkSplitPinAndWasher since CHANGES 459).
"""
import math

import cv2
import numpy as np
from camera.VisionConfig import vFloat, vInt, vTuple

NB = 360
T = np.deg2rad(np.arange(NB) + 0.5)
# 1. outer outline
SHIFT = vFloat("vision.splitpinandwasher.v5.outline.shift", 15.0)               # px either way along the normal
STEP = vFloat("vision.splitpinandwasher.v5.outline.step", 0.5)                 # px between the shifts tried
GAP = vFloat("vision.splitpinandwasher.v5.outline.gap", 2.0)                  # px inside / outside the curve where the grey is read
CONTRAST_MIN = vInt("vision.splitpinandwasher.v5.outline.contrast.min", 25)          # grey levels: a point is "bright inside, dark outside" from this
GOOD_SHARE = vFloat("vision.splitpinandwasher.v5.outline.good.share", 0.75)          # share of a scallop's points that must pass at its best shift
OBSCURED_SHARE = vFloat("vision.splitpinandwasher.v5.outline.obscured.share", 0.25)      # a scallop with more of its points than this on the rough legs is placed from its neighbours
BLEND = vInt("vision.splitpinandwasher.v5.outline.blend", 6)                  # deg from each corner over which a found scallop's shift goes to the corner's shift
CORNER_SEARCH = vInt("vision.splitpinandwasher.v5.outline.corner.search", 8)          # deg either side of an expected corner where the smallest radius is taken
HEAD_TOL = vInt("vision.splitpinandwasher.v5.outline.head.tol", 12)              # deg either side of each end
HEAD_BAND = vTuple("vision.splitpinandwasher.v5.outline.head.band", (4, 30))        # px past the outline
HEAD_V_MIN = vInt("vision.splitpinandwasher.v5.outline.head.v.min", 120)
HEAD_S_MAX = vInt("vision.splitpinandwasher.v5.outline.head.s.max", 100)
HEAD_AREA_MIN = vInt("vision.splitpinandwasher.v5.outline.head.area.min", 15)         # px
RG_PAINT = vInt("vision.splitpinandwasher.v5.outline.rg.paint", 10)              # R - G from which a pixel counts as paint
# 3. rough legs
ROUGH_SECTOR = vInt("vision.splitpinandwasher.v5.outline.rough.sector", 80)          # deg either side of the legs axis
ROUGH_REACH = vInt("vision.splitpinandwasher.v5.outline.rough.reach", 45)           # px past the outline
ROUGH_AREA_MIN = vInt("vision.splitpinandwasher.v5.outline.rough.area.min", 25)        # px


def _bilinear(img, x, y):
    return cv2.remap(img, x.astype(np.float32).reshape(1, -1), y.astype(np.float32).reshape(1, -1),
                     cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).ravel()


def _otsu(vals) -> float:
    v = np.clip(np.asarray(vals), 0, 255).astype(np.uint8).reshape(-1, 1)
    if v.size == 0:
        return 255.0
    t, _ = cv2.threshold(v, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return float(t)


def _polar(shape, cc):
    h, w = shape[:2]
    yy, xx = np.mgrid[:h, :w]
    d = np.hypot(xx - cc[0], yy - cc[1])
    a = np.degrees(np.arctan2(yy - cc[1], xx - cc[0])) % 360
    return yy, xx, d, a


def _rel(a, axis):
    return np.abs(((a - axis) + 180) % 360 - 180)


def corners(fo) -> list:
    """The 12 corners (valleys) of the fitted outline, as degree indices."""
    f = np.where(np.isfinite(fo), fo, np.nanmedian(fo))
    fs = np.convolve(np.r_[f[-5:], f, f[:5]], np.ones(5) / 5, "same")[5:-5]
    ph = math.atan2(np.sum(fs * np.sin(12 * T)), np.sum(fs * np.cos(12 * T)))
    v = []
    for k in range(12):
        a0 = (math.degrees((ph + math.pi) / 12) + 30 * k) % 360
        idx = [(int(a0) - CORNER_SEARCH + j) % NB for j in range(2 * CORNER_SEARCH + 1)]
        v.append(idx[int(np.argmin(fs[idx]))])
    return sorted(set(v))


def roughLegs(crop, cc, fr, rInner, centroid, legsAxis) -> np.ndarray:
    bl = cv2.GaussianBlur(crop, (5, 5), 0).astype(float)
    rg = bl[..., 2] - bl[..., 1]
    yy, xx, d, a = _polar(crop.shape, cc)
    FR = fr[np.clip(a.astype(int), 0, NB - 1)]
    din = np.hypot(xx - centroid[0], yy - centroid[1])
    roi = (_rel(a, legsAxis) <= ROUGH_SECTOR) & (din >= rInner) & (d <= FR + ROUGH_REACH)
    thr = max(_otsu(rg[roi]), RG_PAINT)
    m = cv2.morphologyEx((roi & (rg > thr)).astype(np.uint8), cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, 8)
    keep = np.zeros(m.shape, bool)
    for k in range(1, n):
        if st[k, cv2.CC_STAT_AREA] >= ROUGH_AREA_MIN:
            keep |= lab == k
    return keep


def refineOutline(crop, cc, fo, legsRough=None) -> dict:
    """Step 1. dict(pts (360 x 2, crop coordinates), fr (radii round cc), segs, corners, cornerShift, found (per deg))."""
    grey = cv2.GaussianBlur(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), (3, 3), 0).astype(np.float32)
    cx, cy = cc
    f = np.where(np.isfinite(fo), fo, np.nanmedian(fo))
    xs, ys = cx + f * np.cos(T), cy + f * np.sin(T)
    dx = np.gradient(np.r_[xs[-1], xs, xs[0]])[1:-1]
    dy = np.gradient(np.r_[ys[-1], ys, ys[0]])[1:-1]
    L = np.hypot(dx, dy) + 1e-9
    nx, ny = dy / L, -dx / L
    s_ = np.sign(nx * (xs - cx) + ny * (ys - cy))
    nx, ny = nx * s_, ny * s_
    onLegs = np.zeros(NB, bool)
    if legsRough is not None:
        lr = cv2.dilate(legsRough.astype(np.uint8), np.ones((5, 5), np.uint8))
        h, w = lr.shape
        onLegs = lr[np.clip(np.round(ys).astype(int), 0, h - 1), np.clip(np.round(xs).astype(int), 0, w - 1)] > 0
    V = corners(fo)
    n = len(V)
    shifts = np.arange(-SHIFT, SHIFT + STEP / 2, STEP)
    segs = []
    for i in range(n):
        a, b = V[i], V[(i + 1) % n]
        idx = np.arange(a, b if b > a else b + NB) % NB
        best = None
        for s in shifts:
            px, py = xs[idx] + s * nx[idx], ys[idx] + s * ny[idx]
            c = (_bilinear(grey, px - GAP * nx[idx], py - GAP * ny[idx])
                 - _bilinear(grey, px + GAP * nx[idx], py + GAP * ny[idx]))
            share = float(np.mean(c >= CONTRAST_MIN))
            score = share + float(np.median(c)) / 255.0
            if best is None or score > best[0]:
                best = (score, float(s), share, float(np.median(c)))
        obsc = float(onLegs[idx].mean())
        segs.append(dict(idx=idx, shift=best[1], share=best[2], contrast=best[3], obscured=obsc,
                         found=best[2] >= GOOD_SHARE and obsc <= OBSCURED_SHARE))
    cs = np.full(n, np.nan)
    for i in range(n):                                   # corner i = start of scallop i = end of scallop i - 1
        v = [segs[j % n]["shift"] for j in (i - 1, i) if segs[j % n]["found"]]
        if v:
            cs[i] = float(np.mean(v))
    if np.isnan(cs).all():
        cs[:] = 0.0
    filled = cs.copy()
    for i in range(n):
        if np.isnan(cs[i]):
            for k in range(1, n):
                l, r = cs[(i - k) % n], cs[(i + k) % n]
                if not (np.isnan(l) and np.isnan(r)):
                    filled[i] = float(np.nanmean([l, r]))
                    break
    cs = filled
    per = np.zeros(NB)
    found = np.zeros(NB, bool)
    for i, sg in enumerate(segs):
        idx = sg["idx"]
        m = len(idx)
        c0, c1 = cs[i], cs[(i + 1) % n]
        if sg["found"]:
            k = max(min(BLEND, m // 2), 1)
            sh = np.full(m, sg["shift"])
            sh = c0 + (sh - c0) * np.clip(np.arange(m) / k, 0, 1)
            sh = c1 + (sh - c1) * np.clip((m - 1 - np.arange(m)) / k, 0, 1)
        else:
            sh = c0 + (c1 - c0) * (np.arange(m) / max(m - 1, 1))
        per[idx] = sh
        found[idx] = sg["found"]
    pts = np.column_stack([xs + per * nx, ys + per * ny])
    # radii round cc per whole degree (for the region masks)
    ang = (np.degrees(np.arctan2(pts[:, 1] - cy, pts[:, 0] - cx)) % 360)
    rad = np.hypot(pts[:, 0] - cx, pts[:, 1] - cy)
    order = np.argsort(ang)
    fr = np.interp(np.arange(NB) + 0.5, ang[order], rad[order], period=360)
    return dict(pts=pts, fr=fr, segs=segs, corners=V, cornerShift=cs, found=found)
