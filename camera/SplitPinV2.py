"""
SplitPinV2 - v2's washer geometry, head rules and v1's head oval for the split pin check v5.

Production copy (CHANGES 459) of test/machine2_dryrun/Study_SplitPin_Steps_NoColour_v2.py: the functions and values that
Study_SplitPin_Steps_NoColour_v5's split pin check uses, word for word (geometry() takes the washer outline as an argument where the study's v5 stands in for Study_Washer_SAM.processPicture). Used through camera/SplitPinV5.py
(CheckSplitPinAndWasher.checkSplitPinAndWasher since CHANGES 459).
"""
import cv2
import numpy as np
from camera.VisionConfig import vFloat, vInt, vList, vTuple

import camera.SplitPinLegsLength as LL
import camera.SplitPinLegsProfile as LP
import camera.SplitPinWasherSAM as S
from utils.ImageNormalisationWithMask import removeDotsHMT

# CHANGES 268 (Uddi 10:44, (a)): the pin head's end. The fixed axis has two ends; the legs end carries the blue marker.
# Blue paint (blurred B - max(G, R) >= HEAD_BLUE_MIN) is counted at each end (+- HEAD_BLUE_TOL deg, from
# HEAD_BLUE_BAND[0] inside to HEAD_BLUE_BAND[1] px past the washer outline): when one end has at least HEAD_BLUE_PX and
# HEAD_BLUE_RATIO x the other's, the legs are there and the head at the other end; otherwise the head as before (the
# larger bright, unsaturated blob past the outline, _legs_profile.findHead).
HEAD_BLUE_TOL = vInt("vision.splitpinandwasher.v5.v2.head.blue.tol", 25)
HEAD_BLUE_BAND = vTuple("vision.splitpinandwasher.v5.v2.head.blue.band", (-25, 30))
HEAD_BLUE_S_MIN = vInt("vision.splitpinandwasher.v5.v2.head.blue.s.min", 80)        # CHANGES 278; since 280 the saturation of any marker colour
PAINT_V_MIN = vInt("vision.splitpinandwasher.v5.v2.paint.v.min", 50)            # CHANGES 280
# CHANGES 293 (Uddi 12:42): the pipeline he built in utils/ImageProcessingGUI.py on region A, the same functions of
# utils/ImageNormalisationWithMask.py with his values, run as the GUI runs them - on the whole picture (RGB, 1280 x 720)
# with region A as the mask, so the Otsu blocks are the GUI's (block_width 0 = picture width / 12 = 107 px):
#   bilateral_filter_masked(d 5, sigmaColor 50, sigmaSpace 75), pixContrastNorm_masked(sx 10, sy 10, mindiff 30),
#   pixUnsharpMaskingGray_masked(halfwidth 5, fract 5.0), otsu_threshold_local_block_masked(block_height 50, block_width 0);
# then black dots removed with a hit-miss transform (leptonica pixHMT, `removeDotsHMT`).
GUI_D = vInt("vision.splitpinandwasher.v5.v2.gui.d", 5)
GUI_SC = vFloat("vision.splitpinandwasher.v5.v2.gui.sc", 50.0)
GUI_SS = vFloat("vision.splitpinandwasher.v5.v2.gui.ss", 75.0)
GUI_SX = vInt("vision.splitpinandwasher.v5.v2.gui.sx", 10)
GUI_SY = vInt("vision.splitpinandwasher.v5.v2.gui.sy", 10)
GUI_MINDIFF = vInt("vision.splitpinandwasher.v5.v2.gui.mindiff", 40)                          # CHANGES 299: mindiff 40
GUI_HALFWIDTH = vInt("vision.splitpinandwasher.v5.v2.gui.halfwidth", 5)
GUI_FRACT = vFloat("vision.splitpinandwasher.v5.v2.gui.fract", 5.0)
GUI_BLOCK_H = vInt("vision.splitpinandwasher.v5.v2.gui.block.h", 50)
GUI_BLOCK_W = vInt("vision.splitpinandwasher.v5.v2.gui.block.w", 0)
GUI_OTSU_PCT = vInt("vision.splitpinandwasher.v5.v2.gui.otsu.pct", 55)
GUI_RIM_DEPTH = vInt("vision.splitpinandwasher.v5.v2.gui.rim.depth", 5)
GUI_RIM_MODE = "per ray"
GUI_DOT_MAX = vInt("vision.splitpinandwasher.v5.v2.gui.dot.max", 3)
GUI_POLARITY = "dark = 1"
GUI_DEFAULTS = {}


def guiDefaults() -> dict:
    """The study's GUI_DEFAULTS from the values now in force."""
    return dict(gD=GUI_D, gSc=GUI_SC, gSs=GUI_SS, gSx=GUI_SX, gSy=GUI_SY, gMindiff=GUI_MINDIFF,
                gHalfwidth=GUI_HALFWIDTH, gFract=GUI_FRACT, gBlockH=GUI_BLOCK_H, gBlockW=GUI_BLOCK_W,
                gOtsuPct=GUI_OTSU_PCT, gRimDepth=GUI_RIM_DEPTH, gRimMode=GUI_RIM_MODE, gDotMax=GUI_DOT_MAX,
                gPolarity=GUI_POLARITY)


GUI_POLARITIES = ("dark = 1", "bright = 1")
# Inner edge of the split pin washer (CHANGES 254): from _legs_length.ring's circle outward, the first radius whose
# circle round the centroid is bright (grey above the ring's threshold) on at least INNER_BRIGHT_SHARE of its points
INNER_SEARCH_PX = vFloat("vision.splitpinandwasher.v5.v2.inner.search.px", 20.0)
INNER_STEP = vFloat("vision.splitpinandwasher.v5.v2.inner.step", 0.5)
INNER_RUN_FROM = vInt("vision.splitpinandwasher.v5.v2.inner.run.from", 12)
INNER_RUN_TO = vInt("vision.splitpinandwasher.v5.v2.inner.run.to", 16)
INNER_RUN_MIN_DROP = vFloat("vision.splitpinandwasher.v5.v2.inner.run.min.drop", 0.10)
INNER_RUN_MAX_D = vInt("vision.splitpinandwasher.v5.v2.inner.run.max.d", 30)


def longestRun(b: np.ndarray) -> int:
    """The longest run of True in a circular boolean array."""
    if b.all():
        return len(b)
    if not b.any():
        return 0
    k = int(np.argmin(b))                              # start the scan at a False: no run is cut by the wrap
    r = np.roll(b, -k)
    best = cur = 0
    for v in r:
        cur = cur + 1 if v else 0
        best = max(best, cur)
    return best


