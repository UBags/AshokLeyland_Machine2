"""
Study_SplitPin_Steps_NoColour_v3 (CHANGES 418, Uddi 2026-12-09 19:17) - a new study of the split pin and washer picture.
The window is laid out as v2's (top: picture, model, side and step buttons; bottom: the text on the left 25 %, four
pictures on the right 75 %); the image processing after the washer is new.

  a) the washer's outer profile (the fitted scallop outline) and inner profile (today's inner circle) - exactly as in v2:
     v2's geometry() (holes, washer, outline with its window check and polar fit, ring's inner edge) and v2's inner edge
     ("longest bright run", d 12 - 16, drop 0.10; none -> ring's edge), the same functions and values
  b) the washer's centre = the centroid of the mask inside the outer profile; a circle of radius CIRCLE_R (60) round it
     cut out of the original picture
  c) Otsu in that circle, the threshold from the circle's pixels only
  d) a white copy of the original
  f) the mask from the outer profile outward to the circle's edge, applied to the Otsu picture, its pixels inverted
     (outside the mask white)
  (1) open with a circular (elliptical) kernel of OPEN_K (13): the white opens, the black grows (OpenCV's open on the
     white; the window's "Open" box switches to the black opening, v2's step-5 convention)
  (2) hit-miss (leptonica's pixHMT): black spots (pepper) of up to PEPPER_MAX_PX (7; 5 until CHANGES 420) px in total
     cleared - one Sel per 8-connected shape of 1 - 7 px (28,197 Sels: hit = the shape, miss = the ring of pixels round it),
     so a spot is cleared only when white all round
  (3) prompts (CHANGES 420, 421): positive - in each black piece of (2)'s picture its innermost point, then points just
     inside its periphery (POS_DEPTH_PX in from the edge; thinner pieces: their middle line), each at least POS_SPACING_PX
     (4) from every positive prompt kept before it; negative - on the plate washer (between the outer profile and the
     circle) every NEG_STEP_DEG (10; 30 in CHANGES 420) round the centre, midway out, where no black piece is within
     NEG_CLEAR_PX; and on the washer mask, on the radial line from the centre through each of those plate washer prompts,
     midway across the mask
  (4) MobileSAM on the original crop (CHANGES 422: SAM_MODES; default "per black piece"): each black piece prompted on
     its own - its positive prompts and every negative - MobileSAM's 3 masks, the largest one covering at most
     WASHER_SHARE_MAX (0.25) of the washer mask and INNER_SHARE_MAX (0.10) of the inside of the inner profile kept (none passes ->
     no mask for that piece), with score >= SAM_SCORE_MIN; the pin = the
     union of the pieces' masks. "all prompts, one call" = CHANGES 420 / 421 (one call, its 3 masks shown).
     Why (CHANGES 422): the pin is the same bright metal as the washer it lies on; with all the pieces in one prompt,
     MobileSAM's larger two masks were the washer on 68 / 79 and 79 / 79 pictures however many prompts were added, its
     smallest never - the "whole object" guesses are the washer. Prompting a piece alone and rejecting a mask by its share of
     the washer keeps the largest guess that is still the pin.
  CHANGES 425 (Uddi 2026-12-10 00:35): no negative prompts and no prompted MobileSAM any more (the code is kept, not run);
  the masks as SAMSegmentation_v0.996: (4) the disc of DISC_R round the washer's centre cut out (outside 0) and
  pixBackgroundNorm_masked (40, 40) on it, (5) bilateral (5, 50, 75), (6) gamma 0.5 / 1.5 / 3.0 (its LUT = applyGamma),
  (7) MobileSAMv2AutomaticMaskGenerator on each (YOLO conf 0.1 / IoU 0.85, masks 20 - 250 px, grid points when under 5
  masks), (8) the union of the three sets, (9) of those the masks holding a positive prompt - the shortlist.
  CHANGES 426 (Uddi 00:49): masks up to 800 px; the head side and the leg side - the pin's axis through the washer's
  centre (the QR code's side: LH 116.7 / RH 64.5 deg as v2; auto: the pieces' own axis, the doubled-angle mean weighted by
  area), the black pieces split by which side of the centre they lie along it, the head side = the side holding the
  largest piece (the head's loop; the legs come as two thinner pieces); no shortlisted mask on the head side -> the
  generator at gamma 2.0, 2.5, 3.5, 4.0 in turn, the first giving a mask holding a head-side point taken; the time per
  picture in the text, the status line and the terminal; the masks drawn reddish.
  Before CHANGES 425 - (4) - (8) CHANGES 424 (Uddi 2026-12-10 00:11), before MobileSAM: (4) background normalisation (pixBackgroundNorm,
     tiles BG_TILE 40 x 40), (5) bilateral (5, 50, 75), (6) three pictures at gamma 0.5 / 1.5 / 3.0 (the repo's convention,
     CapMaskFinder.applyGamma: 255 (v / 255) ^ (1 / gamma) - 0.5 darker, 3.0 brighter), (7) masks on each by production's
     generator (HubAndBearingSegmenter.MobileSAMv2AutomaticMaskGenerator: YOLO boxes conf 0.05 / IoU 0.85 -> MobileSAM,
     grid points when under 5 masks; grid alone without the YOLO weights) on the whole crop; masks of MASK_AREA_MIN -
     MASK_AREA_MAX (20 - 250) px kept, (8) of those the ones holding a positive prompt (within POINT_TOL px)
  (9) the earlier step (4): MobileSAM with the prompts (per black piece / one call)
(3) - (9) are shown in the top-right picture.
CHANGES 419 (Uddi 21:16): v3's first steps e) (Image A) and g) (Image B) removed; (1) and (2) added after f).
Every step is shown in the top-left picture (Next Step / Back / Run all / Reset); the inverted ring, the opened picture and
the picture without pepper also in the other three pictures once reached. No text or values on the pictures: they go to
the text box on the left.

Run from the project root (laptop: GPU and the YOLO weights):
    python test\\machine2_dryrun\\Study_SplitPin_Steps_NoColour_v3.py [<folder>] [--side LH|RH|auto] [--model DOST] [--holes morphology]
    ... --auto      no window: every picture of the folder through every step, the values printed
"""
import pathlib
import sys
import threading
import time
import traceback

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import Study_SplitPin_Steps_NoColour_v2 as V2   # v2's geometry, inner edge values, set-up (imports Study_Washer_SAM)  # noqa: E402
S = V2.S
import cv2                                                                                     # noqa: E402
import numpy as np                                                                             # noqa: E402
from Study_Legs_Profile_UI import picturesIn                                                   # noqa: E402

CIRCLE_R = 60                    # b) the circle round the washer's centre, px
OPEN_K = 13                      # (1) the open's circular kernel, px
PEPPER_MAX_PX = 7                # (2) black spots of up to this many px in total cleared by the hit-miss Sels (5 until CHANGES 420)
NEG_STEP_DEG = 10                # (3) a negative prompt on the plate washer every so many degrees round the centre (30 in 420)
POS_DEPTH_PX = 2.0               # (3) the positive prompts round a black piece: this far in from its edge
POS_SPACING_PX = 4.0             # (3) ... each at least this far from every positive prompt kept before it
NEG_OUTER_PX = 0                 # (3) negative prompts also this far outside the circle (the seal); 0 = none (CHANGES 422:
                                 #     tried at 10 on the 30 Nov pictures - the kept masks spread further onto the seal)
BG_TILE = 40                     # (4) background normalisation tiles (sx = sy), CHANGES 424
GAMMAS = (0.5, 1.5, 3.0)         # (6)
MASK_AREA_MIN, MASK_AREA_MAX = 20, 800     # (7) automatic masks kept by area, px (250 in 425; 800 since CHANGES 426, Uddi:
                                           #     "with max area 700 this works much better")
HEAD_GAMMAS = (2.0, 2.5, 3.5, 4.0)         # (10) CHANGES 426: no mask on the head side -> the generator again at these gammas
HEAD_COLOUR, LEG_COLOUR = (0, 255, 255), (0, 220, 0)   # head-side points yellow, leg-side points green
GEN_POINTS_PER_SIDE = 32         # (7) the generator's grid (its grid points when the YOLO boxes give under 5 masks)
GEN_YOLO_CONF, GEN_YOLO_IOU = 0.05, 0.90   # (7) the YOLO boxes' conf / IoU (CHANGES 428, Uddi 09:38; 0.10 / 0.85 before)
# (11) CHANGES 428: the pin head confirmed - a head-side candidate (each head-side shortlisted mask, and their union when
# several) passes all of: broadly elliptical (IoU with its moment ellipse), its major OR minor axis along the pin axis,
# its centre in the head's direction from the washer's centre, its pixels about evenly split by the line washer centre ->
# its centre, and close to / touching the spindle (the washer's inner profile, CHANGES 429)
HEAD_ELL_IOU_MIN = 0.70          # IoU of the mask with the ellipse of the same second moments, at least
HEAD_AXIS_TOL_DEG = 20.0         # the major or the minor axis within this of the pin axis
HEAD_DIR_TOL_DEG = 30.0          # the oval's centre within this of the head direction (washer centre -> head)
HEAD_BALANCE_MIN = 0.60          # the smaller / the larger pixel count on the two sides of the line centre -> oval centre
HEAD_GAP_MAX_PX = 3.0            # the mask's nearest pixel at most this far from the spindle = the washer's inner profile
                                 # (0 = touching; CHANGES 429, Uddi 10:19 - the outer profile in 428)
HEAD_ASPECT_MAX = 2.5            # CHANGES 430: the head's oval at most this long for its width (the legs are long, thin)
LEG_AXIS_TOL_DEG = 30.0          # CHANGES 430: a piece counts as a leg when its long axis lies within this of the pin axis
# CHANGES 431 (Uddi 10:36): among the candidates passing every rule, the one whose line oval centre -> washer centre lies
# closest to the side's fixed head line wins, if significantly closer (by HEAD_LINE_SIG_DEG); those within that margin of
# the closest: the smallest aspect (long / short) wins, among those whose oval area (pi a b) >= HEAD_OVAL_AREA_MIN
HEAD_LINE_LH_DEG, HEAD_LINE_RH_DEG = 116.7, 64.5   # the desired line per side (image deg, y down, modulo 180 - the head may
                                                  # be at either end; = v2's PIN_AXES); side auto: the pieces' axis
HEAD_LINE_SIG_DEG = 5.0          # "significantly" closer: by at least this many degrees
HEAD_OVAL_AREA_MIN = 50.0        # px; an oval below this does not take part in the aspect tie-break
# CHANGES 435 (Uddi 23:28; the 30 Nov 16:48:15.950 picture: the head's teardrop scored ellipse IoU 0.62 - 0.67 and failed)
HEAD_SOLIDITY_MIN = 0.75         # (1) (0.85 in 435; 0.75 since CHANGES 436 - good head 0.84, partial masks 0.62) replaces the ellipse IoU rule: mask area / its convex hull's area, at least (a teardrop
                                 #     is convex; a hollow or partial mask is not)
