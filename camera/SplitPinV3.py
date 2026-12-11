"""
SplitPinV3 - v3's ring steps, inner profile, prompts and head rules for the split pin check v5.

Production copy (CHANGES 459) of test/machine2_dryrun/Study_SplitPin_Steps_NoColour_v3.py: the functions and values that
Study_SplitPin_Steps_NoColour_v5's split pin check uses, word for word (removePepperHMT is v5's stand-in: v3's hit-miss Sels are not used by v5). Used through camera/SplitPinV5.py
(CheckSplitPinAndWasher.checkSplitPinAndWasher since CHANGES 459).
"""
import time

import cv2
import numpy as np
from camera.VisionConfig import vFloat, vInt

import camera.SplitPinV2 as V2

CIRCLE_R = vInt("vision.splitpinandwasher.v5.v3.circle.r", 60)                    # b) the circle round the washer's centre, px
OPEN_K = vInt("vision.splitpinandwasher.v5.v3.open.k", 13)                      # (1) the open's circular kernel, px
PEPPER_MAX_PX = 7                # (2) black spots of up to this many px in total cleared by the hit-miss Sels (5 until CHANGES 420)
NEG_STEP_DEG = vInt("vision.splitpinandwasher.v5.v3.neg.step.deg", 10)                # (3) a negative prompt on the plate washer every so many degrees round the centre (30 in 420)
POS_DEPTH_PX = vFloat("vision.splitpinandwasher.v5.v3.pos.depth.px", 2.0)               # (3) the positive prompts round a black piece: this far in from its edge
POS_SPACING_PX = vFloat("vision.splitpinandwasher.v5.v3.pos.spacing.px", 4.0)             # (3) ... each at least this far from every positive prompt kept before it
NEG_OUTER_PX = vInt("vision.splitpinandwasher.v5.v3.neg.outer.px", 0)                 # (3) negative prompts also this far outside the circle (the seal); 0 = none (CHANGES 422:
                                 #     tried at 10 on the 30 Nov pictures - the kept masks spread further onto the seal)
BG_TILE = 40                     # (4) background normalisation tiles (sx = sy), CHANGES 424
MASK_AREA_MIN = 20   # (7) automatic masks kept by area, px (250 in 425; 800 since CHANGES 426, Uddi:
MASK_AREA_MAX = 800
GEN_POINTS_PER_SIDE = 32         # (7) the generator's grid (its grid points when the YOLO boxes give under 5 masks)
GEN_YOLO_CONF = 0.05   # (7) the YOLO boxes' conf / IoU (CHANGES 428, Uddi 09:38; 0.10 / 0.85 before)
GEN_YOLO_IOU = 0.90
# (11) CHANGES 428: the pin head confirmed - a head-side candidate (each head-side shortlisted mask, and their union when
# several) passes all of: broadly elliptical (IoU with its moment ellipse), its major OR minor axis along the pin axis,
# its centre in the head's direction from the washer's centre, its pixels about evenly split by the line washer centre ->
# its centre, and close to / touching the spindle (the washer's inner profile, CHANGES 429)
HEAD_ELL_IOU_MIN = 0.70          # IoU of the mask with the ellipse of the same second moments, at least
HEAD_AXIS_TOL_DEG = vFloat("vision.splitpinandwasher.v5.v3.head.axis.tol.deg", 20.0)         # the major or the minor axis within this of the pin axis
HEAD_DIR_TOL_DEG = vFloat("vision.splitpinandwasher.v5.v3.head.dir.tol.deg", 30.0)          # the oval's centre within this of the head direction (washer centre -> head)
HEAD_BALANCE_MIN = vFloat("vision.splitpinandwasher.v5.v3.head.balance.min", 0.60)          # the smaller / the larger pixel count on the two sides of the line centre -> oval centre
HEAD_GAP_MAX_PX = vFloat("vision.splitpinandwasher.v5.v3.head.gap.max.px", 3.0)            # the mask's nearest pixel at most this far from the spindle = the washer's inner profile
                                 # (0 = touching; CHANGES 429, Uddi 10:19 - the outer profile in 428)