def otsu(vals) -> float:
    v = np.asarray(vals, np.uint8).reshape(-1, 1)
    if v.size == 0:
        return 0.0
    t, _ = cv2.threshold(v, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return float(t)


# CHANGES 278 (Uddi 20:21): the spindle's hole - and so the split pin - lies on a different axis on the two hubs: LH
# 116.7 / 296.7 deg (image angles, y down; _legs_profile.HEAD_AXIS, measured on the 19 Nov pictures), RH 64.5 / 244.5
# deg (read off Uddi's three RH pictures of 30 Nov: 64 - 67 deg). The side is chosen (window "Side", --side LH|RH;
# production can take it from the part); the head may be at either end of that axis (the 30 Nov RH pictures have both).
# Trying both axes on every picture was tried and dropped: the legs are bent up to ~50 deg off the axis, so splayed blue
# legs of an LH pin also fill the RH axis's end (19 Nov: 321 px at 64 deg vs 212 at 117), and the seal's blue cast was
# taken for paint at the other end.
PIN_AXIS_LH = vFloat("vision.splitpinandwasher.v5.v2.pin.axis.lh", 116.7)
PIN_AXIS_RH = vFloat("vision.splitpinandwasher.v5.v2.pin.axis.rh", 64.5)
PIN_AXES = {}


def refreshDerived() -> None:
    """PIN_AXES and GUI_DEFAULTS from the values now in force (a vision key re-read live; SplitPinV5.measure calls this)."""
    PIN_AXES.clear()
    PIN_AXES.update(LH=PIN_AXIS_LH, RH=PIN_AXIS_RH)
    GUI_DEFAULTS.clear()
    GUI_DEFAULTS.update(guiDefaults())


PIN_SIDE = {"side": "auto"}               # CHANGES 352: LH / RH / auto from --side (mandatory) and the window's Side box -
# Head or legs when the blue marker does not decide: the legs reach farther past the washer outline than the head's loop
# (30 Nov RH: legs ~26 - 33 px past, the loop ~6 - 11 px). Reach = the farthest bright, unsaturated pixel within
# +- HEAD_TOL deg of the end, up to HEAD_REACH_MAX px past the outline; decisive when the two reaches differ by
# HEAD_REACH_DIFF px or more; otherwise the larger bright blob is the head (as before).
HEAD_REACH_MAX = vInt("vision.splitpinandwasher.v5.v2.head.reach.max", 50)
HEAD_REACH_START = vInt("vision.splitpinandwasher.v5.v2.head.reach.start", 4)
# CHANGES 288 (Uddi 03:12): the head's rounded loop at each end of the side's axis (+- LOOP_TOL deg), in a band from
# LOOP_IN px inside the washer outline to LOOP_OUT px past it; "metal" = V >= LOOP_V_MIN and S <= LOOP_S_MAX.
#   eye  dark pixels of the band closed round by metal (not reaching the band's edge through dark pixels), 4 - 150 px
#        each, summed: the loop's eye where the loop lies on the dark seal
#   out  metal past the outline (2 .. LOOP_OUT px): what of the pin projects beyond the washer
# Head: the end with an eye >= LOOP_EYE_MIN px when the other has < LOOP_EYE_OTHER; else the only end projecting (out >=
# LOOP_OUT_MIN, the other <= LOOP_OUT_NONE: bent legs lie on the washer, the loop always shows past it); else, both
# projecting, the end with the smaller projection (the legs are longer than the loop); else the larger bright blob.
# Set on 28 of Uddi's unpainted RH pictures of 30 Nov, read by eye: 27 right with the side given (the old rules 23).
LOOP_TOL = vInt("vision.splitpinandwasher.v5.v2.loop.tol", 20)
LOOP_IN = vInt("vision.splitpinandwasher.v5.v2.loop.in", 8)
LOOP_OUT = vInt("vision.splitpinandwasher.v5.v2.loop.out", 25)
LOOP_V_MIN = vInt("vision.splitpinandwasher.v5.v2.loop.v.min", 110)
LOOP_S_MAX = vInt("vision.splitpinandwasher.v5.v2.loop.s.max", 110)
LOOP_EYE_MIN = vInt("vision.splitpinandwasher.v5.v2.loop.eye.min", 25)
LOOP_EYE_OTHER = vInt("vision.splitpinandwasher.v5.v2.loop.eye.other", 10)
LOOP_OUT_MIN = vInt("vision.splitpinandwasher.v5.v2.loop.out.min", 15)
LOOP_OUT_NONE = vInt("vision.splitpinandwasher.v5.v2.loop.out.none", 5)
LOOP_EYE_AREA = vTuple("vision.splitpinandwasher.v5.v2.loop.eye.area", (8, 150))   # CHANGES 289
LOOP_EYE_ELONG = vFloat("vision.splitpinandwasher.v5.v2.loop.eye.elong", 3.0)


def loopFeatures(crop, cc, fr, e) -> dict:
    """CHANGES 288: dict(eye, out) at the axis end e (deg)."""
    hsv = cv2.cvtColor(cv2.GaussianBlur(crop, (3, 3), 0), cv2.COLOR_BGR2HSV).astype(int)
    metal = (hsv[..., 2] >= LOOP_V_MIN) & (hsv[..., 1] <= LOOP_S_MAX)
    _, _, d, a = LP._polar(crop.shape, cc)
    past = d - np.asarray(fr)[np.clip(a.astype(int), 0, LP.NB - 1)]
    sec = LP._rel(a, e) <= LOOP_TOL
    band = (past >= -LOOP_IN) & (past <= LOOP_OUT) & sec
    dark = (band & ~metal).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(dark, connectivity=4)
    edge = band & ~(cv2.erode(band.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0)
    touching = set(np.unique(lab[edge & (dark > 0)]).tolist())
    # CHANGES 289: the eye = the largest closed dark patch that is roundish (elongation = sqrt of the ratio of the
    # pixel spread's two principal variances <= LOOP_EYE_ELONG). The loop's eye measured 1.3 - 1.9; the gap closed
    # between the two legs is long and thin (5 - 6) and had been summed in as an "eye" at the legs' end.
    eye = 0
    for k in range(1, n):
        ar = int(st[k, cv2.CC_STAT_AREA])
        if k in touching or not (LOOP_EYE_AREA[0] <= ar <= LOOP_EYE_AREA[1]):
            continue
        ys, xs = np.nonzero(lab == k)
        ev = np.sort(np.linalg.eigvalsh(np.cov(np.vstack([xs, ys]).astype(float))))
        if np.sqrt(ev[1] / max(ev[0], 1e-3)) <= LOOP_EYE_ELONG:
            eye = max(eye, ar)
    return dict(eye=eye, out=int((metal & sec & (past >= 2) & (past <= LOOP_OUT)).sum()))


def findHeadBlue(crop, cc, fr, side=None) -> dict:
    """CHANGES 268 (a), 278, 312: the head's end among the 4 ends of the two axes (side is not used since 312). Blue marker decides when one end has >= HEAD_BLUE_PX and
    >= HEAD_BLUE_RATIO x the other's (legs there); else the end whose bright pin reaches farther past the outline is the
    legs' end; else the larger bright blob past the outline is the head. dict(found, end, area, mask, side, how, perEnd)."""
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV).astype(int)
    bl = cv2.GaussianBlur(crop, (5, 5), 0).astype(int)
    _, _, d, a = LP._polar(crop.shape, cc)
    FR = fr[np.clip(a.astype(int), 0, LP.NB - 1)]
    rg = bl[..., 2] - bl[..., 1]
    metal = (hsv[..., 2] >= LP.HEAD_V_MIN) & (hsv[..., 1] <= LP.HEAD_S_MAX) & (rg < LP.RG_PAINT)
    cand = (d >= FR + LP.HEAD_BAND[0]) & (d <= FR + LP.HEAD_BAND[1]) & metal
    # CHANGES 280: any marker colour (blue, red, highlighter yellow / pink / green): paint = a saturated pixel (S >=
    # HEAD_BLUE_S_MIN, V >= PAINT_V_MIN) of any hue - the washer, the head and unpainted legs are unsaturated metal; the
    # washer / seal's blue cast of the 30 Nov pictures stays below (S 33 - 53). The legs' end = the end with clearly more
    # paint; a pin with no marker has none at either end and the reach rule decides.
    hsvB = cv2.cvtColor(cv2.GaussianBlur(crop, (5, 5), 0), cv2.COLOR_BGR2HSV)
    blue = (hsvB[..., 1] >= HEAD_BLUE_S_MIN) & (hsvB[..., 2] >= PAINT_V_MIN)
    pin = metal | blue                                  # CHANGES 280: painted legs count for the reach too
    band = (d >= FR + HEAD_BLUE_BAND[0]) & (d <= FR + HEAD_BLUE_BAND[1])
    past = d - FR
    # CHANGES 312 (Uddi, 2026-12-02): no side. The head rules are applied to the two ends of BOTH axes (LH 116.7 / 296.7,
    # RH 64.5 / 244.5 deg) and the axis whose rule is strongest is taken: the loop's eye, then only one end projects,
    # then the smaller projection, then the larger bright blob; within a rule the larger eye / projection / blob. No side
    # evidence step (CHANGES 281) and no LH default; the window's Side box and --side are gone.
    rank = {"eye": 0, "only": 1, "smaller": 2, "blob": 3}
    perAxis, perEnd = [], {}
    for side, ax in PIN_AXES.items():
        e0, e1 = round(ax % 360, 1), round((ax + 180) % 360, 1)
        info = {}
        for e in (e0, e1):
            sec = LP._rel(a, e) <= LP.HEAD_TOL
            n, lab, st, _ = cv2.connectedComponentsWithStats((cand & sec).astype(np.uint8), 8)
            k = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA])) if n > 1 else 0
            # reach: only bright pieces that start at the outline (touch it within HEAD_REACH_START px) - not the hub's
            # bright rings farther out
            nR, labR, _, _ = cv2.connectedComponentsWithStats((pin & sec & (past >= -3) & (past <= HEAD_REACH_MAX)).astype(np.uint8), 8)
            touch = np.unique(labR[(labR > 0) & (past <= HEAD_REACH_START)])
            reachPx = np.isin(labR, touch) & (past >= 0)
            info[e] = dict(blue=int((blue & band & (LP._rel(a, e) <= HEAD_BLUE_TOL)).sum()),
                           head=int(st[k, cv2.CC_STAT_AREA]) if k else 0, mask=(lab == k) if k else None,
                           reach=float(past[reachPx].max()) if reachPx.any() else 0.0)
            # CHANGES 288 (Uddi 03:12): no marker in this window, so no paint rule (it fired on reflections: 15 of 28
            # unpainted pictures). The head's rounded loop is looked for at both ends of the axis.
            info[e].update(loopFeatures(crop, cc, fr, e))
            perEnd[e] = dict(side=side, eye=info[e]["eye"], out=info[e]["out"], reach=info[e]["reach"], head=info[e]["head"])
        eyeHi, eyeLo = (e0, e1) if info[e0]["eye"] >= info[e1]["eye"] else (e1, e0)
        outHi, outLo = (e0, e1) if info[e0]["out"] >= info[e1]["out"] else (e1, e0)
        if info[eyeHi]["eye"] >= LOOP_EYE_MIN and info[eyeLo]["eye"] < LOOP_EYE_OTHER:
            head, key, strength, rule = eyeHi, "eye", info[eyeHi]["eye"], "the loop's eye (dark, closed round by the wire)"
        elif info[outHi]["out"] >= LOOP_OUT_MIN and info[outLo]["out"] <= LOOP_OUT_NONE:
            head, key, strength, rule = outHi, "only", info[outHi]["out"], "only this end projects past the outline (the legs lie on the washer)"
        elif info[outLo]["out"] >= LOOP_OUT_MIN:
            head, key, strength, rule = outLo, "smaller", info[outLo]["out"], "the smaller projection past the outline (the legs are longer than the loop)"
        else:
            head = e0 if info[e0]["head"] >= info[e1]["head"] else e1
            key, strength, rule = "blob", info[head]["head"], "the larger bright blob"
        perAxis.append(dict(side=side, e0=e0, e1=e1, end=head, key=key, strength=strength, rule=rule,
                            area=info[head]["head"], mask=info[head]["mask"]))
    best = min(perAxis, key=lambda x: (rank[x["key"]], -x["strength"], -x["area"]))
    legs = best["e1"] if best["end"] == best["e0"] else best["e0"]
    per = ", ".join(f"{e:.0f} ({v['side']}): eye {v['eye']} px, pin past the outline {v['out']} px" for e, v in perEnd.items())
    axes = "; ".join(f"{x['side']} axis: {x['rule']} at {x['end']:.0f} ({x['strength']})" for x in perAxis)
    out = dict(side=best["side"], perEnd=perEnd, end=best["end"], area=best["area"], mask=best["mask"], rule=best["key"],
               found=best["key"] != "blob" or best["area"] >= LP.HEAD_AREA_MIN,
               how=f"4 ends - {axes}. Taken: {best['side']} axis, {best['rule']}: head at {best['end']:.0f}, legs at "
                   f"{legs:.0f} ({per})")
    return out