# CHANGES 438 (Uddi 00:07): the solidity rule scrapped - SAM outlines the eye's wire, and whether the hole inside it is in the
# mask changes the solidity (a good head 0.66 - 0.84). Now the head's OUTER PROFILE (the mask's outer contour, filled -
# the eye's hole included) is measured: its area / the area of its oval (same second moments), within these limits; the
# oval, aspect, axis, direction, balance and line are all taken from that filled outer profile
HEAD_FILL_MIN, HEAD_FILL_MAX = 0.85, 1.15   # a filled ellipse 1.00, a teardrop ~0.95, a rectangle 0.955; an open C / sliver less
LEG_ASPECT_MIN = 3.5             # (2) (4.0 in 435; 3.5 since CHANGES 436 - legs lying together as one mask: 3.8) a leg mask: oval at least this long for its width, touching the spindle (head gap rule)
LEG_SPREAD_DEG = 15.0            # (2) two leg masks at one end whose long axes differ by at least this = the legs' V
MASK_DUP_IOU = 0.90              # (4) a mask overlapping a kept one by more than this (IoU) is the same mask (another gamma)
HEAD_OK_COLOUR, HEAD_NOTOK_COLOUR = (0, 255, 0), (0, 0, 255)
LEGS_DRAW_COLOUR = (255, 160, 0)  # the leg masks' outlines in (11)
DISC_R = 80                      # (4) CHANGES 425: the disc round the washer's centre the masks are made on (outside 0)
POINT_TOL = 0                    # (8) a mask holds a positive prompt when the prompt is within this many px of it
SAM_INPUTS = ("original", "bilateral per channel (5, 50, 75)", "grey + bilateral (5, 50, 75)")   # (4) CHANGES 423
SAM_BILATERAL = dict(d=5, sigmaColor=50, sigmaSpace=75)
NEG_CLEAR_PX = 6                 # (3) ... only where no black piece of (2) is within this distance
SAM_VIEW_HALF = CIRCLE_R + 6     # (4) the masks shown zoomed in: the crop +- this round the washer's centre
SAM_MODES = ("per black piece", "all prompts, one call")
WASHER_SHARE_MAX = 0.25          # (4) per piece: a mask covering more of the washer mask than this is the washer, not the pin
INNER_SHARE_MAX = 0.10           # (4) per piece: ... or more of the area inside the inner profile (the nut / spindle) than this
SAM_SCORE_MIN = 0.50             # (4) per piece: masks scored under this not kept
POS_COLOUR, NEG_COLOUR = (0, 220, 0), (0, 0, 255)
MASK_COLOURS = ((255, 0, 255), (255, 200, 0), (0, 165, 255))
OPEN_ON = ("the white opens (black grows)", "the black opens (white grows)")
# CHANGES 455: what one thin mask at one end, without a V, decides: v3 (default here) - that end is the legs' end and only
# the other end's masks are head candidates; v4 - the masks of both ends are judged (pickHead chooses)
LEGS_SINGLE = ("decides the legs' end", "both ends judged")
VIEW_HALF = 80                   # the pictures show the crop +- this round the washer's centre (the circle fits)
OUTER_COLOUR, INNER_COLOUR, CIRCLE_COLOUR, CENTRE_COLOUR = (0, 200, 0), (0, 220, 255), (255, 0, 0), (0, 0, 255)

STEPS = (
    ("a", "a) the washer's outer profile (green) and inner profile (yellow), as in v2"),
    ("mask", "a) the washer mask - between the outer and the inner profile (white)"),
    ("b", "b) the washer's centre (red) and the circle round it (blue)"),
    ("circle", "b) the circle cut out of the original (outside it white)"),
    ("c", "c) Otsu in the circle (threshold from the circle's pixels only)"),
    ("d", "d) a white copy of the original"),
    ("fmask", "f) the mask from the outer profile out to the circle's edge (white)"),
    ("f", "f) that mask on the Otsu picture, inverted (outside the mask white)"),
    ("h", "(1) open, circular kernel"),
    ("i", "(2) hit-miss: small black spots (pepper) cleared"),
    ("p", "(3) positive points (green) in the black pieces"),
    ("bg", "(4) the disc round the centre, background normalised (40 x 40)"),
    ("bil", "(5) bilateral (5, 50, 75)"),
    ("gam", "(6) gamma 0.5 (top left), 1.5 (top right), 3.0 (bottom left); bottom right: (5)"),
    ("gen", "(7) the generator's masks of 20 - 800 px on each gamma picture"),
    ("union", "(8) the union of the three sets of masks, on the original"),
    ("keep", "(9) the shortlist: the masks holding a positive point, on the original; head-side points yellow, leg-side green"),
    ("head", "(11) the pin head: head-side candidates and their ovals (green = confirmed head, red = not)"),
)
SAM_KEYS = ("p", "bg", "bil", "gam", "gen", "union", "keep", "head")     # shown in the top-right picture
DEFAULTS = {"openOn": OPEN_ON[0], "circleR": CIRCLE_R, "openK": OPEN_K, "pepperMax": PEPPER_MAX_PX, "negStep": NEG_STEP_DEG,
            "negClear": NEG_CLEAR_PX, "negOuter": NEG_OUTER_PX, "posSpacing": POS_SPACING_PX, "posDepth": POS_DEPTH_PX, "samMode": SAM_MODES[0], "samInput": SAM_INPUTS[2],
            "bgTile": BG_TILE, "discR": DISC_R, "areaMin": MASK_AREA_MIN, "areaMax": MASK_AREA_MAX, "pointsPerSide": GEN_POINTS_PER_SIDE,
            "yoloConf": GEN_YOLO_CONF, "yoloIou": GEN_YOLO_IOU, "pointTol": POINT_TOL,
            "headIou": HEAD_ELL_IOU_MIN, "headSolid": HEAD_SOLIDITY_MIN, "headFillMin": HEAD_FILL_MIN, "headFillMax": HEAD_FILL_MAX, "legAspect": LEG_ASPECT_MIN,
            "legSpread": LEG_SPREAD_DEG, "headAxisTol": HEAD_AXIS_TOL_DEG, "headDirTol": HEAD_DIR_TOL_DEG,
            "headBalance": HEAD_BALANCE_MIN, "headGap": HEAD_GAP_MAX_PX, "headAspect": HEAD_ASPECT_MAX,
            "headLineLH": HEAD_LINE_LH_DEG, "headLineRH": HEAD_LINE_RH_DEG, "headLineSig": HEAD_LINE_SIG_DEG,
            "headOvalMin": HEAD_OVAL_AREA_MIN, "legsSingle": LEGS_SINGLE[0],
            "washerShare": WASHER_SHARE_MAX, "innerShare": INNER_SHARE_MAX, "scoreMin": SAM_SCORE_MIN}
OPTIONS = dict(DEFAULTS)               # the window's second row (CHANGES 422)
SAM_IMAGE = {"key": None}              # the crop MobileSAM holds the embedding of (set_image only for a new picture)


def pepperSels(maxPx=PEPPER_MAX_PX):
    """Every 8-connected shape of 1 - maxPx pixels (fixed, i.e. each rotation / reflection its own) as a hit-miss Sel:
    1 = hit (the shape, black), -1 = miss (the 8-neighbour ring round it, white), 0 = don't care. Returns a list of
    (kernel, shape offsets from the kernel's anchor)."""
    nb = [(dy, dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx]

    def norm(cells):
        y0, x0 = min(c[0] for c in cells), min(c[1] for c in cells)
        return frozenset((y - y0, x - x0) for y, x in cells)
    level, shapes = {frozenset({(0, 0)})}, [frozenset({(0, 0)})]
    for _ in range(maxPx - 1):
        nxt = set()
        for sh in level:
            for y, x in sh:
                for dy, dx in nb:
                    c = (y + dy, x + dx)
                    if c not in sh:
                        nxt.add(norm(sh | {c}))
        shapes += sorted(nxt, key=sorted)
        level = nxt
    sels = []
    for sh in shapes:
        hgt, wid = max(c[0] for c in sh) + 3, max(c[1] for c in sh) + 3
        k = np.zeros((hgt, wid), np.int32)
        for y, x in sh:
            for dy, dx in nb:
                k[y + 1 + dy, x + 1 + dx] = -1
        for y, x in sh:
            k[y + 1, x + 1] = 1
        ay, ax = hgt // 2, wid // 2                                # OpenCV's default anchor (size // 2, also for even sizes)
        sels.append((k, [(y + 1 - ay, x + 1 - ax) for y, x in sh]))
    return sels


_SELS = {}


def selsFor(maxPx):
    if maxPx not in _SELS:
        _SELS[maxPx] = pepperSels(maxPx)
    return _SELS[maxPx]


PEPPER_SELS = selsFor(PEPPER_MAX_PX)


def removePepperHMT(black):
    """(2) black (bool) -> (cleaned, removed): every Sel's matches, the shape's pixels at each match cleared."""
    full = black
    removedFull = np.zeros_like(full)
    ys0, xs0 = np.nonzero(full)
    if not len(ys0):
        return full.copy(), removedFull
    maxPx = int(OPTIONS["pepperMax"])
    m0 = maxPx + 2                     # the work on the black pixels' bounding box (+ the Sels' reach) only
    y0, y1 = max(ys0.min() - m0, 0), min(ys0.max() + m0 + 1, full.shape[0])
    x0, x1 = max(xs0.min() - m0, 0), min(xs0.max() + m0 + 1, full.shape[1])
    black = full[y0:y1, x0:x1]
    src = black.astype(np.uint8) * 255
    h, w = black.shape
    removed = np.zeros_like(black)
    for k, offs in selsFor(maxPx):
        m = cv2.morphologyEx(src, cv2.MORPH_HITMISS, k, borderType=cv2.BORDER_CONSTANT, borderValue=0) > 0
        if not m.any():
            continue
        ys, xs = np.nonzero(m)
        for dy, dx in offs:
            yy, xx = ys + dy, xs + dx
            ok = (yy >= 0) & (yy < h) & (xx >= 0) & (xx < w)
            removed[yy[ok], xx[ok]] = True
    removedFull[y0:y1, x0:x1] = removed
    return full & ~removedFull, removedFull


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


def samInput(crop, mode):
    """(4) CHANGES 423: the picture MobileSAM sees - the original crop; each channel through a bilateral filter
    (d 5, sigmaColor 50, sigmaSpace 75) and merged back; or grey, the bilateral, then 3 equal channels. BGR in and out."""
    crop = np.ascontiguousarray(crop)
    if mode == SAM_INPUTS[1]:
        return cv2.merge([cv2.bilateralFilter(ch, **SAM_BILATERAL) for ch in cv2.split(crop)])
    if mode == SAM_INPUTS[2]:
        g = cv2.bilateralFilter(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), **SAM_BILATERAL)
        return cv2.merge([g, g, g])
    return crop