HEAD_ASPECT_MAX = vFloat("vision.splitpinandwasher.v5.v3.head.aspect.max", 2.5)            # CHANGES 430: the head's oval at most this long for its width (the legs are long, thin)
# CHANGES 431 (Uddi 10:36): among the candidates passing every rule, the one whose line oval centre -> washer centre lies
# closest to the side's fixed head line wins, if significantly closer (by HEAD_LINE_SIG_DEG); those within that margin of
# the closest: the smallest aspect (long / short) wins, among those whose oval area (pi a b) >= HEAD_OVAL_AREA_MIN
HEAD_LINE_LH_DEG = vFloat("vision.splitpinandwasher.v5.v3.head.line.lh.deg", 116.7)   # the desired line per side (image deg, y down, modulo 180 - the head may
HEAD_LINE_RH_DEG = vFloat("vision.splitpinandwasher.v5.v3.head.line.rh.deg", 64.5)
                                                  # be at either end; = v2's PIN_AXES); side auto: the pieces' axis
HEAD_LINE_SIG_DEG = vFloat("vision.splitpinandwasher.v5.v3.head.line.sig.deg", 5.0)          # "significantly" closer: by at least this many degrees
HEAD_OVAL_AREA_MIN = vFloat("vision.splitpinandwasher.v5.v3.head.oval.area.min", 50.0)        # px; an oval below this does not take part in the aspect tie-break
# CHANGES 435 (Uddi 23:28; the 30 Nov 16:48:15.950 picture: the head's teardrop scored ellipse IoU 0.62 - 0.67 and failed)
HEAD_SOLIDITY_MIN = 0.75         # (1) (0.85 in 435; 0.75 since CHANGES 436 - good head 0.84, partial masks 0.62) replaces the ellipse IoU rule: mask area / its convex hull's area, at least (a teardrop
                                 #     is convex; a hollow or partial mask is not)