# CHANGES 271 (Uddi 11:29): the scallop outline checked after it is drawn. Its radii round the washer centre (one per
# degree) are fitted over the whole 360 deg (robust least squares, harmonics OUTLINE_HARMONICS: offset, ellipse, the
# 12 scallops and their sharper corners). In windows of OUTLINE_WIN deg (+- 45) every OUTLINE_STEP deg (30) the outline
# is badly defined when the share of its degrees more than OUTLINE_RES px off the fit exceeds OUTLINE_SHARE, or their mean
# |residual| exceeds OUTLINE_MEAN. Only in such windows the degrees more than OUTLINE_RES px off (widened by
# OUTLINE_PAD deg each side) are replaced by the fit made without them; the rest of the outline is left as drawn.
OUTLINE_HARMONICS = vList("vision.splitpinandwasher.v5.v2.outline.harmonics", [1, 2, 12, 24, 36])
OUTLINE_WIN = vInt("vision.splitpinandwasher.v5.v2.outline.win", 90)
OUTLINE_STEP = vInt("vision.splitpinandwasher.v5.v2.outline.step", 15)
OUTLINE_RES = vFloat("vision.splitpinandwasher.v5.v2.outline.res", 3.0)
OUTLINE_SHARE = vFloat("vision.splitpinandwasher.v5.v2.outline.share", 0.20)
OUTLINE_MEAN = vFloat("vision.splitpinandwasher.v5.v2.outline.mean", 2.0)
OUTLINE_PAD = vInt("vision.splitpinandwasher.v5.v2.outline.pad", 1)
# CHANGES 276 (Uddi 13:00): windows every 15 deg (was 30); each replaced stretch grown on both sides while the drawn
# outline is more than OUTLINE_GROW px off the fit made without the stretch (the shoulders a 3 px cut left, e.g. 1.9 /
# 1.6 px steps at the ends), then OUTLINE_PAD deg more (was 3); the whole check repeated (up to OUTLINE_ROUNDS) on the
# fixed outline until a round replaces nothing.
OUTLINE_GROW = vFloat("vision.splitpinandwasher.v5.v2.outline.grow", 1.0)
OUTLINE_ROUNDS = vInt("vision.splitpinandwasher.v5.v2.outline.rounds", 3)
# CHANGES 277 (Uddi 13:57): the last step of the outline - the radii unwrapped onto the (angle, radius) plane, a curve
# fitted to them there, and that curve, wrapped back round the centre, is the final outline. The curve: a constant, the
# 1st and 2nd harmonics (the centre's offset, a slight oval) and the 12th, 24th, 36th and 48th (one scallop shape,
# repeated identically every 30 deg); fitted by robust least squares (degrees far off the curve lose their weight, so a
# bulge does not pull it).
OUTLINE_FINAL_HARMONICS = vList("vision.splitpinandwasher.v5.v2.outline.final.harmonics", [1, 2, 12, 24, 36, 48])
# CHANGES 279: the split pin washer has 12 scallops; the final curve's 12th-harmonic amplitude (about 1.4 px on a washer,
# 19 Nov 112449877; 0.34 px when the outline found was a plain circle) below this = no washer with its scallop pattern
WASHER_SCALLOP_MIN = vFloat("vision.splitpinandwasher.v5.v2.washer.scallop.min", 0.7)