def _embed(geo, pred):
    key = (geo["name"], geo.get("model"), id(geo["crop"]), OPTIONS["samInput"])
    if SAM_IMAGE["key"] != key:                           # the embedding once per picture and input
        pred.set_image(cv2.cvtColor(samInput(geo["crop"], OPTIONS["samInput"]), cv2.COLOR_BGR2RGB))
        SAM_IMAGE["key"] = key


def samStep(geo, res, pred):
    """(4) MobileSAM on the original crop. "per black piece": one call per piece (its positives + every negative), the
    largest of its 3 masks covering <= washerShare of the washer mask (score >= scoreMin; none -> the smallest); the pin =
    their union. "all prompts, one call": CHANGES 420 / 421's single call, its 3 masks."""
    pr = prompts(geo, res)
    res.update(prompts=pr, samMasks=[], pieces=[], pin=None, tSam=0.0, samMode=OPTIONS["samMode"])
    if pred is None or not pr["pos"]:
        res["samNote"] = "no positive prompt (no black piece left)" if pred is not None else "no MobileSAM predictor"
        return res
    import torch
    t0 = time.perf_counter()
    negs = [(x, y) for x, y, _ in pr["negPlate"] + pr["negWasher"] + pr["negOuter"]]
    washerPx = max(int(res["washer"].sum()), 1)
    innerPx = max(int(res["insideInner"].sum()), 1)
    with torch.inference_mode():
        _embed(geo, pred)
        if OPTIONS["samMode"] == SAM_MODES[1]:
            pts = [(x, y) for x, y, *_ in pr["pos"]] + negs
            lab = [1] * len(pr["pos"]) + [0] * len(negs)
            masks, scores, _ = pred.predict(point_coords=np.array(pts, np.float32), point_labels=np.array(lab, np.int32),
                                            multimask_output=True)
            res["samMasks"] = [(np.asarray(m, bool), float(sc)) for m, sc in zip(masks, scores)]
        else:
            pin = np.zeros(res["washer"].shape, bool)
            for q in sorted({p[3] for p in pr["pos"]}):
                posQ = [(x, y) for x, y, _, qq in pr["pos"] if qq == q]
                pts, lab = posQ + negs, [1] * len(posQ) + [0] * len(negs)
                masks, scores, _ = pred.predict(point_coords=np.array(pts, np.float32), point_labels=np.array(lab, np.int32),
                                                multimask_output=True)
                cands = []
                for i, (m, sc) in enumerate(zip(masks, scores)):
                    m = np.asarray(m, bool)
                    share = float((m & res["washer"]).sum()) / washerPx
                    shareIn = float((m & res["insideInner"]).sum()) / innerPx
                    cands.append(dict(i=i, px=int(m.sum()), score=float(sc), share=share, shareIn=shareIn, mask=m,
                                      ok=share <= float(OPTIONS["washerShare"]) and shareIn <= float(OPTIONS["innerShare"])
                                      and sc >= float(OPTIONS["scoreMin"])))
                good = [c for c in cands if c["ok"]]
                pick = max(good, key=lambda c: c["px"]) if good else None    # none passes: no mask for this piece
                res["pieces"].append(dict(q=q, area=next(a for _, _, a, qq in pr["pos"] if qq == q), nPos=len(posQ),
                                          cands=cands, pick=pick, fallback=not good))
                if pick is not None:
                    pin |= pick["mask"]
            res["pin"] = pin
    res["tSam"] = time.perf_counter() - t0
    res["samNote"] = ""
    return res


def promptPicture(geo, res):
    out = drawProfiles(geo, geo["crop"], res["centre"], circle=True)
    pr = res.get("prompts") or {}
    cx, cy = res["centre"]
    for x, y, *_ in pr.get("pos", []):                    # CHANGES 425: no negative prompts
        cv2.circle(out, (int(round(x)), int(round(y))), 2, POS_COLOUR, -1, cv2.LINE_AA)
    return out