# CHANGES 438 (Uddi 00:07): the solidity rule scrapped - SAM outlines the eye's wire, and whether the hole inside it is in the
# mask changes the solidity (a good head 0.66 - 0.84). Now the head's OUTER PROFILE (the mask's outer contour, filled -
# the eye's hole included) is measured: its area / the area of its oval (same second moments), within these limits; the
# oval, aspect, axis, direction, balance and line are all taken from that filled outer profile
HEAD_FILL_MIN = vFloat("vision.splitpinandwasher.v5.v3.head.fill.min", 0.85)   # a filled ellipse 1.00, a teardrop ~0.95, a rectangle 0.955; an open C / sliver less
HEAD_FILL_MAX = vFloat("vision.splitpinandwasher.v5.v3.head.fill.max", 1.15)
LEG_ASPECT_MIN = vFloat("vision.splitpinandwasher.v5.v3.leg.aspect.min", 3.5)             # (2) (4.0 in 435; 3.5 since CHANGES 436 - legs lying together as one mask: 3.8) a leg mask: oval at least this long for its width, touching the spindle (head gap rule)
LEG_SPREAD_DEG = vFloat("vision.splitpinandwasher.v5.v3.leg.spread.deg", 15.0)            # (2) two leg masks at one end whose long axes differ by at least this = the legs' V
DISC_R = 80                      # (4) CHANGES 425: the disc round the washer's centre the masks are made on (outside 0)
POINT_TOL = 0                    # (8) a mask holds a positive prompt when the prompt is within this many px of it
SAM_INPUTS = ("original", "bilateral per channel (5, 50, 75)", "grey + bilateral (5, 50, 75)")   # (4) CHANGES 423
NEG_CLEAR_PX = vInt("vision.splitpinandwasher.v5.v3.neg.clear.px", 6)                 # (3) ... only where no black piece of (2) is within this distance
SAM_MODES = ("per black piece", "all prompts, one call")
WASHER_SHARE_MAX = 0.25          # (4) per piece: a mask covering more of the washer mask than this is the washer, not the pin
INNER_SHARE_MAX = 0.10           # (4) per piece: ... or more of the area inside the inner profile (the nut / spindle) than this
SAM_SCORE_MIN = 0.50             # (4) per piece: masks scored under this not kept
OPEN_ON = ("the white opens (black grows)", "the black opens (white grows)")
# CHANGES 455: what one thin mask at one end, without a V, decides: v3 (default here) - that end is the legs' end and only
# the other end's masks are head candidates; v4 - the masks of both ends are judged (pickHead chooses)
LEGS_SINGLE = ("decides the legs' end", "both ends judged")
def currentDefaults() -> dict:
    """The window's second row (CHANGES 422) from the values now in force."""
    return {"openOn": OPEN_ON[0], "circleR": CIRCLE_R, "openK": OPEN_K, "pepperMax": PEPPER_MAX_PX, "negStep": NEG_STEP_DEG,
            "negClear": NEG_CLEAR_PX, "negOuter": NEG_OUTER_PX, "posSpacing": POS_SPACING_PX, "posDepth": POS_DEPTH_PX, "samMode": SAM_MODES[0], "samInput": SAM_INPUTS[2],
            "bgTile": BG_TILE, "discR": DISC_R, "areaMin": MASK_AREA_MIN, "areaMax": MASK_AREA_MAX, "pointsPerSide": GEN_POINTS_PER_SIDE,
            "yoloConf": GEN_YOLO_CONF, "yoloIou": GEN_YOLO_IOU, "pointTol": POINT_TOL,
            "headIou": HEAD_ELL_IOU_MIN, "headSolid": HEAD_SOLIDITY_MIN, "headFillMin": HEAD_FILL_MIN, "headFillMax": HEAD_FILL_MAX, "legAspect": LEG_ASPECT_MIN,
            "legSpread": LEG_SPREAD_DEG, "headAxisTol": HEAD_AXIS_TOL_DEG, "headDirTol": HEAD_DIR_TOL_DEG,
            "headBalance": HEAD_BALANCE_MIN, "headGap": HEAD_GAP_MAX_PX, "headAspect": HEAD_ASPECT_MAX,
            "headLineLH": HEAD_LINE_LH_DEG, "headLineRH": HEAD_LINE_RH_DEG, "headLineSig": HEAD_LINE_SIG_DEG,
            "headOvalMin": HEAD_OVAL_AREA_MIN, "legsSingle": LEGS_SINGLE[0],
            "washerShare": WASHER_SHARE_MAX, "innerShare": INNER_SHARE_MAX, "scoreMin": SAM_SCORE_MIN}


DEFAULTS = currentDefaults()
OPTIONS = dict(DEFAULTS)               # the window's second row (CHANGES 422)


def removePepperHMT(black):
    """(2) black (bool) -> (cleaned, removed). In v5 v3's hit-miss is not run here (Study_SplitPin_Steps_NoColour_v5.ringSteps
    stands this in by (black.copy(), nothing removed)); the black spots of up to pepperMax px are cleared afterwards by
    8-connected components (= the pixHMT with every Sel) - SplitPinV5.ringSteps."""
    return black.copy(), np.zeros_like(black)