def fitOutline(outline, cc) -> tuple:
    """CHANGES 277: (outline = the fitted curve all round, info)."""
    fr = np.asarray(outline["fr"], float)
    fit, w, coef = S.robustFit(fr.copy(), OUTLINE_FINAL_HARMONICS)
    if fit is None:
        return outline, dict(note="fit failed - outline left as it was")
    t = np.deg2rad(np.arange(len(fr)) + 0.5)
    pts = np.column_stack([cc[0] + fit * np.cos(t), cc[1] + fit * np.sin(t)])
    res = fr - fit
    out = dict(outline)
    out.update(pts=pts, fr=fit, frChecked=fr, frDrawn=outline.get("frDrawn", fr))
    info = dict(r0=float(coef["c"]), offset=float(np.hypot(coef["a1"], coef["b1"])),
                scallop=float(np.hypot(coef["a12"], coef["b12"])), rms=float(np.sqrt(np.mean(res[w] ** 2))) if w.any() else 0.0,
                maxRes=float(np.abs(res).max()), outliers=int((~w).sum()))
    return out, info


def checkOutline(outline, cc) -> tuple:
    """CHANGES 271, 276: up to OUTLINE_ROUNDS rounds of checkOutlineOnce. -> (outline, info of all rounds)."""
    info = dict(windows=[], fixed=[], maxRes=None, rounds=0)
    for _ in range(OUTLINE_ROUNDS):
        outline, one = checkOutlineOnce(outline, cc)
        info["rounds"] += 1
        if info["maxRes"] is None:
            info["maxRes"] = one["maxRes"]
        info["lastMaxRes"] = one["maxRes"]
        if one.get("note"):
            info["note"] = one["note"]
            break
        if not one["fixed"]:
            break
        info["windows"] += one["windows"]
        info["fixed"] += [(a, b, m, info["rounds"]) for a, b, m in one["fixed"]]
    return outline, info