def samPicture(geo, res):
    """(4) 2 x 2 tiles, each zoomed in (the crop +- SAM_VIEW_HALF): MobileSAM's 3 masks one per tile (filled in its colour,
    outlined), the 4th tile all three outlines; the prompts as dots on each."""
    pr = res.get("prompts") or {}
    masks = res.get("samMasks", [])
    half = int(OPTIONS["circleR"]) + 6

    def dots(img):
        for x, y, _ in pr.get("negPlate", []) + pr.get("negWasher", []) + pr.get("negOuter", []):
            cv2.circle(img, (int(round(x)), int(round(y))), 1, NEG_COLOUR, -1)
        for x, y, *_ in pr.get("pos", []):
            cv2.circle(img, (int(round(x)), int(round(y))), 1, POS_COLOUR, -1)
        return img

    def outline(img, m, col):
        cs, _ = cv2.findContours(m.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        cv2.drawContours(img, cs, -1, col, 1, cv2.LINE_AA)

    if res.get("pin") is not None:            # per black piece: the pin (union), then up to 3 pieces' masks (largest pieces)
        layers = [(res["pin"], (0, 220, 0))] + [(pc["pick"]["mask"] if pc["pick"] else np.zeros_like(res["pin"]), col)
                                                 for pc, col in zip(sorted(res["pieces"], key=lambda pc: -pc["area"])[:3], MASK_COLOURS)]
        masks = [(m, 0.0) for m, _ in layers]
        cols = [c for _, c in layers]
    else:
        cols = list(MASK_COLOURS)
    tiles = []
    if res.get("pin") is not None:
        for m, col in zip([m for m, _ in masks] + [None] * 4, cols + [None] * 4):
            t = geo["crop"].copy()
            if m is not None:
                over = t.copy()
                over[m] = col
                t = cv2.addWeighted(over, 0.45, t, 0.55, 0)
                outline(t, m, col)
            tiles.append(view(geo, res, dots(t), half))
            if len(tiles) == 4:
                break
        sep = lambda a: cv2.copyMakeBorder(a, 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=(128, 128, 128))
        tiles = [sep(x) for x in tiles]
        return np.vstack([np.hstack(tiles[:2]), np.hstack(tiles[2:])])
    for i in range(3):
        t = geo["crop"].copy()
        if i < len(masks):
            m, col = masks[i][0], MASK_COLOURS[i]
            over = t.copy()
            over[m] = col
            t = cv2.addWeighted(over, 0.45, t, 0.55, 0)
            outline(t, m, col)
        tiles.append(view(geo, res, dots(t), half))
    t = geo["crop"].copy()
    for (m, _), col in zip(masks, MASK_COLOURS):
        outline(t, m, col)
    tiles.append(view(geo, res, dots(t), half))
    sep = lambda a: cv2.copyMakeBorder(a, 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=(128, 128, 128))
    tiles = [sep(x) for x in tiles]
    return np.vstack([np.hstack(tiles[:2]), np.hstack(tiles[2:])])


_GEN_CACHE = {}


def preSam(geo, res):
    """(4) - (6): background normalised (grey, pixBackgroundNorm with tiles bgTile), bilateral (5, 50, 75), the gamma
    pictures. Grey pictures the size of the crop."""
    # CHANGES 425: as SAMSegmentation_v0.996 - the disc cut out (outside 0), pixBackgroundNorm_masked on it (RGB in,
    # grey out), then the bilateral and the gamma LUTs (applyGamma = its _create_gamma_lut: 255 (v / 255) ^ (1 / gamma))
    from utils.ImageNormalisationWithMask import pixBackgroundNorm_masked
    from camera.CapMaskFinder import applyGamma
    rgb = cv2.cvtColor(np.ascontiguousarray(geo["crop"]), cv2.COLOR_BGR2RGB)
    h, w = rgb.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    disc = np.hypot(xx - res["centre"][0], yy - res["centre"][1]) <= float(OPTIONS["discR"])
    rgb[~disc] = 0
    t = int(OPTIONS["bgTile"])
    bg = pixBackgroundNorm_masked(rgb, disc, sx=t, sy=t)                  # bool mask (it indexes with it)
    if bg.ndim == 3:
        bg = cv2.cvtColor(bg, cv2.COLOR_RGB2GRAY)
    bg = np.where(disc, bg, 0).astype(np.uint8)
    bil = cv2.bilateralFilter(bg, **SAM_BILATERAL)
    res["disc"] = disc
    return bg, bil, [applyGamma(bil, g) for g in GAMMAS]


def maskStep(geo, res, pred):
    """(4) - (8). The automatic masks per gamma picture are cached per picture and generator values; the area range and
    the positive prompts are applied afterwards."""
    t0 = time.perf_counter()
    bg, bil, gams = preSam(geo, res)
    res.update(bg=bg, bil=bil, gams=gams)
    pr = prompts(geo, res)
    res["prompts"] = pr
    res["gen"] = None
    if pred is None:
        res["genNote"] = "no MobileSAM"
        return res
    h, w = bil.shape
    x0, y0, x1, y1 = 0, 0, w, h
    yolo = S.yoloModel()
    key = (geo["name"], geo.get("model"), id(geo["crop"]), int(OPTIONS["bgTile"]), int(OPTIONS["pointsPerSide"]),
           float(OPTIONS["yoloConf"]), float(OPTIONS["yoloIou"]), yolo is not None, float(OPTIONS["discR"]),
           int(OPTIONS["areaMin"]), int(OPTIONS["areaMax"]))
    def generate(pictures):
        import torch
        import camera.HubAndBearingSegmenter as H
        from camera.CapFaceCheck import _NoBoxes
        gen_ = H.MobileSAMv2AutomaticMaskGenerator(
            sam_predictor=pred, yolo_model=yolo if yolo is not None else _NoBoxes(),
            conf_threshold=float(OPTIONS["yoloConf"]), iou_threshold=float(OPTIONS["yoloIou"]),
            min_mask_region_area=int(OPTIONS["areaMin"]), max_mask_region_area=int(OPTIONS["areaMax"]), use_grid_points=True,
            points_per_side=int(OPTIONS["pointsPerSide"]))
        out_ = []
        with torch.inference_mode():
            for g in pictures:
                ms = gen_.generate(cv2.cvtColor(g, cv2.COLOR_GRAY2RGB))
                out_.append([dict(mask=np.asarray(m["segmentation"]).astype(bool), area=int(np.asarray(m["segmentation"]).sum()),
                                  iou=float(m.get("predicted_iou", 0.0)), stab=float(m.get("stability_score", 0.0)))
                             for m in ms])
        SAM_IMAGE["key"] = None                     # the generator set its own pictures on the shared predictor
        return out_

    if key not in _GEN_CACHE:
        _GEN_CACHE.clear()
        _GEN_CACHE[key] = {"main": generate(gams)}
    allMasks = _GEN_CACHE[key]["main"]
    lo, hi, tol = int(OPTIONS["areaMin"]), int(OPTIONS["areaMax"]), int(OPTIONS["pointTol"])
    pts = [(int(round(x)), int(round(y))) for x, y, *_ in pr["pos"]]
    gen = []
    for g, masks in zip(GAMMAS, allMasks):
        inRange = [m for m in masks if lo <= m["area"] <= hi]
        kept = []
        for m in inRange:
            mk = m["mask"] if tol <= 0 else cv2.dilate(m["mask"].astype(np.uint8), np.ones((2 * tol + 1,) * 2, np.uint8)) > 0
            held = [i for i, (x, y) in enumerate(pts) if 0 <= y < h and 0 <= x < w and mk[y, x]]
            if held:
                kept.append(dict(m, held=held))
        gen.append(dict(gamma=g, all=len(masks), inRange=inRange, kept=kept))
    # (8) CHANGES 425: the union of the three sets (each mask with its gamma); (9) the shortlist = those holding a point
    # CHANGES 435 (4): the same mask from several gammas kept once (IoU > MASK_DUP_IOU), with every gamma it came from
    res["union"] = []
    for gd in gen:
        for m in gd["inRange"]:
            mergeMask(res["union"], m, gd["gamma"])
    res["shortlist"] = []
    for m in res["union"]:
        mk = m["mask"] if tol <= 0 else cv2.dilate(m["mask"].astype(np.uint8), np.ones((2 * tol + 1,) * 2, np.uint8)) > 0
        held = [i for i, (x, y) in enumerate(pts) if 0 <= y < h and 0 <= x < w and mk[y, x]]
        if held:
            m["held"] = held
            res["shortlist"].append(m)
    res["gen"], res["genBox"], res["tGen"] = gen, (x0, y0, x1, y1), time.perf_counter() - t0
    res["genNote"] = "YOLO boxes" if yolo is not None else "no YOLO weights: the generator's grid alone"
    # (10) CHANGES 426: the head side and the leg side; no shortlisted mask holding a head-side point -> more gammas
    # CHANGES 432 (Uddi 10:43): the head is no longer looked for on a side decided beforehand - the black pieces cannot
    # tell (the legs' end over the plate washer can be the larger piece, the head's loop a thin crescent). The candidates
    # of BOTH ends are judged by the head rules; the winner's end is the head side, the other the legs. pinSides gives the
    # axis (and a first guess of the sides, used only when no head is confirmed). No head confirmed -> more gammas.
    sides = pinSides(res, pr)
    res["sides"] = sides
    res["headTries"] = []
    res["head"] = confirmHead(res)
    # CHANGES 435 (3): more gammas only when the head end (both ends when the legs are not known) has no compact mask -
    # a mask that is there but fails a figure is not helped by another gamma (the same masks came back every time)
    if not res["head"]["confirmed"] and not res["head"]["compactThere"] and pts:
        from camera.CapMaskFinder import applyGamma
        for g in HEAD_GAMMAS:
            if g not in _GEN_CACHE[key]:
                _GEN_CACHE[key][g] = generate([applyGamma(bil, g)])[0]
            new = 0
            for m in _GEN_CACHE[key][g]:
                if not (lo <= m["area"] <= hi):
                    continue
                e = mergeMask(res["union"], m, g, extra=True)
                if e.get("extra") and len(e["gammas"]) == 1 and "held" not in e:     # a mask not seen at any gamma before
                    mk = e["mask"] if tol <= 0 else cv2.dilate(e["mask"].astype(np.uint8), np.ones((2 * tol + 1,) * 2, np.uint8)) > 0
                    held = [i for i, (x, y) in enumerate(pts) if 0 <= y < h and 0 <= x < w and mk[y, x]]
                    e["held"] = held
                    if held:
                        res["shortlist"].append(e)
                        new += 1
            res["head"] = confirmHead(res)
            res["headTries"].append((g, len(_GEN_CACHE[key][g]), new, res["head"]["confirmed"]))
            if res["head"]["confirmed"] or res["head"]["compactThere"]:
                break
    res["headFound"] = res["head"]["confirmed"]
    hd_ = res["head"]
    sgn = None
    if hd_["confirmed"]:
        b = hd_["best"]
        cx, cy = res["centre"]
        u = (np.cos(np.radians(sides["axis"])), np.sin(np.radians(sides["axis"])))
        sgn = 1 if (b["cx"] - cx) * u[0] + (b["cy"] - cy) * u[1] >= 0 else -1
    elif hd_.get("legsEnd"):
        sgn = -hd_["legsEnd"]
    if sgn is not None and sides.get("axis") is not None:
        # the sides from the confirmed head (or, without one, the legs' end): its end of the axis = head side
        cx, cy = res["centre"]
        u = (np.cos(np.radians(sides["axis"])), np.sin(np.radians(sides["axis"])))
        sides["headDeg"] = (sides["axis"] if sgn > 0 else sides["axis"] + 180) % 360
        sides["head"] = [i for i, (x, y) in enumerate(pts) if ((x - cx) * u[0] + (y - cy) * u[1] >= 0) == (sgn > 0)]
        sides["legs"] = [i for i in range(len(pts)) if i not in set(sides["head"])]
        for pc in sides.get("pieces", []):
            pc["side"] = "head" if (pc["t"] >= 0) == (sgn > 0) else "legs"
        sides["how"] += "; sides set by the confirmed head" if hd_["confirmed"] else "; sides set by the legs' masks"
    res["tGen"] = time.perf_counter() - t0
    return res


def mergeMask(kept, m, gamma, extra=False):
    """CHANGES 435 (4): add mask m (from gamma) to the list kept unless it overlaps one there by IoU > MASK_DUP_IOU - then
    only its gamma is noted on that one. Returns the entry of kept that holds it."""
    a = m["mask"]
    na = int(m["area"])
    for e in kept:
        inter = int((e["mask"] & a).sum())
        if inter and inter / max(na + int(e["area"]) - inter, 1) > MASK_DUP_IOU:
            if gamma not in e["gammas"]:
                e["gammas"].append(gamma)
            return e
    e = dict(m, gamma=gamma, gammas=[gamma], extra=extra)
    e.pop("held", None)
    kept.append(e)
    return e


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


def pinSides(res, pr):
    """CHANGES 426: the pin's axis through the washer's centre and the black pieces on each side of the centre along it.
    Axis: the QR code's side (v2's PIN_AXES, LH 116.7 / RH 64.5 deg) - auto: the pieces' own axis (mean of the doubled
    angles of their centroids round the centre, weighted by area). Head side = the side holding the largest piece.
    CHANGES 430 (Uddi 10:22 - the legs were taken for the head): head side = the side whose pieces look least like legs.
    Each piece's oval of the same second moments: elongation = long / short axis; it is leg-like when the long axis lies
    within LEG_AXIS_TOL_DEG of the pin axis; a side's legness = the area-weighted elongation of its leg-like pieces (1 per
    other piece). The side with the larger legness = the legs, the other the head (even when it holds no piece: then no
    head mask). Equal (no leg-like piece) -> the side of the largest piece, as in 426.
    Returns dict(axis deg, how, head = indices of head-side points, legs = indices of leg-side points, pieces)."""
    cx, cy = res["centre"]
    pieces = {}
    for i, (x, y, area, q) in enumerate(pr["pos"]):
        pc = pieces.setdefault(q, dict(q=q, area=area, pts=[]))
        pc["pts"].append(i)
    for pc in pieces.values():
        xs = [pr["pos"][i][0] for i in pc["pts"]]
        ys = [pr["pos"][i][1] for i in pc["pts"]]
        pc["c"] = (float(np.mean(xs)), float(np.mean(ys)))
    side = V2.PIN_SIDE.get("side", "auto")
    if side in V2.PIN_AXES:
        axis, how = float(V2.PIN_AXES[side]), f"the QR code's side {side}"
    elif pieces:
        a2 = [(2 * np.arctan2(pc["c"][1] - cy, pc["c"][0] - cx), pc["area"]) for pc in pieces.values()]
        sx_, sy_ = sum(np.cos(a) * w_ for a, w_ in a2), sum(np.sin(a) * w_ for a, w_ in a2)
        axis, how = float(np.degrees(np.arctan2(sy_, sx_) / 2) % 180), "the pieces' own axis (side auto)"
    else:
        return dict(axis=None, how="no black piece", head=[], legs=[], pieces=[])
    u = (np.cos(np.radians(axis)), np.sin(np.radians(axis)))
    for pc in pieces.values():
        pc["t"] = (pc["c"][0] - cx) * u[0] + (pc["c"][1] - cy) * u[1]
    lab = pr.get("pieceLab")
    for pc in pieces.values():
        pc["elong"], pc["legLike"] = 1.0, False
        if lab is None:
            continue
        mo = cv2.moments((lab == pc["q"]).astype(np.uint8), binaryImage=True)
        if mo["m00"] < 5:
            continue
        mu20, mu02, mu11 = mo["mu20"] / mo["m00"], mo["mu02"] / mo["m00"], mo["mu11"] / mo["m00"]
        cm, df = (mu20 + mu02) / 2, np.sqrt(((mu20 - mu02) / 2) ** 2 + mu11 ** 2)
        pc["elong"] = float(np.sqrt(max(cm + df, 1e-9) / max(cm - df, 1e-9)))
        pc["theta"] = float(np.degrees(0.5 * np.arctan2(2 * mu11, mu20 - mu02)) % 180)
        pc["legLike"] = _angDiff180(pc["theta"], axis) <= LEG_AXIS_TOL_DEG and pc["elong"] > float(OPTIONS["headAspect"])
    legness = {}
    for sgn in (1, -1):
        on = [pc for pc in pieces.values() if (pc["t"] >= 0) == (sgn > 0)]
        tot = sum(pc["area"] for pc in on)
        legness[sgn] = sum(pc["area"] * (pc["elong"] if pc["legLike"] else 1.0) for pc in on) / tot if tot else 0.0
        if not any(pc["legLike"] for pc in on):
            legness[sgn] = 0.0
    if legness[1] != legness[-1]:
        headSign = 1 if legness[1] < legness[-1] else -1
        how += f"; head = the side without / with fewer leg-like pieces (legness {max(legness.values()):.1f} vs {min(legness.values()):.1f})"
    else:
        biggest = max(pieces.values(), key=lambda pc: pc["area"])
        headSign = 1 if biggest["t"] >= 0 else -1
        how += "; no leg-like piece: head = the side of the largest piece"
    head, legs = [], []
    for pc in pieces.values():
        pc["side"] = "head" if (pc["t"] >= 0) == (headSign > 0) else "legs"
        (head if pc["side"] == "head" else legs).extend(pc["pts"])
    return dict(axis=axis, how=how, head=head, legs=legs, headDeg=(axis if headSign > 0 else axis + 180) % 360,
                pieces=sorted(pieces.values(), key=lambda pc: -pc["area"]))


def _colour(i):
    """A reddish colour per mask (BGR; CHANGES 426: red high, blue / green low, so the masks stand out)."""
    rng = np.random.default_rng(i * 7919 + 13)
    return int(rng.integers(0, 110)), int(rng.integers(0, 140)), int(rng.integers(200, 256))


def genPicture(geo, res, key):
    """(4) - (8) pictures for the top-right panel, zoomed as (9)."""
    half = int(OPTIONS["discR"]) + 4
    sep = lambda a: cv2.copyMakeBorder(a, 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=(128, 128, 128))
    grid = lambda ts: np.vstack([np.hstack([sep(t) for t in ts[:2]]), np.hstack([sep(t) for t in ts[2:4]])])
    pos = [(x, y) for x, y, *_ in (res.get("prompts") or {}).get("pos", [])]
    sides = res.get("sides") or {}
    headSet = set(sides.get("head", []))

    def dots(img):
        if sides.get("axis") is not None and key in ("union", "keep", "head"):
            cx, cy = res["centre"]
            r = float(OPTIONS["discR"])
            a = np.radians(sides["headDeg"])
            cv2.line(img, (int(round(cx - r * np.cos(a))), int(round(cy - r * np.sin(a)))),
                     (int(round(cx + r * np.cos(a))), int(round(cy + r * np.sin(a)))), (150, 150, 150), 1, cv2.LINE_AA)
        for i, (x, y) in enumerate(pos):
            col = (HEAD_COLOUR if i in headSet else LEG_COLOUR) if sides else POS_COLOUR
            cv2.circle(img, (int(round(x)), int(round(y))), 1, col, -1)
        return img
    if key == "bg":
        return view(geo, res, res["bg"], half)
    if key == "bil":
        return view(geo, res, res["bil"], half)
    if key == "gam":
        return grid([view(geo, res, g, half) for g in res["gams"]] + [view(geo, res, res["bil"], half)])
    gen = res.get("gen")
    if not gen:
        return view(geo, res, geo["crop"], half)
    if key == "head":
        hd = res.get("head") or {}
        img = geo["crop"].copy()
        over = img.copy()
        for j, c in enumerate(hd.get("cands", [])):
            over[c["mask"]] = _colour(j)
        img = cv2.addWeighted(over, 0.5, img, 0.5, 0)
        # CHANGES 433: every other oval thin red first, the head finally identified last, thick green, on top of them
        for l_ in hd.get("legs", []):
            cs, _ = cv2.findContours(l_["mask"].astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            cv2.drawContours(img, cs, -1, LEGS_DRAW_COLOUR, 2)
        best = hd.get("best") if hd.get("confirmed") else None
        order = [c for c in hd.get("cands", []) if c is not best] + ([best] if best is not None else [])
        for c in order:
            col, th = (HEAD_OK_COLOUR, 3) if c is best else (HEAD_NOTOK_COLOUR, 1)
            cv2.drawContours(img, c["outline"], -1, col, 1)                 # CHANGES 438: the outer profile traced
            cv2.ellipse(img, (int(round(c["cx"])), int(round(c["cy"]))), (max(int(round(c["a"])), 1), max(int(round(c["b"])), 1)),
                        c["theta"], 0, 360, col, th, cv2.LINE_AA)
            cv2.line(img, (int(round(res["centre"][0])), int(round(res["centre"][1]))), (int(round(c["cx"])), int(round(c["cy"]))),
                     col, 2 if c is best else 1, cv2.LINE_AA)
        return view(geo, res, dots(img), half)
    if key in ("union", "keep"):
        masks = res["union"] if key == "union" else res["shortlist"]
        img = geo["crop"].copy()
        over = img.copy()
        for j, m in enumerate(masks):
            over[m["mask"]] = _colour(j)
        img = cv2.addWeighted(over, 0.5, img, 0.5, 0)
        for j, m in enumerate(masks):
            cs, _ = cv2.findContours(m["mask"].astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            cv2.drawContours(img, cs, -1, _colour(j), 1)
        return view(geo, res, dots(img), half)
    tiles = []
    for gi, gd in enumerate(gen):
        img = _bgr(res["gams"][gi])
        masks = gd["inRange"] if key == "gen" else gd["kept"]
        over = img.copy()
        for j, m in enumerate(masks):
            over[m["mask"]] = _colour(j)
        img = cv2.addWeighted(over, 0.55, img, 0.45, 0)
        for j, m in enumerate(masks):
            cs, _ = cv2.findContours(m["mask"].astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            cv2.drawContours(img, cs, -1, _colour(j), 1)
        tiles.append(view(geo, res, dots(img), half))
    if key == "gen":
        tiles.append(view(geo, res, res["bil"], half))
    else:
        img = geo["crop"].copy()
        for gi, gd in enumerate(gen):
            for m in gd["kept"]:
                cs, _ = cv2.findContours(m["mask"].astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
                cv2.drawContours(img, cs, -1, MASK_COLOURS[gi], 1)
        tiles.append(view(geo, res, dots(img), half))
    return grid(tiles)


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


def _bgr(g):
    return cv2.cvtColor(g, cv2.COLOR_GRAY2BGR) if g.ndim == 2 else g.copy()


def _mask(m):
    return np.where(m, 255, 0).astype(np.uint8)


def view(geo, res, img, half=VIEW_HALF):
    """The crop +- half round the washer's centre (edges padded white)."""
    VIEW_HALF = half
    cx, cy = (int(round(v)) for v in res["centre"])
    img = _bgr(img)
    pad = VIEW_HALF + 2
    big = cv2.copyMakeBorder(img, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=(255, 255, 255))
    return big[cy + pad - VIEW_HALF:cy + pad + VIEW_HALF + 1, cx + pad - VIEW_HALF:cx + pad + VIEW_HALF + 1].copy()


def drawProfiles(geo, img, centre=None, circle=False):
    out = _bgr(img)
    cv2.polylines(out, [np.round(np.asarray(geo["outline"]["pts"], float)).astype(np.int32)], True, OUTER_COLOUR, 1, cv2.LINE_AA)
    ic = geo["innerCentre"]
    cv2.circle(out, (int(round(ic[0])), int(round(ic[1]))), int(round(geo["rInnerUsed"])), INNER_COLOUR, 1, cv2.LINE_AA)
    if centre is not None:
        c = (int(round(centre[0])), int(round(centre[1])))
        cv2.drawMarker(out, c, CENTRE_COLOUR, cv2.MARKER_CROSS, 9, 1)
        if circle:
            cv2.circle(out, c, int(OPTIONS["circleR"]), CIRCLE_COLOUR, 1, cv2.LINE_AA)
    return out


def stepPicture(geo, res, key):
    crop = geo["crop"]
    pics = {"a": lambda: drawProfiles(geo, crop),
            "mask": lambda: _mask(res["washer"]),
            "b": lambda: drawProfiles(geo, crop, res["centre"], circle=True),
            "circle": lambda: res["circleCut"],
            "c": lambda: res["otsu"],
            "d": lambda: res["white"],
            "fmask": lambda: _mask(res["ring"]),
            "f": lambda: res["ringInv"],
            "h": lambda: res["opened"],
            "i": lambda: res["cleaned"],
            "p": lambda: promptPicture(geo, res),
            "sam": lambda: samPicture(geo, res)}
    if key in ("bg", "bil", "gam", "gen", "union", "keep", "head"):
        return genPicture(geo, res, key)
    return pics[key]() if key == "sam" else view(geo, res, pics[key]())


def stepLines(geo, res, upto):
    keys = [k for k, _ in STEPS[:upto + 1]]
    cx, cy = res["centre"]
    lines = [f"{geo['name']} ({geo['label'] or '-'}), model {geo.get('model', '-')}",
             f"TIME {res.get('tTotal', 0):.2f} s for this picture - v2's geometry {geo.get('tLoad', 0):.2f} s; steps b) - (2) {res.get('tSteps', 0) * 1000:.1f} ms; masks (4) - (10) {res.get('tGen', 0):.2f} s"]
    for i, (k, title) in enumerate(STEPS[:upto + 1]):
        lines.append(f"{i + 1}. {title}")
        if k == "a":
            ro = np.hypot(np.asarray(geo["outline"]["pts"])[:, 0] - geo["cc"][0], np.asarray(geo["outline"]["pts"])[:, 1] - geo["cc"][1])
            lines.append(f"   outer profile: {len(geo['outline']['pts'])} points, r {ro.min():.1f} - {ro.max():.1f} round C "
                         f"({geo['cc'][0]:.1f}, {geo['cc'][1]:.1f}); scallop amplitude "
                         f"{(geo.get('outlineFit') or {}).get('scallop', float('nan')):.2f} px")
            lines.append(f"   inner profile: ({geo['innerCentre'][0]:.1f}, {geo['innerCentre'][1]:.1f}) r {geo['rInnerUsed']:.1f} - {geo['innerNote']}")
        elif k == "mask":
            lines.append(f"   washer mask {int(res['washer'].sum())} px (inside the outer profile {int(res['insideOuter'].sum())} px)")
        elif k == "b":
            lines.append(f"   centre ({cx:.1f}, {cy:.1f}) in the crop = ({cx + geo['x0']:.1f}, {cy + geo['y0']:.1f}) in the picture; "
                         f"outer profile r {res['rOuter'].min():.1f} - {res['rOuter'].max():.1f} round it; circle r {OPTIONS['circleR']:g}: "
                         f"{int(res['circle'].sum())} px")
            if res["clipped"]:
                lines.append(f"   WARNING: {res['clipped']} px of the washer lie outside the circle (outer profile beyond r {OPTIONS['circleR']:g})")
        elif k == "c":
            lines.append(f"   Otsu threshold {res['otsuT']:.0f} (from the circle's {int(res['circle'].sum())} px); "
                         f"black {int(((res['otsu'] == 0) & res['circle']).sum())} px, white {int(((res['otsu'] == 255) & res['circle']).sum())} px")
        elif k == "fmask":
            lines.append(f"   ring mask {int(res['ring'].sum())} px (outer profile to r {OPTIONS['circleR']:g})")
        elif k == "f":
            lines.append(f"   inverted: black (was white in Otsu) {int(((res['ringInv'] == 0) & res['ring']).sum())} px, "
                         f"white (was black) {int(((res['ringInv'] == 255) & res['ring']).sum())} px")
        elif k == "h":
            lines.append(f"   kernel {OPTIONS['openK']:g}, {OPTIONS['openOn']}: black {int((res['opened'] == 0).sum())} px "
                         f"(before {int((res['ringInv'] == 0).sum())})")
        elif k == "i":
            same = bool(np.array_equal(res["pepper"], res["pepperCC"]))
            lines.append(f"   {len(selsFor(int(OPTIONS['pepperMax'])))} Sels (8-connected shapes of 1 - {OPTIONS['pepperMax']:g} px), {res['tHmt'] * 1000:.0f} ms: "
                         f"{int(res['pepper'].sum())} px of pepper cleared; black left {int((res['cleaned'] == 0).sum())} px; "
                         f"check against connected components of <= {OPTIONS['pepperMax']:g} px: {'the same' if same else 'DIFFERENT'}")
        elif k == "p":
            pr = res.get("prompts") or {}
            pieces = sorted({a for _, _, a, *_ in pr.get("pos", [])}, reverse=True)
            lines.append(f"   positive {len(pr.get('pos', []))} in {len(pieces)} black pieces (innermost point, then {OPTIONS['posDepth']:g} px in "
                         f"from the edge, >= {OPTIONS['posSpacing']:g} px apart): " +
                         "; ".join(f"piece {a} px: {sum(1 for _, _, b, *_ in pr['pos'] if b == a)}" for a in pieces))
            lines.append("      " + ", ".join(f"({x:.0f}, {y:.0f})" for x, y, *_ in pr.get("pos", [])))
        elif k == "bg":
            lines.append(f"   the disc r {OPTIONS['discR']:g} round the centre cut out (outside 0), pixBackgroundNorm_masked on it, tiles "
                         f"{OPTIONS['bgTile']:g} x {OPTIONS['bgTile']:g} (thresh 100, bgval 200) - as SAMSegmentation_v0.996")
        elif k == "bil":
            lines.append("   bilateral d 5, sigmaColor 50, sigmaSpace 75")
        elif k == "gam":
            lines.append("   gamma " + ", ".join(f"{g:g}" for g in GAMMAS) + " - 255 (v / 255) ^ (1 / gamma): 0.5 darker, 3.0 brighter")
        elif k == "gen":
            if res.get("gen"):
                x0, y0, x1, y1 = res["genBox"]
                lines.append(f"   generator on the whole crop: {res['genNote']}, conf {OPTIONS['yoloConf']:.2f}, IoU {OPTIONS['yoloIou']:.2f}, "
                             f"grid {OPTIONS['pointsPerSide']:g} per side; {res['tGen']:.2f} s (masks cached per picture and these values)")
                for gd in res["gen"]:
                    lines.append(f"   gamma {gd['gamma']:g}: {gd['all']} masks, {len(gd['inRange'])} of {OPTIONS['areaMin']:g} - {OPTIONS['areaMax']:g} px: "
                                 + ", ".join(str(m["area"]) for m in sorted(gd["inRange"], key=lambda m: -m["area"])))
            else:
                lines.append(f"   {res.get('genNote', '')}")
        elif k == "union":
            if res.get("gen"):
                u = np.zeros(geo["crop"].shape[:2], bool)
                for m in res["union"]:
                    u |= m["mask"]
                lines.append(f"   union: {len(res['union'])} distinct masks (same mask at several gammas kept once, IoU > {MASK_DUP_IOU:g}; "
                             + ", ".join(f"gamma {gd['gamma']:g}: {len(gd['inRange'])}" for gd in res["gen"])
                             + f"), {int(u.sum())} px together")
        elif k == "keep":
            if res.get("gen"):
                s_ = np.zeros(geo["crop"].shape[:2], bool)
                for m in res["shortlist"]:
                    s_ |= m["mask"]
                lines.append(f"   shortlist: {len(res['shortlist'])} of the {len(res['union'])} distinct masks hold a positive point (tolerance "
                             f"{OPTIONS['pointTol']:g} px), {int(s_.sum())} px together:")
                sd = res.get("sides") or {}
                headSet = set(sd.get("head", []))
                for m in res["shortlist"]:
                    where = "head" if headSet & set(m["held"]) else "legs"
                    lines.append(f"      gamma {_gam(m)}{' (head retry)' if m.get('extra') else ''}: {m['area']} px, score {m['iou']:.2f}, "
                                 f"points {len(m['held'])}, {where} side")
                if sd.get("axis") is not None:
                    lines.append(f"   pin axis {sd['axis']:.1f} deg ({sd['how']}), head towards {sd['headDeg']:.0f} deg; "
                                 f"pieces: " + ", ".join(f"{pc['area']} px {pc['side']} (elong {pc.get('elong', 1):.1f}{', leg-like' if pc.get('legLike') else ''})" for pc in sd["pieces"]))
                    lines.append(f"   head side: {len(sd['head'])} points, mask " + ("found" if res.get("headFound") else "NOT found")
                                 + (" - retried at gamma " + ", ".join(f"{g:g} ({n} masks, {k} new holding a point{', head confirmed' if ok else ''})" for g, n, k, ok in res["headTries"])
                                    if res.get("headTries") else "") + f"; leg side: {len(sd['legs'])} points")
                else:
                    lines.append(f"   pin sides: {sd.get('how', '-')}")
        elif k == "head":
            hd = res.get("head") or {}
            lines.append(f"   HEAD {'CONFIRMED' if hd.get('confirmed') else 'NOT CONFIRMED'} - {hd.get('note', '-')}; rules (on the filled outer profile): area / oval area "
                         f"{OPTIONS['headFillMin']:.2f} - {OPTIONS['headFillMax']:.2f}, aspect <= {OPTIONS['headAspect']:g}, major / minor axis within {OPTIONS['headAxisTol']:g} deg of the pin axis, centre within "
                         f"{OPTIONS['headDirTol']:g} deg of the pin axis (either end), balance >= {OPTIONS['headBalance']:.2f}, gap to the spindle "
                         f"(washer's inner profile) <= {OPTIONS['headGap']:g} px")
            lines.append(f"   legs: " + (f"the {hd['legsDeg']:.0f} deg end - " if hd.get("legsEnd") else "") + hd.get("legsHow", "-")
                         + (" (" + "; ".join(f"{l_['area']} px, aspect {l_['aspect']:.1f}, axis {l_['theta']:.0f} deg" for l_ in hd.get("legs", [])) + ")"
                            if hd.get("legs") else "") + f"; leg mask = aspect >= {OPTIONS['legAspect']:g}, touching the spindle; V = "
                         f">= {OPTIONS['legSpread']:g} deg apart; head candidates only at the other end when the legs are known")
            for c in hd.get("cands", []):
                ck = c["checks"]
                yn = lambda b: "ok" if b else "FAIL"
                lines.append(f"   {'>> ' if c is hd.get('best') else '   '}{c['name']}: {c['area']} px, oval {2 * c['a']:.1f} x {2 * c['b']:.1f} at "
                             f"{c['theta']:.0f} deg; outer profile {c['area']} px (mask {c['rawArea']} px) / oval {c['ovalArea']:.0f} px = {c['fill']:.2f} {yn(ck['fill'])} (ellipse IoU {c['ellIou']:.2f}, solidity {c['solidity']:.2f}); aspect {c['a'] / max(c['b'], 1e-6):.1f} {yn(ck['compact'])}; {c['along']} axis {c['dAxis']:.0f} deg off "
                             f"{yn(ck['axis'])}; direction {c['dirDeg']:.0f} deg, {c['dDir']:.0f} off {yn(ck['direction'])}; balance "
                             f"{c['balance']:.2f} {yn(ck['balance'])}; gap {c['gap']:.1f} px {yn(ck['touching'])}; "
                             f"off the head line {c['line']:.1f}: {c['dLine']:.1f} deg; oval area {c['ovalArea']:.0f} px")
        elif k == "sam":
            if res.get("samNote"):
                lines.append(f"   {res['samNote']}")
            elif res.get("pin") is not None:
                lines.append(f"   per black piece, input {OPTIONS['samInput']}, MobileSAM {res['tSam'] * 1000:.0f} ms: pin (union, green, top left) {int(res['pin'].sum())} px - "
                             f"on the washer {int((res['pin'] & res['washer']).sum())} px "
                             f"({100 * (res['pin'] & res['washer']).sum() / max(res['washer'].sum(), 1):.1f} % of it), on the plate washer ring "
                             f"{int((res['pin'] & res['ring']).sum())} px; kept: the largest mask with <= {OPTIONS['washerShare']:.2f} of the washer, "
                             f"<= {OPTIONS['innerShare']:.2f} of the inside of the inner profile "
                             f"and score >= {OPTIONS['scoreMin']:.2f}")
                for k_, pc in enumerate(sorted(res["pieces"], key=lambda pc: -pc["area"])):
                    where = ("top right, magenta", "bottom left, light blue", "bottom right, orange")[k_] if k_ < 3 else "not shown"
                    lines.append(f"   piece {pc['area']} px ({pc['nPos']} positive, {where}): "
                                 + (f"kept mask {pc['pick']['i'] + 1} - {pc['pick']['px']} px" if pc["pick"] else "no mask passed - none kept"))
                    lines.append("      " + "; ".join(f"mask {c['i'] + 1}: {c['px']} px, score {c['score']:.2f}, washer share {c['share']:.2f}, inner share {c['shareIn']:.2f}"
                                                     + ("" if c["ok"] else " - rejected") for c in pc["cands"]))
            else:
                lines.append(f"   all prompts, one call, input {OPTIONS['samInput']}, MobileSAM {res['tSam'] * 1000:.0f} ms: {len(res['samMasks'])} masks")
                names = ("1 (top left, magenta)", "2 (top right, light blue)", "3 (bottom left, orange)")
                for (m, sc), nm in zip(res["samMasks"], names):
                    lines.append(f"   {nm}: {int(m.sum())} px, score {sc:.3f}; on the washer {int((m & res['washer']).sum())} px, "
                                 f"on the plate washer ring {int((m & res['ring']).sum())} px, inside the inner profile "
                                 f"{int((m & res['insideInner']).sum())} px")
    return lines


def loadOne(path, label, model, models):
    t0 = time.perf_counter()
    geo = V2.geometry(path, label, model, models, im=cv2.imread(str(path)))
    geo["tLoad"], geo["model"] = time.perf_counter() - t0, model
    if geo.get("crop") is None or geo.get("outline") is None or geo.get("rInner") is None:
        return geo, None
    innerProfile(geo)
    t1 = time.perf_counter()
    res = process(geo)
    res["tSteps"] = time.perf_counter() - t1
    maskStep(geo, res, models[0] if models else None)       # CHANGES 425: samStep (prompted MobileSAM) no longer run
    res["tTotal"] = time.perf_counter() - t0
    print(f"TIME {geo['name']}: {res['tTotal']:.2f} s per picture (v2's geometry {geo['tLoad']:.2f} s, steps b) - (2) "
          f"{res['tSteps']:.2f} s, masks (4) - (10) {res.get('tGen', 0):.2f} s)", flush=True)
    return geo, res


def runAuto(folder, model):
    items = picturesIn(folder)
    models = S.setUp()[:3]
    print(f"{len(items)} pictures in {folder}", flush=True)
    done = heads = 0
    for p, lab in items:
        try:
            geo, res = loadOne(p, lab, model, models)
        except Exception as e:
            traceback.print_exc()
            print(f"{p.name}: exception {e}", flush=True)
            continue
        if res is None:
            print(f"{p.name} ({lab or '-'}): not processed - {geo.get('note')}", flush=True)
            continue
        done += 1
        heads += bool((res.get("head") or {}).get("confirmed"))
        print("\n".join(stepLines(geo, res, len(STEPS) - 1)) + "\n", flush=True)
    print(f"RESULT {done} of {len(items)} pictures through every step; pin head confirmed on {heads}", flush=True)


NOT_OK_WAV = HERE.parents[1] / "wavs" / "BadComponent.wav"   # CHANGES 437: the machine's own NOT OK sound (1.8 s)


def playHeadSound(confirmed):
    """CHANGES 428: a short high beep for a confirmed head; not confirmed: since CHANGES 437 (Uddi 23:45) the machine's
    BadComponent.wav (as the heartbeat server plays it; the grating beeps of 432 only if the file is missing). Windows
    winsound; elsewhere the terminal bell. In a thread, so the window does not wait."""
    def play():
        try:
            import winsound
            if confirmed:
                winsound.Beep(1800, 120)
            elif NOT_OK_WAV.is_file():
                winsound.PlaySound(str(NOT_OK_WAV), winsound.SND_FILENAME)
            else:
                for _ in range(2):
                    winsound.Beep(180, 70)
                    winsound.Beep(140, 70)
        except Exception:
            print("\a" if confirmed else "\a\a\a", end="", flush=True)
    threading.Thread(target=play, daemon=True).start()


def main():
    from PySide6.QtCore import Qt, QObject, Signal, QTimer
    from PySide6.QtGui import QImage, QPixmap
    from PySide6.QtWidgets import (QApplication, QComboBox, QDoubleSpinBox, QSpinBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
                                   QMainWindow, QPlainTextEdit, QPushButton, QSizePolicy, QVBoxLayout, QWidget)

    class Picture(QLabel):
        """A picture that keeps its aspect when the panel is resized (as v2's)."""
        def __init__(self, title):
            super().__init__()
            self.setAlignment(Qt.AlignCenter)
            self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
            self.setStyleSheet("QLabel { background: black; }")
            self.setToolTip(title)
            self.bgr = None

        def show_(self, bgr):
            self.bgr = bgr
            self._draw()

        def _draw(self):
            if self.bgr is None:
                self.clear()
                return
            rgb = cv2.cvtColor(_bgr(self.bgr), cv2.COLOR_BGR2RGB)
            img = QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.strides[0], QImage.Format_RGB888).copy()
            self.setPixmap(QPixmap.fromImage(img).scaled(max(self.width(), 10), max(self.height(), 10), Qt.KeepAspectRatio,
                                                         Qt.FastTransformation))

        def resizeEvent(self, e):
            self._draw()
            super().resizeEvent(e)

    class Bridge(QObject):
        loaded = Signal(object)
        status = Signal(str)

    class Window(QMainWindow):
        def __init__(self, folder):
            super().__init__()
            self.setWindowTitle("Study_SplitPin_Steps_NoColour_v3 - washer, circle, Otsu, ring inverted, open, pepper, MobileSAM")
            self.items, self.geo, self.res, self.models, self.step, self.busy = [], None, None, None, -1, False
            self.afterLoadStep = 0          # CHANGES 427: the step an action button asked for, shown once the picture is loaded
            self.loadedKey = None           # (picture index, model, side) of the picture now loaded
            self.bridge = Bridge()
            self.bridge.loaded.connect(self.onLoaded)
            self.bridge.status.connect(lambda s: self.status.setText(s))
            central = QWidget()
            lay = QVBoxLayout(central)
            row = QHBoxLayout()
            fb = QPushButton("Folder...")
            fb.clicked.connect(self.chooseFolder)
            self.pictureBox = QComboBox()
            self.pictureBox.setMinimumWidth(320)
            # CHANGES 427 (Uddi 09:28): no listeners on the input boxes - only the action buttons read them and compute
            prev, nxt = QPushButton("< Picture"), QPushButton("Picture >")
            prev.clicked.connect(lambda: self.act(0, move=-1))
            nxt.clicked.connect(lambda: self.act(0, move=+1))
            self.model = QComboBox()
            self.model.addItems(["DOST", "DOSTPLUS"])
            self.model.setCurrentText(S.arg("--model", "DOST").upper())
            self.side = QComboBox()
            self.side.addItems(["LH", "RH", "auto"])
            self.side.setCurrentText(V2.PIN_SIDE["side"])
            self.nextButton, back, runAll, reset = QPushButton("Next Step"), QPushButton("Back"), QPushButton("Run all"), QPushButton("Reset")
            self.nextButton.clicked.connect(lambda: self.act(self.step + 1))
            back.clicked.connect(lambda: self.act(self.step - 1))
            runAll.clicked.connect(lambda: self.act(len(STEPS) - 1))
            reset.clicked.connect(lambda: self.act(0))
            self.nextRunAll = QPushButton("Load next Picture and Run all")
            self.nextRunAll.clicked.connect(self.loadNextRunAll)
            self.stepLabel = QLabel("")
            for wdg in (fb, self.pictureBox, prev, nxt, self.nextRunAll, QLabel("Model"), self.model, QLabel("Side"), self.side,
                        self.nextButton, back, runAll, reset, self.stepLabel):
                row.addWidget(wdg)
            # CHANGES 422: the values on a second row, each with its default in the label
            row2, row3, row4 = QHBoxLayout(), QHBoxLayout(), QHBoxLayout()
            target = [row2]
            self.valueBoxes = {}

            def combo(key, label, items):
                c = QComboBox()
                c.addItems(items)
                c.setCurrentText(OPTIONS[key])
                target[0].addWidget(QLabel(f"{label} [{DEFAULTS[key]}]"))
                target[0].addWidget(c)
                self.valueBoxes[key] = c

            def spin(key, label, lo, hi, step, dec):
                sp = QDoubleSpinBox() if dec else QSpinBox()
                if dec:
                    sp.setDecimals(dec)
                sp.setRange(lo, hi)
                sp.setSingleStep(step)
                sp.setValue(OPTIONS[key])
                target[0].addWidget(QLabel(f"{label} [{DEFAULTS[key]:g}]"))
                target[0].addWidget(sp)
                self.valueBoxes[key] = sp

            spin("circleR", "circle r", 30, 78, 1, 0)
            spin("openK", "open kernel", 1, 31, 2, 0)
            combo("openOn", "open", OPEN_ON)
            spin("pepperMax", "pepper <= px", 1, 7, 1, 0)
            target[0] = row3
            spin("posSpacing", "pos. apart px", 1.0, 30.0, 0.5, 1)
            spin("posDepth", "pos. in from edge px", 0.0, 10.0, 0.5, 1)
            spin("discR", "disc r", 30, 118, 2, 0)
            spin("bgTile", "bg norm tile", 4, 120, 2, 0)
            target[0] = row4
            spin("pointsPerSide", "auto grid per side", 4, 64, 2, 0)
            spin("yoloConf", "YOLO conf", 0.0, 1.0, 0.01, 2)
            spin("yoloIou", "YOLO IoU", 0.0, 1.0, 0.01, 2)
            spin("areaMin", "mask px from", 1, 5000, 5, 0)
            spin("areaMax", "to", 1, 20000, 10, 0)
            spin("pointTol", "point tolerance px", 0, 10, 1, 0)
            row5 = QHBoxLayout()
            target[0] = row5
            spin("headFillMin", "head: outer profile / oval from", 0.0, 2.0, 0.01, 2)
            spin("headFillMax", "to", 0.0, 2.0, 0.01, 2)
            spin("headAxisTol", "axis tol deg", 0.0, 45.0, 1.0, 1)
            spin("headDirTol", "direction tol deg", 0.0, 90.0, 1.0, 1)
            spin("headBalance", "balance >=", 0.0, 1.0, 0.05, 2)
            spin("headGap", "gap to spindle <= px", 0.0, 60.0, 0.5, 1)
            spin("headAspect", "aspect <=", 1.0, 10.0, 0.1, 1)
            row6 = QHBoxLayout()
            target[0] = row6
            spin("headLineLH", "head line LH deg", 0.0, 180.0, 0.5, 1)
            spin("headLineRH", "RH deg", 0.0, 180.0, 0.5, 1)
            spin("headLineSig", "significantly closer by deg", 0.0, 45.0, 0.5, 1)
            spin("headOvalMin", "tie-break oval area >= px", 0.0, 2000.0, 5.0, 0)
            spin("legAspect", "leg aspect >=", 1.0, 20.0, 0.5, 1)
            spin("legSpread", "legs' V >= deg", 0.0, 90.0, 1.0, 0)
            defaults = QPushButton("Defaults")
            defaults.clicked.connect(self.setDefaults)
            row6.addWidget(defaults)
            self.runPics = QPushButton("Run pictures one after another")
            self.runPics.clicked.connect(self.toggleRunPictures)
            row5.addWidget(self.runPics)
            # CHANGES 434: pictures processed and their verdicts (the latest per picture; a picture run again replaces
            # its own entry, so it is not counted twice)
            self.verdicts = {}
            self.countLabel = QLabel("")
            self.countLabel.setStyleSheet("QLabel { font-weight: bold; }")
            row5.addWidget(self.countLabel)
            countReset = QPushButton("Reset counts")
            countReset.clicked.connect(lambda: (self.verdicts.clear(), self.showCounts()))
            row5.addWidget(countReset)
            self.showCounts()
            self.autoRun, self.autoStarted = False, False
            for r_ in (row2, row3, row4, row5, row6):
                r_.addStretch(1)
            row.addStretch(1)
            lay.addLayout(row)
            lay.addLayout(row2)
            lay.addLayout(row3)
            lay.addLayout(row4)
            lay.addLayout(row5)
            lay.addLayout(row6)
            mid = QFrame()
            grid = QGridLayout(mid)
            grid.setContentsMargins(0, 0, 0, 0)
            self.pics = [Picture(t) for t in ("Steps", "(3) - (9) positive points, masks, shortlist", "(1) opened", "(2) pepper cleared")]
            self.captions = []
            for i, pic in enumerate(self.pics):
                box = QWidget()
                bl = QVBoxLayout(box)
                bl.setContentsMargins(0, 0, 0, 0)
                bl.setSpacing(2)
                cap = QLabel(pic.toolTip())
                cap.setStyleSheet("QLabel { font-weight: bold; }")
                self.captions.append(cap)
                bl.addWidget(cap)
                bl.addWidget(pic, 1)
                box.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
                grid.addWidget(box, i // 2, i % 2)
            for k in (0, 1):
                grid.setRowStretch(k, 1)
                grid.setColumnStretch(k, 1)
            self.text = QPlainTextEdit()
            self.text.setReadOnly(True)
            self.status = QLabel("")
            left = QWidget()
            ll = QVBoxLayout(left)
            ll.setContentsMargins(0, 0, 0, 0)
            ll.addWidget(self.text, 1)
            ll.addWidget(self.status)
            lower = QWidget()
            lw = QHBoxLayout(lower)
            lw.setContentsMargins(0, 0, 0, 0)
            lw.addWidget(left, 25)
            lw.addWidget(mid, 75)
            lay.addWidget(lower, 1)
            self.setCentralWidget(central)
            if folder:
                self.setFolder(pathlib.Path(folder))

        def chooseFolder(self):
            chosen = QFileDialog.getExistingDirectory(self, "Folder of split pin pictures", str(HERE))
            if chosen:
                self.setFolder(pathlib.Path(chosen))

        def showCounts(self):
            n, ok = len(self.verdicts), sum(self.verdicts.values())
            self.countLabel.setText(f"processed {n}: OK {ok}, NOT OK {n - ok}")

        def countVerdict(self):
            """CHANGES 434: the shown picture's verdict (head confirmed = OK; not processed = NOT OK) into the counts."""
            if self.geo is None:
                return
            self.verdicts[self.geo["name"]] = bool(self.res is not None and (self.res.get("head") or {}).get("confirmed"))
            self.showCounts()

        def setFolder(self, folder):
            self.verdicts = {}
            if hasattr(self, "countLabel"):
                self.showCounts()
            self.items = picturesIn(folder)
            self.pictureBox.blockSignals(True)
            self.pictureBox.clear()
            self.pictureBox.addItems([f"{lab or '-'}  {p.name}" for p, lab in self.items])
            self.pictureBox.blockSignals(False)
            self.status.setText(f"{len(self.items)} pictures in {folder}")
            self.loadedKey = None
            if self.items:
                self.act(0)

        def readBoxes(self):
            """CHANGES 427: the input boxes' current values into OPTIONS and the side (read only by the action buttons)."""
            for k, wdg in self.valueBoxes.items():
                OPTIONS[k] = wdg.currentText() if isinstance(wdg, QComboBox) else wdg.value()
            V2.PIN_SIDE["side"] = self.side.currentText()

        def act(self, step, move=0):
            """CHANGES 427: every action button. Reads the boxes; a different picture / model / side -> load it (and go to
            `step` when loaded); other values changed since the last computation -> recompute; then show `step`."""
            if self.busy:
                self.status.setText("still working - wait")
                return
            if move:
                self.pictureBox.setCurrentIndex(max(0, min(self.pictureBox.currentIndex() + move, self.pictureBox.count() - 1)))
            self.readBoxes()
            key = (self.pictureBox.currentIndex(), self.model.currentText(), self.side.currentText())
            if self.res is None or key != self.loadedKey:
                self.afterLoadStep = step
                self.load()
            elif self.res.get("opts") != OPTIONS:
                self.reprocess()
                self.goto(step)
            else:
                self.goto(step)

        def load(self):
            i = self.pictureBox.currentIndex()
            if self.busy or not (0 <= i < len(self.items)):
                return
            self.busy = True
            self.nextButton.setEnabled(False)
            p, lab = self.items[i]
            self.pendingKey = (i, self.model.currentText(), self.side.currentText())
            self.pendingOpts = dict(OPTIONS)
            self.status.setText(f"{p.name}: holes, washer, outline, inner edge ...")
            threading.Thread(target=self._load, args=(p, lab, self.model.currentText()), daemon=True).start()

        def _load(self, p, lab, model):
            try:
                if self.models is None:
                    self.bridge.status.emit("Loading the hole finder and MobileSAM ...")
                    self.models = S.setUp()[:3]
                self.bridge.loaded.emit(loadOne(p, lab, model, self.models))
            except Exception as e:
                traceback.print_exc()
                self.bridge.loaded.emit((dict(name=p.name, label=lab, im=None, note=f"exception: {e}"), None))

        def onLoaded(self, out):
            self.busy = False
            self.nextButton.setEnabled(True)
            self.geo, self.res = out
            self.loadedKey = self.pendingKey
            self.countVerdict()
            if self.res is not None:
                self.res["opts"] = self.pendingOpts
            self.status.setText(f"{self.geo['name']} ({self.geo['label'] or '-'}) {self.geo.get('note', '')}"
                                + (f" - {self.res['tTotal']:.2f} s" if self.res is not None and 'tTotal' in self.res else ""))
            if self.res is None:
                for pic in self.pics:
                    pic.show_(None)
                im = self.geo.get("im")
                self.pics[0].show_(None if im is None else np.ascontiguousarray(im))
                self.text.setPlainText(f"{self.geo['name']}: not processed - {self.geo.get('note')}")
                self.stepLabel.setText("")
                if self.autoRun:
                    self.autoDone()
                return
            step, self.afterLoadStep = self.afterLoadStep, 0
            self.goto(step)
            if self.autoRun:
                self.autoDone()

        def loadNextRunAll(self):
            i = self.pictureBox.currentIndex()
            if self.busy or i + 1 >= self.pictureBox.count():
                self.status.setText("last picture" if i + 1 >= self.pictureBox.count() else "still loading")
                return
            self.act(len(STEPS) - 1, move=+1)

        def toggleRunPictures(self):
            """CHANGES 428: every picture from the one shown on, Run all on each; a short beep when the head is confirmed, a
            longer grating sound when not. Pressed again: stops after the current picture."""
            if self.autoRun:
                self.autoRun = False
                self.runPics.setText("Run pictures one after another")
                return
            self.autoRun, self.autoStarted = True, False
            self.runPics.setText("Stop")
            self.autoStep()

        def autoStep(self):
            if not self.autoRun:
                return
            self.act(len(STEPS) - 1, move=+1 if self.autoStarted else 0)
            self.autoStarted = True
            if not self.busy:                       # nothing to load: shown at once
                self.autoDone()

        def autoDone(self):
            confirmed = bool(self.res is not None and (self.res.get("head") or {}).get("confirmed"))
            playHeadSound(confirmed)
            if self.pictureBox.currentIndex() >= self.pictureBox.count() - 1:
                self.autoRun = False
                self.runPics.setText("Run pictures one after another")
                self.status.setText(self.status.text() + " - last picture")
                return
            QTimer.singleShot(400, self.autoStep)

        def setDefaults(self):
            """Only fills the boxes with the defaults (CHANGES 427: nothing computed until an action button)."""
            for k, wdg in self.valueBoxes.items():
                (wdg.setCurrentText if isinstance(wdg, QComboBox) else wdg.setValue)(DEFAULTS[k])

        def reprocess(self):
            """Recompute steps b) - (10) with OPTIONS (called by act only)."""
            if self.geo is None or self.res is None:
                return
            self.status.setText(f"{self.geo['name']}: recomputing ...")
            QApplication.processEvents()
            t0 = time.perf_counter()
            self.res = process(self.geo)
            self.res["tSteps"] = time.perf_counter() - t0
            maskStep(self.geo, self.res, self.models[0] if self.models else None)
            self.res["tTotal"] = self.geo.get("tLoad", 0) + time.perf_counter() - t0
            self.res["opts"] = dict(OPTIONS)
            self.countVerdict()
            self.status.setText(f"{self.geo['name']} ({self.geo['label'] or '-'}) - recomputed in {time.perf_counter() - t0:.2f} s")

        def goto(self, step):
            if self.res is None:
                return
            self.step = max(0, min(step, len(STEPS) - 1))
            key, title = STEPS[self.step]
            last0 = max(i for i, (k, _) in enumerate(STEPS[:self.step + 1]) if k not in SAM_KEYS)
            self.pics[0].show_(stepPicture(self.geo, self.res, STEPS[last0][0]))
            self.captions[0].setText(f"Step {last0 + 1} of {len(STEPS)}: {STEPS[last0][1]}")
            if key in SAM_KEYS:
                self.pics[1].show_(stepPicture(self.geo, self.res, key))
                self.captions[1].setText(f"Step {self.step + 1} of {len(STEPS)}: {title}")
            else:
                self.pics[1].show_(None)
                self.captions[1].setText("(3) - (9) positive points, masks, shortlist")
            reached = {k for k, _ in STEPS[:self.step + 1]}
            for pic, k in ((self.pics[2], "h"), (self.pics[3], "i")):
                pic.show_(stepPicture(self.geo, self.res, k) if k in reached else None)
            self.stepLabel.setText(f"step {self.step + 1} / {len(STEPS)}")
            self.text.setPlainText("\n".join(stepLines(self.geo, self.res, self.step)))

    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    try:
        from frontend.QtMessages import installQtMessageHandler
        installQtMessageHandler()
    except Exception:
        pass
    flagsWithValue = {S.arg(f) for f in ("--model", "--holes", "--sam", "--marker", "--side")}
    folder = next((a for a in sys.argv[1:] if not a.startswith("--") and a not in flagsWithValue), None)
    w = Window(folder or str(HERE / "splitpin_images_30nov"))
    w.resize(1600, 1000)
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    side = (S.arg("--side") or "auto").upper()
    V2.PIN_SIDE["side"] = "auto" if side not in ("LH", "RH") else side
    if "--auto" in sys.argv:
        flagsWithValue = {S.arg(f) for f in ("--model", "--holes", "--sam", "--marker", "--side")}
        folder = next((a for a in sys.argv[1:] if not a.startswith("--") and a not in flagsWithValue), None)
        runAuto(pathlib.Path(folder) if folder else HERE / "splitpin_images_30nov", S.arg("--model", "DOST").upper())
    else:
        main()