def prompts(geo, res):
    """(3) dict(pos, neg, negPlate, negWasher): points (x, y) in the crop."""
    cleanedBlack = (res["cleaned"] == 0) & res["ring"]
    pos = []
    n, lab, st, _ = cv2.connectedComponentsWithStats(cleanedBlack.astype(np.uint8), 8)
    dist = cv2.distanceTransform(np.pad(cleanedBlack, 1).astype(np.uint8), cv2.DIST_L2, 5)[1:-1, 1:-1]
    spacing, depth = float(OPTIONS["posSpacing"]), float(OPTIONS["posDepth"])
    for q in range(1, n):
        d = np.where(lab == q, dist, -1)
        y, x = np.unravel_index(int(np.argmax(d)), d.shape)
        kept = [(float(x), float(y))]                                         # the innermost point first
        dIn = min(depth, float(d.max()))                                      # a piece thinner than 2 x depth: its middle line
        band = (lab == q) & (np.abs(dist - dIn) <= 0.5) if dIn > 1.0 else (lab == q)
        cs, _ = cv2.findContours(((lab == q) & (dist >= dIn - 0.5)).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        cand = [(float(c[0][0]), float(c[0][1])) for cnt in cs for c in cnt]     # walked round the piece, in order
        cand = [c for c in cand if band[int(c[1]), int(c[0])]] or cand
        for cx_, cy_ in cand:
            if all(np.hypot(cx_ - a, cy_ - b) >= spacing for a, b in kept) and \
                    all(np.hypot(cx_ - a, cy_ - b) >= spacing for a, b, *_ in pos):
                kept.append((cx_, cy_))
        pos += [(a, b, int(st[q, cv2.CC_STAT_AREA]), q) for a, b in kept]
    clear = cv2.distanceTransform((~cleanedBlack).astype(np.uint8), cv2.DIST_L2, 5)
    cx, cy = res["centre"]
    h, w = cleanedBlack.shape
    R = float(OPTIONS["circleR"])
    rs = np.arange(0, R + 0.01, 0.5)
    negPlate, negWasher, skipped = [], [], []
    for deg in np.arange(0, 360, float(OPTIONS["negStep"])):
        c, s_ = np.cos(np.deg2rad(deg)), np.sin(np.deg2rad(deg))
        xs = np.clip(np.round(cx + rs * c).astype(int), 0, w - 1)
        ys = np.clip(np.round(cy + rs * s_).astype(int), 0, h - 1)
        inOuter = res["insideOuter"][ys, xs]
        rOut = float(rs[inOuter].max()) if inOuter.any() else 0.0
        r = (rOut + R) / 2
        px, py = cx + r * c, cy + r * s_
        if clear[int(round(py)), int(round(px))] < float(OPTIONS["negClear"]):
            skipped.append(float(deg))
            continue
        negPlate.append((float(px), float(py), float(deg)))
        onWasher = res["washer"][ys, xs]
        if onWasher.any():
            rw = float(rs[onWasher].mean())
            negWasher.append((float(cx + rw * c), float(cy + rw * s_), float(deg)))
    # CHANGES 422: negative prompts on the seal / dark rings just outside the circle (MobileSAM's masks spread there on
    # the 30 Nov unpainted pictures), on the same angles, none on an angle skipped near black or next to it (the pin goes
    # on outward there)
    negOuter = []
    if float(OPTIONS["negOuter"]) > 0:
        step = float(OPTIONS["negStep"])
        ro = R + float(OPTIONS["negOuter"])
        for _, _, deg in negPlate:
            if any(abs((deg - sd + 180) % 360 - 180) <= step + 1e-6 for sd in skipped):
                continue
            px, py = cx + ro * np.cos(np.deg2rad(deg)), cy + ro * np.sin(np.deg2rad(deg))
            if 0 <= px < w and 0 <= py < h:
                negOuter.append((float(px), float(py), float(deg)))
    return dict(pos=pos, negPlate=negPlate, negWasher=negWasher, negOuter=negOuter, skipped=skipped, pieceLab=lab)


def _gam(m):
    return "/".join(f"{g:g}" for g in m.get("gammas", [m.get("gamma")]))


def _angDiff180(a, b):
    """Difference of two axis directions (deg, modulo 180), 0 - 90."""
    d = abs((a - b) % 180.0)
    return min(d, 180.0 - d)


def headMetrics(mask, res, sides, gapMap):
    """CHANGES 428: the figures that say whether a mask is the pin head (see HEAD_* above). CHANGES 438: measured on the
    mask's outer profile, filled (the eye's hole inside it counted)."""
    rawArea = int(mask.sum())
    outline, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    m8 = np.zeros(mask.shape, np.uint8)
    cv2.drawContours(m8, outline, -1, 1, -1)
    mask = m8 > 0
    mo = cv2.moments(m8, binaryImage=True)
    if mo["m00"] < 5:
        return None
    ex, ey = mo["m10"] / mo["m00"], mo["m01"] / mo["m00"]
    mu20, mu02, mu11 = mo["mu20"] / mo["m00"], mo["mu02"] / mo["m00"], mo["mu11"] / mo["m00"]
    common, diff = (mu20 + mu02) / 2, np.sqrt(((mu20 - mu02) / 2) ** 2 + mu11 ** 2)
    a, b = 2 * np.sqrt(max(common + diff, 1e-9)), 2 * np.sqrt(max(common - diff, 1e-9))   # semi-axes of the same moments
    theta = float(np.degrees(0.5 * np.arctan2(2 * mu11, mu20 - mu02)) % 180)             # the major axis, image deg
    ell = np.zeros_like(m8)
    cv2.ellipse(ell, (int(round(ex)), int(round(ey))), (max(int(round(a)), 1), max(int(round(b)), 1)), theta, 0, 360, 1, -1)
    inter, union = int((ell.astype(bool) & mask).sum()), int((ell.astype(bool) | mask).sum())
    # CHANGES 435 (1): solidity = pixel area / convex hull's area; the hull through the pixel centres is short of the pixel
    # area by about half its perimeter + 1 (Pick), so that is added back (a filled rectangle / disc -> 1.0)
    hull = cv2.convexHull(cv2.findNonZero(m8))
    hullArea = cv2.contourArea(hull) + cv2.arcLength(hull, True) / 2 + 1
    solidity = min(1.0, mo["m00"] / max(hullArea, 1.0))
    cx, cy = res["centre"]
    dMajor = _angDiff180(theta, sides["axis"])
    along = "major" if dMajor <= 45 else "minor"
    dAxis = dMajor if along == "major" else 90.0 - dMajor
    dirDeg = float(np.degrees(np.arctan2(ey - cy, ex - cx)) % 360)
    dDir = _angDiff180(dirDeg, sides["axis"])      # CHANGES 432: either end of the axis (the head's end is not known yet)
    ys, xs = np.nonzero(mask)
    cross = (ex - cx) * (ys - cy) - (ey - cy) * (xs - cx)
    nL, nR = int((cross > 0).sum()), int((cross < 0).sum())
    side = V2.PIN_SIDE.get("side", "auto")
    line = float(OPTIONS["headLineLH"] if side == "LH" else OPTIONS["headLineRH"] if side == "RH" else sides["axis"])
    return dict(line=line, dLine=_angDiff180(dirDeg, line), ovalArea=float(np.pi * a * b), solidity=float(solidity),
                fill=float(mo["m00"] / max(np.pi * a * b, 1e-6)), rawArea=rawArea, outline=outline,
                cx=ex, cy=ey, a=float(a), b=float(b), theta=theta, ellIou=inter / max(union, 1), along=along, dAxis=dAxis,
                dirDeg=dirDeg, dDir=dDir, balance=min(nL, nR) / max(nL, nR, 1), gap=float(gapMap[mask].min()), area=int(mask.sum()))


def confirmHead(res):
    """Is the pin head among the masks? (428; 432: both ends; CHANGES 435, Uddi 23:28: solidity instead of ellipse IoU,
    the legs found from the masks.) Every shortlisted mask is measured (headMetrics). Leg masks: aspect >= legAspect and
    touching the spindle (gap <= headGap). The legs' end = the end with a V (two leg masks whose long axes differ by >=
    legSpread deg) when only one end has one, else the only end with leg masks; none -> unknown. Head candidates = the masks
    of the other end (both ends when unknown) and per such end their union; confirmed = one passes every rule; pickHead
    chooses among those passing. compactThere = a single mask of those ends passes the aspect rule (the retry needs none)."""
    sides = res.get("sides") or {}
    out = dict(confirmed=False, cands=[], best=None, note="", legsEnd=None, legs=[], legsHow="", compactThere=False)
    if sides.get("axis") is None:
        out["note"] = "no pin axis (no black piece)"
        return out
    masks = res.get("shortlist", [])
    if not masks:
        out["note"] = "no mask in the shortlist"
        return out
    gapMap = cv2.distanceTransform((~res["insideInner"]).astype(np.uint8), cv2.DIST_L2, 5)   # to the spindle (inner profile)
    cx, cy = res["centre"]
    u_ = (np.cos(np.radians(sides["axis"])), np.sin(np.radians(sides["axis"])))
    endDeg = lambda sgn: (sides["axis"] if sgn > 0 else sides["axis"] + 180) % 360
    measured = []
    for i, m in enumerate(masks):
        mt = headMetrics(m["mask"], res, sides, gapMap)
        if mt is None:
            continue
        sgn = 1 if (mt["cx"] - cx) * u_[0] + (mt["cy"] - cy) * u_[1] >= 0 else -1
        mt.update(sgn=sgn, mask=m["mask"], aspect=mt["a"] / max(mt["b"], 1e-6),
                  name=f"mask {i + 1} (gamma {_gam(m)}{', retry' if m.get('extra') else ''}) at the {endDeg(sgn):.0f} deg end")
        measured.append(mt)
    # (2) the legs from the masks
    legs = {sg: [mt for mt in measured if mt["sgn"] == sg and mt["aspect"] >= float(OPTIONS["legAspect"])
                 and mt["gap"] <= float(OPTIONS["headGap"])] for sg in (1, -1)}
    spread = {sg: max((_angDiff180(p_["theta"], q_["theta"]) for k_, p_ in enumerate(L) for q_ in L[k_ + 1:]), default=0.0)
              for sg, L in legs.items()}
    vee = {sg: len(legs[sg]) >= 2 and spread[sg] >= float(OPTIONS["legSpread"]) for sg in (1, -1)}
    if vee[1] != vee[-1]:
        le = 1 if vee[1] else -1
        out["legsHow"] = f"a V of {len(legs[le])} thin masks, {spread[le]:.0f} deg apart"
    elif not vee[1] and bool(legs[1]) != bool(legs[-1]):
        le = 1 if legs[1] else -1
        out["legsHow"] = f"{len(legs[le])} thin mask(s) only at that end (no V)"
    else:
        le = None
        out["legsHow"] = ("a V at both ends" if vee[1] else "thin masks at both ends" if legs[1] else "no thin mask") + " - legs not known"
    out["legsEnd"], out["legs"] = le, (legs[le] if le else [])
    out["legsDeg"] = endDeg(le) if le else None
    ends = [-le] if le else [1, -1]
    # CHANGES 455 (28 Nov 16:24:25, Uddi 20:26): one thin mask touching the spindle at one end is weak evidence of the
    # legs (it can be the pin's shank or a nut tooth beside the head) - with "both ends judged" the head is looked for at
    # both ends; a V still decides
    if le and not vee[le] and OPTIONS.get("legsSingle", LEGS_SINGLE[0]) == LEGS_SINGLE[1]:
        ends = [1, -1]
        out["legsHow"] += " - weak: both ends judged"
    cands = [mt for mt in measured if mt["sgn"] in ends and not any(mt is l_ for l_ in out["legs"])]
    for sg in ends:
        ms = [mt for mt in cands if mt["sgn"] == sg]
        if len(ms) > 1:
            un = np.zeros_like(ms[0]["mask"])
            for mt in ms:
                un |= mt["mask"]
            mt = headMetrics(un, res, sides, gapMap)
            if mt is not None:
                mt.update(sgn=sg, mask=un, aspect=mt["a"] / max(mt["b"], 1e-6), union=True,
                          name=f"union of the {len(ms)} masks at the {endDeg(sg):.0f} deg end")
                cands.append(mt)
    for mt in cands:
        checks = dict(fill=float(OPTIONS["headFillMin"]) <= mt["fill"] <= float(OPTIONS["headFillMax"]),
                      compact=mt["aspect"] <= float(OPTIONS["headAspect"]),
                      axis=mt["dAxis"] <= float(OPTIONS["headAxisTol"]),
                      direction=mt["dDir"] <= float(OPTIONS["headDirTol"]),
                      balance=mt["balance"] >= float(OPTIONS["headBalance"]),
                      touching=mt["gap"] <= float(OPTIONS["headGap"]))
        out["cands"].append(dict(mt, checks=checks, ok=all(checks.values())))
    out["compactThere"] = any(c["checks"]["compact"] for c in out["cands"] if not c.get("union"))
    passing = [c for c in out["cands"] if c["ok"]]
    if passing:
        out["confirmed"] = True
        out["best"], out["pick"] = pickHead(passing)
    out["note"] = ("head confirmed - " + out["pick"]) if passing else ("no candidate passes every rule" if out["cands"]
                                                                         else "no head candidate")
    return out


def pickHead(passing):
    """CHANGES 431: the closest to the side's head line (dLine) wins when significantly closer than every other; else,
    among those within HEAD_LINE_SIG_DEG of the closest, the smallest aspect among those with oval area >= the minimum
    (none large enough -> the closest)."""
    ranked = sorted(passing, key=lambda c: c["dLine"])
    best = ranked[0]
    if len(ranked) == 1:
        return best, "the only candidate passing every rule"
    sig = float(OPTIONS["headLineSig"])
    close = [c for c in ranked if c["dLine"] - best["dLine"] < sig]
    if len(close) == 1:
        return best, f"closest to the head line ({best['dLine']:.1f} deg, next {ranked[1]['dLine']:.1f})"
    big = [c for c in close if c["ovalArea"] >= float(OPTIONS["headOvalMin"])]
    if not big:
        return best, f"{len(close)} within {sig:g} deg of the head line, none with oval area >= {OPTIONS['headOvalMin']:g}: the closest"
    win = min(big, key=lambda c: c["a"] / max(c["b"], 1e-6))
    return win, (f"{len(close)} within {sig:g} deg of the head line: the smallest aspect {win['a'] / max(win['b'], 1e-6):.2f} "
                 f"among those with oval area >= {OPTIONS['headOvalMin']:g}")


def innerProfile(geo):
    """v2's inner edge with v2's default method ("longest bright run", d INNER_RUN_FROM - INNER_RUN_TO, drop
    INNER_RUN_MIN_DROP; else ring's edge) - the same code as v2's Window.compute, without the window."""
    geo["rInnerUsed"], geo["innerNote"] = geo["rInner"], "ring's inner edge"
    geo["innerCentre"] = geo["centroid"]
    rp = geo.get("runProfile") or {}
    if "runs" in rp:
        d0, d1 = sorted((int(V2.INNER_RUN_FROM), int(V2.INNER_RUN_TO)))
        ds, runs = rp["d"][d0:d1 + 1], rp["runs"][d0:d1 + 1]
        drops = runs[:-1] - runs[1:]
        prof = ", ".join(f"d {d} r {rp['rMax'] - d:.1f}: {v:.2f}" for d, v in zip(ds, runs))
        if len(drops) and drops.max() >= V2.INNER_RUN_MIN_DROP:
            k = int(np.argmax(drops))
            geo["rInnerUsed"] = float(rp["rMax"] - ds[k])
            geo["innerCentre"] = (rp["cx"], rp["cy"])
            geo["innerNote"] = (f"longest bright run: drop {drops[k]:.2f} from d {ds[k]} to d {ds[k + 1]} -> edge d {ds[k]} = "
                                f"r {geo['rInnerUsed']:.1f} round the scallops' centroid (outermost r {rp['rMax']:.1f}); {prof}")
        else:
            geo["innerNote"] = (f"longest bright run: no drop of {V2.INNER_RUN_MIN_DROP:.2f} between d {d0} and {d1} "
                                f"(largest {drops.max() if len(drops) else 0:.2f}); ring's edge r {geo['rInner']:.1f} kept; {prof}")
    return geo


def process(geo) -> dict:
    """Steps a) - g) on geo (v2's geometry() output with the inner edge). Every picture the size of the crop."""
    crop = geo["crop"]
    h, w = crop.shape[:2]
    grey = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    yy, xx = np.mgrid[0:h, 0:w]
    # a) the profiles
    pts = np.round(np.asarray(geo["outline"]["pts"], float)).astype(np.int32)
    insideOuter = np.zeros((h, w), np.uint8)
    cv2.fillPoly(insideOuter, [pts], 1)
    insideOuter = insideOuter > 0
    ic, rIn = geo["innerCentre"], float(geo["rInnerUsed"])
    insideInner = np.hypot(xx - ic[0], yy - ic[1]) < rIn
    washer = insideOuter & ~insideInner
    # b) the centre and the circle
    mo = cv2.moments(insideOuter.astype(np.uint8), binaryImage=True)
    cx, cy = mo["m10"] / mo["m00"], mo["m01"] / mo["m00"]
    circle = np.hypot(xx - cx, yy - cy) <= float(OPTIONS["circleR"])
    circleCut = np.full_like(crop, 255)
    circleCut[circle] = crop[circle]
    # c) Otsu, the threshold from the circle's pixels only
    vals = grey[circle].reshape(-1, 1)
    t, _ = cv2.threshold(vals, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    otsu = np.full((h, w), 255, np.uint8)
    otsu[circle] = np.where(grey[circle] > t, 255, 0).astype(np.uint8)
    # d) the white copy
    white = np.full((h, w), 255, np.uint8)
    # f) the mask from the outer profile out to the circle's edge; the Otsu picture through it, inverted
    ring = circle & ~insideOuter
    ringInv = np.full((h, w), 255, np.uint8)
    ringInv[ring] = 255 - otsu[ring]
    # (1) open, circular kernel OPEN_K: the white opens (OpenCV) or the black opens (v2's convention)
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(OPTIONS["openK"]), int(OPTIONS["openK"])))
    if OPTIONS["openOn"] == OPEN_ON[0]:
        opened = cv2.morphologyEx(ringInv, cv2.MORPH_OPEN, ker, borderType=cv2.BORDER_CONSTANT, borderValue=255)
    else:
        opened = 255 - cv2.morphologyEx(255 - ringInv, cv2.MORPH_OPEN, ker, borderType=cv2.BORDER_CONSTANT, borderValue=0)
    # (2) hit-miss: black spots of up to PEPPER_MAX_PX px cleared
    t2 = time.perf_counter()
    cleanedBlack, pepper = removePepperHMT(opened == 0)
    tHmt = time.perf_counter() - t2
    cleaned = np.where(cleanedBlack, 0, 255).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats((opened == 0).astype(np.uint8), 8)     # cross-check of (2)
    small = np.isin(lab, [q for q in range(1, n) if st[q, cv2.CC_STAT_AREA] <= int(OPTIONS["pepperMax"])])
    clipped = int((insideOuter & ~circle).sum())       # washer pixels outside the circle (outer profile beyond r 60)
    return dict(insideOuter=insideOuter, insideInner=insideInner, washer=washer, centre=(cx, cy), circle=circle,
                circleCut=circleCut, otsuT=float(t), otsu=otsu, white=white, ring=ring, ringInv=ringInv,
                opened=opened, cleaned=cleaned, pepper=pepper, pepperCC=small, tHmt=tHmt, clipped=clipped,
                rOuter=np.hypot(pts[:, 0] - cx, pts[:, 1] - cy))