def checkOutlineOnce(outline, cc) -> tuple:
    """CHANGES 271: (outline with the badly defined stretches replaced by the 360 deg fit, info dict)."""
    fr = np.asarray(outline["fr"], float)
    nb = len(fr)
    fit, _, _ = S.robustFit(fr.copy(), OUTLINE_HARMONICS)
    info = dict(windows=[], fixed=[], maxRes=0.0)
    if fit is None:
        info["note"] = "fit failed - outline left as drawn"
        return outline, info
    res = fr - fit
    info["maxRes"] = float(np.abs(res).max())
    off = np.abs(res) > OUTLINE_RES
    bad = np.zeros(nb, bool)
    for c0 in range(0, 360, OUTLINE_STEP):
        idx = np.arange(c0 - OUTLINE_WIN // 2, c0 + OUTLINE_WIN // 2) % nb
        share, mean = float(off[idx].mean()), float(np.abs(res[idx]).mean())
        if share > OUTLINE_SHARE or mean > OUTLINE_MEAN:
            info["windows"].append((c0, share, mean))
            bad[idx[off[idx]]] = True
    if not bad.any():
        return outline, info
    fit2 = None
    for _ in range(4):                                  # CHANGES 276: grow over the shoulders, refit, until stable
        r = fr.copy()
        r[bad] = np.nan
        fit2, _, _ = S.robustFit(r, OUTLINE_HARMONICS)
        if fit2 is None:
            info["note"] = "fit without the bad degrees failed - outline left as drawn"
            return outline, info
        off2 = np.abs(fr - fit2) > OUTLINE_GROW
        grown = bad.copy()
        while True:
            nxt = grown | ((np.roll(grown, 1) | np.roll(grown, -1)) & off2)
            if nxt.sum() == grown.sum():
                break
            grown = nxt
        if grown.sum() == bad.sum():
            break
        bad = grown
    pad = np.zeros(nb, bool)                            # then OUTLINE_PAD deg each side
    for k in range(-OUTLINE_PAD, OUTLINE_PAD + 1):
        pad |= np.roll(bad, k)
    bad = pad
    r = fr.copy()
    r[bad] = np.nan
    fit2, _, _ = S.robustFit(r, OUTLINE_HARMONICS)
    if fit2 is None:
        info["note"] = "fit without the bad degrees failed - outline left as drawn"
        return outline, info
    frNew = fr.copy()
    frNew[bad] = fit2[bad]
    pts = np.array(outline["pts"], float, copy=True)
    ang = np.degrees(np.arctan2(pts[:, 1] - cc[1], pts[:, 0] - cc[0])) % 360
    deg = np.clip(ang.astype(int), 0, nb - 1)
    sel = bad[deg]
    rr = np.interp(ang[sel], np.arange(nb) + 0.5, frNew, period=360)
    pts[sel, 0] = cc[0] + rr * np.cos(np.deg2rad(ang[sel]))
    pts[sel, 1] = cc[1] + rr * np.sin(np.deg2rad(ang[sel]))
    runs, start = [], None                              # the replaced stretches, for the text
    for i in range(nb + 1):
        b = bad[i % nb] if i < nb else False
        if b and start is None:
            start = i
        if not b and start is not None:
            runs.append((start, i - 1, float(np.abs(res[start:i]).max())))
            start = None
    if len(runs) > 1 and runs[0][0] == 0 and runs[-1][1] == nb - 1:     # a stretch across 0 deg
        runs = [(runs[-1][0], runs[0][1], max(runs[0][2], runs[-1][2]))] + runs[1:-1]
    info["fixed"] = runs
    out = dict(outline)
    out.update(pts=pts, fr=frNew, frDrawn=outline.get("frDrawn", fr),
               fixedDeg=bad | np.asarray(outline.get("fixedDeg", np.zeros(nb, bool))))
    return out, info


def geometry(name, label, model, washer, im):
    """Everything up to the two regions' axis: dict, or dict(note=...) when a step fails. im = the picture already read.
    washer = (r, g) - the washer's first outline as Study_Washer_SAM.processPicture gives it; in v5 (and here) made by
    SplitPinV5.washerGeometry from the three gammas' washer masks (the study passes it by standing in for processPicture)."""
    # CHANGES 266: the original picture (as read, at 1280 x 720), kept apart and read-only: every panel and every step
    # but A1's YOLO / MobileSAM works on it, and any code writing into it raises at once (the place it happens)
    r, g = washer
    im = cv2.resize(im, (1280, 720))
    im.flags.writeable = False
    out = dict(name=name, label=label, im=im, note="")
    if g is None or g.get("fo") is None:
        out["note"] = r.get("fail") or "no washer outline"
        return out
    x0, y0 = g["x0"], g["y0"]
    crop = im[y0:y0 + 2 * S.CROP_HALF, x0:x0 + 2 * S.CROP_HALF].copy()
    crop.flags.writeable = False                        # CHANGES 266: the original crop, read-only
    g["crop"] = crop
    R = LL.ring(g, None)
    if not R.get("found"):
        out["note"] = f"inner edge not found ({R.get('reason')})"
        return out
    cc = tuple(g["cc"])
    # CHANGES 254: the share of bright points on circles round the centroid, from ring's inner edge outward
    greyC = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    ang = np.deg2rad(np.arange(0, 360, 0.5))
    radii = np.arange(R["rInner"], R["rInner"] + INNER_SEARCH_PX + 1e-6, INNER_STEP)
    shares = []
    for rr in radii:
        xs = np.clip(np.round(R["centroid"][0] + rr * np.cos(ang)).astype(int), 0, crop.shape[1] - 1)
        ys = np.clip(np.round(R["centroid"][1] + rr * np.sin(ang)).astype(int), 0, crop.shape[0] - 1)
        shares.append(float((greyC[ys, xs] > R["threshold"]).mean()))
    innerProfile = (radii, np.array(shares), float(R["threshold"]))
    head0 = findHeadBlue(crop, cc, g["fo"])               # CHANGES 268 (a)
    rough = LP.roughLegs(crop, cc, g["fo"], R["rInner"], R["centroid"], (head0["end"] + 180) % 360) if head0["found"] else None
    outline = LP.refineOutline(crop, cc, g["fo"], rough)
    outline, outlineCheck = checkOutline(outline, cc)     # CHANGES 271: badly defined stretches fitted from the rest
    outline, outlineFit = fitOutline(outline, cc)         # CHANGES 277: last step - the fitted curve is the outline
    # CHANGES 279: no split pin washer with its 12 scallops -> said so, the picture not processed further
    sc = outlineFit.get("scallop")
    if sc is None or sc < WASHER_SCALLOP_MIN:
        out["note"] = ("no split pin washer with its scallop pattern found: " +
                       (f"scallop amplitude of the outline {sc:.2f} px < {WASHER_SCALLOP_MIN:.2f} (a washer gives about 1.4)"
                        if sc is not None else outlineFit.get("note", "outline fit failed")))
        out["outlineFit"] = outlineFit
        return out
    # CHANGES 255: longest bright run on circles round the scallop polygon's centroid, outermost scallop radius - d
    runProfile = None
    try:
        pts0 = np.asarray(outline["pts"], float)          # the scallop outline drawn (dark blue)
        mo = cv2.moments(pts0.astype(np.float32))
        mcx, mcy = mo["m10"] / mo["m00"], mo["m01"] / mo["m00"]
        rMax = float(np.hypot(pts0[:, 0] - mcx, pts0[:, 1] - mcy).max())
        ds = np.arange(0, INNER_RUN_MAX_D + 1)
        runs = []
        for d in ds:
            rr = rMax - d
            xs = np.clip(np.round(mcx + rr * np.cos(ang)).astype(int), 0, crop.shape[1] - 1)
            ys = np.clip(np.round(mcy + rr * np.sin(ang)).astype(int), 0, crop.shape[0] - 1)
            runs.append(longestRun(greyC[ys, xs] > R["threshold"]) / len(ang))
        runProfile = dict(cx=mcx, cy=mcy, rMax=rMax, d=ds, runs=np.array(runs))
    except Exception as e:
        runProfile = dict(error=str(e))
    head = findHeadBlue(crop, cc, outline["fr"])          # CHANGES 268 (a)
    out.update(innerProfile=innerProfile, runProfile=runProfile, outlineCheck=outlineCheck, outlineFit=outlineFit)
    out.update(crop=crop, x0=x0, y0=y0, cc=cc, rInner=R["rInner"], centroid=R["centroid"], outline=outline, head=head,
               axis=(head["end"] + 180) % 360)
    if not head["found"]:
        out["note"] = "no pin head (no split pin?) - the legs axis is taken opposite the end tried first"
    return out


def outerProfileRadius(angle: np.ndarray, rInner: float, n: float, e: float, w: float, so: float) -> np.ndarray:
    """Radius of region B's outer profile at image angle(s) in radians (0 = east, +pi/2 = south: image y points down)."""
    c, s = np.cos(angle), np.sin(angle)
    return rInner + c * c * np.where(c >= 0, e, w) + s * s * np.where(s >= 0, so, n)


def regions(geo, sector, fromPx, toPx, outer=None):
    """(region A, region B). Since CHANGES 241 both follow the drawn scallop outline itself (the polygon of
    outline["pts"]): A = inside it, B = outside it, from fromPx to toPx px from it (fromPx 0 = on the outline).
    outer = (n, e, w, s) (CHANGES 260): B's outer edge = the inner edge's circle + those px instead of toPx."""
    crop, cc = geo["crop"], geo["cc"]
    h, w = crop.shape[:2]
    yy, xx = np.mgrid[:h, :w]
    a = np.degrees(np.arctan2(yy - cc[1], xx - cc[0])) % 360
    rel = np.abs(((a - geo["axis"]) + 180) % 360 - 180)
    sec = rel <= sector
    inside = np.zeros((h, w), np.uint8)
    cv2.fillPoly(inside, [np.round(geo["outline"]["pts"]).astype(np.int32)], 1)
    dist = cv2.distanceTransform((1 - inside).astype(np.uint8), cv2.DIST_L2, 5)     # px from the outline, outside it
    ic = geo.get("innerCentre", geo["centroid"])           # CHANGES 255: the inner edge's own centre
    din = np.hypot(xx - ic[0], yy - ic[1])
    out = inside == 0
    rIn = geo.get("rInnerUsed", geo["rInner"])
    if outer is not None:                                   # CHANGES 260: the elliptical profile round the inner edge
        far = din <= outerProfileRadius(np.arctan2(yy - ic[1], xx - ic[0]), rIn, *outer)
    else:
        far = dist <= toPx
    return sec & (din >= rIn) & (inside == 1), sec & out & (dist > fromPx - 0.5) & far


# ---- CHANGES 301 (Uddi 17:28): the head by its oval loop over the two washers. Wire map = phase 1's seams over the
# whole split pin washer (dilated 3 x 3) OR plain Otsu's bright pixels on the plate washer (outside the scallop outline,
# up to HEAD_PLATE_PX past its largest radius). At each end of both pin axes an oval ring (long axis radial, sizes
# HEAD_OVAL_SIZES = semi-axes a x b px) is slid round the outline (radius outline - 12 .. + 25 px, +- 24 deg); score =
# the least covered of its four quarters (both rounded ends and both sides on wire - two straight legs leave the ends
# open) minus the share of its eye (0.35 x the oval) on wire. Head = the best end; found when it beats every other end
# by HEAD_OVAL_MARGIN. Measured on the 75 unpainted 30 Nov pictures with a washer (all RH; sandbox geometry): head end
# >= 0.56, other ends <= 0.50, margin >= 0.31 - 75 / 75 (the rules before: 64 / 75).
HEAD_OVAL_SIZES = ((8, 6), (9, 6.5), (10, 7), (11, 8))
HEAD_OVAL_DEG = vInt("vision.splitpinandwasher.v5.v2.head.oval.deg", 24)
HEAD_OVAL_DEG_STEP = vInt("vision.splitpinandwasher.v5.v2.head.oval.deg.step", 2)
HEAD_OVAL_R = vTuple("vision.splitpinandwasher.v5.v2.head.oval.r", (-12, 25))
HEAD_PLATE_PX = vInt("vision.splitpinandwasher.v5.v2.head.plate.px", 32)
HEAD_OVAL_MARGIN = vFloat("vision.splitpinandwasher.v5.v2.head.oval.margin", 0.20)
# CHANGES 314 (Uddi, 2026-12-02: LH heads in the south-west not found, north-east found): at the SW end of the LH axis
# the loop lies mostly ON the split pin washer, where the wire map holds only the seams beside the wire - the bright
# loop on the bright washer leaves little to fit an oval to (at NE it stands over the dark seal and is fitted well).
# The rules head sees it there (the loop's eye, or only this end projecting). So when the oval search finds no head
# (margin < HEAD_OVAL_MARGIN), the rules head is taken if it came from one of HEAD_RULES_FALLBACK - the decisive rules;
# "the smaller projection" and "the larger bright blob" never decide (on an NE picture the smaller projection pointed
# at the legs, and the oval put it right). Its oval (point C) = the oval search's best oval at that end.
HEAD_RULES_FALLBACK = ("eye", "only")
_OV_TH = np.linspace(0, 2 * np.pi, 64, endpoint=False)
_OV_Q = (((_OV_TH + np.pi / 4) % (2 * np.pi)) // (np.pi / 2)).astype(int)    # 0 / 2: the rounded ends, 1 / 3: the sides
_OV_EYE = _OV_TH[::5]


def headWireMap(geo, pa):
    """CHANGES 301: the wire map (bool, crop) - phase 1's seams over the whole washer OR plain Otsu bright on the plate."""
    crop = geo["crop"]
    grey = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    whole, _ = regions(geo, 180, 0, 0)                  # the split pin washer all round (sector +- 180)
    seams = runGuiPipeline(geo, whole, pa)["gmask"]
    inside = np.zeros(grey.shape, np.uint8)
    cv2.fillPoly(inside, [np.round(geo["outline"]["pts"]).astype(np.int32)], 1)
    yy, xx = np.mgrid[:grey.shape[0], :grey.shape[1]]
    d = np.hypot(xx - geo["cc"][0], yy - geo["cc"][1])
    plate = (inside == 0) & (d <= float(np.max(geo["outline"]["fr"])) + HEAD_PLATE_PX)
    t = otsu(grey[plate]) if plate.any() else 255.0
    return (plate & (grey > t)) | (cv2.dilate(seams.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0)


def headByOval(geo, pa, side="auto"):
    """CHANGES 301: dict(found, end, side, how, perEnd, oval=(cx, cy, a, b, e), score, margin, mask=None, area=0)."""
    wire = headWireMap(geo, pa).astype(np.float32)
    fr, cc = geo["outline"]["fr"], geo["cc"]
    sides = [side] if side in PIN_AXES else list(PIN_AXES)
    ends = [(sd, round((PIN_AXES[sd] + k) % 360, 1)) for sd in sides for k in (0, 180)]
    per = {}
    for sd, e in ends:
        ex, ey = np.cos(np.radians(e)), np.sin(np.radians(e))
        tx, ty = -ey, ex
        rOut = float(fr[int(round(e)) % len(fr)])
        cands = [(R, dl, a, b) for dl in np.arange(-HEAD_OVAL_DEG, HEAD_OVAL_DEG + 1, HEAD_OVAL_DEG_STEP)
                 for R in np.arange(rOut + HEAD_OVAL_R[0], rOut + HEAD_OVAL_R[1] + 1, 1.0) for a, b in HEAD_OVAL_SIZES]
        C = np.array(cands, np.float64)
        ad = np.radians(e + C[:, 1])
        cx, cy = cc[0] + C[:, 0] * np.cos(ad), cc[1] + C[:, 0] * np.sin(ad)
        u, v = C[:, 2:3] * np.cos(_OV_TH)[None], C[:, 3:4] * np.sin(_OV_TH)[None]
        rx, ry = cx[:, None] + u * ex + v * tx, cy[:, None] + u * ey + v * ty
        eu, ev = 0.35 * C[:, 2:3] * np.cos(_OV_EYE)[None], 0.35 * C[:, 3:4] * np.sin(_OV_EYE)[None]
        qx = np.hstack([cx[:, None], cx[:, None] + eu * ex + ev * tx])
        qy = np.hstack([cy[:, None], cy[:, None] + eu * ey + ev * ty])
        ring = cv2.remap(wire, rx.astype(np.float32), ry.astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT) > 0.5
        eye = cv2.remap(wire, qx.astype(np.float32), qy.astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT) > 0.5
        quart = np.stack([ring[:, _OV_Q == q].mean(axis=1) for q in range(4)], 1)
        score = quart.min(axis=1) - eye.mean(axis=1)
        k = int(np.argmax(score))
        per[e] = dict(side=sd, score=float(score[k]), oval=(float(cx[k]), float(cy[k]), float(C[k, 2]), float(C[k, 3]), e),
                      quarters=tuple(round(float(x), 2) for x in quart[k]), eye=round(float(eye[k].mean()), 2))
    best = max(per, key=lambda e: per[e]["score"])
    second = max((v["score"] for e, v in per.items() if e != best), default=0.0)
    margin = per[best]["score"] - second
    found = margin >= HEAD_OVAL_MARGIN
    txt = ", ".join(f"{e:.0f} ({v['side']}) {v['score']:.2f}" for e, v in sorted(per.items(), key=lambda t: -t[1]["score"]))
    return dict(found=found, end=best, side=per[best]["side"], score=per[best]["score"], margin=margin, oval=per[best]["oval"],
                perEnd=per, mask=None, area=0,
                how=(f"oval loop over the two washers (CHANGES 301): {per[best]['side']} head at {best:.0f} deg, score "
                     f"{per[best]['score']:.2f} (quarters {per[best]['quarters']}, eye {per[best]['eye']}), "
                     f"{margin:.2f} above the next end - " + ("found" if found else f"not found (margin < {HEAD_OVAL_MARGIN})")
                     + f"; all ends: {txt}"))


def headFromOvalOrRules(ho, rules):
    """CHANGES 314: the oval's head when it found one; else the rules head when it came from a decisive rule
    (HEAD_RULES_FALLBACK), with the oval search's best oval at that end; else the oval's (not found)."""
    if ho.get("found") or not (rules or {}).get("found") or rules.get("rule") not in HEAD_RULES_FALLBACK:
        return ho
    per = (ho.get("perEnd") or {}).get(rules["end"])
    if per is None:
        return ho
    return dict(ho, found=True, end=rules["end"], side=per["side"], score=per["score"], oval=per["oval"],
                how=(f"rules head at {rules['end']:.0f} deg ({rules['rule']}; CHANGES 314: the oval search found none - "
                     f"{ho.get('how', '')})"))


def removeShallowOuterBlobs(black, region, geo, minDepth):
    """CHANGES 296: black masks (8-connected) of region A that touch its outer edge (the scallop outline) and do not
    reach minDepth px from that edge towards the inner edge are not a leg - removed. Depth = the largest distance of
    the blob's pixels from the outline (inside it). Blobs not touching the outer edge are kept. minDepth 0 = off.
    -> (kept, removed)."""
    black = black.astype(bool)
    removed = np.zeros_like(black)
    if minDepth <= 0 or not black.any():
        return black, removed
    inside = np.zeros(black.shape, np.uint8)
    cv2.fillPoly(inside, [np.round(geo["outline"]["pts"]).astype(np.int32)], 1)
    dOut = cv2.distanceTransform(inside, cv2.DIST_L2, 5)      # px from the outline, inside it (1 on its first pixel)
    n, lab = cv2.connectedComponents(black.astype(np.uint8), connectivity=8)
    if n <= 1:
        return black, removed
    idx = lab.ravel()
    d = dOut.ravel()
    lo = np.full(n, np.inf)
    hi = np.zeros(n)
    np.minimum.at(lo, idx, d)
    np.maximum.at(hi, idx, d)
    drop = (lo <= 1.5) & (hi < float(minDepth))
    drop[0] = False
    removed = drop[lab]
    return black & ~removed, removed


RIM_RAY_PER_DEG = vInt("vision.splitpinandwasher.v5.v2.rim.ray.per.deg", 4)          # CHANGES 296: rays a degree for removeShallowOuterRuns (0.25 deg = 0.4 px at r 90)
EDGE_START_PX = vInt("vision.splitpinandwasher.v5.v2.edge.start.px", 2)      # CHANGES 299: a black run "touches" the edge when it starts at most this many px inside it


def removeShallowOuterRuns(black, region, geo, minDepth, edge="outer", startPx=EDGE_START_PX):
    """CHANGES 296: per ray instead of per blob - along every ray from region A's outer edge towards the inner edge's
    centre, the black run starting at the outer edge (its first pixel within 1 px of the edge) is removed when it is
    shorter than minDepth px. A leg crossing the washer gives long runs, the dark rim at the outer edge short ones -
    also where the rim and a leg's seam are one blob. minDepth 0 = off. -> (kept, removed).
    CHANGES 299: edge "outer" (from the scallop outline inward) or "inner" (from the inner edge outward); the run may
    start up to startPx px from the edge (the dark band need not begin on the region's last pixel)."""
    black = black.astype(bool)
    removed = np.zeros_like(black)
    if minDepth <= 0 or not black.any():
        return black, removed
    h, w = black.shape
    ic = tuple(float(v) for v in geo.get("innerCentre", geo["centroid"]))
    ys, xs = np.nonzero(region)
    rMax = int(np.ceil(np.hypot(xs - ic[0], ys - ic[1]).max())) + 3
    rows = 360 * RIM_RAY_PER_DEG
    flags = cv2.WARP_POLAR_LINEAR | cv2.INTER_NEAREST | cv2.WARP_FILL_OUTLIERS
    P_reg = cv2.warpPolar(region.astype(np.uint8), (rMax, rows), ic, rMax, flags) > 0
    P_blk = cv2.warpPolar(black.astype(np.uint8), (rMax, rows), ic, rMax, flags) > 0
    P_rem = np.zeros_like(P_blk)
    step = -1 if edge == "outer" else 1                 # walking direction from the edge into the region
    for k in np.nonzero(P_reg.any(axis=1))[0]:
        cols = np.nonzero(P_reg[k])[0]
        e = int(cols.max()) if edge == "outer" else int(cols.min())
        r = -1
        for o in range(int(startPx) + 1):               # the first black pixel within startPx of the edge
            c = e + step * o
            if 0 <= c < rMax and P_reg[k, c] and P_blk[k, c]:
                r = c
                break
        if r < 0:
            continue
        end = r
        while 0 <= end + step < rMax and P_reg[k, end + step] and P_blk[k, end + step]:
            end += step
        if abs(end - r) + 1 < float(minDepth):
            P_rem[k, min(r, end):max(r, end) + 1] = True
    back = cv2.warpPolar(P_rem.astype(np.uint8), (w, h), ic, rMax, flags | cv2.WARP_INVERSE_MAP) > 0
    removed = black & back
    return black & ~removed, removed


RIM_MODES = ("per ray", "per blob")      # CHANGES 296: removeShallowOuterRuns / removeShallowOuterBlobs


def runGuiPipeline(geo, region, p):
    """CHANGES 293: region A by Uddi's ImageProcessingGUI pipeline (whole picture, region A as the mask). -> dict of the
    steps' pictures (crop-sized) and the binary result in the crop."""
    from utils.ImageNormalisationWithMask import (bilateral_filter_masked as bil, pixContrastNorm_masked,
                                                  pixUnsharpMaskingGray_masked, otsu_threshold_local_block_masked)
    im, x0, y0 = geo["im"], geo["x0"], geo["y0"]
    h, w = region.shape
    full = np.zeros(im.shape[:2], bool)
    full[y0:y0 + h, x0:x0 + w] = region
    rgb = cv2.cvtColor(im, cv2.COLOR_BGR2RGB)                         # the GUI works on RGB pictures
    s1 = bil(rgb, full, d=int(p["gD"]), sigmaColor=float(p["gSc"]), sigmaSpace=float(p["gSs"]))
    s2 = pixContrastNorm_masked(s1, full, sx=int(p["gSx"]), sy=int(p["gSy"]), mindiff=int(p["gMindiff"]))
    s3 = pixUnsharpMaskingGray_masked(s2, full, halfwidth=int(p["gHalfwidth"]), fract=float(p["gFract"]))
    s4 = otsu_threshold_local_block_masked(s3, full, block_height=int(p["gBlockH"]), block_width=int(p["gBlockW"]),
                                           otsu_pct=float(p.get("gOtsuPct", 100.0)))    # CHANGES 295
    cut = lambda a: a[y0:y0 + h, x0:x0 + w]
    otsuBin = cut(s4) > 127
    black = region & ~otsuBin                                        # the black pixels of the Otsu picture in region A
    cleaned, removed = removeDotsHMT(black, int(p["gDotMax"]))       # CHANGES 297: dots first, then the outer edge
    rimFn = removeShallowOuterBlobs if p.get("gRimMode", RIM_MODES[0]) == "per blob" else removeShallowOuterRuns
    afterOut, outRemoved = rimFn(cleaned, region, geo, float(p.get("gRimDepth", 0)))   # CHANGES 296
    if rimFn is removeShallowOuterRuns:                 # CHANGES 299: the same at the inner edge (per ray)
        afterRim, inRemoved = removeShallowOuterRuns(afterOut, region, geo, float(p.get("gRimDepth", 0)), edge="inner")
    else:
        afterRim, inRemoved = afterOut, np.zeros_like(afterOut)
    rimRemoved = outRemoved | inRemoved
    mask = afterRim if p.get("gPolarity", GUI_POLARITIES[0]) == GUI_POLARITIES[0] else region & ~afterRim
    bw = int(p["gBlockW"]) if int(p["gBlockW"]) > 0 else max(3, int(round(im.shape[1] / 12.0)))
    bw += 1 - bw % 2
    return dict(gbil=cut(s1), gcontrast=cut(s2), gunsharp=cut(s3), gotsu=otsuBin, gblack=black, gremoved=removed,
                grimRemoved=rimRemoved, grim=afterRim, grimOut=outRemoved, grimIn=inRemoved,
                gcleaned=cleaned, gmask=mask & region, gBlockWUsed=bw, gBlockHUsed=int(p["gBlockH"]) + 1 - int(p["gBlockH"]) % 2)


refreshDerived()
