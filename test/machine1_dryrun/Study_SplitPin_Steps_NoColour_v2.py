"""
Study_SplitPin_Steps_NoColour_v2 (CHANGES 315 - 322) - v1 with a new split pin head search. Since CHANGES 322 (Uddi,
2026-12-02 16:47) it is the head search of v3 (CHANGES 319 - 321: Uddi's plan of 16:14; headSearchV3 / headV3), replacing
v2's earlier one (CHANGES 318: the eye in M1 / M2 - headEndsV2 / headV2, kept, not used). The legs stay v1's.
Every step shown in the first picture (Next: H1 - H16, then the legs).
Part 1 - the top of the head, outside the washer:
  1. circle round C, the scallop profile's mean radius + HEAD3_BAND_PX;  2. the band between the scallops and it;
  3. Otsu in the band (its pixels only), threshold max(78, 1.2 x Otsu) - white;
  4. the white regions (>= HEAD3_MIN_REGION px; all of them - "at most 3, the largest" left the head out twice): the linear
     ones (elongation >= HEAD3_LINEAR_ELONG) discarded; the head = the one that re-enters the scallop profile (touches it
     in 2 places HEAD3_TOUCH_GAP_DEG apart, within HEAD3_TOUCH_PX); none -> the one spanning most along the edge for how
     far it sticks out;
  5. only that region white, "morph_open" 11 x 11 elliptical read on the black (Uddi's convention: the black opens, the
     white loop grows and fills its eye; a plain OpenCV open would erase a 4 - 6 px wire);
  6. C1 = the white blob's centroid;  7. S = the sector +- HEAD3_SECTOR_DEG round C - C1;  8. F1 = the inverse.
Part 2 - the head on the washer (CHANGES 323, Uddi 2026-12-02 17:09):
  (1) the washer mask: inside the scallop outline and at or outside today's inner circle (CHANGES 324); (2) a white copy with
  the mask's original; (3) bilateral d 5, sigmaColor 50, sigmaSpace 75, inputs only from within the mask
  (bilateralInMask); (4) contrast normalisation sx 5 sy 5 mindiff 45; (5) background normalisation sx 10 sy 10 thresh 50
  mincount 20 bgval 200 smooth 2 / 2; (6) global Otsu (mask only); (7) the black inside S kept; (8) close 7 x 7
  elliptical on the black (white holes filled), within the mask and S; (9) aggressive edge clean-up - a HEAD3_EDGE_STRIP
  (3) px strip along the scallop and the inner edge cleared, pieces under HEAD3_SPECK px dropped; (10) close 25 x 25 elliptical = F2; (11) F1 on F2; (12) close 9 x 9
  elliptical over the whole image; an oval on the outer profile of the black blob holding F1's = the head.
  No head region -> v1's head search. The head end handed to the legs = the nearest of v1's 4 axis ends.
Prototype (sandbox, fixed hub centre; 43 failing LH SW + 17 LH NE + 5 RH): part 1 picked the head's top in 65 of 65.

v1's description follows.

a copy of Study_SplitPin_Steps_FluorescentBlue for unpainted split pin legs (shiny metal
legs on the shiny washer; Uddi, 2026-12-01 00:40; CHANGES 284).

The first steps are those of the FluorescentBlue window, unchanged in every detail: the hub's holes, the washer, its
outer (scallop) outline with the window check and the final polar fit, the inner edge, the pin head and the hub side,
the legs' axis, and the two 150 deg regions - A over the split pin washer, B over the grey plate washer / seal.

Region A (the split pin washer), no other technique applied:
  A0  region A
  A1  MobileSAM + YOLO (optional, top row, unticked by default; the FluorescentBlue window's defaults); when on, the
      union of its kept masks is ANDed into region A's mask at A7, as in that window
  A2  region A unwrapped onto a horizontal strip - x = the angle round the washer centre (legs' axis +- the sector, one
      column per px of arc at the region's mid radius), y = the radius (inner edge at the top, outer at the bottom) -
      and turned grey
  A3  close, kernel 7 long (along x) x 3 high (along y), using only the strip pixels inside region A
  A4  open, kernel 5 x 5, using only the strip pixels inside region A
  A5  bilateral d 3, sigmaColor 25, sigmaSpace 25, every neighbour taken from inside region A only
  A6  Otsu over region A's strip pixels, threshold 100 % of Otsu; dark = 1
  A7  wrapped back onto the picture: region A's mask (red)
Region B (the plate washer / seal):
  B0  region B
  B1  grey, bilateral d 3, sigmaColor 50, sigmaSpace 25, every neighbour taken from inside region B only
  B2  Otsu over region B, 100 %; bright = 1: region B's mask (red)
Result: region A's mask OR region B's mask (red). The bridges, join and the P steps after the result are left in the
window, unticked.

Run from the project root (laptop: GPU and the YOLO weights):
    python test\\machine2_dryrun\\Study_SplitPin_Steps_NoColour_v2.py [<folder>] --side LH|RH|auto [--model DOST] [--holes morphology]
"""
import pathlib
import sys
import threading
import time
import traceback

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import Study_Washer_SAM as S          # sets the paths, the vendor and cv2 / numpy                    # noqa: E402
S.STEPS["nut"] = S.STEPS["legs_study"] = False
import cv2                                                                                     # noqa: E402
import numpy as np                                                                             # noqa: E402
import _legs_length as LL                                                                      # noqa: E402
import _legs_profile as LP                                                                     # noqa: E402
from Study_Legs_Profile_UI import picturesIn                                                   # noqa: E402

try:
    from utils.ImageNormalisationWithMask import bilateral_filter_masked
except Exception:                                   # the same steps, if the project module cannot be imported
    def bilateral_filter_masked(image, mask, d=9, sigmaColor=75.0, sigmaSpace=75.0):
        g = image.copy()
        if mask.sum() > 0:
            g[~mask] = int(np.mean(image[mask]))
        f = cv2.bilateralFilter(g, d, sigmaColor, sigmaSpace)
        out = image.copy()
        out[mask] = f[mask]
        return out

SOURCES = ("grey (dark = 1)", "grey (bright = 1)", "2R - G - B (bright = 1)", "max(R - B, 0) (bright = 1)",
           "R (bright = 1)", "R - G (bright = 1)", "2B - G - R (bright = 1)",
           "B + G - 2R (bright = 1)", "B - R (bright = 1)", "2B - 2R (bright = 1)", "2B + G - 3R (bright = 1)",
           "B + 2G - 3R (bright = 1)", "B (bright = 1)", "R - B (bright = 1)",
           "B (dark = 1)", "R - B (dark = 1)", "R (dark = 1)")      # R (dark = 1): CHANGES 263
# Steps per region (CHANGES 241: region B starts with the open; a step whose mask is out of the AND, or the open when
# off, is skipped by Next Step / Back)
STEPS = {"A": ("region", "sam", "chan1", "filt1", "polar1", "otsu1", "chan2", "filt2", "otsu2", "mask3", "small",   # small: 267
               "p1open", "p1small",
               # "p1edge",           # CHANGES 270 (Uddi 11:15): the edge-skirt step commented out
               "p1dilate"),                                                                    # CHANGES 268
         "B": ("region", "rgbgamma", "grey", "gamma", "otsu1", "open1", "chan2", "filt2", "otsu2", "mask3")}   # CHANGES 243, 254
STEP_TITLES = dict(region="region", open="open in the mask", chan1="channel 1", filt1="bilateral 1",
                   otsu1="Otsu 1 -> mask 1", chan2="channel 2", filt2="bilateral 2", otsu2="Otsu 2 -> mask 2",
                   mask3="mask 3 = (SAM masks) AND mask 1 AND mask 2", grey="grey = blue channel (deep copy)", gamma="relative gamma",
                   open1="open of the Otsu mask -> mask 1", sam="MobileSAM masks", rgbgamma="colour gamma (all 3 channels)",
                   small="mask 3 blobs under share x the largest removed",
                   polar1="polar black-hat / top-hat (legs bright)",
                   p1open="black sector, white masks, open", p1small="blobs under share x the largest removed",
                   p1edge="blobs only skirting the inner / outer edge removed", p1dilate="open -> region A's mask")   # CHANGES 272: was dilate
# CHANGES 268 (Uddi 10:44): region A after A9 - the masks white on a black copy of the sector, open k x k (3); blobs
# under share (0.25) x the largest removed; blobs that only skirt the inner or the outer edge (touch it and reach less
# than depth px (3) from it) removed; dilate k x k (3). The result = this mask.
P1_OPEN, P1_SHARE, P1_DEPTH, P1_DILATE = 3, 0.25, 3, 3
# CHANGES 268 (Uddi 10:44, (a)): the pin head's end. The fixed axis has two ends; the legs end carries the blue marker.
# Blue paint (blurred B - max(G, R) >= HEAD_BLUE_MIN) is counted at each end (+- HEAD_BLUE_TOL deg, from
# HEAD_BLUE_BAND[0] inside to HEAD_BLUE_BAND[1] px past the washer outline): when one end has at least HEAD_BLUE_PX and
# HEAD_BLUE_RATIO x the other's, the legs are there and the head at the other end; otherwise the head as before (the
# larger bright, unsaturated blob past the outline, _legs_profile.findHead).
HEAD_BLUE_MIN, HEAD_BLUE_TOL, HEAD_BLUE_BAND, HEAD_BLUE_PX, HEAD_BLUE_RATIO = 25, 25, (-25, 30), 60, 2.0   # PX 60 (was 30): CHANGES 280
HEAD_BLUE_S_MIN = 80        # CHANGES 278; since 280 the saturation of any marker colour
PAINT_V_MIN = 50            # CHANGES 280
# CHANGES 267 (Uddi 10:02): region A - YOLO + MobileSAM off by default; after mask 3, its blobs (8-connected) smaller than
# SMALL_SHARE x the largest blob removed (box "drop small blobs", on)
SMALL_SHARE = 0.25
# Region A's step 1 (CHANGES 245): every mask MobileSAM gives inside the region - from a grid of point prompts, from the
# object-aware YOLO's boxes (production's MobileSAMv2 detector, ModelManager), or both. Drawn only; not used further.
SAM_MODES = ("MobileSAM points", "YOLO boxes -> MobileSAM", "both")
# Uddi's values of 2026-11-29 01:11 (CHANGES 246): mode both, grid 2, IoU and stability 0.05, YOLO conf 0.05, share 0.20,
# mask area (inside the region) 75 - 160 px
SAM_MODE_DEFAULT = "both"
SAM_GRID, SAM_IOU_MIN, SAM_STAB_MIN, SAM_YOLO_CONF = 2, 0.05, 0.05, 0.05
SAM_MIN_AREA, SAM_MAX_AREA, SAM_MAX_SHARE, SAM_DUP_IOU, SAM_BATCH = 75, 160, 0.20, 0.7, 64
# Uddi 09:47 (CHANGES 248): YOLO imgsz 1280, retina_masks True, max_det 1000, conf 0.05, iou 0.9; MobileSAM
# pred_iou_thresh 0.5, stability_score_thresh 0.5, box_nms_thresh 0.9, min_mask_region_area 0
SAM_IOU_MIN, SAM_STAB_MIN = 0.5, 0.5
# Uddi 15:53 (CHANGES 261): YOLO conf 0.05, retina_masks False (box prompts: multimask_output False, as before);
# MobileSAM mode both, grid 2 (3 masks per point), pred_iou_thresh 0.45, stability_score_thresh 0.25,
# min_mask_region_area 75
SAM_IOU_MIN, SAM_STAB_MIN, SAM_MIN_REGION = 0.45, 0.25, 75
SAM_CFG = dict(mode=SAM_MODE_DEFAULT, grid=SAM_GRID, yoloConf=0.05, yoloIou=0.9, yoloMaxDet=1000,
               yoloRetina=False, iouMin=SAM_IOU_MIN, stabMin=SAM_STAB_MIN, minRegion=SAM_MIN_REGION, minArea=SAM_MIN_AREA,
               maxArea=SAM_MAX_AREA, maxShare=SAM_MAX_SHARE, boxNms=0.9, useNms=True, yoloOverlap=1)
# CHANGES 264: a YOLO box is used when it covers at least yoloOverlap px of region A (was: its centre inside region A,
# which a box round the washer / nut - centred on the hub, inside the region's inner edge - never is)
# region A's bilateral filters start off (CHANGES 246; region B keeps DEFAULTS)
A_BILATERAL = {1: False, 2: False}
# Uddi's screenshots of 2026-11-29 12:21 (CHANGES 254): every value of both regions; where the two screenshots differ,
# the later one (stability min 0.35)
UD = {
    # CHANGES 270: region A's two bilaterals d 3, sigmaColor 75, sigmaSpace 75 (were 9 / 75 / 50 and 9 / 25 / 25);
    # channel 1 from the crop opened 3 x 3 (CHANGES 273; was 5 x 5) with only the region's pixels (chan1Open, chan1OpenK)
    "A": dict(sector=75, src1="grey (dark = 1)", bil1=False, d1=3, sc1=75.0, ss1=75.0, pct1=100.0, min1=0, abs1=0, and1=True,    # CHANGES 283: mask 1 (the polar top-hat legs) in the AND
              chan1Open=True, chan1OpenK=3,                 # CHANGES 273: 3 x 3 (was 5)
              src2="B (dark = 1)", bil2=True, d2=3, sc2=75.0, ss2=75.0, pct2=70.0, min2=0, abs2=0, and2=False,   # CHANGES 283: mask 2 (dark B, a blue marker) out
              sam=False, samMode="both", samGrid=2, samIou=0.45, samStab=0.25, samConf=0.05, samShare=0.50, samMinA=100,
              samMaxA=700, samAnd=True, yoloMaxDet=1000, yoloIou=0.90, yoloRetina=False, samUseNms=True, samBoxNms=0.90,
              samMinRegion=75, yoloOverlap=1, dropSmall=False, smallShare=SMALL_SHARE,   # dropSmall off: CHANGES 274
              p1Open=True, p1OpenK=P1_OPEN, p1Small=False, p1Share=P1_SHARE, p1Edge=True, p1Depth=P1_DEPTH,
              p1Dilate=True, p1DilateK=P1_DILATE),                    # CHANGES 261: conf 0.05, retina False, stability 0.25, min region 75
    "B": dict(sector=82, src1="max(R - B, 0) (bright = 1)", bil1=True, d1=9, sc1=75.0, ss1=50.0, pct1=100.0, min1=0, abs1=0,
              and1=False, src2="R - B (bright = 1)", bil2=True, d2=9, sc2=25.0, ss2=25.0, pct2=90.0, min2=5, abs2=0, and2=True,
              frm=0, to=29, open=False, openK=5, pivotF=2.0, redo=False, redoShare=0.20, redoThr=100,
              rgbGamma=True, rgbGammaV=2.0),
}
# ---- CHANGES 284: this window's steps and defaults (the FluorescentBlue ones above stay defined, unused here)
STEPS_BLUE, STEP_TITLES_BLUE = STEPS, STEP_TITLES
STEPS_NC_ALL = ("region", "spre1", "sunsharp", "spre2", "sam", "unwrap", "ebil", "edges", "enhance", "eclose", "eotsu",
                "close", "open", "bilateral", "otsu")   # CHANGES 284 - 292: steps not shown since CHANGES 298 (methods kept)
STEPS = {"A": ("region",
               "gbil", "gcontrast", "gunsharp", "gotsu", "gdots", "grim",                       # CHANGES 293, 296, 297: GUI pipeline
               "legsA", "samin", "sam",                                                         # CHANGES 298: Step A / Step B
               "mask"),
         "B": ("region", "bilateral", "bedge", "mask")}          # CHANGES 302: bedge
STEP_TITLES = dict(region="region", sam="Step B: MobileSAM + YOLO masks",
                   legsA="Step A: legs from the seams (3 x 1 dilate along the angle, gaps filled)",
                   samin="Step B: picture for MobileSAM (average with the seams, bilateral 3 / 50 / 50)", spre1="for SAM: bilateral in the mask",
                   sunsharp="for SAM: unsharp in the mask", spre2="for SAM: bilateral in the mask", unwrap="unwrapped onto a horizontal strip, grey",
                   close="close in the mask", open="open in the mask", bilateral="bilateral in the mask",
                   otsu="Otsu, dark = 1", mask="mask",
                   ebil="bilateral in the mask", edges="edges", enhance="edges enhanced", eclose="close in the mask",
                   eotsu="Otsu, bright = 1",
                   gbil="bilateral (ImageNormalisationWithMask)", gcontrast="contrast normalisation",
                   gunsharp="unsharp masking", gotsu="Otsu local block", grim="shallow black at the outer and inner edges removed", gdots="black dots removed (hit-miss)", bedge="shallow bright at the inner and outer edges removed")
# CHANGES 287 (Uddi 01:54): region A by edges - bilateral 5 / 75 / 25, edges, the edges enhanced (stretched so the
# 99th percentile of the region's edge values = 255), close; Otsu, bright = 1. A shiny leg on the shiny washer differs
# little in brightness but has edges along both its sides. "intensity" = CHANGES 284's steps (close, open, bilateral,
# Otsu dark = 1). Edges: "Sobel magnitude" (all directions), "Sobel along the angle" (only the change along the strip:
# edges across the ring - a leg crossing it - not the ring's own inner / outer edges, which run along the strip), Canny.
A_METHODS = ("edges", "intensity", "GUI pipeline")    # GUI pipeline: CHANGES 293
# CHANGES 293 (Uddi 12:42): the pipeline he built in utils/ImageProcessingGUI.py on region A, the same functions of
# utils/ImageNormalisationWithMask.py with his values, run as the GUI runs them - on the whole picture (RGB, 1280 x 720)
# with region A as the mask, so the Otsu blocks are the GUI's (block_width 0 = picture width / 12 = 107 px):
#   bilateral_filter_masked(d 5, sigmaColor 50, sigmaSpace 75), pixContrastNorm_masked(sx 10, sy 10, mindiff 30),
#   pixUnsharpMaskingGray_masked(halfwidth 5, fract 5.0), otsu_threshold_local_block_masked(block_height 50, block_width 0);
# then black dots removed with a hit-miss transform (leptonica pixHMT, `removeDotsHMT`).
GUI_DEFAULTS = dict(gD=5, gSc=50.0, gSs=75.0, gSx=10, gSy=10, gMindiff=40,   # CHANGES 299: mindiff 40
                    gHalfwidth=5, gFract=5.0, gBlockH=50, gBlockW=0,
                    gOtsuPct=55, gRimDepth=5, gRimMode="per ray", gDotMax=3, gPolarity="dark = 1")
GUI_POLARITIES = ("dark = 1", "bright = 1")
EDGE_TYPES = ("Sobel magnitude", "Sobel along the angle", "Canny")
EDGE_PCT = 99.0
STRIP_KEYS = {"unwrap", "close", "open", "bilateral", "otsu", "ebil", "edges", "enhance", "eclose", "eotsu"}   # shown on the strip
STRIP_SCALE = 3                                                     # the strip shown at 3 x
ODD_SIZES = tuple(range(1, 32, 2))
# CHANGES 291 (Uddi 09:29, his screenshots): this window's MobileSAM + YOLO defaults
SAM_NC = dict(samMode="both", samGrid=2, samIou=0.05, samStab=0.25, samMinRegion=60, samUseNms=True, samBoxNms=0.90,   # CHANGES 298: min areas 60
              samMinA=60, samMaxA=700, samShare=0.70, samConf=0.05, yoloIou=0.90, yoloMaxDet=1000, yoloRetina=False,
              yoloOverlap=1,
              # CHANGES 292 (Uddi 11:01): the picture MobileSAM / YOLO get - a copy of region A: bilateral, unsharp, bilateral
              pre1D=5, pre1Sc=75.0, pre1Ss=25.0, usSigma=1.0, usAmount=1.0, pre2D=5, pre2Sc=75.0, pre2Ss=75.0)                                  # CHANGES 285: the kernel drop-downs (1 .. 31, odd)
NC = {"A": dict(sector=75, closeL=7, closeH=3, openL=5, openH=5, d=3, sc=25.0, ss=25.0, pct=100.0,
                **GUI_DEFAULTS, method=A_METHODS[2], cont="Step A", eD=5, eSc=75.0, eSs=25.0, edgeType=EDGE_TYPES[1], eCloseL=7, eCloseH=3),   # along the angle: CHANGES 287 run
      "B": dict(sector=82, frm=0, to=29, outerMethod=None, outN=None, outE=None, outW=None, outS=None,
                d=3, sc=50.0, ss=25.0, pct=120.0, edgeDepth=5, minThr=78)}   # CHANGES 306: minThr   # CHANGES 302: edgeDepth       # CHANGES 298: Otsu 120 % (Uddi 16:06)
# CHANGES 298 (Uddi 16:06): after phase 1's fixed steps, one of two continuations (radio buttons; Step A the default)
CONT_STEPS = ("Step A", "Step B")
UI_DEFAULTS = dict(bridge=False, bridgeMode="closest points", bridgeLength=19, bridgeWidth=5, join=False, joinKernel=5,
                   outlines=True, finalZoom=True)
# Region B's first step (CHANGES 254): every colour channel of the region's pixels through gamma 2.0 (brighter:
# 255 * (v / 255) ** (1 / gamma), the project's convention); all of B's other steps on that picture
RGB_GAMMA = 2.0
# Inner edge of the split pin washer (CHANGES 254): from _legs_length.ring's circle outward, the first radius whose
# circle round the centroid is bright (grey above the ring's threshold) on at least INNER_BRIGHT_SHARE of its points
INNER_BRIGHT_SHARE, INNER_SEARCH_PX, INNER_STEP = 0.80, 20.0, 0.5
# Inner edge by the longest bright run (CHANGES 255, Uddi 12:57): circles round the scallop polygon's centroid at the
# outermost scallop radius minus d px, d = INNER_RUN_FROM .. INNER_RUN_TO; on each, the longest run of consecutive bright
# points (round the circle) as a share of its points; going inward, the largest drop between neighbouring circles - if
# at least INNER_RUN_MIN_DROP - and the circle just outside it is the inner edge (inside it bright and dark alternate:
# the castle nut's notches). The profile is kept for d 0 .. INNER_RUN_MAX_D so the range can be changed live.
INNER_METHODS = ("longest bright run", "bright share", "ring's edge")
INNER_RUN_FROM, INNER_RUN_TO, INNER_RUN_MIN_DROP, INNER_RUN_MAX_D = 12, 16, 0.10, 30


# Two steps after the result (CHANGES 257, Uddi 13:06): P1 = a black copy of the zoomed washer area, the red masks
# white, a morphological open (POST_OPEN); P2 = connected components: the largest blobs = those of at least
# POST_LARGE_SHARE x the largest's area; a blob smaller than POST_MIN_SHARE x the largest, or farther than POST_FAR_PX
# from the nearest largest blob, is removed.
POST_OPEN, POST_LARGE_SHARE, POST_MIN_SHARE, POST_FAR_PX = 3, 0.50, 0.20, 15
POST_CLOSE = 5        # CHANGES 259: a close after the open
FOLDER_GAP_SEC = 1.0  # CHANGES 262: Process folder - seconds between two pictures


def postProcess(red: np.ndarray, k: int, largeShare: float, minShare: float, farPx: float, kClose: int = POST_CLOSE) -> dict:
    """P1 and P2 on the final red mask. -> dict(opened, kept, removed, comps: list of (label, area, distance, reason))."""
    b = red.astype(np.uint8)
    opened = cv2.morphologyEx(b, cv2.MORPH_OPEN, np.ones((k, k), np.uint8)) if k >= 2 else b.copy()
    if kClose >= 2:                                          # CHANGES 259: then a close
        opened = cv2.morphologyEx(opened, cv2.MORPH_CLOSE, np.ones((kClose, kClose), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(opened, connectivity=8)
    comps, kept = [], np.zeros(red.shape, bool)
    if n <= 1:
        return dict(opened=opened.astype(bool), kept=kept, removed=np.zeros_like(kept), comps=comps, amax=0)
    areas = stats[1:, cv2.CC_STAT_AREA]
    amax = int(areas.max())
    large = [i + 1 for i, a in enumerate(areas) if a >= largeShare * amax]
    largeMask = np.isin(lab, large)
    dist = cv2.distanceTransform((~largeMask).astype(np.uint8), cv2.DIST_L2, 5)     # px from the nearest largest blob
    for i in range(1, n):
        m = lab == i
        a = int(stats[i, cv2.CC_STAT_AREA])
        dmin = float(dist[m].min())
        if i in large:
            reason = "largest blob"
        elif a < minShare * amax:
            reason = f"removed: {a} px < {minShare:.2f} x {amax}"
        elif dmin > farPx:
            reason = f"removed: {dmin:.1f} px from the largest blobs > {farPx:.0f}"
        else:
            reason = "kept"
        if not reason.startswith("removed"):
            kept |= m
        comps.append((i, a, dmin, reason))
    return dict(opened=opened.astype(bool), kept=kept, removed=opened.astype(bool) & ~kept, comps=comps, amax=amax)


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
# SAM_MAX_SHARE: a mask covering more of the region than this (after clipping to it) is the washer, not a leg - dropped
GAMMA_PIVOT_FACTOR = 2.0             # region B: pivot = this x the region's mean grey (CHANGES 243)
GAMMA_BELOW, GAMMA_ABOVE = 0.5, 2.0  # darker below the pivot, brighter above it
# Region B, Otsu 1 (CHANGES 247, Uddi 01:29): a mask over REDO_SHARE of the region -> once more with the fixed threshold
REDO_SHARE, REDO_THRESHOLD = 0.20, 100
OPEN_KERNEL = 5                      # px: region B's first step, a morphological open inside the mask only (CHANGES 241)
STEP_NAMES = ("region", "channel 1", "bilateral 1", "Otsu 1 -> mask 1", "channel 2", "bilateral 2",
              "Otsu 2 -> mask 2", "mask 3 = mask 1 AND mask 2")
MASK1_COLOUR, MASK2_COLOUR, MASK3_COLOUR = (255, 90, 0), (0, 220, 0), (0, 0, 255)
REGION_COLOUR = (255, 255, 0)
SCALLOP_COLOUR, INNER_COLOUR = (139, 0, 0), (0, 255, 255)
# Uddi's values of 2026-11-28 12:56 (CHANGES 231), the same for regions A and B
DEFAULTS = dict(bil1=True, d1=9, sc1=75.0, ss1=50.0, pct1=100.0, bil2=True, d2=9, sc2=75.0, ss2=75.0, pct2=70.0)
# Otsu minimum (Uddi 16:27, CHANGES 233): a raw Otsu value below it -> the mask is empty (0 = off). Defaults from the
# 24 Nov pictures: only region B's channel 2 (2R - G - B) separates - OK 1 - 24 (median 4), NOT OK 4 - 50 (median 21)
OTSU_MIN = {"A": (0, 0), "B": (0, 14)}
# Marker colour (CHANGES 236, Uddi 19:02): red = the steps above; blue (fluorescent blue marker) = Otsu 1 left out of
# the AND (mask 3 = mask 2) and channel 2 = clamped B + G - 2R in both regions (CHANGES 237; 2B - G - R in 236). --marker blue|red, and the Marker box.
MARKER_PRESETS = {
    "red": dict(A=("grey (dark = 1)", "2R - G - B (bright = 1)"), B=("max(R - B, 0) (bright = 1)", "2R - G - B (bright = 1)"),
                and1=False),      # CHANGES 240: mask 1 out of the AND by default (was True)
    "blue": dict(A=("grey (dark = 1)", "B + G - 2R (bright = 1)"), B=("max(R - B, 0) (bright = 1)", "B + G - 2R (bright = 1)"),
                 and1=False),
}
BRIDGE_LENGTH, BRIDGE_WIDTH = 19, 5   # px: the directed bridge at a leg's end (CHANGES 232)
BRIDGE_END_PX = 12                    # px: the last part of a leg whose main axis gives the bridge's direction
BRIDGE_MIN_AREA = 10                  # px: smaller pieces get no bridge
SECTOR = 75                          # deg either side of the legs axis: 150 deg (Uddi 20:31, CHANGES 238; was 60 = 120 deg)
JOIN_KERNEL = 5                      # px: the open on the white copy with the masks black (CHANGES 231)
VIEW_HALF = 85                       # px round the washer centre in the three washer panels (head and straight legs in view)


def view(img, geo):
    cx, cy = (int(round(v)) for v in geo["cc"])
    h, w = img.shape[:2]
    x0, y0 = max(0, min(w - 2 * VIEW_HALF, cx - VIEW_HALF)), max(0, min(h - 2 * VIEW_HALF, cy - VIEW_HALF))
    return cv2.resize(img[y0:y0 + 2 * VIEW_HALF, x0:x0 + 2 * VIEW_HALF], None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)


def channel(crop: np.ndarray, source: str):
    """(uint8 grey picture, dark = 1?) for a source of SOURCES."""
    B, G, R = (crop[..., k].astype(float) for k in range(3))
    if source.startswith("grey"):
        return cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), "dark" in source
    if source.startswith("2R"):
        v = 2 * R - G - B
    elif source.startswith("2B - G - R"):            # CHANGES 236 (kept; not the preset since CHANGES 237)
        v = 2 * B - G - R
    elif source.startswith("B + G"):                 # fluorescent blue marker, seen cyan (CHANGES 237)
        v = B + G - 2 * R
    elif source.startswith("B - R"):                 # CHANGES 238: candidates compared with B + G - 2R
        v = B - R
    elif source.startswith("2B - 2R"):
        v = 2 * B - 2 * R
    elif source.startswith("2B + G"):
        v = 2 * B + G - 3 * R
    elif source.startswith("B + 2G"):                # CHANGES 240
        v = B + 2 * G - 3 * R
    elif source.startswith("max(R - B"):
        v = R - B
    elif source.startswith("R - G"):
        v = R - G
    elif source.startswith("R - B"):                 # CHANGES 249 (clamped: the same values as max(R - B, 0))
        v = R - B
    elif source.startswith("B ("):                   # CHANGES 249: the blue channel alone
        v = B
    else:
        v = R
    return np.clip(v, 0, 255).astype(np.uint8), "(dark = 1)" in source     # CHANGES 253: B / R - B also with dark = 1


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
PIN_AXES = {"LH": 116.7, "RH": 64.5}
PIN_SIDE = {"side": "auto"}               # CHANGES 352: LH / RH / auto from --side (mandatory) and the window's Side box -
                                          # step 1 of the head search (v1's search stays without a side, CHANGES 312)
# CHANGES 312 (Uddi, 2026-12-02): no side any more - findHeadBlue applies its rules at the 4 ends (both axes) and the
# strongest wins, headByOval scores the 4 ends; the side evidence step below (CHANGES 281) is no longer used. The note
# above ("trying both axes ... dropped") was for blue-marked legs and the paint / reach rules; the loop rules of
# CHANGES 288 look for the head's loop, not the paint.
# CHANGES 281 (Uddi 20:47: an RH picture run as LH put region A on the wrong side): side "auto" - the pin is the axis
# with pin (bright metal or paint) past the washer outline at BOTH its ends (the head at one, the legs at the other):
# per axis the smaller of its two ends' counts (+- SIDE_TOL deg, SIDE_BAND px past the outline); the larger wins when it
# is >= SIDE_MIN px and >= SIDE_RATIO x the other axis's; else LH and the text says the side was not clear. Bent legs can
# lie along the other axis (19 Nov LH: 241 - 293 px at 64 deg) but not at both its ends.
SIDE_TOL, SIDE_BAND, SIDE_MIN, SIDE_RATIO = 12, (3, 20), 10, 2.0
# Head or legs when the blue marker does not decide: the legs reach farther past the washer outline than the head's loop
# (30 Nov RH: legs ~26 - 33 px past, the loop ~6 - 11 px). Reach = the farthest bright, unsaturated pixel within
# +- HEAD_TOL deg of the end, up to HEAD_REACH_MAX px past the outline; decisive when the two reaches differ by
# HEAD_REACH_DIFF px or more; otherwise the larger bright blob is the head (as before).
HEAD_REACH_MAX, HEAD_REACH_DIFF, HEAD_REACH_START = 50, 6, 4


# CHANGES 288 (Uddi 03:12): the head's rounded loop at each end of the side's axis (+- LOOP_TOL deg), in a band from
# LOOP_IN px inside the washer outline to LOOP_OUT px past it; "metal" = V >= LOOP_V_MIN and S <= LOOP_S_MAX.
#   eye  dark pixels of the band closed round by metal (not reaching the band's edge through dark pixels), 4 - 150 px
#        each, summed: the loop's eye where the loop lies on the dark seal
#   out  metal past the outline (2 .. LOOP_OUT px): what of the pin projects beyond the washer
# Head: the end with an eye >= LOOP_EYE_MIN px when the other has < LOOP_EYE_OTHER; else the only end projecting (out >=
# LOOP_OUT_MIN, the other <= LOOP_OUT_NONE: bent legs lie on the washer, the loop always shows past it); else, both
# projecting, the end with the smaller projection (the legs are longer than the loop); else the larger bright blob.
# Set on 28 of Uddi's unpainted RH pictures of 30 Nov, read by eye: 27 right with the side given (the old rules 23).
LOOP_TOL, LOOP_IN, LOOP_OUT, LOOP_V_MIN, LOOP_S_MAX = 20, 8, 25, 110, 110
LOOP_EYE_MIN, LOOP_EYE_OTHER, LOOP_OUT_MIN, LOOP_OUT_NONE = 25, 10, 15, 5
LOOP_EYE_AREA, LOOP_EYE_ELONG = (8, 150), 3.0          # CHANGES 289


def loopFeatures(crop, cc, fr, e) -> dict:
    """CHANGES 288: dict(eye, out) at the axis end e (deg)."""
    import _legs_profile as LP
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
    import _legs_profile as LP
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
OUTLINE_HARMONICS = [1, 2, 12, 24, 36]
OUTLINE_WIN, OUTLINE_STEP, OUTLINE_RES, OUTLINE_SHARE, OUTLINE_MEAN, OUTLINE_PAD = 90, 15, 3.0, 0.20, 2.0, 1
# CHANGES 276 (Uddi 13:00): windows every 15 deg (was 30); each replaced stretch grown on both sides while the drawn
# outline is more than OUTLINE_GROW px off the fit made without the stretch (the shoulders a 3 px cut left, e.g. 1.9 /
# 1.6 px steps at the ends), then OUTLINE_PAD deg more (was 3); the whole check repeated (up to OUTLINE_ROUNDS) on the
# fixed outline until a round replaces nothing.
OUTLINE_GROW, OUTLINE_ROUNDS = 1.0, 3


# CHANGES 277 (Uddi 13:57): the last step of the outline - the radii unwrapped onto the (angle, radius) plane, a curve
# fitted to them there, and that curve, wrapped back round the centre, is the final outline. The curve: a constant, the
# 1st and 2nd harmonics (the centre's offset, a slight oval) and the 12th, 24th, 36th and 48th (one scallop shape,
# repeated identically every 30 deg); fitted by robust least squares (degrees far off the curve lose their weight, so a
# bulge does not pull it).
OUTLINE_FINAL_HARMONICS = [1, 2, 12, 24, 36, 48]
# CHANGES 279: the split pin washer has 12 scallops; the final curve's 12th-harmonic amplitude (about 1.4 px on a washer,
# 19 Nov 112449877; 0.34 px when the outline found was a plain circle) below this = no washer with its scallop pattern
WASHER_SCALLOP_MIN = 0.7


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


def outlinePlot(geo, width=720, height=300):
    """CHANGES 277: the outline unwrapped onto the (angle, radius) plane, no text: as first drawn (blue), after the window
    check (yellow), the final fitted curve (green); a grey line every 30 deg."""
    o = geo["outline"]
    curves = [(o.get("frDrawn"), (255, 120, 0)), (o.get("frChecked"), (0, 220, 255)), (o.get("fr"), (0, 220, 0))]
    curves = [(np.asarray(r, float), c) for r, c in curves if r is not None]
    img = np.zeros((height, width, 3), np.uint8)
    lo = min(float(r.min()) for r, _ in curves) - 1
    hi = max(float(r.max()) for r, _ in curves) + 1
    for a in range(0, 361, 30):
        x = int(round(a / 360 * (width - 1)))
        cv2.line(img, (x, 0), (x, height - 1), (60, 60, 60), 1)
    for r, col in curves:
        xs = (np.arange(len(r)) + 0.5) / 360 * (width - 1)
        ys = (height - 1) - (r - lo) / max(hi - lo, 1e-6) * (height - 1)
        cv2.polylines(img, [np.round(np.column_stack([xs, ys])).astype(np.int32)], False, col, 1, cv2.LINE_AA)
    return img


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


def fitLine(info) -> str:
    """CHANGES 277: the final fitted outline in one line of the text box."""
    if not info:
        return "final outline: not fitted"
    if info.get("note"):
        return f"final outline: {info['note']}"
    return (f"final outline = curve fitted on the (angle, radius) plane: r {info['r0']:.1f} px, centre offset {info['offset']:.1f} px, "
            f"scallop amplitude {info['scallop']:.2f} px; outline vs curve rms {info['rms']:.2f} px, max {info['maxRes']:.1f} px, "
            f"{info['outliers']} deg given no weight")


def outlineLine(info) -> str:
    """CHANGES 271: the outline check in one line of the text box."""
    if not info:
        return "scallop outline: not checked"
    if info.get("note"):
        return f"scallop outline: {info['note']}"
    if not info["fixed"]:
        return f"scallop outline: well defined in every {OUTLINE_WIN} deg window (max {info['maxRes']:.1f} px off the 360 deg fit)"
    return ("scallop outline: badly defined in the windows centred " + ", ".join(sorted({f"{c}" for c, _, _ in info["windows"]}, key=int))
            + " deg; replaced by the fit: " + ", ".join(f"{a % 360} - {b % 360} deg (up to {mx:.1f} px off, round {k})"
                                                       for a, b, mx, k in info["fixed"])
            + f"; {info['rounds']} round(s), afterwards max {info.get('lastMaxRes', 0):.1f} px off")


def edgeDepths(geo):
    """CHANGES 268: per pixel of the crop, px inside region A from its inner edge (the inner circle) and from its outer
    edge (the scallop outline)."""
    crop = geo["crop"]
    h, w = crop.shape[:2]
    yy, xx = np.mgrid[:h, :w]
    ic = geo.get("innerCentre", geo["centroid"])
    dIn = np.hypot(xx - ic[0], yy - ic[1]) - geo.get("rInnerUsed", geo["rInner"])
    inside = np.zeros((h, w), np.uint8)
    cv2.fillPoly(inside, [np.round(geo["outline"]["pts"]).astype(np.int32)], 1)
    dOut = np.maximum(cv2.distanceTransform(inside, cv2.DIST_L2, 5) - 1.0, 0.0)   # 0 on the outline's own pixels, as dIn
    return dIn, dOut


def phase1Post(resA, geo, p):
    """CHANGES 268: region A after A9 (the finalised mask 3). Each step on / off; the result = the last mask."""
    m = resA["mask3"].copy()
    out = resA.setdefault("p1", {})
    out["in"] = m.copy()
    k = int(p.get("p1OpenK", P1_OPEN))
    if p.get("p1Open", True) and k >= 2:               # (b) black copy of the sector, the masks white, open
        m = cv2.morphologyEx(m.astype(np.uint8) * 255, cv2.MORPH_OPEN, np.ones((k, k), np.uint8)) > 0
    out["open"] = m.copy()
    n, lab, st, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8), connectivity=8)
    areas = st[1:, cv2.CC_STAT_AREA] if n > 1 else np.zeros(0, int)
    largest = int(areas.max()) if len(areas) else 0
    share = float(p.get("p1Share", P1_SHARE))
    removedSmall = np.zeros_like(m)
    if p.get("p1Small", False) and len(areas):          # (c) blobs under share x the largest
        small = np.flatnonzero(areas < share * largest) + 1
        removedSmall = np.isin(lab, small)
        m = m & ~removedSmall
    out.update(small=m.copy(), removedSmall=removedSmall, blobs=len(areas), largest=largest, share=share,
               nSmall=int(len(np.flatnonzero(areas < share * largest))) if p.get("p1Small", False) else 0)
    # CHANGES 270 (Uddi 11:15): (d) commented out - blobs only skirting the inner / outer edge are no longer removed
    # depth = float(p.get("p1Depth", P1_DEPTH))
    # removedEdge, edgeList = np.zeros_like(m), []
    # if p.get("p1Edge", True) and m.any():              # (d) blobs that only skirt the inner or the outer edge
    #     dIn, dOut = edgeDepths(geo)
    #     n2, lab2, st2, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8), connectivity=8)
    #     for j in range(1, n2):
    #         b = lab2 == j
    #         di, do = dIn[b], dOut[b]
    #         onIn, onOut = float(di.min()) <= 1.5, float(do.min()) <= 1.5
    #         reachIn, reachOut = float(di.max()), float(do.max())
    #         skirt = (onIn and reachIn < depth) or (onOut and reachOut < depth)
    #         edgeList.append((int(st2[j, cv2.CC_STAT_AREA]), onIn, reachIn, onOut, reachOut, skirt))
    #         if skirt:
    #             removedEdge |= b
    #     m = m & ~removedEdge
    depth = float(p.get("p1Depth", P1_DEPTH))
    removedEdge, edgeList = np.zeros_like(m), []
    out.update(edge=m.copy(), removedEdge=removedEdge, edgeList=edgeList, depth=depth)
    kd = int(p.get("p1DilateK", P1_DILATE))
    if p.get("p1Dilate", True) and kd >= 2:            # (e) CHANGES 272 (Uddi 11:57): an open k x k (was a dilate)
        m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN, np.ones((kd, kd), np.uint8)) > 0
    out["dilate"] = m.copy()
    resA["mask3"] = m
    return resA


def geometry(path, label, model, models, im=None):
    """Everything up to the two regions' axis: dict, or dict(note=...) when a step fails. im = the picture already read."""
    pred, FindHubHoles, SP = models
    # CHANGES 266: the original picture (as read, at 1280 x 720), kept apart and read-only: every panel and every step
    # but A1's YOLO / MobileSAM works on it, and any code writing into it raises at once (the place it happens)
    if im is None:
        im = cv2.imread(str(path))
    orig = None if im is None else cv2.resize(im, (1280, 720))
    r, g, im = S.processPicture(path, label, model, pred, FindHubHoles, SP, im=None if im is None else im.copy())
    if orig is not None:
        if im is not None and not np.array_equal(im, orig):
            print(f"   WARNING {pathlib.Path(path).name}: the hole finder / washer step changed its copy of the picture "
                  f"({int((im != orig).any(axis=2).sum())} px) - the original is used", flush=True)
        im = orig
        im.flags.writeable = False
    out = dict(name=pathlib.Path(path).name, label=label, im=im, note="")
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


# Region B's outer edge (CHANGES 260, Uddi 15:23): the inner edge's circle (innerCentre, rInnerUsed) plus 25 px to the
# north, 28 east and west, 31 south - a slightly elliptical profile; between two compass points the extra is blended by
# cos^2 / sin^2 of the angle. Region B = between the scallop outline and this profile, then the sector.
OUTER_METHODS = ("inner edge + N / E / W / S", "px past outline")
OUTER_N, OUTER_E, OUTER_W, OUTER_S = 30, 31, 31, 33   # CHANGES 350 (was 25, 28, 28, 31)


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


# CHANGES 282 (Uddi 00:03): channel 1 unwrapped onto the (angle, radius) plane round the washer centre (POLAR_ROWS_PER_DEG
# rows a degree, 1 px a column), closed there with a POLAR_DEG deg x POLAR_PX px rectangle - an annulus sector along the
# ring at every point - and wrapped back; legs = closed - channel 1 (black-hat: the dark legs across the bright washer,
# narrower along the ring than the kernel, come out bright). Otsu 1 then takes the bright part (mask 1 = the legs).
POLAR_ROWS_PER_DEG, POLAR_DEG, POLAR_PX, POLAR_RMAX = 2, 10, 3, 120   # 10 deg: 5 deg is barely wider than a leg (~4 deg at r 40)
# What the step keeps: dark legs (black-hat: close - picture; a dark marker across the bright washer), bright legs
# (top-hat: picture - open; unpainted silver legs on the washer, as on the 30 Nov RH pictures), or both (the larger)
POLAR_OPS = ("top-hat (bright legs)", "black-hat (dark legs)", "both")   # CHANGES 283: top-hat first = the default


def polarBlackHat(grey, centre, deg=POLAR_DEG, px=POLAR_PX, op=POLAR_OPS[0]):
    """CHANGES 282: (legs picture, closed picture) in the crop's coordinates; op one of POLAR_OPS."""
    h, w = grey.shape[:2]
    rows = 360 * POLAR_ROWS_PER_DEG
    flags = cv2.WARP_POLAR_LINEAR | cv2.INTER_LINEAR | cv2.WARP_FILL_OUTLIERS
    P = cv2.warpPolar(grey, (POLAR_RMAX, rows), tuple(float(v) for v in centre), POLAR_RMAX, flags)
    kr = max(int(round(deg * POLAR_ROWS_PER_DEG)), 1)
    kernel = np.ones((kr, max(int(px), 1)), np.uint8)     # rows = angle (along the ring), columns = radius
    # the angle wraps: pad by the kernel's height top and bottom so 0 / 360 deg are closed across the seam
    Pp = np.vstack([P[-kr:], P, P[:kr]])
    C = cv2.morphologyEx(Pp, cv2.MORPH_CLOSE, kernel)[kr:-kr]
    O = cv2.morphologyEx(Pp, cv2.MORPH_OPEN, kernel)[kr:-kr]
    inv = flags | cv2.WARP_INVERSE_MAP
    closed = np.maximum(cv2.warpPolar(C, (w, h), tuple(float(v) for v in centre), POLAR_RMAX, inv), grey)   # never darker
    opened = np.minimum(cv2.warpPolar(O, (w, h), tuple(float(v) for v in centre), POLAR_RMAX, inv), grey)   # never brighter
    black, white = cv2.subtract(closed, grey), cv2.subtract(grey, opened)
    if op.startswith("black"):
        return black, closed
    if op.startswith("top"):
        return white, opened
    return np.maximum(black, white), closed


def maskedOpen(crop, mask, k):
    """Morphological open (k x k) of each colour channel using only the mask's pixels: the erosion sees pixels outside
    the mask as 255 (they never lower a minimum), the dilation sees them as 0 (they never raise a maximum); outside
    the mask the picture is unchanged (CHANGES 241)."""
    if k < 2 or not mask.any():
        return crop.copy()
    kernel = np.ones((int(k), int(k)), np.uint8)
    out = crop.copy()
    for c in range(crop.shape[2]):
        ch = crop[..., c].copy()
        ch[~mask] = 255
        er = cv2.erode(ch, kernel)
        er[~mask] = 0
        di = cv2.dilate(er, kernel)
        out[..., c][mask] = di[mask]
    return out


_SAM_CACHE = {}


def samMasks(crop, region, predictor, yolo, cfg, cacheKey=None, centre=None):
    """CHANGES 245, 246, 248. Masks MobileSAM gives inside region. cfg (window values; defaults SAM_CFG):
      mode            "MobileSAM points" / "YOLO boxes -> MobileSAM" / "both"
      grid            a positive point every grid px inside the region (3 masks each)
      yoloConf, yoloIou, yoloMaxDet, yoloRetina   yolo.predict(conf, iou, max_det, retina_masks; imgsz not passed since
                      CHANGES 249 - the model's own size); the
                      boxes covering at least yoloOverlap px of the region, 1 mask each (CHANGES 264; YOLO gets
                      the BGR crop, as ultralytics expects of a numpy picture; MobileSAM the RGB one)
      centre          the washer centre in the crop (only for the per-box console lines: r of each box centre)
      iouMin, stabMin MobileSAM's pred_iou_thresh / stability_score_thresh
      minRegion       min_mask_region_area: holes and islands smaller than this removed from each mask (0 = off)
      minArea, maxArea, maxShare   the mask, clipped to the region: area limits and largest share of the region
      boxNms          box_nms_thresh: NMS of the masks' boxes (score = predicted IoU)
    -> (list of dict(mask, iou, stab, source, area), info dict)."""
    if cacheKey is not None and cacheKey in _SAM_CACHE:
        return _SAM_CACHE[cacheKey]
    import torch
    from torchvision.ops import batched_nms
    from mobile_sam.utils.amg import calculate_stability_score, remove_small_regions
    c = dict(SAM_CFG); c.update(cfg or {})
    crop = np.array(crop, copy=True)                    # CHANGES 266: A1's own copy; the original crop is not touched
    rgb = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)
    info = dict(points=0, boxes=0, raw=0, kept=0, note="", lowIou=0, lowStab=0, small=0, overArea=0, overShare=0, nms=0,
                lowScore=0, large=0)
    regionPx = max(int(region.sum()), 1)
    cands = []
    predictor.set_image(rgb)
    thr = predictor.model.mask_threshold

    def collect(logits, iou, source):
        stab = calculate_stability_score(logits, thr, 1.0)
        masks = (logits > thr).cpu().numpy()
        for m, q, st in zip(masks, iou.cpu().numpy(), stab.cpu().numpy()):
            info["raw"] += 1
            if q < c["iouMin"]:
                info["lowIou"] += 1
                continue
            if st < c["stabMin"]:
                info["lowStab"] += 1
                continue
            if c["minRegion"] > 0:                     # as SamAutomaticMaskGenerator's postprocess_small_regions
                m, _ = remove_small_regions(m, c["minRegion"], mode="holes")
                m, _ = remove_small_regions(m, c["minRegion"], mode="islands")
            inside = m & region
            ai = int(inside.sum())
            if ai < c["minArea"]:
                info["small"] += 1
                continue
            info.setdefault("areas", []).append(ai)    # CHANGES 252: sizes reaching the max px filter
            if ai > c["maxArea"]:
                info["overArea"] += 1
                continue
            if ai > c["maxShare"] * regionPx:
                info["overShare"] += 1
                continue
            cands.append(dict(mask=inside, iou=float(q), stab=float(st), source=source, area=ai))

    with torch.inference_mode():
        if c["mode"] in ("MobileSAM points", "both"):
            ys, xs = np.nonzero(region)
            g = int(c["grid"])
            pts = np.array([(x, y) for y in range(ys.min() if len(ys) else 0, (ys.max() + 1) if len(ys) else 0, g)
                            for x in range(xs.min() if len(xs) else 0, (xs.max() + 1) if len(xs) else 0, g)
                            if region[y, x]], float)
            info["points"] = len(pts)
            for i in range(0, len(pts), SAM_BATCH):
                cc = torch.as_tensor(pts[i:i + SAM_BATCH], dtype=torch.float, device=predictor.device)[:, None, :]
                cc = predictor.transform.apply_coords_torch(cc, rgb.shape[:2])
                lab = torch.ones(cc.shape[:2], dtype=torch.int, device=predictor.device)
                logits, iou, _ = predictor.predict_torch(point_coords=cc, point_labels=lab, boxes=None,
                                                         multimask_output=True, return_logits=True)
                collect(logits.flatten(0, 1), iou.flatten(0, 1), "points")
        if c["mode"] in ("YOLO boxes -> MobileSAM", "both"):
            if yolo is None:
                info["note"] = "YOLO weights not available here: no boxes"
            else:
                # CHANGES 249: imgsz not passed (1280 gave no boxes on the laptop); the model's own size is used.
                # CHANGES 264: the BGR crop - ultralytics takes a numpy picture as BGR (cv2.imread order) and turns it
                # to RGB itself; given rgb it saw red and blue swapped (Study_Washer_SAM and the cap check pass BGR)
                res = yolo.predict(crop.copy(), conf=float(c["yoloConf"]), iou=float(c["yoloIou"]),
                                   max_det=int(c["yoloMaxDet"]), retina_masks=bool(c["yoloRetina"]), verbose=False)
                ok = len(res) and res[0].boxes is not None
                boxes = res[0].boxes.xyxy.cpu().numpy() if ok else np.zeros((0, 4))
                confs = res[0].boxes.conf.cpu().numpy() if ok else np.zeros(0)
                info["yoloAll"] = len(boxes)
                # CHANGES 264: a box is used when it covers at least yoloOverlap px of the region (was: its centre in
                # the region - a thin arc of ~2 % of the crop, which the boxes round whole objects never centre on)
                h, w = region.shape
                integ = cv2.integral(region.astype(np.uint8))
                keepB, info["yoloBoxes"] = [], []
                for bi, (bx, bc) in enumerate(zip(boxes, confs)):
                    x0, y0 = int(np.clip(np.floor(bx[0]), 0, w)), int(np.clip(np.floor(bx[1]), 0, h))
                    x1, y1 = int(np.clip(np.ceil(bx[2]), 0, w)), int(np.clip(np.ceil(bx[3]), 0, h))
                    ov = int(integ[y1, x1] - integ[y0, x1] - integ[y1, x0] + integ[y0, x0]) if x1 > x0 and y1 > y0 else 0
                    bcx, bcy = (bx[0] + bx[2]) / 2, (bx[1] + bx[3]) / 2
                    r = float(np.hypot(bcx - centre[0], bcy - centre[1])) if centre is not None else float("nan")
                    used = ov >= int(c["yoloOverlap"])
                    info["yoloBoxes"].append(dict(conf=float(bc), box=tuple(float(v) for v in bx), r=r, overlap=ov, used=used))
                    if used:
                        keepB.append(bi)
                boxes = boxes[keepB] if len(boxes) else boxes
                info["boxes"] = len(boxes)
                for i in range(0, len(boxes), SAM_BATCH):
                    b = torch.as_tensor(boxes[i:i + SAM_BATCH], dtype=torch.float, device=predictor.device)
                    b = predictor.transform.apply_boxes_torch(b, rgb.shape[:2])
                    logits, iou, _ = predictor.predict_torch(point_coords=None, point_labels=None, boxes=b,
                                                             multimask_output=False, return_logits=True)
                    collect(logits[:, 0], iou[:, 0], "YOLO")
        kept = cands
        if len(cands) > 1 and c.get("useNms", True):   # box NMS of the masks, as SamAutomaticMaskGenerator
            bx = []
            for d in cands:
                ys, xs = np.nonzero(d["mask"])
                bx.append((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1))
            keep = batched_nms(torch.as_tensor(bx, dtype=torch.float), torch.as_tensor([d["iou"] for d in cands]),
                               torch.zeros(len(cands)), float(c["boxNms"])).tolist()
            info["nms"] = len(cands) - len(keep)
            kept = [cands[k] for k in keep]
    info["kept"] = len(kept)
    # CHANGES 251: the same counts on the console (the SAMW lines printed at load are the washer outline, not this step)
    n, steps = info["raw"], []
    for lab, k in ((f"IoU >= {c['iouMin']:.2f}", "lowIou"), (f"stability >= {c['stabMin']:.2f}", "lowStab"),
                   (f">= {int(c['minArea'])} px", "small"), (f"<= {int(c['maxArea'])} px", "overArea"),
                   (f"<= {c['maxShare']:.2f} of the region", "overShare"),
                   (f"box NMS {c['boxNms']:.2f}" if c.get("useNms", True) else "box NMS off", "nms")):
        n -= info.get(k, 0)
        steps.append(f"{lab} {n}")
    for bi, b in enumerate(info.get("yoloBoxes", [])):        # CHANGES 264: every box YOLO gave
        x0, y0, x1, y1 = b["box"]
        print(f"   YOLOBOX {bi:2d} conf {b['conf']:.3f} box ({x0:.0f},{y0:.0f})-({x1:.0f},{y1:.0f}) {x1 - x0:.0f} x {y1 - y0:.0f}"
              f" centre r {b['r']:.0f}, overlap with region A {b['overlap']} px -> {'used' if b['used'] else 'not used'}", flush=True)
    print(f"   MOBILESAM {c['mode']}"
          + f": {info['points']} points every {int(c['grid'])} px, {info['boxes']} YOLO boxes on region A"
          + f" (overlap >= {int(c['yoloOverlap'])} px)"
          + (f" (of {info['yoloAll']})" if "yoloAll" in info else "") + f"; masks {info['raw']} -> " + " -> ".join(steps)
          + f"; kept {len(kept)}: " + ", ".join(f"{d['area']} px ({d['source']})" for d in kept)
          + (("; areas reaching max px (region %d px): min %d, p10 %d, p25 %d, p50 %d, p75 %d, p90 %d, max %d"
              % ((regionPx,) + tuple(int(v) for v in np.percentile(info["areas"], [0, 10, 25, 50, 75, 90, 100]))))
             if info.get("areas") else "")
          + (f"; {info['note']}" if info["note"] else ""), flush=True)
    out = (kept, info)
    if cacheKey is not None:
        _SAM_CACHE[cacheKey] = out
    return out


SAM_COLOURS = [(255, 0, 255), (0, 255, 255), (255, 128, 0), (0, 255, 0), (255, 255, 0), (128, 0, 255), (0, 128, 255),
               (255, 0, 128), (128, 255, 0), (0, 0, 255), (255, 255, 255), (0, 200, 128)]


def drawSamMasks(crop, region, masks):
    """Each mask a light fill and a 1 px outline in its own colour, inside the region; no text (CHANGES 245)."""
    out = fill(crop, region, REGION_COLOUR, 0.12)
    for i, d in enumerate(masks):
        col = SAM_COLOURS[i % len(SAM_COLOURS)]
        out = fill(out, d["mask"], col, 0.25)
        for c in cv2.findContours(d["mask"].astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]:
            cv2.polylines(out, [c], True, col, 1)
    return out


def runRegion(crop, region, p):
    """Steps 1 - 7 on one region with the values p; every intermediate picture and value."""
    res = dict(region=region, px=int(region.sum()))
    if p.get("rgbGamma") and region.any():             # CHANGES 254: region B's first step, all 3 channels brighter
        gv = max(float(p.get("rgbGammaV", RGB_GAMMA)), 0.01)
        lut = np.clip(255.0 * (np.arange(256) / 255.0) ** (1.0 / gv), 0, 255).astype(np.uint8)
        c2 = crop.copy()
        c2[region] = lut[crop[region]]
        crop = c2
        res["rgbGammaPic"] = crop
    if p.get("samResult") is not None:                 # CHANGES 245: region A's MobileSAM masks (drawn only)
        res["samMasks"], res["samInfo"] = p["samResult"]
    if p.get("open") and not p.get("blueB"):           # CHANGES 241's colour open; not in this copy's region B, where
        crop = maskedOpen(crop, region, int(p.get("openK", OPEN_KERNEL)))   # "open" = the Otsu 1 open (CHANGES 247 fix)
    res["opened"] = crop
    blueB = bool(p.get("blueB"))
    if blueB:                                          # CHANGES 243: region B's first step
        grey = crop.copy()[..., 0].copy()             # CHANGES 244: the blue channel only (was the BGR -> grey mix)
        mean = float(grey[region].mean()) if region.any() else 0.0
        pivot = max(mean * float(p.get("pivotF", GAMMA_PIVOT_FACTOR)), 1.0)
        r = grey.astype(float) / pivot
        gam = np.clip(np.where(r >= 1, pivot * r ** GAMMA_ABOVE, pivot * r ** (1.0 / GAMMA_BELOW)), 0, 255).astype(np.uint8)
        gam[~region] = 0
        t0 = otsu(gam[region]) if region.any() else 0.0
        absolute = p.get("abs1", 0) > 0
        t = float(p["abs1"]) if absolute else t0 * p["pct1"] / 100.0
        below = (not absolute) and p.get("min1", 0) > 0 and t0 < p["min1"]
        om = np.zeros_like(region) if below else region & (gam > t)
        redone, firstPx, firstThr = False, int(om.sum()), t
        if p.get("redo", True) and region.any() and om.sum() > float(p.get("redoShare", REDO_SHARE)) * region.sum():
            t = float(p.get("redoThr", REDO_THRESHOLD))     # once only: the result stands whatever its size
            om = region & (gam > t)
            redone = True
        k = int(p.get("openK", OPEN_KERNEL))
        if p.get("open") and k >= 2 and om.any():
            m1 = cv2.morphologyEx(om.astype(np.uint8), cv2.MORPH_OPEN, np.ones((k, k), np.uint8)).astype(bool) & region
        else:
            m1 = om
        res.update(redone1=redone, firstPx1=firstPx, firstThr1=firstThr)
        res.update(grey=grey, gamma=gam, mean=mean, pivot=pivot, otsu1=t0, thr1=t, below1=below, abs1=absolute,
                   dark1=False, otsuMask1=om, mask1=m1, chan1=grey, filt1=gam)
    for k in ((2,) if blueB else (1, 2)):
        src = crop
        if k == 1 and p.get("chan1Open") and region.any():     # CHANGES 270: open k x k, only the region's pixels
            src = maskedOpen(crop, region, int(p.get("chan1OpenK", 3)))
            res["chan1Opened"] = src
        g, dark = channel(src, p[f"src{k}"])
        res[f"chan{k}"] = g
        if p[f"bil{k}"] and region.any():
            g = bilateral_filter_masked(g, region, int(p[f"d{k}"]), float(p[f"sc{k}"]), float(p[f"ss{k}"]))
        res[f"filt{k}"] = g
        if k == 1 and p.get("polar1") and region.any() and p.get("polarCentre") is not None:   # CHANGES 282
            bh, _ = polarBlackHat(g, p["polarCentre"], float(p.get("polarDeg", POLAR_DEG)), int(p.get("polarPx", POLAR_PX)),
                                  p.get("polarOp", POLAR_OPS[0]))
            res["polarBH"] = bh
            g, dark = bh, False                         # the legs bright: Otsu 1 takes the bright part
        t0 = otsu(g[region]) if region.any() else 0.0
        absolute = p.get(f"abs{k}", 0) > 0                 # CHANGES 242: a fixed threshold overrides Otsu, % and minimum
        t = float(p[f"abs{k}"]) if absolute else t0 * p[f"pct{k}"] / 100.0
        below = (not absolute) and p.get(f"min{k}", 0) > 0 and t0 < p[f"min{k}"]
        m = np.zeros_like(region) if below else region & ((g <= t) if dark else (g > t))
        res.update({f"otsu{k}": t0, f"thr{k}": t, f"mask{k}": m, f"dark{k}": dark, f"below{k}": below, f"abs{k}": absolute})
    use1, use2 = p["and1"], p["and2"]
    m3 = (res["mask1"] if use1 else region) & (res["mask2"] if use2 else region)
    useSam = bool(p.get("sam") and p.get("samAnd") and res.get("samInfo"))     # CHANGES 246: the SAM masks in the AND
    if useSam:
        union = np.zeros_like(region)
        for d in res.get("samMasks") or []:
            union |= d["mask"]
        res["samUnion"] = union
        m3 = m3 & union
    if not use1 and not use2 and not useSam:
        m3 = np.zeros_like(region)
    res["mask3"] = m3
    res["samInAnd"] = useSam
    res["mask3Raw"] = m3
    if p.get("dropSmall"):                              # CHANGES 267: blobs under smallShare x the largest removed
        share = float(p.get("smallShare", SMALL_SHARE))
        n, lab, st, _ = cv2.connectedComponentsWithStats(m3.astype(np.uint8), connectivity=8)
        areas = st[1:, cv2.CC_STAT_AREA] if n > 1 else np.zeros(0, int)
        largest = int(areas.max()) if len(areas) else 0
        keep = np.flatnonzero(areas >= share * largest) + 1 if len(areas) else np.zeros(0, int)
        kept = np.isin(lab, keep) & m3
        res["mask3"] = kept
        res["mask3Small"] = kept
        res["small"] = dict(blobs=len(areas), largest=largest, share=share, limit=share * largest,
                            removed=int(len(areas) - len(keep)), before=int(m3.sum()), after=int(kept.sum()),
                            removedMask=m3 & ~kept)
    return res


def radialPastOutline(geo):
    """Per pixel of the crop: its distance from the washer centre minus the refined outline's radius in its direction
    (> 0 beyond the washer)."""
    crop, cc = geo["crop"], geo["cc"]
    h, w = crop.shape[:2]
    yy, xx = np.mgrid[:h, :w]
    d = np.hypot(xx - cc[0], yy - cc[1])
    a = np.degrees(np.arctan2(yy - cc[1], xx - cc[0])) % 360
    return d - geo["outline"]["fr"][np.clip(a.astype(int), 0, 359)]


def bridges(fromMask: np.ndarray, toMask: np.ndarray, past: np.ndarray, outward: bool, length: int, width: int):
    """Uddi 14:42, built so that nothing is invented: for each piece of fromMask, its end towards the other region (the
    outermost pixels when outward, else the innermost), the direction of its last BRIDGE_END_PX px (main axis, pointing
    away from the rest of the piece); a length x width rectangle from that end along it, kept only up to the first pixel
    of toMask it meets - no toMask pixel in it, no bridge. (mask of the bridges, [(end x, y, angle deg, px)])."""
    out = np.zeros(fromMask.shape, bool)
    info = []
    n, lab = cv2.connectedComponents(fromMask.astype(np.uint8), connectivity=8)
    for k in range(1, n):
        ys, xs = np.nonzero(lab == k)
        if len(xs) < BRIDGE_MIN_AREA:
            continue
        r = past[ys, xs]
        i0 = int(np.argmax(r) if outward else np.argmin(r))
        ex, ey = float(xs[i0]), float(ys[i0])
        near = np.hypot(xs - ex, ys - ey) <= BRIDGE_END_PX
        px, py = xs[near].astype(float), ys[near].astype(float)
        if len(px) < 3:
            continue
        P = np.array([px.mean(), py.mean()])
        cov = np.cov(np.vstack([px - P[0], py - P[1]]))
        evals, evecs = np.linalg.eigh(cov)
        axis = evecs[:, int(np.argmax(evals))]
        away = np.array([ex, ey]) - np.array([xs.mean(), ys.mean()])     # from the rest of the piece to its end
        if np.dot(axis, away) < 0:
            axis = -axis
        start = np.array([ex, ey])
        centre = start + axis * length / 2.0
        ang = float(np.degrees(np.arctan2(axis[1], axis[0])))
        box = cv2.boxPoints(((float(centre[0]), float(centre[1])), (float(length), float(width)), ang))
        rect = np.zeros(fromMask.shape, np.uint8)
        cv2.fillPoly(rect, [np.round(box).astype(np.int32)], 1)
        rect = rect.astype(bool)
        hit = rect & toMask
        if not hit.any():
            continue
        hy, hx = np.nonzero(hit)
        tHit = float(((hx - start[0]) * axis[0] + (hy - start[1]) * axis[1]).min())
        ry, rx = np.nonzero(rect)
        t = (rx - start[0]) * axis[0] + (ry - start[1]) * axis[1]
        keep = t <= tHit + 1
        out[ry[keep], rx[keep]] = True
        info.append((ex, ey, ang % 360, int(keep.sum())))
    return out, info


def bridgesClosest(maskA: np.ndarray, maskB: np.ndarray, length: int, width: int):
    """CHANGES 232, the default: for each piece of maskA and each piece of maskB whose closest pixels are at most
    length px apart, a bar width px wide between those two pixels. Only real pieces are joined: nothing is drawn
    where no piece of the other region is within reach. (mask of the bars, [(ax, ay, bx, by, gap px)])."""
    out = np.zeros(maskA.shape, np.uint8)
    info = []
    nA, labA = cv2.connectedComponents(maskA.astype(np.uint8), connectivity=8)
    nB, labB = cv2.connectedComponents(maskB.astype(np.uint8), connectivity=8)
    piecesB = [np.column_stack(np.nonzero(labB == j)[::-1]).astype(float) for j in range(1, nB)]
    for i in range(1, nA):
        a = np.column_stack(np.nonzero(labA == i)[::-1]).astype(float)
        if len(a) < BRIDGE_MIN_AREA:
            continue
        for b in piecesB:
            if len(b) < BRIDGE_MIN_AREA:
                continue
            d = np.hypot(a[:, None, 0] - b[None, :, 0], a[:, None, 1] - b[None, :, 1])
            k = int(np.argmin(d))
            ia, ib = divmod(k, d.shape[1])
            gap = float(d[ia, ib])
            if gap > length or gap < 1.5:
                continue
            pa, pb = tuple(int(v) for v in a[ia]), tuple(int(v) for v in b[ib])
            cv2.line(out, pa, pb, 1, max(int(width), 1))
            info.append((pa[0], pa[1], pb[0], pb[1], gap))
    return out.astype(bool), info


def joinMasks(mask: np.ndarray, k: int) -> np.ndarray:
    """Uddi 12:56: a white copy of the washer area, the masks' pixels black, an open with a k x k kernel - on white that
    is a closing of the black, so masks broken at the scallops' edge join; the black is the final mask."""
    white = np.full(mask.shape, 255, np.uint8)
    white[mask] = 0
    opened = cv2.morphologyEx(white, cv2.MORPH_OPEN, np.ones((k, k), np.uint8))
    return opened == 0


def mask1Colour(p):
    """CHANGES 279: mask 1 red in region A (the 150 deg sector on the split pin washer), blue in region B."""
    return MASK1_COLOUR if p.get("blueB") else MASK3_COLOUR


def fill(img, mask, colour, alpha=0.45):
    if mask is None or not mask.any():
        return img.copy()                               # CHANGES 266: always a new picture (callers draw on it)
    over = img.copy()
    over[mask] = colour
    out = cv2.addWeighted(over, alpha, img, 1 - alpha, 0)
    for c in cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]:
        cv2.polylines(out, [c], True, colour, 1)
    return out


def greyInRegion(crop, grey, region):
    """The grey picture inside the region, the original dimmed outside it."""
    out = (crop * 0.35).astype(np.uint8)
    out[region] = cv2.cvtColor(grey, cv2.COLOR_GRAY2BGR)[region]
    return out


def outlines(img, geo):
    o = geo["outline"]
    cv2.polylines(img, [np.round(o["pts"]).astype(np.int32)], True, SCALLOP_COLOUR, 1, cv2.LINE_AA)
    cx, cy = geo.get("innerCentre", geo["centroid"])
    cv2.circle(img, (int(round(cx)), int(round(cy))), int(round(geo.get("rInnerUsed", geo["rInner"]))), INNER_COLOUR, 1, cv2.LINE_AA)
    if geo["head"]["found"] and geo["head"].get("mask") is not None:
        for c in cv2.findContours(geo["head"]["mask"].astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]:
            cv2.polylines(img, [c], True, (255, 255, 255), 1)
    if geo["head"].get("oval") is not None:             # CHANGES 301: the head's oval (green found, red not)
        cx, cy, a, b, e = geo["head"]["oval"]
        ex, ey = np.cos(np.radians(e)), np.sin(np.radians(e))
        pts = np.stack([cx + a * np.cos(_OV_TH) * ex - b * np.sin(_OV_TH) * ey, cy + a * np.cos(_OV_TH) * ey + b * np.sin(_OV_TH) * ex], 1)
        cv2.polylines(img, [np.round(pts * 4).astype(np.int32)], True, (0, 200, 0) if geo["head"]["found"] else (0, 0, 255),
                      1, cv2.LINE_AA, shift=2)
    return img


# ---- CHANGES 301 (Uddi 17:28): the head by its oval loop over the two washers. Wire map = phase 1's seams over the
# whole split pin washer (dilated 3 x 3) OR plain Otsu's bright pixels on the plate washer (outside the scallop outline,
# up to HEAD_PLATE_PX past its largest radius). At each end of both pin axes an oval ring (long axis radial, sizes
# HEAD_OVAL_SIZES = semi-axes a x b px) is slid round the outline (radius outline - 12 .. + 25 px, +- 24 deg); score =
# the least covered of its four quarters (both rounded ends and both sides on wire - two straight legs leave the ends
# open) minus the share of its eye (0.35 x the oval) on wire. Head = the best end; found when it beats every other end
# by HEAD_OVAL_MARGIN. Measured on the 75 unpainted 30 Nov pictures with a washer (all RH; sandbox geometry): head end
# >= 0.56, other ends <= 0.50, margin >= 0.31 - 75 / 75 (the rules before: 64 / 75).
HEAD_OVAL_SIZES = ((8, 6), (9, 6.5), (10, 7), (11, 8))
HEAD_OVAL_DEG, HEAD_OVAL_DEG_STEP = 24, 2
HEAD_OVAL_R = (-12, 25)
HEAD_PLATE_PX = 32
HEAD_OVAL_MARGIN = 0.20
# CHANGES 314 (Uddi, 2026-12-02: LH heads in the south-west not found, north-east found): at the SW end of the LH axis
# the loop lies mostly ON the split pin washer, where the wire map holds only the seams beside the wire - the bright
# loop on the bright washer leaves little to fit an oval to (at NE it stands over the dark seal and is fitted well).
# The rules head sees it there (the loop's eye, or only this end projecting). So when the oval search finds no head
# (margin < HEAD_OVAL_MARGIN), the rules head is taken if it came from one of HEAD_RULES_FALLBACK - the decisive rules;
# "the smaller projection" and "the larger bright blob" never decide (on an NE picture the smaller projection pointed
# at the legs, and the oval put it right). Its oval (point C) = the oval search's best oval at that end.
HEAD_RULES_FALLBACK = ("eye", "only")
# CHANGES 319 (Uddi, 2026-12-02 16:14): the head search of v3 (headSearchV3, headV3)
HEAD3_BAND_PX = 30              # part 1, step 1: the scallop profile's mean radius + this (25 until CHANGES 331)
HEAD3_MIN_REGION = 15           # step 4: white pieces of fewer px are not regions
HEAD3_LINEAR_ELONG = 5.0        # step 4: sqrt of the PCA eigenvalue ratio at or above which a region is linear (the legs;
                                # 4.5 until CHANGES 325 - the 3 x 3 close lifts some heads to 4.5 - 4.6)
HEAD3_TOUCH_PX, HEAD3_TOUCH_GAP_DEG = 2.0, 6     # step 4: touching the scallop profile; separate contacts
# CHANGES 325 (Uddi, 17:42): after part 1's Otsu, removeDotsHMT (1 and 2 px salts) and a 3 x 3 elliptical close of the
# white ("open on the black": small black holes filled); limits a region must meet to be the head's top (the head's top
# on 63 pictures: bounding box 13 - 24 px, nearest point 0.6 - 13.6 px inside the outermost scallop radius, area 43 - 155,
# 4 - 16 px past the scallops, 17 - 30 deg, none of it on the band's outer circle)
HEAD3_DOTS_MAX = 3              # removeDotsHMT maxSize: dots fitting 1 x 1 and 3 x 3 (a 2 px salt needs 3)
HEAD3_HOLES = 3                 # elliptical close of the white
HEAD3_JOIN = 9                  # CHANGES 326: then a 9 x 9 elliptical "open on the black" (close of the white) - joins a head's
                                # top broken in the middle, so it re-enters the scallop profile
# the size limits are relative to the washer's size, rS = the scallop profile's mean radius (rS ~45 px on the LH pictures,
# ~58 on an RH picture of 30 Nov whose head's top - box 38 px, 262 px - failed fixed limits set on the LH ones)
HEAD3_BBOX_MAX = 1.20           # (a) x rS: the bounding box's longer side (joined head's top: up to ~1.0; the rim arcs > 2.5)
HEAD3_NEAR_C = 0.07             # (b) x rS: the nearest point from C <= the outermost scallop radius + this
HEAD3_AREA_MAX = 0.16           # x rS^2 (the joined head's top: up to ~0.125; 0.12 until CHANGES 326)
HEAD3_AREA_MIN = 0.015          # x rS^2 (head's top: >= 0.021 LH) - specks
HEAD3_REACH_MAX = 0.55          # x rS: past the scallop profile (the joined head's top: up to ~0.46; 0.45 until CHANGES 326)
HEAD3_ANGSPAN_MAX = 55          # deg round C (the joined head's top: up to 49; 45 until CHANGES 326)
HEAD3_OUTER_SHARE_MAX = 0.10    # share of its pixels within 2 px of the band's outer circle (the plate washer's rim)
HEAD3_OPEN = 11                 # step 5: elliptical kernel ("open" on the black)
HEAD3_SECTOR_DEG = 20           # step 7
HEAD3_EDGE_STRIP, HEAD3_EDGE_NEAR, HEAD3_EDGE_SHARE = 3, 4, None  # part 2 (9): a 3 px strip along both edges; no share
# rule (None): the washer band is 8 - 12 px wide, so '>= 50 % within 4 px of an edge' dropped every piece (CHANGES 323)
HEAD3_SPECK = 10
# CHANGES 323 (Uddi, 2026-12-02 17:09): part 2's order and values
HEAD3_BILATERAL = dict(d=5, sigmaColor=50.0, sigmaSpace=75.0)    # (3) inputs only from within the mask
HEAD3_CONTRAST = dict(sx=5, sy=5, mindiff=45)                    # (4)
HEAD3_BGNORM = dict(sx=10, sy=10, thresh=50, mincount=20, bgval=200, smoothx=2, smoothy=2)   # (5)
HEAD3_FILL = 7                                                   # (8) close on the black (fills white holes), elliptical
HEAD3_CLOSE = 25                # part 2 (5): F2's close (elliptical, on the black; 9 until 320, 15 until 321)
HEAD3_CLOSE_FINAL = 9           # part 2 (6): F1 on F2, over the whole image (elliptical; 3 until 320, 5 until 321)
HEAD3_GREEN_PX = 3
# CHANGES 327 (Uddi, 2026-12-02 18:14): the head's top = the MOST CURVED candidate, as the first rule ("when something is
# more curved than another, attempt that first"). Curvature: the region's outline is cut into edges at its two farthest-apart
# points and at its sharp corners; its 2 longest edges are taken; each edge's bend = sagitta / chord (the farthest point of the
# smoothed edge from the straight line joining its ends, over that line's length: 0 straight, ~0.5 a half circle); the
# region's curvature = the mean bend of its 2 longest edges
HEAD3_CURV_SMOOTH = 2           # outline points averaged on either side before the edges are cut (pixel steps)
HEAD3_CORNER_DEG = 60           # turn (deg) over n/16 points (>= 3) at which an outline point is a sharp corner
HEAD3_EDGE_MIN = 4              # chord (px) under which an edge has no measurable bend (0)
# CHANGES 328 (Uddi, 2026-12-02 18:56): the choice among the candidates, in this order - (1) re-entering regions before the
# others (exactly one -> it); (2) between re-entering regions, the smaller radius of curvature; (3) when none re-enters, the
# one whose outer profile has the smaller radius of curvature. The outer profile = per 1 px of arc round C, the region's pixel
# farthest from C; its radius of curvature = the radius of the circle fitted to those points (least squares). edgesBend
# (327) is no longer used for the choice.
HEAD3_RCURV_MIN = 6.0           # CHANGES 330 (Uddi, 19:40): rule (3) - only radii above this (px; the head's top: 6.9 - 20.3)
HEAD3_RCURV_ALL_SMALL = 10.0    # CHANGES 333 (Uddi, 21:12): rule (3a) - all radii above HEAD3_RCURV_MIN under this -> the largest wins
HEAD3_AXIS_TOL = 20.0           # CHANGES 334 / 335 (Uddi): rule (3a) - the ellipse fitted to the region's perimeter has an axis (major
                                # or minor) within this of the line from its centre to the split pin washer's centre; applied only
                                # when no region re-enters (9 re-entering heads' tops lie 22 - 43 deg off)
HEAD3_CONTACT_SPAN = (17.0, 35.0)  # CHANGES 352 (Uddi, 2026-12-03 12:56): rule (3b) also passes when the single contact spans this (deg)
HEAD3_AXIS_WINDOW = 8.0           # CHANGES 352 (Uddi, 12:46): step 1 - a candidate's centre -> the washer's centre within this (deg) of the side's pin axis
HEAD3_FALLBACK = False            # CHANGES 352 (Uddi, 12:52): candidates but none kept -> v1's head search only when True (else no head, NOT OK)
HEAD3_RATIO_RANGE = (2.25, 4.25)  # CHANGES 336 (Uddi, 00:56): rule (3b) - a candidate touching the scallops once is not the head
                                # if its ellipse's major / minor axis is outside this (heads' tops 2.86 - 3.98)
HEAD3_PROFILE_MIN = 5           # outer-profile points needed for a circle fit (fewer: radius infinite)
# CHANGES 318 (Uddi, 2026-12-02 13:53): the head search of v2 - his steps 1 - 17 (headEndsV2, headV2 below)
HEAD2_BGNORM = dict(sx=5, sy=5, thresh=100, mincount=20, bgval=200, smoothx=2, smoothy=2)     # step 3 (ImageProcessingGUI)
HEAD2_CONTRAST = dict(sx=5, sy=5, mindiff=45)
HEAD2_BILATERAL = dict(d=5, sigmaColor=75.0, sigmaSpace=75.0)
HEAD2_USE_BILATERAL = True       # CHANGES 319: step 3's bilateral filter on / off
HEAD2_TOP_BLUR, HEAD2_TOP_STEP, HEAD2_TOP_MARGIN, HEAD2_TOP_RESID = 3, 0.5, 2, 2.0   # step 1: the bright top's inner edge
HEAD2_SPECK_MAX = 10            # step 3b: black pieces of fewer px removed before the close
HEAD2_CLOSE = 7                 # steps 4, 11: close (on the black)
HEAD2_CLOSE_SMALL = 3           # steps 12, 13
HEAD2_BLOBS = 3                 # step 5: at most this many large blobs (the largest)
HEAD2_SIDE_DEG = 75             # step 8: L1, L2 at +- this from C - Ci
HEAD2_O1_PX = 25                # step 8: O1 = the scallop profile's innermost point + this
HEAD2_OTSU_MIN, HEAD2_OTSU_FACTOR = 78, 1.2                                              # step 10
HEAD2_EYE_MIN, HEAD2_EYE_RATIO = 5, 1.5                                                  # step 16
HEAD2_AXIS_CLEAR = 5            # deg: the head clearly nearer one axis end (else both ends decide; CHANGES 317)
HEAD2_GREEN_PX = 3              # step 17: the head's oval, thick green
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


def _angDiff(a, b):
    return abs((a - b + 180) % 360 - 180)


def brightTopEdge(geo):
    """Step 1 (Uddi 2026-12-02: the profile's inner boundary at the edge between the washer's bright top and the grey
    taper towards the nut, not the nut's dark rim): on each ray (1 deg) from today's inner circle outwards, inside the
    scallop profile, the radius of the largest rise in grey; a circle fitted to those points, points more than
    HEAD2_TOP_RESID px off it (pin crossings) dropped, fitted again (3 rounds). dict(cx, cy, r, pts, kept)."""
    crop, cc, fr = geo["crop"], geo["cc"], np.asarray(geo["outline"]["fr"])
    ic = geo.get("innerCentre", geo["centroid"])
    rIn = geo.get("rInnerUsed", geo["rInner"])
    g = cv2.GaussianBlur(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), (HEAD2_TOP_BLUR, HEAD2_TOP_BLUR), 0).astype(np.float32)
    rs = np.arange(rIn, float(np.max(fr)), HEAD2_TOP_STEP)
    th = np.radians(np.arange(360) + 0.5)
    X = (ic[0] + rs[None, :] * np.cos(th)[:, None]).astype(np.float32)
    Y = (ic[1] + rs[None, :] * np.sin(th)[:, None]).astype(np.float32)
    D = np.diff(cv2.remap(g, X, Y, cv2.INTER_LINEAR), axis=1)
    dc = np.hypot(X - cc[0], Y - cc[1])[:, 1:]
    ac = (np.degrees(np.arctan2(Y - cc[1], X - cc[0])) % 360)[:, 1:]
    D[dc > fr[np.clip(ac.astype(int), 0, len(fr) - 1)] - HEAD2_TOP_MARGIN] = -np.inf
    k = D.argmax(axis=1)
    px, py = X[np.arange(360), k + 1], Y[np.arange(360), k + 1]
    keep = np.ones(360, bool)
    cx, cy, r = float(ic[0]), float(ic[1]), float(rIn)
    for _ in range(3):
        if keep.sum() < 10:
            break
        A = np.c_[2 * px[keep], 2 * py[keep], np.ones(keep.sum())]
        (cx, cy, c0), *_ = np.linalg.lstsq(A, px[keep] ** 2 + py[keep] ** 2, rcond=None)
        r = float(np.sqrt(c0 + cx ** 2 + cy ** 2))
        keep = np.abs(np.hypot(px - cx, py - cy) - r) <= HEAD2_TOP_RESID
    return dict(cx=float(cx), cy=float(cy), r=r, pts=np.c_[px, py], kept=keep)


def _closeBlack(black, k, within=None):
    """A close with the black pixels as the objects: they grow and merge (Uddi: "fill ... with black")."""
    out = cv2.morphologyEx(black.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((k, k), np.uint8)).astype(bool)
    return out & within if within is not None else out


def headEndsV2(geo):
    """CHANGES 318: Uddi's steps 1 - 16. dict(ok, why, ends=[dict(angle, centre, blob, M, otsu, inv, profile (X), oval,
    eye, holes)], head (index or None), note, steps)."""
    from utils.ImageNormalisationWithMask import (pixBackgroundNorm_masked, pixContrastNorm_masked,
                                                  bilateral_filter_masked as bil, otsu_threshold_global_masked)
    crop, cc, fr = geo["crop"], geo["cc"], np.asarray(geo["outline"]["fr"])
    grey = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    h, w = grey.shape
    _, _, d, a = LP._polar(crop.shape, cc)
    inside = np.zeros((h, w), np.uint8)
    cv2.fillPoly(inside, [np.round(geo["outline"]["pts"]).astype(np.int32)], 1)
    top = brightTopEdge(geo)                                                                    # 1.
    mask = (inside > 0) & (np.hypot(np.arange(w)[None, :] - top["cx"], np.arange(h)[:, None] - top["cy"]) >= top["r"])
    steps = dict(top=top, mask=mask)
    if mask.sum() < 50:
        return dict(ok=False, why="no washer area", steps=steps)
    white = np.full_like(grey, 255)
    white[mask] = grey[mask]                                                                    # 2.
    x1 = pixBackgroundNorm_masked(white, mask, **HEAD2_BGNORM)                                  # 3.
    x2 = pixContrastNorm_masked(x1, mask, **HEAD2_CONTRAST)
    x3 = bil(x2, mask, **HEAD2_BILATERAL) if HEAD2_USE_BILATERAL else x2
    b = otsu_threshold_global_masked(x3, mask).copy()
    b[~mask] = 255
    black = (b == 0) & mask
    n, lab, st, _ = cv2.connectedComponentsWithStats(black.astype(np.uint8), 8)
    despeck = np.isin(lab, [q for q in range(1, n) if st[q, cv2.CC_STAT_AREA] >= HEAD2_SPECK_MAX])     # 3b.
    closed = _closeBlack(despeck, HEAD2_CLOSE, mask)                                            # 4.
    n, lab, st, _ = cv2.connectedComponentsWithStats(closed.astype(np.uint8), 8)
    order = sorted(range(1, n), key=lambda q: -st[q, cv2.CC_STAT_AREA])[:HEAD2_BLOBS]
    blobs = [lab == q for q in order]
    steps.update(white=white, bg=x1, contrast=x2, bilateral=x3, otsu=b, otsuT=otsu(x3[mask]), black=black,
                 despeck=despeck, specks=n, closed=closed, blobs=blobs, blobAreas=[int(st[q, cv2.CC_STAT_AREA]) for q in order])
    if len(blobs) < 2:
        return dict(ok=False, why=f"{len(blobs)} black blob(s) after the close", steps=steps)
    if len(blobs) == 3:                                                                         # 5. / 6b.
        def gap(m1, m2):
            return float(cv2.distanceTransform((~m2).astype(np.uint8), cv2.DIST_L2, 3)[m1].min())
        g, i1, i2 = min((gap(blobs[i], blobs[j]), i, j) for i in range(3) for j in range(i + 1, 3))
        k = 3 - i1 - i2
        steps["legsPair"] = (i1, i2, g, k)
        ends = [blobs[k], blobs[i1] | blobs[i2]]
    else:
        ends = blobs                                                                            # 6a.
    rMin = float(np.min(fr))
    out = []
    for m in ends:
        ys, xs = np.nonzero(m)
        cx, cy = float(xs.mean()), float(ys.mean())                                             # C1 / C2
        ang = float(np.degrees(np.arctan2(cy - cc[1], cx - cc[0])) % 360)
        rel = np.abs((a - ang + 180) % 360 - 180)
        M = (inside == 0) & (rel <= HEAD2_SIDE_DEG) & (d <= rMin + HEAD2_O1_PX)                # 8. / 9.
        t = otsu(grey[M]) if M.any() else 255.0                                                 # 10.
        thr = max(HEAD2_OTSU_MIN, t * HEAD2_OTSU_FACTOR)
        otsuI = M & (grey >= thr)
        inv = _closeBlack(otsuI, HEAD2_CLOSE)                                                   # 11.
        X = _closeBlack(inv | m, HEAD2_CLOSE_SMALL)                                             # 12. / 13.
        nX, lX, _, _ = cv2.connectedComponentsWithStats(X.astype(np.uint8), 8)
        ids = np.unique(lX[m])
        prof = np.isin(lX, ids[ids > 0])                                # the black blob holding B's blob
        cs = cv2.findContours(prof.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]
        cMax = max(cs, key=cv2.contourArea)
        oval = None
        if len(cMax) >= 5:                                                                      # 14. / 15.
            (ex, ey), (ow, oh), oe = cv2.fitEllipse(cMax)
            oval = (float(ex), float(ey), float(ow) / 2, float(oh) / 2, float(oe))
        # 16. the eye: the largest dark hole that the bright parts of step 10 and the washer enclose, in M
        shape = (otsuI | (inside > 0)).astype(np.uint8)
        filled = np.zeros_like(shape)
        for c in cv2.findContours(shape, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)[0]:
            cv2.drawContours(filled, [c], -1, 1, -1)
        holes = (filled > 0) & (shape == 0) & cv2.dilate(M.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
        nh, _, sh, _ = cv2.connectedComponentsWithStats(holes.astype(np.uint8), 8)
        eye = int(sh[1:, cv2.CC_STAT_AREA].max()) if nh > 1 else 0
        out.append(dict(angle=ang, centre=(cx, cy), blob=m, M=M, otsuT=float(t), thr=float(thr), otsu=otsuI, inv=inv,
                        profile=prof, oval=oval, eye=eye, holes=holes, blobArea=int(m.sum())))
    e0, e1 = out[0]["eye"], out[1]["eye"]
    hi = 0 if e0 >= e1 else 1
    big, small = out[hi]["eye"], out[1 - hi]["eye"]
    decided = big >= HEAD2_EYE_MIN and big >= HEAD2_EYE_RATIO * small and out[hi]["oval"] is not None
    note = (f"C1 at {out[0]['angle']:.0f} deg, C2 at {out[1]['angle']:.0f} deg (blobs {out[0]['blobArea']} / {out[1]['blobArea']} px), "
            f"eyes {e0} / {e1} px")
    return dict(ok=True, ends=out, head=hi if decided else None, note=note, steps=steps)


def _ell(k):
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))


def bilateralInMask(grey, mask, d, sigmaColor, sigmaSpace):
    """CHANGES 323: a bilateral filter whose inputs come only from within the mask - OpenCV's weights (window d x d,
    spatial exp(-r^2 / 2 sigmaSpace^2), colour exp(-diff^2 / 2 sigmaColor^2)), neighbours outside the mask weighted 0;
    only the mask's pixels are written."""
    g = grey.astype(np.float32)
    rad = d // 2
    pad = np.pad(g, rad, mode="edge")
    pm = np.pad(mask, rad, mode="constant", constant_values=False)
    num = np.zeros_like(g)
    den = np.zeros_like(g)
    h, w = g.shape
    for dy in range(-rad, rad + 1):
        for dx in range(-rad, rad + 1):
            if dx * dx + dy * dy > rad * rad:          # OpenCV's window is round
                continue
            nb = pad[rad + dy:rad + dy + h, rad + dx:rad + dx + w]
            nm = pm[rad + dy:rad + dy + h, rad + dx:rad + dx + w]
            wgt = (np.exp(-(dx * dx + dy * dy) / (2 * sigmaSpace ** 2))
                   * np.exp(-((nb - g) ** 2) / (2 * sigmaColor ** 2)) * nm)
            num += wgt * nb
            den += wgt
    out = grey.copy()
    out[mask] = np.clip(np.round(num[mask] / np.maximum(den[mask], 1e-6)), 0, 255).astype(grey.dtype)
    return out


def edgesBend(m):
    """CHANGES 327: the curvature of region m = the mean bend (sagitta / chord) of the 2 longest edges of its outline.
    Returns (curvature, [(edge points (k x 2, float), bend), ...] for the 2 longest edges)."""
    cs, _ = cv2.findContours(m.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cs:
        return 0.0, []
    c = max(cs, key=len)[:, 0, :].astype(float)
    n = len(c)
    if n < 8:
        return 0.0, []
    k = HEAD3_CURV_SMOOTH
    c = np.mean([np.roll(c, sh, 0) for sh in range(-k, k + 1)], axis=0)            # smoothed (circular)
    D = np.hypot(c[:, None, 0] - c[None, :, 0], c[:, None, 1] - c[None, :, 1])
    i, j = np.unravel_index(int(D.argmax()), D.shape)                               # the two farthest-apart points
    s = max(3, n // 16)
    v1, v2 = c - np.roll(c, s, 0), np.roll(c, -s, 0) - c
    turn = np.degrees(np.abs((np.arctan2(v2[:, 1], v2[:, 0]) - np.arctan2(v1[:, 1], v1[:, 0]) + np.pi) % (2 * np.pi) - np.pi))
    cuts = [int(i), int(j)]
    for q in np.argsort(-turn):                                                    # sharp corners, strongest first
        if turn[q] < HEAD3_CORNER_DEG:
            break
        if all(min(abs(q - x), n - abs(q - x)) > s for x in cuts):
            cuts.append(int(q))
    cuts = sorted(cuts)
    edges = []
    for u, v in zip(cuts, cuts[1:] + [cuts[0] + n]):
        e = c[np.arange(u, v + 1) % n]
        p0, p1 = e[0], e[-1]
        chord = float(np.hypot(*(p1 - p0)))
        bend, sag = 0.0, np.zeros(2)
        if chord >= HEAD3_EDGE_MIN:
            t = (p1 - p0) / chord
            off = (e[:, 0] - p0[0]) * t[1] - (e[:, 1] - p0[1]) * t[0]
            q = int(np.abs(off).argmax())
            bend, sag = float(abs(off[q]) / chord), e[q] - (p0 + p1) / 2       # sag: the way the edge bulges
        edges.append((e, bend, sag))
    edges = sorted(edges, key=lambda x: -len(x[0]))[:2]
    if len(edges) < 2:
        return 0.0, [(e, b) for e, b, _ in edges], False
    same = float(np.dot(edges[0][2], edges[1][2])) > 0                             # both bulge the same way: a curved band
    return float(np.mean([b for _, b, _ in edges])), [(e, b) for e, b, _ in edges], same


def outerProfileCurvature(m, d, a):
    """CHANGES 328: region m's outer profile (per 1 px of arc round C, its pixel farthest from C; d, a = the distance from C
    and the angle in deg, per pixel) and its radius of curvature (circle fitted by least squares). Returns (radius, points,
    circle (cx, cy, r) or None)."""
    ys, xs = np.nonzero(m)
    dm, am = d[ys, xs], a[ys, xs]
    ang0 = float(np.degrees(np.arctan2(np.sin(np.radians(am)).mean(), np.cos(np.radians(am)).mean())))
    rel = np.radians((am - ang0 + 180) % 360 - 180)
    b = np.round(rel * dm.mean()).astype(int)                         # 1 px of arc at the region's mean radius
    pts = []
    for q in np.unique(b):
        k = np.nonzero(b == q)[0]
        j = k[int(dm[k].argmax())]
        pts.append((float(xs[j]), float(ys[j])))
    P = np.asarray(pts)
    if len(P) < HEAD3_PROFILE_MIN:
        return float("inf"), P, None
    A = np.c_[2 * P[:, 0], 2 * P[:, 1], np.ones(len(P))]              # x^2 + y^2 = 2 cx x + 2 cy y + c
    sol, *_ = np.linalg.lstsq(A, (P ** 2).sum(1), rcond=None)
    cx, cy, c0 = sol
    r2 = c0 + cx * cx + cy * cy
    if not np.isfinite(r2) or r2 <= 0:
        return float("inf"), P, None
    r = float(np.sqrt(r2))
    return r, P, (float(cx), float(cy), r)


def sideAxes(side):
    """CHANGES 352: the pin axes to look on - the side's (LH / RH); both for auto."""
    return [PIN_AXES[side]] if side in PIN_AXES else [PIN_AXES["LH"], PIN_AXES["RH"]]


def pinAxisOff(x, y, wx, wy, side):
    """CHANGES 352 (step 1): deg between the line from a region's centre to the split pin washer's centre and the
    nearest pin axis of the side, the axis taken as a line (the head may be at either end)."""
    ang = np.degrees(np.arctan2(y - wy, x - wx))
    return float(min(abs(((ang - ax) + 90) % 180 - 90) for ax in sideAxes(side)))


def contactSpan(tang):
    """CHANGES 352 (rule 3b's alternative): the total angular span (deg) of a region's contacts with the scallop profile
    - its touching pixels' angles, split into contacts where HEAD3_TOUCH_GAP_DEG or more apart."""
    if not len(tang):
        return 0.0
    gaps = np.diff(np.r_[tang, tang[0] + 360])
    cut = np.nonzero(gaps >= HEAD3_TOUCH_GAP_DEG)[0]
    if not len(cut):
        return 360.0
    starts, ends = (cut + 1) % len(tang), np.r_[cut[1:], cut[0]]
    return float(sum((tang[e] - tang[b]) % 360 for b, e in zip(starts, ends)))


def rule3Keeps(x):
    """Rule 3 (no region re-enters) - the candidates kept: (3a) an ellipse axis within HEAD3_AXIS_TOL of the line to the
    washer's centre (334 / 335); (3b) touching the scallops once -> major / minor axis within HEAD3_RATIO_RANGE (336), or
    its contact spanning HEAD3_CONTACT_SPAN deg (352); (3c) outer-profile radius above HEAD3_RCURV_MIN (330)."""
    lo, hi = HEAD3_RATIO_RANGE
    sLo, sHi = HEAD3_CONTACT_SPAN
    ratioOk = x["contacts"] != 1 or (x.get("axisRatio") is not None and lo <= x["axisRatio"] <= hi) \
        or sLo <= x.get("contactSpan", 0.0) <= sHi
    return bool(x["aligned"] and ratioOk and x["rCurv"] > HEAD3_RCURV_MIN)


def headSearchV3(geo):
    """CHANGES 319: Uddi's plan of 2026-12-02 16:14. dict(ok, why, C1, angle, oval, steps)."""
    from utils.ImageNormalisationWithMask import (pixBackgroundNorm_masked, pixContrastNorm_masked,
                                                  bilateral_filter_masked as bil, otsu_threshold_global_masked,
                                                  removeDotsHMT)
    crop, cc, fr = geo["crop"], geo["cc"], np.asarray(geo["outline"]["fr"])
    _mo = cv2.moments(np.asarray(geo["outline"]["pts"], np.float32))            # CHANGES 335: the split pin washer's centre
    wx0, wy0 = _mo["m10"] / _mo["m00"], _mo["m01"] / _mo["m00"]                  # = the fitted scallop outline's centroid
    side = PIN_SIDE["side"]                                                      # CHANGES 352: LH / RH / auto
    grey = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    h, w = grey.shape
    _, _, d, a = LP._polar(crop.shape, cc)
    inside = np.zeros((h, w), np.uint8)
    cv2.fillPoly(inside, [np.round(geo["outline"]["pts"]).astype(np.int32)], 1)
    st = dict(inside=inside > 0)
    # ---- part 1
    R = float(np.mean(fr)) + HEAD3_BAND_PX                                                    # 1.
    band = (inside == 0) & (d <= R)                                                           # 2.
    t = otsu(grey[band]) if band.any() else 255.0                                             # 3.
    thr = max(HEAD2_OTSU_MIN, t * HEAD2_OTSU_FACTOR)
    white0 = band & (grey >= thr)
    white1, _ = removeDotsHMT(white0, HEAD3_DOTS_MAX)                                         # CHANGES 325
    white2 = (cv2.morphologyEx(white1.astype(np.uint8), cv2.MORPH_CLOSE, _ell(HEAD3_HOLES)) > 0) & band
    dist = cv2.distanceTransform((1 - inside).astype(np.uint8), cv2.DIST_L2, 3)               # from the scallop profile

    def measure(img):
        n, lab, cs_, _ = cv2.connectedComponentsWithStats(img.astype(np.uint8), 8)
        regs = []
        for q in range(1, n):                                                                     # 4.
            if cs_[q, cv2.CC_STAT_AREA] < HEAD3_MIN_REGION:
                continue
            m = lab == q
            ys, xs = np.nonzero(m)
            P = np.c_[xs, ys].astype(float)
            P -= P.mean(0)
            ev = np.maximum(np.linalg.eigvalsh(np.cov(P.T)), 1e-6)
            elong = float(np.sqrt(ev[1] / ev[0]))
            ang = float(np.degrees(np.arctan2(ys.mean() - cc[1], xs.mean() - cc[0])) % 360)
            tang = np.sort(a[m & (dist <= HEAD3_TOUCH_PX)])
            contacts = 0
            if len(tang):
                gaps = np.diff(np.r_[tang, tang[0] + 360])
                contacts = max(1, int((gaps >= HEAD3_TOUCH_GAP_DEG).sum()))
            rel = (a[m] - ang + 180) % 360 - 180
            span = float((rel.max() - rel.min()) * np.pi / 180 * d[m].mean())
            reach = float(dist[m].max())
            bbox = int(max(cs_[q, cv2.CC_STAT_WIDTH], cs_[q, cv2.CC_STAT_HEIGHT]))
            nearC = float(d[m].min())
            angSpan = float(rel.max() - rel.min())
            outer = float((d[m] >= R - 2).mean())
            rS = float(np.mean(fr))
            lim = dict(box=HEAD3_BBOX_MAX * rS, near=float(np.max(fr)) + HEAD3_NEAR_C * rS, aMax=HEAD3_AREA_MAX * rS * rS,
                       aMin=HEAD3_AREA_MIN * rS * rS, reach=HEAD3_REACH_MAX * rS)
            axisOff, axisRatio = None, None                                      # CHANGES 334 / 335 / 336
            cs2, _ = cv2.findContours(m.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            per = max(cs2, key=len) if cs2 else None
            if per is not None and len(per) >= 5:
                (ex, ey), (ew, eh), ea = cv2.fitEllipse(per.astype(np.float32))
                major = ea + 90 if ew < eh else ea                               # the major axis' direction (deg)
                axisRatio = float(max(ew, eh) / max(min(ew, eh), 1e-6))          # CHANGES 336: major / minor
                # CHANGES 335: against the line from the oval's centre to the split pin washer's centre (the fitted
                # scallop outline's centroid); 334 used C (cc) -> the region's centroid
                toW = float(np.degrees(np.arctan2(wy0 - ey, wx0 - ex)))
                axisOff = float(abs((major - toW + 90) % 180 - 90))              # 0 = major axis along it, 90 = minor axis
            aligned = axisOff is not None and min(axisOff, 90 - axisOff) <= HEAD3_AXIS_TOL
            posOff = pinAxisOff(float(xs.mean()), float(ys.mean()), wx0, wy0, side)     # CHANGES 352: step 1
            cSpan = contactSpan(tang)
            fails = [f for f, bad in (("box %d px > %.0f" % (bbox, lim["box"]), bbox > lim["box"]),
                                      ("nearest %.1f px from C > %.1f" % (nearC, lim["near"]), nearC > lim["near"]),
                                      ("area %d > %.0f" % (int(m.sum()), lim["aMax"]), int(m.sum()) > lim["aMax"]),
                                      ("area %d < %.0f" % (int(m.sum()), lim["aMin"]), int(m.sum()) < lim["aMin"]),
                                      ("%.0f px out > %.0f" % (reach, lim["reach"]), reach > lim["reach"]),
                                      ("%.0f deg > %d" % (angSpan, HEAD3_ANGSPAN_MAX), angSpan > HEAD3_ANGSPAN_MAX),
                                      ("%.0f %% on the outer circle" % (100 * outer), outer > HEAD3_OUTER_SHARE_MAX),
                                      ("%.1f deg off the %s pin axis > %g" % (posOff, side if side in PIN_AXES else "LH / RH",
                                                                            HEAD3_AXIS_WINDOW), posOff > HEAD3_AXIS_WINDOW)) if bad]
            regs.append(dict(mask=m, area=int(m.sum()), elong=elong, contacts=contacts, angle=ang, span=span, reach=reach,
                             arc=span / max(reach, 1.0), linear=elong >= HEAD3_LINEAR_ELONG, bbox=bbox, nearC=nearC,
                             angSpan=angSpan, outer=outer, fails=fails, axisOff=axisOff, aligned=aligned, axisRatio=axisRatio,
                             posOff=posOff, contactSpan=cSpan))
            regs[-1]["rCurv"], regs[-1]["profile"], regs[-1]["circle"] = outerProfileCurvature(m, d, a)   # CHANGES 328
        return regs

    # CHANGES 326: the 9 x 9 join only for the pieces that may be the head's top - not the linear ones (the legs), not those
    # whose nearest point is too far out or that lie on the band's outer circle (the plate washer's rim); joining all the
    # white merged a head with the leg crossing beside it (RH picture 163858467)
    regs2 = measure(white2)
    joinable = np.zeros_like(white2)
    for x in regs2:
        if not x["linear"] and not any(f.startswith("nearest") or f.endswith("on the outer circle") for f in x["fails"]):
            joinable |= x["mask"]
    others = [x for x in regs2 if not (x["mask"] & joinable).any()]
    joined = ((cv2.morphologyEx(joinable.astype(np.uint8), cv2.MORPH_CLOSE, _ell(HEAD3_JOIN)) > 0) & band) if HEAD3_JOIN else joinable
    regs = measure(joined) + others
    white = joined | white2
    st.update(white=white, joinable=joinable)
    st["regions"] = regs
    curved = [x for x in regs if not x["linear"] and not x["fails"]]                    # CHANGES 325: the limits
    reent = [x for x in curved if x["contacts"] >= 2]
    if len(reent) == 1:                                                                 # CHANGES 328 (1)
        head, why = reent[0], "the only region re-entering the scallop profile"
    elif reent or [x for x in curved if rule3Keeps(x)]:                                 # (2) / (3)
        pool = reent or [x for x in curved if rule3Keeps(x)]
        allSmall = not reent and all(x["rCurv"] < HEAD3_RCURV_ALL_SMALL for x in pool)  # CHANGES 333: (3a)
        head = (max if allSmall else min)(pool, key=lambda x: x["rCurv"])
        why = ((f"{len(reent)} regions re-enter: the smallest" if reent else
                f"none re-enters: (3a) axis aligned, (3b) axis ratio {HEAD3_RATIO_RANGE[0]:g} - {HEAD3_RATIO_RANGE[1]:g} or contact "
                f"{HEAD3_CONTACT_SPAN[0]:g} - {HEAD3_CONTACT_SPAN[1]:g} deg, "
                f"(3c) above {HEAD3_RCURV_MIN:g} px, "
                + (f"(3d) all under {HEAD3_RCURV_ALL_SMALL:g} px, so the largest" if allSmall else "(3e) the smallest"))
               + f" radius of curvature of the outer profile, {head['rCurv']:.1f} px"
               + (f" (next {sorted(x['rCurv'] for x in pool)[-2 if allSmall else 1]:.1f})" if len(pool) > 1 else " (the only candidate)"))
    elif not curved:                                           # (a) no candidate at all: NOT OK, no fallback head
        return dict(ok=False, fallback=False, why="no curved white region in the band within the limits", steps=st)
    else:                                                      # (b) candidates, none kept: v1's head search
        return dict(ok=False, why="none re-enters and no candidate passes rules 3a - 3c (axis aligned, axis ratio, radius)",
                    steps=st)
    head["chosen"] = True
    img = np.zeros((h, w), np.uint8)
    img[head["mask"]] = 255                                                                   # 5.
    filled = cv2.morphologyEx(img, cv2.MORPH_CLOSE, _ell(HEAD3_OPEN))      # "open" on the black: the white grows
    ys, xs = np.nonzero(filled)
    C1 = (float(xs.mean()), float(ys.mean()))                                                 # 6.
    ang = float(np.degrees(np.arctan2(C1[1] - cc[1], C1[0] - cc[0])) % 360)
    S = np.abs((a - ang + 180) % 360 - 180) <= HEAD3_SECTOR_DEG                               # 7.
    F1black = filled > 0                                                                      # 8. F1 = inverse: black here
    st.update(head=head, why=why, filled=filled > 0, C1=C1, angle=ang, S=S, F1=F1black)
    # ---- part 2 (CHANGES 323, Uddi 2026-12-02 17:09); the inner edge = today's inner circle (CHANGES 324: the bright top's
    # fitted circle of 318 removed - Uddi)
    ic = geo.get("innerCentre", geo["centroid"])
    top = dict(cx=float(ic[0]), cy=float(ic[1]), r=float(geo.get("rInnerUsed", geo["rInner"])))
    mask = (inside > 0) & (np.hypot(np.arange(w)[None, :] - top["cx"], np.arange(h)[:, None] - top["cy"]) >= top["r"])  # (1)
    whiteW = np.full_like(grey, 255)
    whiteW[mask] = grey[mask]                                                                 # (2)
    x1 = bilateralInMask(whiteW, mask, **HEAD3_BILATERAL)                                     # (3)
    x2 = pixContrastNorm_masked(x1, mask, **HEAD3_CONTRAST)                                   # (4)
    x3 = pixBackgroundNorm_masked(x2, mask, **HEAD3_BGNORM)                                   # (5)
    b = otsu_threshold_global_masked(x3, mask).copy()                                         # (6)
    b[~mask] = 255
    black = (b == 0) & mask
    st.update(top=top, mask=mask, washerWhite=whiteW, bilateral=x1, contrast=x2, bg=x3, otsu=b, otsuT=otsu(x3[mask]))
    kept = black & S                                                                          # (7)
    filled7 = (cv2.morphologyEx(kept.astype(np.uint8), cv2.MORPH_CLOSE, _ell(HEAD3_FILL)) > 0) & mask & S   # (8)
    distOut = cv2.distanceTransform(inside, cv2.DIST_L2, 3)                                   # (9)
    distIn = np.hypot(np.arange(w)[None, :] - top["cx"], np.arange(h)[:, None] - top["cy"]) - top["r"]
    stripped = filled7 & (distOut > HEAD3_EDGE_STRIP) & (distIn > HEAD3_EDGE_STRIP)
    near = (distOut <= HEAD3_EDGE_NEAR) | (distIn <= HEAD3_EDGE_NEAR)
    n, lab, cs_, _ = cv2.connectedComponentsWithStats(stripped.astype(np.uint8), 8)
    clean = np.zeros_like(stripped)
    for q in range(1, n):
        m = lab == q
        if cs_[q, cv2.CC_STAT_AREA] >= HEAD3_SPECK and (HEAD3_EDGE_SHARE is None or near[m].mean() < HEAD3_EDGE_SHARE):
            clean |= m
    st.update(filled7=filled7)
    F2 = cv2.morphologyEx(clean.astype(np.uint8), cv2.MORPH_CLOSE, _ell(HEAD3_CLOSE)) > 0       # (10) on the black
    both = cv2.morphologyEx((F2 | F1black).astype(np.uint8), cv2.MORPH_CLOSE, _ell(HEAD3_CLOSE_FINAL)) > 0   # (11), (12)
    n, lab, _, _ = cv2.connectedComponentsWithStats(both.astype(np.uint8), 8)
    ids = np.unique(lab[F1black])
    blob = np.isin(lab, ids[ids > 0])
    cs = cv2.findContours(blob.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]
    cMax = max(cs, key=cv2.contourArea)
    st.update(kept=kept, clean=clean, F2=F2, both=both, blob=blob)
    if len(cMax) < 5:
        return dict(ok=False, fallback=False, why="the head's outline has fewer than 5 points", steps=st)
    (ex, ey), (ow, oh), oe = cv2.fitEllipse(cMax)
    oval = (float(ex), float(ey), float(ow) / 2, float(oh) / 2, float(oe))
    return dict(ok=True, why=why, C1=C1, angle=ang, oval=oval, steps=st)


H_STEPS = ("h1", "h2", "h2b", "h2c", "h2d") + tuple(f"h{i}" for i in range(3, 18))
H_TITLES = dict(h1=f"part 1, steps 1 - 2: circle (the scallops' mean radius + {HEAD3_BAND_PX} px) and the band",
                h2="step 3: Otsu in the band (white)",
                h2b=f"removeDotsHMT (maxSize {HEAD3_DOTS_MAX}): 1 and 2 px salts removed",
                h2c=f"close {HEAD3_HOLES} x {HEAD3_HOLES} elliptical of the white (small black holes filled)",
                h2d=f"open {HEAD3_JOIN} x {HEAD3_JOIN} elliptical on the black (close of the white): a broken head's top joined",
                h3=("step 4: the white regions - linear grey, outside the limits orange, curved blue, the head green (contacts red); "
                    "the head: (1) the only re-entering region; (2) several: the smallest outer-profile radius; (3) none: (3a) an ellipse axis within 20 deg of the line to the washer's centre, (3b) touching once: axis ratio 2.25 - 4.25, (3c) radius above 6 px, (3d) all under 10 px: the largest, (3e) else the smallest (magenta, its circle pink)"),
                h4=f"step 5: the head only, open {HEAD3_OPEN} x {HEAD3_OPEN} elliptical (on the black: the loop filled)",
                h5=f"steps 6 - 7: C1, the line C - C1, sector S (+- {HEAD3_SECTOR_DEG} deg)", h6="step 8: F1 (the inverse)",
                h7="part 2 (1) - (2): the washer mask (scallop outline green, today's inner circle yellow), white copy",
                h8=f"(3) bilateral, inputs only from the mask {HEAD3_BILATERAL}", h9=f"(4) contrast normalisation {HEAD3_CONTRAST}",
                h10=f"(5) background normalisation {HEAD3_BGNORM}", h11="(6) global Otsu (washer mask only)",
                h12="(7) the black inside S kept (the rest white)",
                h13=f"(8) close {HEAD3_FILL} x {HEAD3_FILL} elliptical on the black (white holes filled)",
                h14=(f"(9) edges: a {HEAD3_EDGE_STRIP} px strip along the scallop and the inner edge cleared"
                     + (f", pieces >= {HEAD3_EDGE_SHARE:.0%} within {HEAD3_EDGE_NEAR} px of an edge" if HEAD3_EDGE_SHARE else "")
                     + f", pieces under {HEAD3_SPECK} px dropped"),
                h15=f"(10) close {HEAD3_CLOSE} x {HEAD3_CLOSE} elliptical (on the black) = F2",
                h16=f"(11) - (12) F1 on F2, close {HEAD3_CLOSE_FINAL} x {HEAD3_CLOSE_FINAL} elliptical over the whole image",
                h17="the oval on the outer profile = the head (thick green)")


def _drawOval(img, oval, col, px):
    cx, cy, a, b, e = oval
    cv2.ellipse(img, ((cx, cy), (2 * a, 2 * b), e), col, px, cv2.LINE_AA)


def headStepPicture(geo, key):
    """CHANGES 319: the picture of head step key (crop size, BGR), for the first panel."""
    crop = geo["crop"]
    r = geo.get("headV3") or {}
    st = r.get("steps") or {}
    cc = geo["cc"]
    W = np.full(crop.shape, 255, np.uint8)
    cen = (int(round(cc[0])), int(round(cc[1])))
    if key in ("h1", "h2", "h2b", "h2c", "h2d", "h3"):
        out = (crop * (0.6 if key != "h1" else 1.0)).astype(np.uint8)
        cv2.polylines(out, [np.round(geo["outline"]["pts"]).astype(np.int32)], True, (0, 255, 0), 1)
        if "R" in st:
            cv2.circle(out, cen, int(round(st["R"])), (0, 220, 220), 1)
        if key == "h1" and "band" in st:
            out[st["band"]] = (out[st["band"]] * 0.6 + np.array([0, 60, 60])).astype(np.uint8)
        if key in ("h2", "h2b", "h2c", "h2d") and "white0" in st:
            out[st[{"h2": "white0", "h2b": "white1", "h2c": "white2", "h2d": "white"}[key]]] = (255, 255, 255)
            if key == "h2b":
                out[st["white0"] & ~st["white1"]] = (0, 0, 255)          # the dots removed, red
        if key == "h3":
            for x in st.get("regions", []):
                out[x["mask"]] = ((0, 220, 0) if x.get("chosen") else (150, 150, 150) if x["linear"]
                                  else (0, 140, 255) if x.get("fails") else (255, 120, 0))
            d = cv2.distanceTransform((1 - st["inside"].astype(np.uint8)), cv2.DIST_L2, 3) if "inside" in st else None
            for x in st.get("regions", []):
                if d is not None:
                    out[x["mask"] & (d <= HEAD3_TOUCH_PX)] = (0, 0, 255)
            for x in st.get("regions", []):                              # CHANGES 327: the 2 longest edges of the candidates
                if not x["linear"] and not x.get("fails"):
                    if x.get("circle"):                                          # CHANGES 328
                        ccx, ccy, cr = x["circle"]
                        if cr < 4 * max(out.shape[:2]):
                            cv2.circle(out, (int(round(ccx)), int(round(ccy))), int(round(cr)), (203, 192, 255), 1, cv2.LINE_AA)
                    for px, py in np.round(x.get("profile", np.zeros((0, 2)))).astype(int):
                        out[py, px] = (255, 0, 255)
        return out
    if key == "h4":
        out = np.zeros(crop.shape, np.uint8)
        if "filled" in st:
            out[st["filled"]] = (255, 255, 255)
        return out
    if key == "h5":
        out = (crop * 0.6).astype(np.uint8)
        if "S" in st:
            out[st["S"]] = (out[st["S"]] * 0.6 + np.array([60, 40, 0])).astype(np.uint8)
            out[st["filled"]] = (255, 255, 255)
            c1 = tuple(int(round(v)) for v in st["C1"])
            cv2.line(out, cen, c1, (0, 0, 255), 1)
            cv2.circle(out, c1, 2, (0, 0, 255), -1)
            cv2.circle(out, cen, 2, (0, 0, 255), -1)
        return out
    if key == "h6":
        out = W.copy()
        if "F1" in st:
            out[st["F1"]] = (0, 0, 0)
        return out
    if key == "h7":
        out = crop.copy()
        cv2.polylines(out, [np.round(geo["outline"]["pts"]).astype(np.int32)], True, (0, 255, 0), 1)
        t = st.get("top")
        if t is not None:
            cv2.circle(out, (int(round(t["cx"])), int(round(t["cy"]))), int(round(t["r"])), (0, 220, 220), 1)
        return out
    if key in ("h8", "h9", "h10", "h11"):
        img = st.get({"h8": "bilateral", "h9": "contrast", "h10": "bg", "h11": "otsu"}[key])
        if img is None:
            return W.copy()
        g = np.full(img.shape, 255, np.uint8)
        g[st["mask"]] = np.clip(img[st["mask"]], 0, 255).astype(np.uint8)
        return cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
    out = W.copy()
    if key == "h12" and "kept" in st:
        out[st["kept"]] = (0, 0, 0)
    elif key == "h13" and "filled7" in st:
        out[st["filled7"]] = (0, 0, 0)
    elif key == "h14" and "clean" in st:
        out[st["filled7"] & ~st["clean"]] = (170, 170, 255)       # removed, light red
        out[st["clean"]] = (0, 0, 0)
    elif key == "h15" and "F2" in st:
        out[st["F2"]] = (0, 0, 0)
    elif key == "h16" and "both" in st:
        out[st["both"]] = (110, 110, 110)
        out[st["blob"]] = (0, 0, 0)
    elif key == "h17":
        out = crop.copy()
        if geo["head"].get("found") and geo["head"].get("oval") is not None:
            _drawOval(out, geo["head"]["oval"], (0, 200, 0), HEAD3_GREEN_PX)
    return out


def headStepLines(geo, key):
    """CHANGES 319: the text of head step key."""
    r = geo.get("headV3") or {}
    st = r.get("steps") or {}
    out = [f"head {H_TITLES[key]}"]
    if key == "h1" and "R" in st:
        out.append(f"   circle r {st['R']:.1f} (mean scallop r {float(np.mean(geo['outline']['fr'])):.1f} + {HEAD3_BAND_PX}); band {int(st['band'].sum())} px")
    elif key == "h2" and "bandThr" in st:
        out.append(f"   Otsu {st['bandOtsu']:.0f} (band only), threshold max({HEAD2_OTSU_MIN}, {HEAD2_OTSU_FACTOR} x Otsu) = {st['bandThr']:.0f}; "
                   f"white {int(st['white'].sum())} px")
    elif key in ("h2b", "h2c", "h2d") and "white1" in st:
        out.append(f"   white {int(st['white0'].sum())} -> after the dots {int(st['white1'].sum())} -> after the 3 x 3 close "
                   f"{int(st['white2'].sum())} -> after the {HEAD3_JOIN} x {HEAD3_JOIN} join {int(st['white'].sum())} px")
    elif key == "h3":
        for x in st.get("regions", []):
            out.append(f"   region at {x['angle']:3.0f} deg: {x['area']} px, elongation {x['elong']:.1f} "
                       f"({'linear' if x['linear'] else 'curved'}), contacts {x['contacts']}, box {x['bbox']} px, nearest from C "
                       f"{x['nearC']:.1f} px, {x['angSpan']:.0f} deg, along the edge {x['span']:.0f} px, sticks out {x['reach']:.0f} px, "
                       f"outer profile radius of curvature {x.get('rCurv', float('inf')):.1f} px, ellipse axis "
                       + ("-" if x.get("axisOff") is None else f"{x['axisOff']:.0f} deg from the line to the washer's centre")
                       + ("" if x.get("aligned") else f" (not within {HEAD3_AXIS_TOL:g} of 0 or 90)")
                       + ("" if x.get("axisRatio") is None else f", axis ratio {x['axisRatio']:.2f}")
                       + (f", contact {x['contactSpan']:.1f} deg, {x['posOff']:.1f} deg off the pin axis" if "posOff" in x else "")
                       + (f"; outside the limits: {', '.join(x['fails'])}" if x["fails"] else "")
                       + ("  <- the head" if x.get("chosen") else ""))
        out.append(f"   {st.get('why', r.get('why', ''))}")
    elif key in ("h5", "h6") and "C1" in st:
        out.append(f"   C1 ({st['C1'][0]:.1f}, {st['C1'][1]:.1f}), {st['angle']:.0f} deg from C ({geo['cc'][0]:.1f}, {geo['cc'][1]:.1f})")
    elif key == "h7" and "top" in st:
        t = st["top"]
        out.append(f"   today's inner circle ({t['cx']:.1f}, {t['cy']:.1f}) r {t['r']:.1f}; washer mask {int(st['mask'].sum())} px")
    elif key == "h11" and "otsuT" in st:
        out.append(f"   Otsu threshold {st['otsuT']:.0f}")
    elif key == "h12" and "kept" in st:
        out.append(f"   black inside S: {int(st['kept'].sum())} px")
    elif key == "h13" and "filled7" in st:
        out.append(f"   black after the fill: {int(st['filled7'].sum())} px")
    elif key == "h14" and "clean" in st:
        out.append(f"   kept {int(st['clean'].sum())} px, removed {int((st['filled7'] & ~st['clean']).sum())} px")
    elif key == "h15" and "F2" in st:
        out.append(f"   F2: {int(st['F2'].sum())} px black")
    elif key == "h16" and "blob" in st:
        out.append(f"   the black blob holding F1's: {int(st['blob'].sum())} px")
    elif key == "h17" and r.get("oval"):
        o = r["oval"]
        out.append(f"   oval centre ({o[0]:.1f}, {o[1]:.1f}), semi-axes {o[2]:.1f} x {o[3]:.1f}, {o[4]:.0f} deg")
    if not r.get("ok", True) and key in ("h3", "h17"):
        out.append(f"   {r.get('why', '')}")
    out.append(f"   result: {geo['head'].get('how', '-')}")
    return out


def noHead(geo, how):
    """CHANGES 341: no split pin head - found=False, no oval -> assessOK says "no split pin head" (NOT OK). The rules
    head's end is kept only so that the legs' regions can still be built for the picture."""
    return dict(geo["headRule"], found=False, oval=None, score=0.0, margin=0.0, how=how)


def headV3(geo, pa):
    """CHANGES 319: the head by headSearchV3; candidates but none kept -> v1's head search. CHANGES 341: no candidate
    at all, the head's outline under 5 points or the search failing -> no head (NOT OK), never a default head."""
    v1 = headFromOvalOrRules(headByOval(geo, pa, "auto"), geo["headRule"])     # CHANGES 352: v1 without the side, as before
    try:
        r = headSearchV3(geo)
    except Exception as e:
        traceback.print_exc()
        r = dict(ok=False, fallback=False, why=f"failed: {e}")
    geo["headV3"] = r
    if not r["ok"] and not r.get("fallback", True):
        return noHead(geo, f"head (v3): {r['why']} - no head (NOT OK)")
    if not r["ok"] and not HEAD3_FALLBACK:                                       # CHANGES 352: v1's search off
        return noHead(geo, f"head (v3): {r['why']} - the earlier head search is off (head.top.fallback) - no head (NOT OK)")
    if not r["ok"]:
        return dict(v1, how=f"head (v3): {r['why']} - v1's head search: {v1.get('how', '')}")
    axisEnds = {round((PIN_AXES[sd] + q) % 360, 1): sd for sd in PIN_AXES for q in (0, 180)}
    end = min(axisEnds, key=lambda e: _angDiff(e, r["angle"]))
    return dict(found=True, end=end, side=axisEnds[end], score=0.0, margin=0.0, oval=r["oval"], mask=None, area=0,
                perEnd=v1.get("perEnd"),
                how=f"head (v3) at the {axisEnds[end]} axis end {end:.0f} deg (C1 at {r['angle']:.0f} deg; {r['why']})")


def headV2(geo, pa):
    """CHANGES 315: the head by headEndsV2; undecided -> v1's head search between its two ends; no ends -> v1's."""
    v1 = headFromOvalOrRules(headByOval(geo, pa, "auto"), geo["headRule"])     # CHANGES 352: v1 without the side, as before
    try:
        r = headEndsV2(geo)
    except Exception as e:
        traceback.print_exc()
        r = dict(ok=False, why=f"failed: {e}")
    geo["headV2"] = r
    if not r["ok"]:
        return dict(v1, how=f"head (v2): {r['why']} - v1's head search: {v1.get('how', '')}")
    if r["head"] is not None:
        h = r["ends"][r["head"]]
        legs = r["ends"][1 - r["head"]]
        # the head end = one of v1's 4 axis ends (LH 116.7 / 296.7, RH 64.5 / 244.5), so the legs' axis (end + 180), their
        # regions A / B and everything after them are exactly as v1 builds them; the measured angles only reported.
        # CHANGES 317: the nearest axis end to the head's blob; when the blob sits about midway between the two axes
        # (within HEAD2_AXIS_CLEAR deg - 89 / 90 deg seen: 25.5 deg from RH 64.5, 26.7 from LH 116.7), the axis that fits
        # both ends best (the head's blob to one end, the legs' blob to the other)
        axisEnds = {round((PIN_AXES[sd] + q) % 360, 1): sd for sd in PIN_AXES for q in (0, 180)}
        byHead = sorted(axisEnds, key=lambda e: _angDiff(e, h["angle"]))
        if _angDiff(byHead[1], h["angle"]) - _angDiff(byHead[0], h["angle"]) >= HEAD2_AXIS_CLEAR:
            end = byHead[0]
        else:
            end = min(byHead[:2], key=lambda e: _angDiff(e, h["angle"]) + _angDiff((e + 180) % 360, legs["angle"]))
        return dict(found=True, end=end, side=axisEnds[end], score=float(h["eye"]), margin=0.0, oval=h["oval"],
                    mask=None, area=int(h["profile"].sum()), perEnd=v1.get("perEnd"),
                    how=(f"head (v2) at the {axisEnds[end]} axis end {end:.0f} deg (C{r['head'] + 1} at {h['angle']:.0f} deg, the "
                         f"other side at {legs['angle']:.0f}) by the eye: {r['note']}"))
    # undecided: v1's oval scores / decisive rules, only at the 4 axis ends nearest the two ends found
    per = v1.get("perEnd") or {}
    near = [min(per, key=lambda e: _angDiff(e, x["angle"])) for x in r["ends"]] if per else []
    if len(set(near)) < 2:
        return dict(v1, found=False, how=f"head (v2): undecided ({r['note']}); its two ends fall on one axis end - not found")
    best = max(near, key=lambda e: per[e]["score"])
    other = near[1] if best == near[0] else near[0]
    margin = per[best]["score"] - per[other]["score"]
    rules = geo["headRule"]
    if margin >= HEAD_OVAL_MARGIN:
        choice, how = best, f"v1's oval {per[best]['score']:.2f}, {margin:.2f} above the other end"
    elif rules.get("found") and rules.get("rule") in HEAD_RULES_FALLBACK and rules["end"] in near:
        choice, how = rules["end"], f"v1's rules ({rules['rule']}; the oval's margin {margin:.2f} < {HEAD_OVAL_MARGIN})"
    else:
        return dict(v1, found=False, end=best, oval=per[best]["oval"], side=per[best]["side"],
                    how=(f"head (v2): undecided ({r['note']}); v1 between {near[0]:.0f} / {near[1]:.0f}: oval margin "
                         f"{margin:.2f} < {HEAD_OVAL_MARGIN}, no decisive rule there - not found"))
    return dict(found=True, end=choice, side=per[choice]["side"], score=per[choice]["score"], margin=margin,
                oval=per[choice]["oval"], mask=None, area=0, perEnd=per,
                how=f"head (v2): undecided ({r['note']}); v1 between {near[0]:.0f} / {near[1]:.0f} -> {choice:.0f} ({how})")


# ---- CHANGES 303 (Uddi 18:30): OK / NOT OK. C = the head oval's centre; A = where the line from C through the fitted
# scallop outline's centre (CHANGES 332; was the washer centre cc) meets the split pin washer's scallop outline on the far side (CHANGES 304, Uddi 18:56; was the plate washer's
# outer edge); region X = the fan beyond A,
# within FAN_DEG of the direction C -> A on either side (rays from A at +- 85 deg to CA, going away from C).
# OK = split pin washer found + head found + no red in region X + at least OK_MIN_RED px of red outside it.
# CHANGES 329 (Uddi, 2026-12-02 19:15): up to OK_MAX_RED_IN_X px of red allowed in region X (0 until now); OK_MIN_RED 75 (100)
# CHANGES 348 (Uddi, 2026-12-03 09:23): region X = beyond the scallop outline pushed out by A_PAST_PX px (radially from
# its centroid O) for +- REGION_X_ARC_DEG round C -> A, then beyond the straight lines from that arc's ends at
# +- REGION_X_EDGE_DEG to C -> A (the arc's tangents there); was the fan beyond A within 85 deg of C -> A; A 5 px past (2)
A_PAST_PX = 5.0          # CHANGES 305 (Uddi 19:01): point A this many px past the scallop outline, into the plate washer
REGION_X_ARC_DEG = 45.0          # CHANGES 350 (was 30)
REGION_X_EDGE_DEG = 120.0
OK_MIN_RED = 75
OK_MAX_RED_IN_X = 5


def regionX(geo, d):
    """CHANGES 348: region X -> (mask (crop, uint8 0 / 1), the boundary to draw: 200 px of each line, the arc between)."""
    pts = np.asarray(geo["outline"]["pts"], float)
    mo = cv2.moments(pts.astype(np.float32))
    O = np.array([mo["m10"] / mo["m00"], mo["m01"] / mo["m00"]])
    ang = np.degrees(np.arctan2(pts[:, 1] - O[1], pts[:, 0] - O[0])) % 360
    rad = np.hypot(pts[:, 0] - O[0], pts[:, 1] - O[1])
    d = np.asarray(d, float)
    phi = np.degrees(np.arctan2(d[1], d[0]))
    th = np.arange(-REGION_X_ARC_DEG, REGION_X_ARC_DEG + 1e-9, 0.5)
    r = np.interp((phi + th) % 360, ang, rad, period=360) + A_PAST_PX
    arc = O + r[:, None] * np.stack([np.cos(np.radians(phi + th)), np.sin(np.radians(phi + th))], 1)

    def rot(v, deg):
        c, s_ = np.cos(np.radians(deg)), np.sin(np.radians(deg))
        return np.array([v[0] * c - v[1] * s_, v[0] * s_ + v[1] * c])
    tMinus, tPlus = rot(d, -REGION_X_EDGE_DEG), rot(d, REGION_X_EDGE_DEG)
    eMinus, ePlus = arc[0], arc[-1]
    far = 2000.0
    poly = np.vstack([eMinus + far * tMinus, arc, ePlus + far * tPlus,
                      ePlus + far * (tPlus + d), eMinus + far * (tMinus + d)])
    hh, ww = geo["crop"].shape[:2]
    X = np.zeros((hh, ww), np.uint8)
    cv2.fillPoly(X, [np.round(poly * 4).astype(np.int32)], 1, cv2.LINE_8, 2)
    edge = np.vstack([eMinus + 200 * tMinus, arc, ePlus + 200 * tPlus])
    return X, edge


def legsOverPlate(geo, red):
    """CHANGES 348: the red only where it lies over the plate washer (outside the scallop outline) - for the picture."""
    inside = np.zeros(red.shape, np.uint8)
    cv2.fillPoly(inside, [np.round(geo["outline"]["pts"]).astype(np.int32)], 1)
    return red & (inside == 0)


def assessOK(geo, red):
    """CHANGES 303: dict(ok, reasons, C, A, X (crop mask), inX, outX)."""
    out = dict(ok=False, reasons=[], C=None, A=None, X=None, inX=0, outX=int(red.sum()) if red is not None else 0)
    if geo is None or geo.get("crop") is None:
        out["reasons"].append("no split pin washer")
        return out
    h = geo.get("head") or {}
    if not h.get("found") or h.get("oval") is None:
        out["reasons"].append("no split pin head")
        return out
    cx, cy = h["oval"][:2]
    # CHANGES 332 (Uddi, 2026-12-02 20:07): the line C -> the centre of the fitted scallop outline (the polygon's centroid;
    # was geo["cc"], the nut's / the hub holes' centre)
    mo = cv2.moments(np.asarray(geo["outline"]["pts"], np.float32))
    wx, wy = mo["m10"] / mo["m00"], mo["m01"] / mo["m00"]
    out["O"] = (float(wx), float(wy))
    d = np.array([wx - cx, wy - cy], float)
    if np.hypot(*d) < 1e-6:
        out["reasons"].append("head oval at the washer's centre")
        return out
    d /= np.hypot(*d)
    poly = np.round(geo["outline"]["pts"]).astype(np.float32).reshape(-1, 1, 2)
    A = None
    for t in np.arange(np.hypot(wx - cx, wy - cy), 400.0, 0.25):   # CHANGES 304: from the washer centre on, to the scallop outline
        px, py = cx + t * d[0], cy + t * d[1]
        if cv2.pointPolygonTest(poly, (float(px), float(py)), False) < 0:
            A = (float(px + A_PAST_PX * d[0]), float(py + A_PAST_PX * d[1]))   # CHANGES 305: 2 px into the plate washer
            break
    if A is None:
        out["reasons"].append("point A not found")
        return out
    Xm, edge = regionX(geo, d)                  # CHANGES 348
    X = Xm > 0
    inX, outX = int((red & X).sum()), int((red & ~X).sum())
    out.update(C=(float(cx), float(cy)), A=A, X=X, inX=inX, outX=outX, dir=(float(d[0]), float(d[1])), edge=edge)
    if inX > OK_MAX_RED_IN_X:
        out["reasons"].append(f"{inX} px of red in region X (> {OK_MAX_RED_IN_X})")
    if outX < OK_MIN_RED:
        out["reasons"].append(f"only {outX} px of red outside region X (< {OK_MIN_RED})")
    out["ok"] = not out["reasons"]
    return out


def drawAssessment(img, a):
    """CHANGES 303: line C - A and region X's boundary (CHANGES 348: the arc and its two lines; outlines only), on a
    crop-sized picture."""
    if a.get("A") is None:
        return img
    (cx, cy), (ax, ay), (dx, dy) = a["C"], a["A"], a["dir"]
    col = (0, 200, 0) if a["ok"] else (0, 0, 255)
    sh = lambda x, y: (int(round(x * 4)), int(round(y * 4)))
    cv2.line(img, sh(cx, cy), sh(ax, ay), (0, 220, 220), 1, cv2.LINE_AA, shift=2)
    if a.get("edge") is not None:
        cv2.polylines(img, [np.round(np.asarray(a["edge"], float) * 4).astype(np.int32)], False, col, 1, cv2.LINE_AA, shift=2)
    return img


def verdictSound(ok):
    """CHANGES 303: OK = a short high beep (a barcode scanner's), NOT OK = a low grating buzz. Windows: winsound from a
    thread (the window is not held up); elsewhere the system beep."""
    import io, wave
    rate = 22050
    if ok:
        t = np.arange(int(rate * 0.09)) / rate
        sig = 0.6 * np.sin(2 * np.pi * 2700 * t) * np.minimum(1, np.minimum(t, t[-1] - t) / 0.005)
    else:
        t = np.arange(int(rate * 0.45)) / rate
        saw = 2 * ((t * 110) % 1) - 1                    # sawtooth 110 Hz + a little noise: a grating buzz
        sig = 0.5 * np.clip(1.5 * saw + 0.25 * np.random.default_rng(0).standard_normal(len(t)), -1, 1)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((sig * 32767).astype(np.int16).tobytes())
    data = buf.getvalue()
    try:
        if not sys.platform.startswith("win"):        # a winsound stand-in is set elsewhere on other systems
            raise RuntimeError("not Windows")
        import winsound
        threading.Thread(target=lambda: winsound.PlaySound(data, winsound.SND_MEMORY), daemon=True).start()
        return "winsound"
    except Exception:
        try:
            from PySide6.QtWidgets import QApplication
            QApplication.beep()
            return "system beep"
        except Exception:
            return "no sound"


def unwrapMaps(cc, axisDeg, sectorDeg, rIn, rOut):
    """CHANGES 284: maps for the horizontal strip of region A: column x = angle axis - sector + x / rMid (rad; one column
    per px of arc at the mid radius), row y = radius r0 + y (inner edge at the top)."""
    sec = np.radians(sectorDeg)
    rMid = max((rIn + rOut) / 2.0, 1.0)
    step = 1.0 / rMid
    nA = int(np.ceil(2 * sec / step)) + 1
    a0 = np.radians(axisDeg) - sec
    r0 = int(np.floor(rIn)) - 1
    nR = int(np.ceil(rOut)) + 2 - r0
    th = a0 + np.arange(nA) * step
    rr = r0 + np.arange(nR, dtype=float)
    mx = (cc[0] + rr[:, None] * np.cos(th)[None, :]).astype(np.float32)
    my = (cc[1] + rr[:, None] * np.sin(th)[None, :]).astype(np.float32)
    return dict(mx=mx, my=my, a0=a0, step=step, r0=r0, nA=nA, nR=nR, rMid=rMid, cc=tuple(cc))


def wrapBack(stripBool, U, shape):
    """CHANGES 284: a strip mask back onto the crop (each crop pixel takes the strip pixel at its angle and radius)."""
    h, w = shape[:2]
    yy, xx = np.mgrid[:h, :w]
    dx, dy = xx - U["cc"][0], yy - U["cc"][1]
    x = (((np.arctan2(dy, dx) - U["a0"]) % (2 * np.pi)) / U["step"]).astype(np.float32)
    y = (np.hypot(dx, dy) - U["r0"]).astype(np.float32)
    out = cv2.remap(stripBool.astype(np.uint8), x, y, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    return out > 0


def maskedMorph(grey, mask, op, length, height):
    """CHANGES 284: grey close / open with a length (x) x height (y) rectangle using only the pixels in mask: for the
    erosion the pixels outside are 255 (never lower a minimum), for the dilation 0 (never raise a maximum). Outside the
    mask the picture is returned unchanged."""
    k = np.ones((max(int(height), 1), max(int(length), 1)), np.uint8)

    def erode(g):
        t = g.copy()
        t[~mask] = 255
        return cv2.erode(t, k)

    def dilate(g):
        t = g.copy()
        t[~mask] = 0
        return cv2.dilate(t, k)

    r = erode(dilate(grey)) if op == "close" else dilate(erode(grey))
    out = grey.copy()
    out[mask] = r[mask]
    return out


def maskedBilateral(grey, mask, d, sigmaColor, sigmaSpace):
    """CHANGES 284: bilateral filter in which every neighbour is taken from inside the mask only (the window's pixels
    outside the mask get weight 0); OpenCV's circular window of diameter d. Outside the mask unchanged."""
    rad = max(int(d) // 2, 0)
    if rad == 0 or not mask.any():
        return grey.copy()
    g = grey.astype(np.float64)
    h, w = g.shape
    gp = np.pad(g, rad, mode="edge")
    mp = np.pad(mask, rad, constant_values=False)
    num, den = np.zeros_like(g), np.zeros_like(g)
    for dy in range(-rad, rad + 1):
        for dx in range(-rad, rad + 1):
            if dx * dx + dy * dy > rad * rad:
                continue
            nb = gp[rad + dy:rad + dy + h, rad + dx:rad + dx + w]
            nm = mp[rad + dy:rad + dy + h, rad + dx:rad + dx + w]
            wgt = np.exp(-(dx * dx + dy * dy) / (2.0 * sigmaSpace ** 2)) * np.exp(-((nb - g) ** 2) / (2.0 * sigmaColor ** 2)) * nm
            num += wgt * nb
            den += wgt
    out = grey.copy()
    ok = mask & (den > 0)
    out[ok] = np.clip(np.round(num[ok] / den[ok]), 0, 255).astype(grey.dtype)
    return out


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


RIM_RAY_PER_DEG = 4          # CHANGES 296: rays a degree for removeShallowOuterRuns (0.25 deg = 0.4 px at r 90)


EDGE_START_PX = 2      # CHANGES 299: a black run "touches" the edge when it starts at most this many px inside it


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


# hmt / removeDotsHMT live in utils.ImageNormalisationWithMask since CHANGES 294
from utils.ImageNormalisationWithMask import hmt, removeDotsHMT  # noqa: E402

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


# ---- CHANGES 297 (Uddi 15:28): two ways from the GUI pipeline's black (the dark seams beside the legs) to the legs
LEG_GAP = 8          # (A) widest bright gap between two seams that is filled (px; one strip column = 1 px of arc)


def legsBySeamFill(black, region, geo, sector, maxGap=LEG_GAP):
    """CHANGES 297, option (A): region A unwrapped onto the strip (angle x, radius y); the black dilated 3 x 1 along the
    angle; then every white run inside the region that has black at both ends and is at most maxGap px long is filled -
    along the rows (a leg crossing the ring: its two seams left and right of it) and along the columns (a leg lying
    along the ring: its seams above and below it). -> (dilated, legs) in the crop, both clipped to region A."""
    cc = geo["cc"]
    ys, xs = np.nonzero(region)
    dd = np.hypot(xs - cc[0], ys - cc[1])
    U = unwrapMaps(cc, geo["axis"], sector, float(dd.min()), float(dd.max()))
    sm = cv2.remap(region.astype(np.uint8), U["mx"], U["my"], cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0) > 0
    sb = cv2.remap(black.astype(np.uint8), U["mx"], U["my"], cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0) > 0
    sd = (cv2.dilate(sb.astype(np.uint8), np.ones((1, 3), np.uint8)) > 0) & sm
    fillS = np.zeros_like(sd)

    def fillLines(B, M, F):
        for i in range(B.shape[0]):
            b, m = B[i], M[i]
            idx = np.nonzero(b)[0]
            for a, c in zip(idx[:-1], idx[1:]):
                if 1 < c - a <= maxGap + 1 and m[a + 1:c].all():
                    F[i, a + 1:c] = True
    fillLines(sd, sm, fillS)
    fillT = np.zeros_like(sd.T)
    fillLines(sd.T, sm.T, fillT)
    legsS = sd | fillS | fillT.T
    return wrapBack(sd, U, region.shape) & region, wrapBack(legsS, U, region.shape) & region


SAMIN_BIL = (3, 50.0, 50.0)   # (C): bilateral of the average picture before MobileSAM (Uddi 15:28)


def samInputFromSeams(geo, region, black, bil=SAMIN_BIL):
    """CHANGES 297, option (C): the picture for MobileSAM (+ YOLO) - inside region A the average of the grey crop and the
    seam picture (black = 0, the rest 255), then a bilateral (bil) with neighbours from region A only; outside region A
    the grey crop. -> (average, filtered) grey, and the filtered one as 3-channel BGR for samMasks."""
    grey = cv2.cvtColor(geo["crop"], cv2.COLOR_BGR2GRAY)
    seam = np.where(black, 0, 255).astype(np.float32)
    avg = grey.copy()
    avg[region] = np.round((grey[region].astype(np.float32) + seam[region]) / 2.0).astype(np.uint8)
    filt = maskedBilateral(avg, region, int(bil[0]), float(bil[1]), float(bil[2]))
    return avg, filt, cv2.cvtColor(filt, cv2.COLOR_GRAY2BGR)


def runA(geo, region, p, samRes=None, samFn=None):
    """CHANGES 284: region A - unwrap, grey, masked close, masked open, masked bilateral, Otsu (dark = 1), wrap back."""
    crop, cc = geo["crop"], geo["cc"]
    res = dict(tag="A", region=region, px=int(region.sum()))
    if samRes is not None:
        res["samMasks"], res["samInfo"] = samRes
        res["samPre"] = p.get("samPre")                 # CHANGES 292
    if not region.any():
        res["mask3"] = np.zeros_like(region)
        return res
    if p.get("method") == "GUI pipeline" and "cont" in p:     # CHANGES 298: Step A / Step B after the pipeline
        res.update(runGuiPipeline(geo, region, p))
        seams = res["gmask"]
        if p["cont"] == CONT_STEPS[0]:
            res["legsDil"], res["legsA"] = legsBySeamFill(seams, region, geo, p["sector"])
            final = res["legsA"]
        else:
            res["samAvg"], res["samFilt"], bgr = samInputFromSeams(geo, region, seams)
            sr = samFn(bgr) if callable(samFn) else ([], {})
            res["samMasks"], res["samInfo"] = sr
            final = np.zeros_like(region)
            for d_ in sr[0]:
                final |= d_["mask"]
        res["maskBack"] = res["mask3"] = final & region
        return res
    if p.get("method") == "GUI pipeline":              # CHANGES 293
        res.update(runGuiPipeline(geo, region, p))
        final = res["gmask"]
        res["maskBack"] = final
        if samRes is not None and samRes[1] and samRes[0]:
            union = np.zeros_like(region)
            for d_ in samRes[0]:
                union |= d_["mask"]
            res["samUnion"] = union
            final = final & union
        res["mask3"] = final
        return res
    ys, xs = np.nonzero(region)
    dd = np.hypot(xs - cc[0], ys - cc[1])
    U = unwrapMaps(cc, geo["axis"], p["sector"], float(dd.min()), float(dd.max()))
    # nearest-neighbour sampling: each strip pixel is one crop pixel, so the strip's region-A pixels hold only region A's
    # values (a linear interpolation at the region's edge would mix in the pixels just outside it)
    strip = cv2.remap(crop, U["mx"], U["my"], cv2.INTER_NEAREST, borderMode=cv2.BORDER_REPLICATE)
    smask = cv2.remap(region.astype(np.uint8), U["mx"], U["my"], cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT,
                      borderValue=0) > 0
    grey = cv2.cvtColor(strip, cv2.COLOR_BGR2GRAY)
    if p.get("method", A_METHODS[0]) == "edges":       # CHANGES 287
        ebil = maskedBilateral(grey, smask, int(p["eD"]), float(p["eSc"]), float(p["eSs"]))
        inner = cv2.erode(smask.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0   # 3 x 3 neighbourhood inside the region:
        et = p.get("edgeType", EDGE_TYPES[0])                                     # the region's own border is no edge
        g = ebil.astype(np.float32)
        if et == "Canny":
            hi = otsu(ebil[smask]) if smask.any() else 100.0
            edges = cv2.Canny(ebil, hi * 0.5, hi).astype(np.float32)
        else:
            gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)
            gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
            edges = np.abs(gx) if et == "Sobel along the angle" else np.hypot(gx, gy)
        edges[~inner] = 0
        top = float(np.percentile(edges[inner], EDGE_PCT)) if inner.any() else 1.0
        enh = np.clip(edges * 255.0 / max(top, 1e-6), 0, 255).astype(np.uint8)
        eclosed = maskedMorph(enh, smask, "close", p["eCloseL"], p["eCloseH"])
        t0 = otsu(eclosed[smask]) if smask.any() else 0.0
        t = t0 * float(p["pct"]) / 100.0
        sm = smask & (eclosed > t)
        res.update(ebil=ebil, edgesPic=np.clip(edges * 255.0 / max(float(edges.max()), 1e-6), 0, 255).astype(np.uint8),
                   edgeTop=top, enh=enh, eclosed=eclosed)
        closed = opened = filt = None
    else:
        closed = maskedMorph(grey, smask, "close", p["closeL"], p["closeH"])
        opened = maskedMorph(closed, smask, "open", p["openL"], p["openH"])
        filt = maskedBilateral(opened, smask, int(p["d"]), float(p["sc"]), float(p["ss"]))
        t0 = otsu(filt[smask]) if smask.any() else 0.0
        t = t0 * float(p["pct"]) / 100.0
        sm = smask & (filt <= t)
    back = wrapBack(sm, U, crop.shape) & region
    final = back
    if samRes is not None and samRes[1] and samRes[0]:             # MobileSAM on: its masks ANDed in, as in FluorescentBlue
        union = np.zeros_like(region)
        for d_ in samRes[0]:
            union |= d_["mask"]
        res["samUnion"] = union
        final = back & union
    res.update(U=U, strip=strip, smask=smask, grey=grey, closed=closed, opened=opened, filt=filt, otsu=t0, thr=t,
               stripMask=sm, maskBack=back, mask3=final)
    return res


def runB(crop, region, p, geo=None):
    """CHANGES 284: region B - grey, masked bilateral, Otsu (bright = 1). CHANGES 302: then the bright runs starting at
    region B's inner edge (the scallop outline) or its outer edge and less than edgeDepth px deep removed, per ray as in
    region A (with both legs on the split pin washer the Otsu is low and the edges' bands come out bright)."""
    res = dict(tag="B", region=region, px=int(region.sum()))
    grey = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    filt = maskedBilateral(grey, region, int(p["d"]), float(p["sc"]), float(p["ss"]))
    t0 = otsu(filt[region]) if region.any() else 0.0
    t = max(float(p.get("minThr", 0)), t0 * float(p["pct"]) / 100.0)   # CHANGES 306 (Uddi 19:24): never below minThr
    bright = region & (filt > t)
    dep = float(p.get("edgeDepth", 0))
    if geo is not None and dep > 0 and bright.any():
        k1, rOut = removeShallowOuterRuns(bright, region, geo, dep, edge="outer")
        k2, rIn = removeShallowOuterRuns(k1, region, geo, dep, edge="inner")
    else:
        k2, rOut, rIn = bright, np.zeros_like(bright), np.zeros_like(bright)
    res.update(grey=grey, filt=filt, otsu=t0, thr=t, bright=bright, edgeOut=rOut, edgeIn=rIn, mask3=k2)
    return res


def stripPicture(grey, smask, red=None):
    """CHANGES 284: the strip (grey) with the pixels outside region A dimmed, red over the mask if given, at STRIP_SCALE x."""
    out = cv2.cvtColor(grey, cv2.COLOR_GRAY2BGR)
    out[~smask] = (out[~smask] * 0.3).astype(np.uint8)
    if red is not None:
        out = fill(out, red, MASK3_COLOUR, 0.55)
    return cv2.resize(out, None, fx=STRIP_SCALE, fy=STRIP_SCALE, interpolation=cv2.INTER_NEAREST)


def maskedBilateralColour(img, mask, d, sigmaColor, sigmaSpace):
    """CHANGES 292: colour bilateral in which every neighbour is taken from inside the mask only (weight 0 outside); the
    range weight from the Euclidean BGR distance; OpenCV's circular window of diameter d. Outside the mask unchanged."""
    rad = max(int(d) // 2, 0)
    if rad == 0 or not mask.any():
        return img.copy()
    f = img.astype(np.float64)
    h, w = mask.shape
    fp = np.pad(f, ((rad, rad), (rad, rad), (0, 0)), mode="edge")
    mp = np.pad(mask, rad, constant_values=False)
    num, den = np.zeros_like(f), np.zeros((h, w))
    for dy in range(-rad, rad + 1):
        for dx in range(-rad, rad + 1):
            if dx * dx + dy * dy > rad * rad:
                continue
            nb = fp[rad + dy:rad + dy + h, rad + dx:rad + dx + w]
            nm = mp[rad + dy:rad + dy + h, rad + dx:rad + dx + w]
            wgt = (np.exp(-(dx * dx + dy * dy) / (2.0 * sigmaSpace ** 2))
                   * np.exp(-((nb - f) ** 2).sum(axis=2) / (2.0 * sigmaColor ** 2)) * nm)
            num += wgt[..., None] * nb
            den += wgt
    out = img.copy()
    ok = mask & (den > 0)
    out[ok] = np.clip(np.round(num[ok] / den[ok][:, None]), 0, 255).astype(img.dtype)
    return out


def maskedUnsharpColour(img, mask, sigma, amount):
    """CHANGES 292: unsharp mask (picture + amount x (picture - its Gaussian blur, sigma)) with the blur taken over the
    mask's pixels only (normalised: blur(picture x mask) / blur(mask)). Outside the mask unchanged."""
    m = mask.astype(np.float32)
    den = cv2.GaussianBlur(m, (0, 0), float(sigma))
    out = img.copy()
    for c in range(img.shape[2]):
        f = img[..., c].astype(np.float32)
        blur = cv2.GaussianBlur(f * m, (0, 0), float(sigma)) / np.maximum(den, 1e-6)
        sh = np.clip(f + float(amount) * (f - blur), 0, 255).astype(img.dtype)
        out[..., c][mask] = sh[mask]
    return out


def stepSkipped(tag, key, p):
    """CHANGES 284, 287, 292: the MobileSAM steps when off; in region A the steps of the method not chosen."""
    if tag == "A" and key == "legsA":                    # CHANGES 298
        return p.get("cont", CONT_STEPS[0]) != CONT_STEPS[0]
    if tag == "A" and key in ("samin", "sam") and "cont" in p:
        return p["cont"] != CONT_STEPS[1]
    if key in ("sam", "spre1", "sunsharp", "spre2"):
        return not p.get("sam")
    if tag == "A":
        m = p.get("method", A_METHODS[0])
        if key in ("ebil", "edges", "enhance", "eclose", "eotsu"):
            return m != "edges"
        if key in ("close", "open", "bilateral", "otsu"):
            return m != "intensity"
        if key in ("gbil", "gcontrast", "gunsharp", "gotsu", "gdots", "grim"):
            return m != "GUI pipeline"
        if key == "unwrap":
            return m == "GUI pipeline"
    return False


def stepPicture(crop, res, key, p):
    """CHANGES 284: region A's strip steps on the strip, the rest on the crop."""
    if key == "region":
        return fill(crop, res["region"], REGION_COLOUR, 0.25)
    if key in ("gbil", "gcontrast", "gunsharp", "gotsu", "gdots", "grim"):     # CHANGES 293: on the zoomed picture
        if "gmask" not in res:
            return crop.copy()
        if key == "gotsu":                              # the Otsu picture: white / black inside region A
            bw = np.where(res["gotsu"], 255, 0).astype(np.uint8)
            return greyInRegion(crop, bw, res["region"])
        if key == "grim":                               # CHANGES 296: black left, the removed outer-edge blobs red
            bw = np.where(res["region"] & ~res["grim"], 255, 0).astype(np.uint8)
            return fill(greyInRegion(crop, bw, res["region"]), res["grimRemoved"], MASK3_COLOUR, 0.9)
        if key == "gdots":                              # black after the clean-up, the removed dots red
            bw = np.where(res["region"] & ~res["gcleaned"], 255, 0).astype(np.uint8)
            return fill(greyInRegion(crop, bw, res["region"]), res["gremoved"], MASK3_COLOUR, 0.9)
        return greyInRegion(crop, res[key], res["region"])
    if key == "legsA":                                  # CHANGES 298: Step A's legs red
        return fill(crop, res.get("legsA"), MASK3_COLOUR, 0.6)
    if key == "samin":                                  # CHANGES 298: the picture MobileSAM gets
        return greyInRegion(crop, res["samFilt"], res["region"]) if "samFilt" in res else crop.copy()
    if key == "sam" and "samFilt" in res:               # CHANGES 298: the masks on that picture
        base = cv2.cvtColor(res["samFilt"], cv2.COLOR_GRAY2BGR)
        return drawSamMasks(base, res["region"], res.get("samMasks") or [])
    if key in ("spre1", "sunsharp", "spre2"):              # CHANGES 292: the copy for SAM, on the picture
        pre = (res.get("samPre") or {}).get(key)
        if pre is None:
            return crop.copy()
        out = crop.copy()
        out[res["region"]] = pre[res["region"]]
        return out
    if key == "sam":                                    # CHANGES 292: on the picture SAM was given
        base = crop.copy()
        pre = (res.get("samPre") or {}).get("spre2")
        if pre is not None:
            base[res["region"]] = pre[res["region"]]
        return drawSamMasks(base, res["region"], res.get("samMasks") or [])
    if res.get("tag") == "A" and key in STRIP_KEYS:
        if "strip" not in res:
            return crop.copy()
        if key == "unwrap":
            return stripPicture(res["grey"], res["smask"])
        if key in ("ebil", "edges", "enhance", "eclose", "eotsu"):     # CHANGES 287
            if "enh" not in res:
                return stripPicture(res["grey"], res["smask"])
            return {"ebil": lambda: stripPicture(res["ebil"], res["smask"]),
                    "edges": lambda: stripPicture(res["edgesPic"], res["smask"]),
                    "enhance": lambda: stripPicture(res["enh"], res["smask"]),
                    "eclose": lambda: stripPicture(res["eclosed"], res["smask"]),
                    "eotsu": lambda: stripPicture(res["eclosed"], res["smask"], res["stripMask"])}[key]()
        if res.get("filt") is None:
            return stripPicture(res["grey"], res["smask"])
        if key == "close":
            return stripPicture(res["closed"], res["smask"])
        if key == "open":
            return stripPicture(res["opened"], res["smask"])
        if key == "bilateral" and res.get("filt") is not None:
            return stripPicture(res["filt"], res["smask"])
        if key == "otsu":
            return stripPicture(res["filt"], res["smask"], res["stripMask"])
    if key == "bedge" and "bright" in res:              # CHANGES 302: the Otsu mask, the removed edge runs red
        out = fill(crop, res["mask3"], MASK1_COLOUR, 0.6)
        return fill(out, res["edgeOut"] | res["edgeIn"], MASK3_COLOUR, 0.9)
    if key == "bilateral":                              # region B
        return greyInRegion(crop, res["filt"], res["region"])
    return fill(crop, res["mask3"], MASK3_COLOUR, 0.55)


def stepLines(tag, res, upto, p):
    """CHANGES 284: the text of the region's steps up to (and with) index upto of STEPS[tag]."""
    lines = []
    for i, key in enumerate(STEPS[tag][:upto + 1]):
        head = f"{tag}{i} {STEP_TITLES[key]}"
        if stepSkipped(tag, key, p):                    # CHANGES 289: the reason named
            lines.append(f"{head}: skipped (" + (f"{p['cont']} chosen" if key in ("legsA", "samin", "sam") and "cont" in p
                                                 else "MobileSAM + YOLO off" if key == "sam" else f"method {p.get('method', A_METHODS[0])}") + ")")
        elif key == "legsA":                            # CHANGES 298
            if "legsA" in res:
                lines.append(f"{head}: region A unwrapped; seams dilated 3 x 1 along the angle ({int(res['legsDil'].sum())} px); "
                             f"white runs with a seam at both ends and at most {LEG_GAP} px long filled along the angle and the "
                             f"radius; wrapped back: {int(res['legsA'].sum())} px")
        elif key == "samin":                            # CHANGES 298
            lines.append(f"{head}: inside region A (grey + seam picture (seams 0, else 255)) / 2, then bilateral "
                         f"{SAMIN_BIL[0]} / {SAMIN_BIL[1]:g} / {SAMIN_BIL[2]:g} with neighbours from region A only")
        elif key == "region":
            lines.append(f"{head}: {res['px']} px")
        elif key in ("gbil", "gcontrast", "gunsharp", "gotsu", "gdots", "grim"):   # CHANGES 293
            if "gmask" not in res:
                continue
            if key == "gbil":
                lines.append(f"{head}: bilateral_filter_masked(d {int(p['gD'])}, sigmaColor {p['gSc']:g}, sigmaSpace {p['gSs']:g}) on the "
                             f"whole picture (RGB), region A as the mask (outside filled with the region's mean, as that function does)")
            elif key == "gcontrast":
                lines.append(f"{head}: pixContrastNorm_masked(sx {int(p['gSx'])}, sy {int(p['gSy'])}, mindiff {int(p['gMindiff'])})")
            elif key == "gunsharp":
                lines.append(f"{head}: pixUnsharpMaskingGray_masked(halfwidth {int(p['gHalfwidth'])}, fract {p['gFract']:g})")
            elif key == "gotsu":
                lines.append(f"{head}: otsu_threshold_local_block_masked(block_height {int(p['gBlockH'])}, block_width {int(p['gBlockW'])}, otsu_pct {float(p.get('gOtsuPct', 100.0)):g}) - "
                             f"blocks {res['gBlockHUsed']} x {res['gBlockWUsed']} px of the whole picture; region A: "
                             f"{int(res['gotsu'][res['region']].sum())} px white, {int(res['gblack'].sum())} px black")
            elif key == "grim":                         # CHANGES 296
                lines.append(f"{head}: black starting within {EDGE_START_PX} px of the outer / inner edge and less than "
                             f"{float(p.get('gRimDepth', 0)):g} px deep ({p.get('gRimMode', RIM_MODES[0])}; 0 = off): "
                             f"{int(res['grimOut'].sum())} px at the outer edge + {int(res['grimIn'].sum())} px at the inner edge "
                             f"removed (shown red); black "
                             f"{int(res['gcleaned'].sum())} -> {int(res['grim'].sum())} px; mask = {p.get('gPolarity')}: "
                             f"{int(res['gmask'].sum())} px")
            else:
                lines.append(f"{head}: hit-miss Sels (k + 2) x (k + 2), hit at the centre, misses on the border, k = 1 .. "
                             f"{int(p['gDotMax'])} (odd): {int(res['gremoved'].sum())} px of black dots removed "
                             f"(shown red); black {int(res['gblack'].sum())} -> {int(res['gcleaned'].sum())} px")
        elif key in ("spre1", "sunsharp", "spre2"):     # CHANGES 292
            u = p.get("samPreValues") or {}
            if key == "spre1":
                lines.append(f"{head}: d {int(u.get('pre1D', 5))}, sigmaColor {u.get('pre1Sc', 75.0):g}, sigmaSpace {u.get('pre1Ss', 25.0):g}, "
                             f"neighbours from region A only (colour)")
            elif key == "sunsharp":
                lines.append(f"{head}: picture + {u.get('usAmount', 1.0):g} x (picture - Gaussian blur sigma {u.get('usSigma', 1.0):g} over "
                             f"region A's pixels only)")
            else:
                lines.append(f"{head}: d {int(u.get('pre2D', 5))}, sigmaColor {u.get('pre2Sc', 75.0):g}, sigmaSpace {u.get('pre2Ss', 75.0):g}, "
                             f"neighbours from region A only (colour); MobileSAM / YOLO get this picture")
        elif key == "sam":
            inf, ms = res.get("samInfo") or {}, res.get("samMasks") or []
            if not inf:
                lines.append(f"{head}: not run (MobileSAM not loaded)")
            else:                                       # CHANGES 289: every kept mask listed
                n, after = inf.get("raw", 0), []
                for lab, k in (("IoU", "lowIou"), ("stability", "lowStab"), ("min px", "small"), ("max px", "overArea"),
                               ("share of region", "overShare"), ("box NMS", "nms")):
                    n -= inf.get(k, 0)
                    after.append(f"{lab} {n}")
                lines.append(f"{head}: {inf.get('points', 0)} points, {inf.get('boxes', 0)} YOLO boxes on region A"
                             + (f" (of {inf['yoloAll']})" if "yoloAll" in inf else "") + f"; masks {inf.get('raw', 0)} -> "
                             + " -> ".join(after) + f"; kept {inf.get('kept', 0)}, their union = A{STEPS['A'].index('mask')}"
                             + (f"; {inf['note']}" if inf.get("note") else ""))
                for i, d_ in enumerate(ms):
                    lines.append(f"   mask {i + 1}: {d_['source']}, {d_['area']} px, IoU {d_['iou']:.2f}, stability {d_['stab']:.2f}")
        elif tag == "A" and key == "mask" and "gmask" in res and "cont" in p:     # CHANGES 298
            lines.append(f"{head}: {p['cont']}: {int(res['mask3'].sum())} px")
        elif tag == "A" and key == "mask" and "gmask" in res:     # CHANGES 293
            lines.append(f"{head}: {int(res['maskBack'].sum())} px" +
                         (f"; AND MobileSAM union {int(res['samUnion'].sum())} px -> {int(res['mask3'].sum())} px" if "samUnion" in res else ""))
        elif "U" not in res and tag == "A" and "gmask" not in res:
            lines.append(f"{head}: region empty")
        elif tag == "A" and key == "unwrap":
            U = res["U"]
            lines.append(f"{head}: {U['nA']} x {U['nR']} px - angle {np.degrees(U['a0']):.0f} .. "
                         f"{np.degrees(U['a0'] + (U['nA'] - 1) * U['step']):.0f} deg ({np.degrees(U['step']):.2f} deg a column = 1 px "
                         f"of arc at r {U['rMid']:.1f}), radius {U['r0']} .. {U['r0'] + U['nR'] - 1} px; region A {int(res['smask'].sum())} px "
                         f"of the strip; grey mean {float(res['grey'][res['smask']].mean()):.1f}")
        elif tag == "A" and key in ("ebil", "edges", "enhance", "eclose", "eotsu"):    # CHANGES 287
            m = res["smask"]
            if key == "ebil":
                lines.append(f"{head}: d {int(p['eD'])}, sigmaColor {p['eSc']:g}, sigmaSpace {p['eSs']:g}, neighbours from region A only; "
                             f"mean {float(res['grey'][m].mean()):.1f} -> {float(res['ebil'][m].mean()):.1f}")
            elif key == "edges":
                lines.append(f"{head}: {p.get('edgeType', EDGE_TYPES[0])} (3 x 3) on the bilateral; only where the 3 x 3 neighbourhood "
                             f"is inside region A (the region's own border is no edge)")
            elif key == "enhance":
                lines.append(f"{head}: stretched so the {EDGE_PCT:g}th percentile ({res['edgeTop']:.1f}) = 255; mean "
                             f"{float(res['enh'][m].mean()):.1f}")
            elif key == "eclose":
                lines.append(f"{head}: {p['eCloseL']} long x {p['eCloseH']} high, only region A's pixels; mean "
                             f"{float(res['enh'][m].mean()):.1f} -> {float(res['eclosed'][m].mean()):.1f}")
            else:
                lines.append(f"{head}: Otsu {res['otsu']:.0f} x {p['pct']:.0f} % = {res['thr']:.1f}; bright = 1: "
                             f"{int(res['stripMask'].sum())} px of the strip")
        elif tag == "A" and key in ("close", "open"):
            L, H = (p["closeL"], p["closeH"]) if key == "close" else (p["openL"], p["openH"])
            before = res["grey"] if key == "close" else res["closed"]
            after = res["closed"] if key == "close" else res["opened"]
            m = res["smask"]
            lines.append(f"{head}: {int(L)} long x {int(H)} high, only region A's pixels; mean {float(before[m].mean()):.1f} -> "
                         f"{float(after[m].mean()):.1f}")
        elif key == "bilateral":
            m = res["smask"] if tag == "A" else res["region"]
            src = res["opened"] if tag == "A" else res["grey"]
            lines.append(f"{head}: d {int(p['d'])}, sigmaColor {p['sc']:g}, sigmaSpace {p['ss']:g}, neighbours from region {tag} only; "
                         f"mean {float(src[m].mean()):.1f} -> {float(res['filt'][m].mean()):.1f}")
        elif tag == "A" and key == "otsu":
            lines.append(f"{head}: Otsu {res['otsu']:.0f} x {p['pct']:.0f} % = {res['thr']:.1f}; dark = 1: {int(res['stripMask'].sum())} px of the strip")
        elif key == "bedge" and "bright" in res:       # CHANGES 302
            lines.append(f"{head}: max({float(p.get('minThr', 0)):g}, Otsu {res['otsu']:.0f} x {p['pct']:.0f} %) = {res['thr']:.1f}, bright = 1: {int(res['bright'].sum())} px; "
                         f"bright starting within {EDGE_START_PX} px of the inner / outer edge and less than {float(p.get('edgeDepth', 0)):g} px "
                         f"deep (per ray; 0 = off): {int(res['edgeIn'].sum())} px at the inner + {int(res['edgeOut'].sum())} px at the outer "
                         f"edge removed (shown red)")
        elif key == "mask":
            if tag == "A":
                lines.append(f"{head}: wrapped back {int(res['maskBack'].sum())} px" +
                             (f"; AND MobileSAM union {int(res['samUnion'].sum())} px -> {int(res['mask3'].sum())} px" if "samUnion" in res else ""))
            else:
                lines.append(f"{head}: max({float(p.get('minThr', 0)):g}, Otsu {res['otsu']:.0f} x {p['pct']:.0f} %) = {res['thr']:.1f}; bright = 1: "
                             + (f"{int(res['bright'].sum())} px, after the edges {int(res['mask3'].sum())} px" if "bright" in res else f"{int(res['mask3'].sum())} px"))
    return lines


def stepSkippedBlue(tag, key, p):
    """True when Next Step / Back pass over this step (CHANGES 241)."""
    if key == "polar1":                                 # CHANGES 282
        return not (p["and1"] and p.get("polar1"))
    if key in ("chan1", "filt1", "otsu1", "grey", "gamma", "open1"):
        if key == "open1" and p["and1"]:
            return not p.get("open")
        return not p["and1"]
    if key in ("chan2", "filt2", "otsu2"):
        return not p["and2"]
    if key == "open":
        return not p.get("open")
    if key == "sam":
        return not p.get("sam")
    if key == "small":
        return not p.get("dropSmall")
    if key in ("p1open", "p1small", "p1edge", "p1dilate"):     # CHANGES 268
        return not p.get({"p1open": "p1Open", "p1small": "p1Small", "p1edge": "p1Edge", "p1dilate": "p1Dilate"}[key], True)
    if key == "rgbgamma":
        return not p.get("rgbGamma")
    return False


def stepPictureBlue(crop, res, key, p):
    if key == "region":
        return fill(crop, res["region"], REGION_COLOUR, 0.25)
    if key == "sam":
        return drawSamMasks(crop, res["region"], res.get("samMasks") or [])
    if key == "rgbgamma":
        out = crop.copy()
        if "rgbGammaPic" in res:
            out[res["region"]] = res["rgbGammaPic"][res["region"]]
        return out
    if key == "open":
        out = crop.copy()
        out[res["region"]] = res["opened"][res["region"]]
        return out
    if key == "polar1":                                 # CHANGES 282: the black-hat, stretched to 0 - 255 in the region
        bh = res.get("polarBH")
        if bh is None:
            return crop.copy()
        v = bh[res["region"]]
        top = float(v.max()) if v.size else 1.0
        return greyInRegion(crop, np.clip(bh.astype(float) * 255.0 / max(top, 1.0), 0, 255).astype(np.uint8), res["region"])
    if key in ("chan1", "filt1", "chan2", "filt2", "grey", "gamma"):
        return greyInRegion(crop, res[key], res["region"])
    if key == "otsu1":
        return fill(crop, res.get("otsuMask1", res["mask1"]), mask1Colour(p))
    if key == "open1":
        return fill(crop, res["mask1"], mask1Colour(p))
    if key == "otsu2":
        base = fill(crop, res["mask1"], mask1Colour(p), 0.35) if p["and1"] else crop
        return fill(base, res["mask2"], MASK2_COLOUR, 0.35)
    if key in ("p1open", "p1small", "p1edge", "p1dilate"):     # CHANGES 268: black copy of the sector, white masks
        q = res.get("p1") or {}
        m = q.get({"p1open": "open", "p1small": "small", "p1edge": "edge", "p1dilate": "dilate"}[key])
        if key == "p1dilate":                           # CHANGES 269: region A's final mask, red on the original
            return fill(crop, m, MASK3_COLOUR, 0.55)
        bw = np.zeros(crop.shape, np.uint8)
        if m is not None:
            if key == "p1small":
                bw[q["removedSmall"]] = 70              # removed: dark grey
            if key == "p1edge":
                bw[q["removedEdge"]] = 70
            bw[m] = 255
        return bw
    if key == "small":                                  # CHANGES 267: kept red, removed blobs grey
        return fill(fill(crop, res["small"]["removedMask"] if "small" in res else None, (170, 170, 170), 0.55),
                    res.get("mask3Small", res["mask3"]), MASK3_COLOUR, 0.55)
    return fill(crop, res.get("mask3Raw", res["mask3"]), MASK3_COLOUR, 0.55)


def stepLinesBlue(tag, res, upto, p):
    """The text of the region's steps up to (and with) index upto of STEPS[tag]; skipped steps say so."""
    if upto < 0:
        return []
    lines = []
    for i, key in enumerate(STEPS[tag][:upto + 1]):
        head = f"{tag}{i} {STEP_TITLES[key]}"
        if stepSkipped(tag, key, p):
            lines.append(f"{head}: skipped" + (" (mask %s not in the AND)" % key[-1] if key != "open" else " (open off)"))
        elif key == "region":
            lines.append(f"{head}: {res['px']} px")
        elif key == "rgbgamma":
            lines.append(f"{head}: gamma {p.get('rgbGammaV', RGB_GAMMA):.2f} on B, G and R of the region's pixels "
                         f"(255 x (v / 255) ** (1 / gamma)); the later steps on this picture")
        elif key == "sam":
            inf, ms = res.get("samInfo") or {}, res.get("samMasks") or []
            if not inf:
                lines.append(f"{head}: not run (MobileSAM not loaded)")
            else:
                n = inf["raw"]                          # CHANGES 250: the masks step by step
                after = []
                for lab, k in ((f"IoU >= {p['samIou']:.2f}", "lowIou"), (f"stability >= {p['samStab']:.2f}", "lowStab"),
                               (f">= {int(p['samMinA'])} px", "small"), (f"<= {int(p['samMaxA'])} px", "overArea"),
                               (f"<= {p['samShare']:.2f} of the region", "overShare"),
                               (f"box NMS {p['samBoxNms']:.2f}" if p.get("samUseNms", True) else "box NMS off", "nms")):
                    n -= inf.get(k, 0)
                    after.append(f"{lab} {n}")
                lines.append(f"{head}: {p['samMode']} on the colour crop"
                             + f"; {inf['points']} points every {p['samGrid']} px, {inf['boxes']} YOLO boxes on the region"
                             + f" (overlap >= {int(p.get('yoloOverlap', 1))} px)"
                             + (f" (of {inf['yoloAll']} found)" if "yoloAll" in inf else "")
                             + (f"; {inf['note']}" if inf["note"] else ""))
                for bi, b in enumerate(inf.get("yoloBoxes", [])):    # CHANGES 264
                    x0, y0, x1, y1 = b["box"]
                    lines.append(f"   YOLO box {bi + 1}: conf {b['conf']:.3f}, ({x0:.0f},{y0:.0f})-({x1:.0f},{y1:.0f}), "
                                 f"{x1 - x0:.0f} x {y1 - y0:.0f}, centre r {b['r']:.0f}, overlap {b['overlap']} px - "
                                 + ("used" if b["used"] else "not used"))
                lines.append(f"   masks {inf['raw']} -> " + " -> ".join(after) + f"; kept {inf['kept']}")
                if inf.get("areas"):                    # CHANGES 252
                    q = np.percentile(inf["areas"], [0, 10, 25, 50, 75, 90, 100]).astype(int)
                    lines.append(f"   sizes reaching max px (region {res['px']} px): min {q[0]}, p10 {q[1]}, p25 {q[2]}, p50 {q[3]}, "
                                 f"p75 {q[4]}, p90 {q[5]}, max {q[6]}")
                for i, d in enumerate(ms):
                    lines.append(f"   mask {i + 1}: {d['source']}, {d['area']} px, IoU {d['iou']:.2f}, stability {d['stab']:.2f}")
        elif key == "grey":
            lines.append(f"{head}: mean in the region {res['mean']:.1f}")
        elif key == "gamma":
            lines.append(f"{head}: pivot {p.get('pivotF', GAMMA_PIVOT_FACTOR):.2f} x {res['mean']:.1f} = {res['pivot']:.1f}; "
                         f"below gamma {GAMMA_BELOW}, above gamma {GAMMA_ABOVE}; no bilateral")
        elif key == "open1":
            k = int(p.get("openK", OPEN_KERNEL))
            lines.append(f"{head}: {k} x {k}: {int(res['otsuMask1'].sum())} -> {int(res['mask1'].sum())} px")
        elif key == "open":
            lines.append(f"{head}: {int(p.get('openK', OPEN_KERNEL))} x {int(p.get('openK', OPEN_KERNEL))}, only the region's pixels")
        elif key == "polar1":                           # CHANGES 282
            bh = res.get("polarBH")
            if bh is not None:
                v = bh[res["region"]]
                lines.append(f"{head}: (angle, radius) plane round the washer centre, {p.get('polarOp', POLAR_OPS[0])} with "
                             f"{p.get('polarDeg', POLAR_DEG):g} deg x {int(p.get('polarPx', POLAR_PX))} px, in the region: max {int(v.max()) if v.size else 0}, "
                             f"mean {float(v.mean()) if v.size else 0:.1f}; Otsu 1 on it, bright = 1 (shown stretched)")
        elif key in ("chan1", "chan2"):
            lines.append(f"{head}: {p['src' + key[-1]]}"
                         + (f" of the crop opened {int(p.get('chan1OpenK', 3))} x {int(p.get('chan1OpenK', 3))} "
                            f"(only the region's pixels)" if key == "chan1" and "chan1Opened" in res else ""))
        elif key in ("filt1", "filt2"):
            k = key[-1]
            lines.append(f"{head}: " + (f"d {p['d' + k]}, sigmaColor {p['sc' + k]}, sigmaSpace {p['ss' + k]}" if p["bil" + k] else "bypassed"))
        elif key in ("otsu1", "otsu2"):
            k = int(key[-1])
            if k == 1 and "otsuMask1" in res and res.get("redone1"):
                lines.append(f"{head}: threshold {res['firstThr1']:.1f} gave {res['firstPx1']} px > {p.get('redoShare', REDO_SHARE):.2f} of "
                             f"the region -> redone once at {res['thr1']:.0f}: {int(res['otsuMask1'].sum())} px (before the open)")
                continue
            if k == 1 and "otsuMask1" in res and not res.get("abs1") and not res.get("below1"):
                lines.append(f"{head}: {res['otsu1']:.0f} x {p['pct1']:.2f} % = {res['thr1']:.1f} (bright = 1) "
                             f"{int(res['otsuMask1'].sum())} px (before the open)")
                continue
            if res.get(f"abs{k}"):
                lines.append(f"{head}: absolute threshold {res[f'thr{k}']:.0f} (Otsu would be {res[f'otsu{k}']:.0f}; % and minimum not used) "
                             f"({'dark' if res[f'dark{k}'] else 'bright'} = 1) {int(res[f'mask{k}'].sum())} px")
            elif res.get(f"below{k}"):
                lines.append(f"{head}: {res[f'otsu{k}']:.0f} < minimum {p[f'min{k}']} -> mask {k} empty")
            else:
                lines.append(f"{head}: {res[f'otsu{k}']:.0f} x {p[f'pct{k}']:.2f} % = {res[f'thr{k}']:.1f} "
                             f"({'dark' if res[f'dark{k}'] else 'bright'} = 1) {int(res[f'mask{k}'].sum())} px")
        elif key in ("p1open", "p1small", "p1edge", "p1dilate"):   # CHANGES 268
            q = res.get("p1") or {}
            if not q:
                continue
            if key == "p1open":
                lines.append(f"{head}: {int(p.get('p1OpenK', P1_OPEN))} x {int(p.get('p1OpenK', P1_OPEN))}: "
                             f"{int(q['in'].sum())} -> {int(q['open'].sum())} px")
            elif key == "p1small":
                lines.append(f"{head}: {q['blobs']} blobs, largest {q['largest']} px; under {q['share']:.2f} x "
                             f"{q['largest']} = {q['share'] * q['largest']:.0f} px: {q['nSmall']} removed; "
                             f"{int(q['open'].sum())} -> {int(q['small'].sum())} px")
            elif key == "p1edge":
                nr = sum(1 for e in q["edgeList"] if e[5])
                lines.append(f"{head}: depth < {q['depth']:.0f} px from the edge it touches: {nr} of {len(q['edgeList'])} "
                             f"blobs removed; {int(q['small'].sum())} -> {int(q['edge'].sum())} px")
                for e in q["edgeList"]:
                    lines.append(f"   blob {e[0]} px: inner edge {'touched' if e[1] else 'not touched'}, reaches {e[2]:.1f} px;"
                                 f" outer edge {'touched' if e[3] else 'not touched'}, reaches {e[4]:.1f} px"
                                 + (" - removed" if e[5] else ""))
            else:
                k = int(p.get("p1DilateK", P1_DILATE))
                lines.append(f"{head}: {k} x {k}: {int(q['edge'].sum())} -> {int(q['dilate'].sum())} px = region A's mask")
        elif key == "small":                            # CHANGES 267
            sm = res.get("small")
            if sm:
                lines.append(f"{head}: {sm['blobs']} blobs, largest {sm['largest']} px; under {sm['share']:.2f} x {sm['largest']}"
                             f" = {sm['limit']:.0f} px: {sm['removed']} removed; {sm['before']} -> {sm['after']} px")
        else:
            used = " AND ".join(n for n, u in (("SAM masks", res.get("samInAnd")), ("mask 1", p["and1"]), ("mask 2", p["and2"])) if u) or "nothing"
            lines.append(f"{tag}{i} mask 3 = {used}: {int(res.get('mask3Raw', res['mask3']).sum())} px")
    return lines


# ---------------------------------------------------------------------------------------------------- window
def main():
    from PySide6.QtCore import Qt, QObject, QTimer, Signal
    from PySide6.QtGui import QImage, QPixmap
    from PySide6.QtWidgets import (QFrame, QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QGridLayout,
                                   QGroupBox, QHBoxLayout, QLabel, QMainWindow, QPlainTextEdit, QPushButton, QScrollArea,
                                   QSizePolicy, QSpinBox, QVBoxLayout, QWidget, QAbstractSpinBox,
                                   QRadioButton, QButtonGroup)   # CHANGES 298: the continuation choice

    class Lock(QObject):
        """CHANGES 261: while on, no click, key or wheel reaches the value and choice boxes it watches (spin boxes are
        also read-only). Their own enabled / disabled state (greyed-out boxes) is left alone."""
        BLOCKED = None

        def __init__(self):
            super().__init__()
            self.on = True
            from PySide6.QtCore import QEvent
            Lock.BLOCKED = {QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick, QEvent.Wheel,
                            QEvent.KeyPress, QEvent.KeyRelease}

        def eventFilter(self, obj, ev):
            return self.on and ev.type() in Lock.BLOCKED

    def readable(wdg):
        """CHANGES 239: never squeezed below the width that shows its whole value (spin box) or its longest item
        (combo box, also in the open list)."""
        if isinstance(wdg, QComboBox):
            wdg.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
            fm = wdg.fontMetrics()
            longest = max((fm.horizontalAdvance(wdg.itemText(i)) for i in range(wdg.count())), default=40)
            wdg.setMinimumWidth(longest + 40)
            wdg.view().setMinimumWidth(longest + 40)
        elif isinstance(wdg, QAbstractSpinBox):
            wdg.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.UpDownArrows)
            wdg.setMinimumWidth(wdg.sizeHint().width() + 8)
        return wdg

    class Picture(QLabel):
        """A picture that keeps its aspect when the panel is resized."""
        def __init__(self, title):
            super().__init__()
            self.setAlignment(Qt.AlignCenter)
            self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
            self.setBorder(None)
            self.setToolTip(title)
            self.bgr = None

        def setBorder(self, colour):
            """CHANGES 285: a coloured border round the picture (None = none)."""
            self.setStyleSheet("QLabel { background: black; %s }" % (f"border: 4px solid {colour};" if colour else ""))   # the label only: its tooltip keeps its own colours (CHANGES 232)

        def show_(self, bgr):
            self.bgr = bgr
            self._draw()

        def _draw(self):
            if self.bgr is None:
                self.clear()
                return
            rgb = cv2.cvtColor(self.bgr, cv2.COLOR_BGR2RGB)
            img = QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.strides[0], QImage.Format_RGB888).copy()
            self.setPixmap(QPixmap.fromImage(img).scaled(max(self.width(), 10), max(self.height(), 10), Qt.KeepAspectRatio,
                                                         Qt.SmoothTransformation))

        def resizeEvent(self, e):
            self._draw()
            super().resizeEvent(e)

    class Bridge(QObject):
        loaded = Signal(object)
        status = Signal(str)

    class Window(QMainWindow):
        def __init__(self, folder):
            super().__init__()
            self.setWindowTitle("Study_SplitPin_Steps_NoColour_v2 - the split pin legs step by step (unpainted legs)")
            self.items, self.geo, self.models, self.step, self.busy = [], None, None, -1, False
            self.bridge = Bridge()
            self.bridge.loaded.connect(self.onLoaded)
            self.bridge.status.connect(lambda s: self.status.setText(s))
            central = QWidget()
            lay = QVBoxLayout(central)

            # ---- top 25 %: values and choice boxes
            top = QWidget()
            tl = QVBoxLayout(top)
            tl.setContentsMargins(0, 0, 0, 0)
            row = QHBoxLayout()
            fb = QPushButton("Folder...")
            fb.clicked.connect(self.chooseFolder)
            self.pictureBox = QComboBox()
            self.pictureBox.setMinimumWidth(320)
            self.pictureBox.currentIndexChanged.connect(lambda i: self.load())
            prev, nxt = QPushButton("< Picture"), QPushButton("Picture >")
            prev.clicked.connect(lambda: self.pictureBox.setCurrentIndex(max(self.pictureBox.currentIndex() - 1, 0)))
            nxt.clicked.connect(lambda: self.pictureBox.setCurrentIndex(min(self.pictureBox.currentIndex() + 1, self.pictureBox.count() - 1)))
            self.model = QComboBox()
            self.model.addItems(["DOST", "DOSTPLUS"])
            self.model.setCurrentText(S.arg("--model", "DOST").upper())
            self.model.currentIndexChanged.connect(lambda i: self.load())
            self.side = QComboBox()                                      # CHANGES 352: the side again (step 1 of the head search)
            self.side.addItems(["LH", "RH", "auto"])
            self.side.setCurrentText(PIN_SIDE["side"])
            self.side.currentTextChanged.connect(lambda t: (PIN_SIDE.update(side=t), self.load()))
            self.nextButton, back, runAll, reset = QPushButton("Next Step"), QPushButton("Back"), QPushButton("Run all"), QPushButton("Reset")
            self.nextButton.clicked.connect(lambda: self.goto(self.step + 1, +1))
            back.clicked.connect(lambda: self.goto(self.step - 1, -1))
            runAll.clicked.connect(lambda: self.goto(len(self.sequence()) - 1))
            self.nextRunAll = QPushButton("Load next Picture and Run all")   # CHANGES 300
            self.nextRunAll.clicked.connect(self.loadNextRunAll)
            self.runAllAfterLoad = False
            reset.clicked.connect(lambda: self.goto(0))
            self.outlinesBox = QCheckBox("Outlines on original")
            self.outlinesBox.setChecked(True)
            self.finalZoom = QCheckBox("Final zoomed")
            self.finalZoom.setChecked(UI_DEFAULTS["finalZoom"])     # CHANGES 254
            self.polarBox = QCheckBox("Outline on the polar plane")    # CHANGES 277: the top-left panel shows the plot
            self.polarBox.setChecked(False)
            for wdg in (self.outlinesBox, self.finalZoom, self.polarBox):
                wdg.stateChanged.connect(lambda _: self.redraw())
            self.stepLabel = QLabel("")
            self.folderButton = QPushButton("Process folder")             # CHANGES 262
            self.folderButton.clicked.connect(self.processFolder)
            self.folderGap = QDoubleSpinBox()
            self.folderGap.setRange(0.0, 60.0)
            self.folderGap.setSingleStep(0.5)
            self.folderGap.setDecimals(1)
            self.folderGap.setValue(FOLDER_GAP_SEC)
            readable(self.folderGap)
            self.folderRun, self.folderTimes, self.procTime = False, [], None
            # CHANGES 298: the MobileSAM box and "Allow changing defaults" gone (Step B is a continuation; the values fixed)
            self.allowChange = QCheckBox()
            self.unlocked = set()
            for wdg in (fb, self.pictureBox, prev, nxt, self.nextRunAll, QLabel("Model"), self.model, QLabel("Side"), self.side, self.nextButton, back, runAll, reset,
                        self.folderButton, QLabel("gap s"), self.folderGap,
                        self.outlinesBox, self.finalZoom, self.polarBox, self.stepLabel):
                row.addWidget(wdg)
            row.addStretch(1)
            tl.addLayout(row)
            self.p = {"A": {}, "B": {}}
            self.widgets = {"A": {}, "B": {}, "S": {}}     # S: MobileSAM / YOLO values (CHANGES 290)
            # CHANGES 298 (Uddi 16:06): the steps fixed; one below the other - phase 1 (washer), its continuation
            # (Step A / Step B with the MobileSAM + YOLO values), phase 2 (plate washer), the join
            regionsBox = QGroupBox("Steps")
            rg = QGridLayout(regionsBox)
            rg.setContentsMargins(6, 4, 6, 4)
            rg.setVerticalSpacing(2)
            self.phaseRows(rg)
            rg.setColumnStretch(rg.columnCount(), 1)
            boxes = QVBoxLayout()
            boxes.addWidget(regionsBox)
            row3 = QHBoxLayout()
            self.joinBox = QCheckBox("Join the masks (white copy, masks black, open)")
            self.joinBox.setChecked(True)               # CHANGES 298: the join is a step (its kernel in the Steps box)
            self.joinBox.stateChanged.connect(lambda _: self.redraw())
            self.joinKernelOld = QSpinBox()              # CHANGES 298: replaced by the join row's drop-down
            self.bridgeBox = QCheckBox("Bridge leg ends")
            self.bridgeBox.setChecked(UI_DEFAULTS["bridge"])
            self.bridgeBox.stateChanged.connect(lambda _: self.redraw())
            self.bridgeLength, self.bridgeWidth = QSpinBox(), QSpinBox()
            for s, v in ((self.bridgeLength, BRIDGE_LENGTH), (self.bridgeWidth, BRIDGE_WIDTH)):
                s.setRange(1, 60)
                s.setValue(v)
                s.valueChanged.connect(lambda _: self.redraw())
            self.bridgeMode = QComboBox()
            self.bridgeMode.addItems(["closest points", "leg direction"])
            self.bridgeMode.currentIndexChanged.connect(lambda _: self.redraw())
            for wdg in (self.joinKernelOld, self.bridgeLength, self.bridgeWidth, self.bridgeMode, self.model, self.side):
                readable(wdg)
            for wdg in (self.bridgeBox, self.bridgeMode, QLabel("length px"), self.bridgeLength, QLabel("width px"), self.bridgeWidth):
                row3.addWidget(wdg)
            for wdg in (self.joinBox, QLabel("kernel px"), self.joinKernelOld):
                row3.addWidget(wdg)
            self.innerBox = QCheckBox("share >=")            # CHANGES 254 (used by "bright share")
            self.innerBox.setChecked(True)
            self.innerBox.stateChanged.connect(lambda _: self.redraw(recompute=True))
            self.innerMethod = QComboBox()                   # CHANGES 255
            self.innerMethod.addItems(INNER_METHODS)
            self.innerMethod.currentIndexChanged.connect(lambda _: self.redraw(recompute=True))
            self.innerRun = {}
            for key, lo, hi, val, step, dec in (("from", 0, INNER_RUN_MAX_D, INNER_RUN_FROM, 1, 0),
                                                ("to", 0, INNER_RUN_MAX_D, INNER_RUN_TO, 1, 0),
                                                ("drop", 0.0, 1.0, INNER_RUN_MIN_DROP, 0.01, 2)):
                sp = QDoubleSpinBox() if dec else QSpinBox()
                if dec:
                    sp.setDecimals(dec)
                sp.setRange(lo, hi)
                sp.setSingleStep(step)
                sp.setValue(val)
                sp.valueChanged.connect(lambda _: self.redraw(recompute=True))
                self.innerRun[key] = readable(sp)
            self.innerShare = QDoubleSpinBox()
            self.innerShare.setDecimals(2)
            self.innerShare.setRange(0.05, 1.0)
            self.innerShare.setSingleStep(0.05)
            self.innerShare.setValue(INNER_BRIGHT_SHARE)
            self.innerShare.valueChanged.connect(lambda _: self.redraw(recompute=True))
            self.innerBox.setToolTip("The first circle round the washer's centre, from ring's inner edge outward (up to 20 px), "
                                     "with at least this share of its points bright")
            self.postBox = QCheckBox("After the result: open")                    # CHANGES 257
            self.postBox.setChecked(False)                  # CHANGES 284: not asked for in this window
            self.postBox.stateChanged.connect(self._postToggled)
            self.postOpen, self.postLarge, self.postMin, self.postFar = QSpinBox(), QDoubleSpinBox(), QDoubleSpinBox(), QDoubleSpinBox()
            self.postClose = QSpinBox()
            for sp, lo, hi, val, step in ((self.postOpen, 1, 15, POST_OPEN, 1), (self.postClose, 1, 15, POST_CLOSE, 1), (self.postLarge, 0.05, 1.0, POST_LARGE_SHARE, 0.05),
                                          (self.postMin, 0.0, 1.0, POST_MIN_SHARE, 0.05), (self.postFar, 0.0, 200.0, POST_FAR_PX, 1.0)):
                if isinstance(sp, QDoubleSpinBox):
                    sp.setDecimals(2)
                sp.setRange(lo, hi)
                sp.setSingleStep(step)
                sp.setValue(val)
                sp.valueChanged.connect(lambda _: self.redraw())
                readable(sp)
            for wdg in (QLabel("Inner edge"), readable(self.innerMethod), QLabel("d from"), self.innerRun["from"], QLabel("to"),
                        self.innerRun["to"], QLabel("px, min drop"), self.innerRun["drop"], self.innerBox, readable(self.innerShare)):
                row3.addWidget(wdg)
            row3.addStretch(1)                  # CHANGES 298: row3 (bridges, join, inner edge) not shown - their defaults used
            rowP = QHBoxLayout()                    # CHANGES 257: the two steps after the result
            for wdg in (self.postBox, self.postOpen, QLabel("then close"), self.postClose, QLabel("then connected components: the largest blobs >="), self.postLarge,
                        QLabel("x the largest; removed if <"), self.postMin, QLabel("x the largest or >"), self.postFar,
                        QLabel("px from the largest blobs")):
                rowP.addWidget(wdg)
            rowP.addStretch(1)                  # CHANGES 298: the after-result steps not shown (off)
            tl.addLayout(boxes)
            tl.addStretch(1)

            # ---- four pictures
            mid = QFrame()                          # CHANGES 285: the four pictures' holding panel (its border = washer found)
            mid.setObjectName("panels")
            self.panels = mid
            grid = QGridLayout(mid)
            grid.setContentsMargins(0, 0, 0, 0)
            self.pics = [Picture(t) for t in ("Original", "Split pin washer (A)", "Plate washer / seal (B)", "Result")]
            for i, pic in enumerate(self.pics[:3]):
                grid.addWidget(pic, i // 2, i % 2)
            resultBox = QWidget()                   # CHANGES 254: the processing time above the result (not drawn on it)
            rbl = QVBoxLayout(resultBox)
            rbl.setContentsMargins(0, 0, 0, 0)
            rbl.setSpacing(2)
            self.resultCaption = QLabel("Result")
            self.resultCaption.setStyleSheet("QLabel { font-weight: bold; }")
            rbl.addWidget(self.resultCaption)
            rbl.addWidget(self.pics[3], 1)
            grid.addWidget(resultBox, 1, 1)
            resultBox.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)   # CHANGES 256: the 4 panels share the space
            for k in (0, 1):                    # equally again (the caption's height had taken row 0's space)
                grid.setRowStretch(k, 1)
                grid.setColumnStretch(k, 1)

            # ---- the text (left of the pictures since CHANGES 230)
            self.text = QPlainTextEdit()
            self.text.setReadOnly(True)
            self.status = QLabel("")
            bottom = QWidget()
            bl = QVBoxLayout(bottom)
            bl.setContentsMargins(0, 0, 0, 0)
            bl.addWidget(self.text, 1)
            bl.addWidget(self.status)
            # top 25 %: the values; bottom 75 %: the text (left 25 %) and the pictures (right 75 %) - CHANGES 230
            lower = QWidget()
            ll = QHBoxLayout(lower)
            ll.setContentsMargins(0, 0, 0, 0)
            ll.addWidget(bottom, 25)
            ll.addWidget(mid, 75)
            topScroll = QScrollArea()       # CHANGES 239: the values scroll if the top 25 % is too low for them
            topScroll.setWidgetResizable(True)
            topScroll.setWidget(top)
            lay.addWidget(topScroll, 30)          # CHANGES 245: 30 / 70 (the MobileSAM row)
            lay.addWidget(lower, 70)
            self.setCentralWidget(central)
            self.lock = Lock()                  # CHANGES 261; nothing locked since CHANGES 298 (only the values shown can change)
            self.locked = []
            for wdg in self.locked:
                wdg.installEventFilter(self.lock)
                if isinstance(wdg, QAbstractSpinBox):
                    wdg.lineEdit().installEventFilter(self.lock)
            self.applyLock()
            if folder:
                self.setFolder(pathlib.Path(folder))

        def regionBox(self, g, row0, tag, title, sources, and1=True):
            """The region's two rows in the shared grid g from row row0 (CHANGES 239)."""
            w = self.widgets[tag]

            def dv(key, default):               # CHANGES 254: Uddi's defaults per region
                return UD[tag].get(key, default)

            def spin(key, low, high, value, step=1.0, dec=0):
                s = QDoubleSpinBox() if dec else QSpinBox()
                if dec:
                    s.setDecimals(dec)
                s.setRange(low, high)
                s.setSingleStep(step)
                s.setValue(value)
                s.valueChanged.connect(lambda _: self.redraw(recompute=True))
                w[key] = s
                return readable(s)

            def check(key, text, value):
                c = QCheckBox(text)
                c.setChecked(value)
                c.stateChanged.connect(lambda _: self.redraw(recompute=True))
                w[key] = c
                return c

            head = QLabel(f"<b>{title}</b>")
            g.addWidget(head, row0, 0)
            g.addWidget(QLabel("Sector +- deg"), row0, 1)
            g.addWidget(spin("sector", 10, 120, dv("sector", SECTOR)), row0, 2)
            if tag == "A":                      # CHANGES 245: the MobileSAM step, its own row
                sw = QWidget()
                sl = QHBoxLayout(sw)
                sl.setContentsMargins(0, 0, 0, 0)
                sl.addWidget(check("dropSmall", "drop small blobs of mask 3, under", dv("dropSmall", False)))   # CHANGES 267
                sl.addWidget(spin("smallShare", 0.0, 1.0, dv("smallShare", SMALL_SHARE), 0.05, 2))
                sl.addWidget(QLabel("x the largest   "))
                sl.addWidget(check("sam", "MobileSAM masks first", dv("sam", False)))       # CHANGES 267: off
                mode = QComboBox()
                mode.addItems(SAM_MODES)
                mode.setCurrentText(dv("samMode", SAM_MODE_DEFAULT))
                mode.currentIndexChanged.connect(lambda _: self.redraw(recompute=True))
                w["samMode"] = mode
                sl.addWidget(readable(mode))
                for lab, key, lo, hi, val, st, dec in (("grid px", "samGrid", 2, 30, SAM_GRID, 1, 0),
                                                       ("IoU min", "samIou", 0.0, 1.0, SAM_IOU_MIN, 0.05, 2),
                                                       ("stability min", "samStab", 0.0, 1.0, SAM_STAB_MIN, 0.05, 2),
                                                       ("YOLO conf", "samConf", 0.01, 0.9, SAM_YOLO_CONF, 0.01, 2),
                                                       ("max share of region", "samShare", 0.05, 1.0, SAM_MAX_SHARE, 0.05, 2),
                                                       ("min px", "samMinA", 1, 5000, SAM_MIN_AREA, 5, 0),
                                                       ("max px", "samMaxA", 1, 20000, SAM_MAX_AREA, 5, 0)):
                    sl.addWidget(QLabel(lab))
                    sl.addWidget(spin(key, lo, hi, dv(key, val), st, dec))
                sl.addWidget(check("samAnd", "SAM masks in AND", dv("samAnd", True)))      # CHANGES 246
                sl.addStretch(1)
                g.addWidget(sw, row0 + 2, 0, 1, -1)     # the whole width, so no value column is widened
                sw2 = QWidget()                         # CHANGES 248: YOLO and MobileSAM settings
                s2 = QHBoxLayout(sw2)
                s2.setContentsMargins(0, 0, 0, 0)
                s2.addWidget(QLabel("   YOLO:"))
                for lab, key, lo, hi, val, st, dec in (("max_det", "yoloMaxDet", 1, 5000, SAM_CFG["yoloMaxDet"], 50, 0),
                                                       ("iou (NMS)", "yoloIou", 0.05, 1.0, SAM_CFG["yoloIou"], 0.05, 2),
                                                       ("min overlap px", "yoloOverlap", 1, 20000, SAM_CFG["yoloOverlap"], 10, 0)):
                    s2.addWidget(QLabel(lab))
                    s2.addWidget(spin(key, lo, hi, dv(key, val), st, dec))
                s2.addWidget(check("yoloRetina", "retina_masks", dv("yoloRetina", SAM_CFG["yoloRetina"])))
                s2.addWidget(QLabel("   MobileSAM:"))
                s2.addWidget(check("samUseNms", "box NMS", dv("samUseNms", True)))         # CHANGES 250
                for lab, key, lo, hi, val, st, dec in (("box_nms_thresh", "samBoxNms", 0.05, 1.0, SAM_CFG["boxNms"], 0.05, 2),
                                                       ("min_mask_region_area", "samMinRegion", 0, 5000, SAM_CFG["minRegion"], 5, 0)):
                    s2.addWidget(QLabel(lab))
                    s2.addWidget(spin(key, lo, hi, dv(key, val), st, dec))
                s2.addWidget(QLabel("(pred_iou_thresh = IoU min, stability_score_thresh = stability min)"))
                s2.addStretch(1)
                g.addWidget(sw2, row0 + 3, 0, 1, -1)
                sw3 = QWidget()                         # CHANGES 268: A10 - A13 after the finalised mask
                s3 = QHBoxLayout(sw3)
                s3.setContentsMargins(0, 0, 0, 0)
                s3.addWidget(check("polar1", "Polar black-hat", dv("polar1", True)))       # CHANGES 282
                s3.addWidget(spin("polarDeg", 1.0, 30.0, dv("polarDeg", float(POLAR_DEG)), 0.5, 1))
                s3.addWidget(QLabel("deg x"))
                s3.addWidget(spin("polarPx", 1, 15, dv("polarPx", POLAR_PX), 1, 0))
                s3.addWidget(QLabel("px"))
                pop = QComboBox()                       # CHANGES 282: dark legs / bright legs / both
                pop.addItems(POLAR_OPS)
                pop.setCurrentText(dv("polarOp", POLAR_OPS[0]))
                pop.currentIndexChanged.connect(lambda _: self.redraw(recompute=True))
                w["polarOp"] = pop
                s3.addWidget(readable(pop))
                s3.addWidget(QLabel("   "))
                s3.addWidget(check("chan1Open", "Channel 1: open in the sector", dv("chan1Open", True)))   # CHANGES 270
                s3.addWidget(spin("chan1OpenK", 1, 15, dv("chan1OpenK", 3), 1, 0))
                s3.addWidget(QLabel("   After A9:"))
                s3.addWidget(check("p1Open", "open", dv("p1Open", True)))
                s3.addWidget(spin("p1OpenK", 1, 15, dv("p1OpenK", P1_OPEN), 1, 0))
                s3.addWidget(check("p1Small", "   drop blobs under", dv("p1Small", False)))   # CHANGES 275: off
                s3.addWidget(spin("p1Share", 0.0, 1.0, dv("p1Share", P1_SHARE), 0.05, 2))
                s3.addWidget(QLabel("x the largest"))
                # CHANGES 270: the edge-skirt step commented out
                # s3.addWidget(check("p1Edge", "   drop edge skirts, depth <", dv("p1Edge", True)))
                # s3.addWidget(spin("p1Depth", 1, 30, dv("p1Depth", P1_DEPTH), 1, 0))
                # s3.addWidget(QLabel("px"))
                s3.addWidget(check("p1Dilate", "   last open", dv("p1Dilate", True)))     # CHANGES 272: was dilate
                s3.addWidget(spin("p1DilateK", 1, 15, dv("p1DilateK", P1_DILATE), 1, 0))
                s3.addStretch(1)
                g.addWidget(sw3, row0 + 4, 0, 1, -1)
            if tag == "B":                      # B: outline + from px .. outline + to px; the open first (CHANGES 241)
                op = QWidget()
                ol = QHBoxLayout(op)
                ol.setContentsMargins(0, 0, 0, 0)
                ol.addWidget(check("rgbGamma", "Colour gamma first", dv("rgbGamma", True)))     # CHANGES 254
                ol.addWidget(spin("rgbGammaV", 0.1, 5.0, dv("rgbGammaV", RGB_GAMMA), 0.1, 2))
                ol.addWidget(check("open", "Open Otsu 1, kernel", dv("open", True)))
                ol.addWidget(spin("openK", 1, 25, dv("openK", OPEN_KERNEL)))
                ol.addWidget(QLabel("Gamma pivot x mean"))
                ol.addWidget(spin("pivotF", 0.1, 5.0, dv("pivotF", GAMMA_PIVOT_FACTOR), 0.1, 2))
                ol.addWidget(check("redo", "Otsu 1 over", dv("redo", True)))         # CHANGES 247
                ol.addWidget(spin("redoShare", 0.01, 1.0, dv("redoShare", REDO_SHARE), 0.05, 2))
                ol.addWidget(QLabel("of the region -> once more at"))
                ol.addWidget(spin("redoThr", 0, 255, dv("redoThr", REDO_THRESHOLD)))
                ol.addStretch(1)
                g.addWidget(op, row0 + 2, 0, 1, -1)    # CHANGES 243: own row, so the value columns keep their width
                ft = QWidget()
                fl = QHBoxLayout(ft)
                fl.setContentsMargins(0, 0, 0, 0)
                fl.addWidget(QLabel("Region B: from px past outline"))
                fl.addWidget(spin("from", 0, 20, dv("frm", 0)))        # 0 = on the scallop outline (CHANGES 241; was 1)
                om = QComboBox()                                        # CHANGES 260: the outer edge
                om.addItems(OUTER_METHODS)
                om.setCurrentText(dv("outerMethod", OUTER_METHODS[0]))
                om.currentTextChanged.connect(lambda _: self.redraw(recompute=True))
                w["outerMethod"] = om
                fl.addWidget(QLabel("out to"))
                fl.addWidget(readable(om))
                for key, lab, val in (("outN", "N", OUTER_N), ("outE", "E", OUTER_E), ("outW", "W", OUTER_W), ("outS", "S", OUTER_S)):
                    fl.addWidget(QLabel(lab))
                    fl.addWidget(spin(key, 0, 80, dv(key, val)))
                fl.addWidget(QLabel("| or past outline"))
                fl.addWidget(spin("to", 5, 80, dv("to", 30)))
                fl.addStretch(1)
                g.addWidget(ft, row0 + 3, 0, 1, -1)     # CHANGES 260: own row (rows 4 - 7 for B)
            C = 3                               # first column of the channel values
            for k in (1, 2):
                r = row0 + k - 1
                src = QComboBox()
                src.addItems(SOURCES)
                src.setCurrentText(dv(f"src{k}", sources[k - 1]))
                src.currentIndexChanged.connect(lambda _: self.redraw(recompute=True))
                w[f"src{k}"] = src
                g.addWidget(QLabel(f"Channel {k}"), r, C)
                g.addWidget(readable(src), r, C + 1)
                g.addWidget(check(f"bil{k}", "Bilateral", dv(f"bil{k}", A_BILATERAL[k] if tag == "A" else DEFAULTS[f"bil{k}"])), r, C + 2)
                g.addWidget(QLabel("d"), r, C + 3)
                g.addWidget(spin(f"d{k}", -1, 25, dv(f"d{k}", DEFAULTS[f"d{k}"])), r, C + 4)
                g.addWidget(QLabel("sigmaColor"), r, C + 5)
                g.addWidget(spin(f"sc{k}", 1, 300, dv(f"sc{k}", DEFAULTS[f"sc{k}"]), 5, 1), r, C + 6)
                g.addWidget(QLabel("sigmaSpace"), r, C + 7)
                g.addWidget(spin(f"ss{k}", 1, 300, dv(f"ss{k}", DEFAULTS[f"ss{k}"]), 5, 1), r, C + 8)
                g.addWidget(QLabel("Otsu %"), r, C + 9)
                g.addWidget(spin(f"pct{k}", 50, 300, dv(f"pct{k}", DEFAULTS[f"pct{k}"]), 0.05, 2), r, C + 10)
                g.addWidget(QLabel("Otsu min"), r, C + 11)
                g.addWidget(spin(f"min{k}", 0, 255, dv(f"min{k}", OTSU_MIN[tag][k - 1])), r, C + 12)
                g.addWidget(QLabel("Absolute"), r, C + 13)        # CHANGES 242: > 0 = this threshold, Otsu / % / min not used
                g.addWidget(spin(f"abs{k}", 0, 255, dv(f"abs{k}", 0)), r, C + 14)
                g.addWidget(check(f"and{k}", f"Mask {k} in AND", dv(f"and{k}", (True if tag == "B" else and1) if k == 1 else True)), r, C + 15)
                if tag == "B" and k == 1:               # CHANGES 243: B's step 1 is grey -> gamma -> Otsu -> open
                    for key in ("src1", "bil1", "d1", "sc1", "ss1"):
                        w[key].setEnabled(False)
                        w[key].setToolTip("Not used: region B's step 1 is grey -> relative gamma -> Otsu -> open")

        def regionBoxNoColour(self, g, row, tag, title):
            """CHANGES 284: one row per region with this window's values."""
            w = self.widgets[tag]
            d = NC[tag]

            def spin(key, low, high, value, step=1.0, dec=0):
                s = QDoubleSpinBox() if dec else QSpinBox()
                if dec:
                    s.setDecimals(dec)
                s.setRange(low, high)
                s.setSingleStep(step)
                s.setValue(value)
                s.valueChanged.connect(lambda _: self.redraw(recompute=True))
                w[key] = s
                return readable(s)

            rw = QWidget()
            rl = QHBoxLayout(rw)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.addWidget(QLabel(f"<b>{title}</b>"))
            rl.addWidget(QLabel("Sector +- deg"))
            rl.addWidget(spin("sector", 10, 120, d["sector"]))
            if tag == "A":                      # CHANGES 285: the kernels over the washer from drop-downs of odd sizes
                for lab, key, val in (("   close: length", "closeL", d["closeL"]), ("height", "closeH", d["closeH"]),
                                      ("   open: length", "openL", d["openL"]), ("height", "openH", d["openH"])):
                    rl.addWidget(QLabel(lab))
                    cb = QComboBox()
                    cb.addItems([str(k) for k in ODD_SIZES])
                    cb.setCurrentText(str(val))
                    cb.currentIndexChanged.connect(lambda _: self.redraw(recompute=True))
                    w[key] = cb
                    self.unlocked.add(cb)           # always changeable, so a kernel can be changed and re-run
                    rl.addWidget(readable(cb))
            else:
                rl.addWidget(QLabel("   from px past outline"))
                rl.addWidget(spin("from", 0, 20, d["frm"]))
                om = QComboBox()
                om.addItems(OUTER_METHODS)
                om.setCurrentText(OUTER_METHODS[0])
                om.currentTextChanged.connect(lambda _: self.redraw(recompute=True))
                w["outerMethod"] = om
                rl.addWidget(QLabel("out to"))
                rl.addWidget(readable(om))
                for key, lab, val in (("outN", "N", OUTER_N), ("outE", "E", OUTER_E), ("outW", "W", OUTER_W), ("outS", "S", OUTER_S)):
                    rl.addWidget(QLabel(lab))
                    rl.addWidget(spin(key, 0, 80, val))
                rl.addWidget(QLabel("| or past outline"))
                rl.addWidget(spin("to", 5, 80, d["to"]))
            rl.addWidget(QLabel("   bilateral d"))
            rl.addWidget(spin("d", 1, 25, d["d"]))
            rl.addWidget(QLabel("sigmaColor"))
            rl.addWidget(spin("sc", 1, 300, d["sc"], 5, 1))
            rl.addWidget(QLabel("sigmaSpace"))
            rl.addWidget(spin("ss", 1, 300, d["ss"], 5, 1))
            rl.addWidget(QLabel("   Otsu %"))
            rl.addWidget(spin("pct", 10, 300, d["pct"], 1, 1))
            rl.addStretch(1)
            g.addWidget(rw, row, 0, 1, -1)
            if tag == "A":                              # CHANGES 287: the method and the edges' values, a second row
                rw2 = QWidget()
                r2 = QHBoxLayout(rw2)
                r2.setContentsMargins(0, 0, 0, 0)

                def combo(key, items, value, unlocked=False):
                    cb = QComboBox()
                    cb.addItems([str(x) for x in items])
                    cb.setCurrentText(str(value))
                    cb.currentIndexChanged.connect(lambda _: self.redraw(recompute=True))
                    w[key] = cb
                    if unlocked:
                        self.unlocked.add(cb)
                    return readable(cb)

                r2.addWidget(QLabel("      method"))
                r2.addWidget(combo("method", A_METHODS, d["method"], True))
                r2.addWidget(QLabel("   edges: bilateral d"))
                r2.addWidget(spin("eD", 1, 25, d["eD"]))
                r2.addWidget(QLabel("sigmaColor"))
                r2.addWidget(spin("eSc", 1, 300, d["eSc"], 5, 1))
                r2.addWidget(QLabel("sigmaSpace"))
                r2.addWidget(spin("eSs", 1, 300, d["eSs"], 5, 1))
                r2.addWidget(QLabel("   edges"))
                r2.addWidget(combo("edgeType", EDGE_TYPES, d["edgeType"], True))
                r2.addWidget(QLabel("   close: length"))
                r2.addWidget(combo("eCloseL", ODD_SIZES, d["eCloseL"], True))
                r2.addWidget(QLabel("height"))
                r2.addWidget(combo("eCloseH", ODD_SIZES, d["eCloseH"], True))
                r2.addWidget(QLabel("(Otsu % and the intensity method's values: the row above)"))
                r2.addStretch(1)
                g.addWidget(rw2, row + 1, 0, 1, -1)
                rw3 = QWidget()                         # CHANGES 293: the GUI pipeline's values
                r3 = QHBoxLayout(rw3)
                r3.setContentsMargins(0, 0, 0, 0)
                r3.addWidget(QLabel("      GUI pipeline: bilateral d"))
                for lab, key, lo, hi, st, dec in (("", "gD", 1, 25, 2, 0), ("sigmaColor", "gSc", 1, 300, 5, 1), ("sigmaSpace", "gSs", 1, 300, 5, 1),
                                                  ("   contrast sx", "gSx", 2, 100, 1, 0), ("sy", "gSy", 2, 100, 1, 0),
                                                  ("mindiff", "gMindiff", 1, 255, 5, 0), ("   unsharp halfwidth", "gHalfwidth", 1, 50, 1, 0),
                                                  ("fract", "gFract", 0.0, 20.0, 0.5, 1), ("   Otsu block height", "gBlockH", 3, 400, 2, 0),
                                                  ("width (0 = picture / 12)", "gBlockW", 0, 1280, 2, 0),
                                                  ("Otsu %", "gOtsuPct", 10, 200, 5, 0),
                                                  ("   outer-edge depth", "gRimDepth", 0, 60, 1, 0),
                                                  ("   dots up to", "gDotMax", 1, 31, 2, 0)):
                    if lab:
                        r3.addWidget(QLabel(lab))
                    r3.addWidget(spin(key, lo, hi, d[key], st, dec))
                r3.addWidget(combo("gRimMode", RIM_MODES, d["gRimMode"], True))      # CHANGES 296
                r3.addWidget(QLabel("px   mask"))
                r3.addWidget(combo("gPolarity", GUI_POLARITIES, d["gPolarity"], True))
                r3.addStretch(1)
                g.addWidget(rw3, row + 2, 0, 1, -1)

        def phaseRows(self, g):
            """CHANGES 298: phase 1 (fixed steps, Otsu %), its continuation (Step A / Step B and the MobileSAM + YOLO
            values), phase 2 (fixed steps, Otsu %), the join (kernel) - one below the other."""
            a, b = NC["A"], NC["B"]

            def line(row, *wdgs):
                rw = QWidget()
                rl = QHBoxLayout(rw)
                rl.setContentsMargins(0, 0, 0, 0)
                for x in wdgs:
                    rl.addWidget(QLabel(x) if isinstance(x, str) else x)
                rl.addStretch(1)
                g.addWidget(rw, row, 0, 1, -1)

            def pct(tag, key, value, lo=10, hi=300, step=5):
                sp = QSpinBox()
                sp.setRange(lo, hi)
                sp.setSingleStep(step)
                sp.setValue(int(value))
                sp.valueChanged.connect(lambda _: self.redraw(recompute=True))
                self.widgets[tag][key] = sp
                return readable(sp)

            line(0, f"<b>Phase 1 - split pin washer (A, {2 * a['sector']} deg)</b>:  bilateral {a['gD']} / {a['gSc']:g} / {a['gSs']:g}"
                    f"  ->  contrast norm {a['gSx']} / {a['gSy']} / {a['gMindiff']}  ->  unsharp {a['gHalfwidth']} / {a['gFract']:g}"
                    f"  ->  Otsu local block {a['gBlockH']} x picture / 12  at", pct("A", "gOtsuPct", a["gOtsuPct"]),
                 f"% of Otsu  ->  black dots up to {a['gDotMax']} px removed  ->  black at the outer and inner edges less than",
                 pct("A", "gRimDepth", a["gRimDepth"], 0, 15, 1), "px deep removed  ->  black = seams")
            self.contA = QRadioButton("Step A - legs from the seams (3 x 1 dilate along the angle, gaps up to %d px filled)" % LEG_GAP)
            self.contB = QRadioButton("Step B - MobileSAM + YOLO on (grey + seams) / 2, bilateral %d / %g / %g" % SAMIN_BIL)
            self.contA.setChecked(True)
            self.contGroup = QButtonGroup(self)
            for rb in (self.contA, self.contB):
                self.contGroup.addButton(rb)
            self.contA.toggled.connect(lambda _: self.redraw(recompute=True))
            line(1, "      then:", self.contA, "   ", self.contB)
            self.samRow(g, 2)                           # rows 2 - 3: the MobileSAM + YOLO values (used by Step B)
            line(4, f"<b>Phase 2 - plate washer / seal (B)</b>:  grey  ->  bilateral {b['d']} / {b['sc']:g} / {b['ss']:g} "
                    f"(region B's pixels only)  ->  Otsu, bright = 1, at", pct("B", "pct", b["pct"]), f"% of Otsu (at least {b['minThr']})  ->  bright at the inner "
                    "and outer edges less than", pct("B", "edgeDepth", b["edgeDepth"], 0, 15, 1), "px deep removed")
            self.joinKernel = QComboBox()
            self.joinKernel.addItems([str(k) for k in ODD_SIZES[:8]])
            self.joinKernel.setCurrentText(str(JOIN_KERNEL))
            self.joinKernel.currentIndexChanged.connect(lambda _: self.redraw())
            line(5, "<b>Join A and B</b>:  a white copy, the masks of A and B black, open with a kernel of",
                 readable(self.joinKernel), "x the same px (on white: a closing of the black)")

        def joinK(self):
            """CHANGES 298: the join's kernel (px)."""
            return int(self.joinKernel.currentText())

        def samRow(self, g, row):
            """CHANGES 290, 291: the MobileSAM + YOLO values (defaults SAM_NC), two rows;
            used when "MobileSAM + YOLO" is ticked; always changeable (not locked)."""
            w, u = self.widgets["S"], SAM_NC

            def add(lay, key, wdg, sig):
                sig.connect(lambda *_: self.redraw(recompute=True) if self.contB.isChecked() else None)
                w[key] = wdg
                self.unlocked.add(wdg)
                lay.addWidget(readable(wdg) if not isinstance(wdg, QCheckBox) else wdg)

            def spin(lay, label, key, lo, hi, step, dec):
                lay.addWidget(QLabel(label))
                sp = QDoubleSpinBox() if dec else QSpinBox()
                if dec:
                    sp.setDecimals(dec)
                sp.setRange(lo, hi)
                sp.setSingleStep(step)
                sp.setValue(u[key])
                add(lay, key, sp, sp.valueChanged)

            def check(lay, label, key):
                c = QCheckBox(label)
                c.setChecked(bool(u[key]))
                add(lay, key, c, c.stateChanged)

            rows = []
            for k in range(3):                          # CHANGES 292: a third row - the picture given to SAM
                rw = QWidget()
                rl = QHBoxLayout(rw)
                rl.setContentsMargins(0, 0, 0, 0)
                rows.append((rw, rl))
            r1, r2 = rows[0][1], rows[1][1]
            r1.addWidget(QLabel("            Step B  MobileSAM:  mode"))
            mode = QComboBox()
            mode.addItems(SAM_MODES)
            mode.setCurrentText(u["samMode"])
            add(r1, "samMode", mode, mode.currentIndexChanged)
            spin(r1, "grid px", "samGrid", 1, 30, 1, 0)
            spin(r1, "pred_iou_thresh", "samIou", 0.0, 1.0, 0.05, 2)
            spin(r1, "stability_score_thresh", "samStab", 0.0, 1.0, 0.05, 2)
            spin(r1, "min_mask_region_area", "samMinRegion", 0, 5000, 5, 0)
            check(r1, "box NMS", "samUseNms")
            spin(r1, "box_nms_thresh", "samBoxNms", 0.05, 1.0, 0.05, 2)
            spin(r1, "mask min px", "samMinA", 1, 5000, 5, 0)
            spin(r1, "max px", "samMaxA", 1, 20000, 5, 0)
            spin(r1, "max share of region", "samShare", 0.05, 1.0, 0.05, 2)
            r1.addStretch(1)
            r2.addWidget(QLabel("            Step B  YOLO:  conf"))
            spin(r2, "", "samConf", 0.01, 0.9, 0.01, 2)
            spin(r2, "iou (NMS)", "yoloIou", 0.05, 1.0, 0.05, 2)
            spin(r2, "max_det", "yoloMaxDet", 1, 5000, 50, 0)
            check(r2, "retina_masks", "yoloRetina")
            spin(r2, "min overlap px", "yoloOverlap", 1, 20000, 10, 0)
            r2.addStretch(1)
            g.addWidget(rows[0][0], row, 0, 1, -1)    # CHANGES 298: the third row (CHANGES 292's picture for SAM) gone
            g.addWidget(rows[1][0], row + 1, 0, 1, -1)

        def params(self, tag):
            # CHANGES 298: the fixed values, then the few shown in the window
            p = dict(NC[tag]) if tag in NC else dict(SAM_NC)
            if tag == "B":
                p.update(outerMethod=OUTER_METHODS[0], outN=OUTER_N, outE=OUTER_E, outW=OUTER_W, outS=OUTER_S)
                p["from"] = p["frm"]
            for k, wdg in self.widgets[tag].items():
                if isinstance(wdg, QComboBox):
                    p[k] = wdg.currentText()
                elif isinstance(wdg, QCheckBox):
                    p[k] = wdg.isChecked()
                else:
                    p[k] = wdg.value()
            if tag == "A":                              # CHANGES 298: the continuation chosen
                p["method"] = A_METHODS[2]
                p["cont"] = CONT_STEPS[0] if self.contA.isChecked() else CONT_STEPS[1]
                p["sam"] = p["cont"] == CONT_STEPS[1]
            return p

        def chooseFolder(self):
            chosen = QFileDialog.getExistingDirectory(self, "Folder of split pin pictures", str(HERE))
            if chosen:
                self.setFolder(pathlib.Path(chosen))

        def setFolder(self, folder):
            self.items = picturesIn(folder)
            self.pictureBox.blockSignals(True)
            self.pictureBox.clear()
            self.pictureBox.addItems([f"{lab or '-'}  {p.name}" for p, lab in self.items])
            self.pictureBox.blockSignals(False)
            self.status.setText(f"{len(self.items)} pictures in {folder}")
            if self.items:
                self.load()

        def load(self):
            i = self.pictureBox.currentIndex()
            if self.busy or not (0 <= i < len(self.items)):
                return
            self.busy = True
            self.nextButton.setEnabled(False)
            p, lab = self.items[i]
            self.status.setText(f"{p.name}: holes, washer, outline, head ...")
            threading.Thread(target=self._load, args=(p, lab, self.model.currentText()), daemon=True).start()

        def _load(self, p, lab, model):
            try:
                if self.models is None:
                    self.bridge.status.emit("Loading the hole finder and MobileSAM ...")
                    self.models = S.setUp()[:3]
                tr = time.perf_counter()
                im = cv2.imread(str(p))                     # CHANGES 262: the read is not processing time
                t0 = time.perf_counter()
                geo = geometry(p, lab, model, self.models, im=im)
                geo["tLoad"] = time.perf_counter() - t0     # CHANGES 254: holes, washer outline, inner edge, scallops, head
                geo["tRead"] = t0 - tr
                self.bridge.loaded.emit(geo)
            except Exception as e:
                traceback.print_exc()
                self.bridge.loaded.emit(dict(name=p.name, label=lab, im=None, note=f"exception: {e}"))

        def onLoaded(self, geo):
            self.busy = False
            self.nextButton.setEnabled(True)
            self.geo = geo
            self.res = None
            self.procTime = None
            self.status.setText(f"{geo['name']} ({geo['label'] or '-'}) {geo['note']}")
            if not self.folderRun:
                if self.runAllAfterLoad:                # CHANGES 300: "Load next Picture and Run all"
                    self.runAllAfterLoad = False
                    self.goto(len(self.sequence()) - 1)
                else:
                    self.goto(0)
                return
            self.goto(len(self.sequence()) - 1)         # CHANGES 262: Process folder - straight to the full mask
            a = getattr(self, "assess", None) if geo.get("crop") is not None else None     # CHANGES 303: the verdict
            self.folderTimes.append((geo["name"], self.procTime, geo.get("note", "") + ("" if a is None else (" OK" if a["ok"] else " NOT OK: " + "; ".join(a["reasons"])))))
            self.status.setText(f"Process folder: {len(self.folderTimes)} of {self.pictureBox.count()} - {geo['name']}"
                                + (f" {self.procTime:.2f} s" if self.procTime is not None else f" {geo.get('note', '')}"))
            QTimer.singleShot(int(self.folderGap.value() * 1000), self.folderNext)

        def loadNextRunAll(self):
            """CHANGES 300: the next picture of the list, then every step (as Run all) once it is loaded."""
            i = self.pictureBox.currentIndex()
            if self.busy or i + 1 >= self.pictureBox.count():
                self.status.setText("last picture" if i + 1 >= self.pictureBox.count() else "still loading")
                return
            self.runAllAfterLoad = True
            self.pictureBox.setCurrentIndex(i + 1)         # starts the load; onLoaded runs every step

        def processFolder(self):
            """CHANGES 262: the pictures of the list one after the other, each to its last step, folderGap s apart;
            clicked again = stop after the picture in hand."""
            if self.folderRun:
                self.folderRun = False
                self.folderButton.setText("Process folder")
                self.folderSummary(stopped=True)
                return
            if self.busy or not self.items:
                return
            self.folderRun, self.folderTimes = True, []
            self.folderButton.setText("Stop")
            if self.pictureBox.currentIndex() == 0:
                self.load()
            else:
                self.pictureBox.setCurrentIndex(0)              # its signal loads the picture

        def folderNext(self):
            if not self.folderRun:
                return
            i = self.pictureBox.currentIndex() + 1
            if i < self.pictureBox.count():
                self.pictureBox.setCurrentIndex(i)
                return
            self.folderRun = False
            self.folderButton.setText("Process folder")
            self.folderSummary()

        def folderSummary(self, stopped=False):
            ts = [t for _, t, _ in self.folderTimes if t is not None]
            lines = [f"PROCESS FOLDER{' (stopped)' if stopped else ''}: {len(self.folderTimes)} pictures, {len(ts)} processed "
                     "(time from the picture read to the full mask shown)"]
            lines += [f"   {n}: " + (f"{t:.2f} s {note}" if t is not None else f"not processed - {note}") for n, t, note in self.folderTimes]
            if ts:
                lines.append(f"   mean {np.mean(ts):.2f} s, median {np.median(ts):.2f} s, min {min(ts):.2f} s, max {max(ts):.2f} s; "
                             f"over 1.5 s: {sum(t > 1.5 for t in ts)}, over 2 s: {sum(t > 2.0 for t in ts)}")
            print("\n".join(lines), flush=True)
            self.text.appendPlainText("\n" + "\n".join(lines))
            self.status.setText(lines[0] + (f"; mean {np.mean(ts):.2f} s, max {max(ts):.2f} s" if ts else ""))

        def compute(self):
            geo = self.geo
            t0 = time.perf_counter()
            pa, pb = self.params("A"), self.params("B")
            geo["rInnerUsed"], geo["innerNote"] = geo["rInner"], "ring's inner edge"     # CHANGES 254
            geo["innerCentre"] = geo["centroid"]
            prof = geo.get("innerProfile")
            method = self.innerMethod.currentText()
            rp = geo.get("runProfile") or {}
            if method == "longest bright run" and "runs" in rp:          # CHANGES 255
                d0, d1 = int(self.innerRun["from"].value()), int(self.innerRun["to"].value())
                d0, d1 = min(d0, d1), max(d0, d1)
                ds, runs = rp["d"][d0:d1 + 1], rp["runs"][d0:d1 + 1]
                drops = runs[:-1] - runs[1:]                    # from each perimeter to the next one inward
                prof_txt = ", ".join(f"d {d} r {rp['rMax'] - d:.1f}: {v:.2f}" for d, v in zip(ds, runs))
                if len(drops) and drops.max() >= self.innerRun["drop"].value():
                    k = int(np.argmax(drops))
                    geo["rInnerUsed"] = float(rp["rMax"] - ds[k])
                    geo["innerCentre"] = (rp["cx"], rp["cy"])
                    geo["innerNote"] = (f"longest bright run: drop {drops[k]:.2f} from d {ds[k]} to d {ds[k + 1]} -> edge d {ds[k]} = "
                                        f"r {geo['rInnerUsed']:.1f} round the scallops' centroid (outermost r {rp['rMax']:.1f}); {prof_txt}")
                else:
                    geo["innerNote"] = (f"longest bright run: no drop of {self.innerRun['drop'].value():.2f} between d {d0} and {d1} "
                                        f"(largest {drops.max() if len(drops) else 0:.2f}); ring's edge r {geo['rInner']:.1f} kept; {prof_txt}")
            elif method == "bright share" and self.innerBox.isChecked() and prof is not None:
                radii, shares, thr = prof
                ok = np.flatnonzero(shares >= self.innerShare.value())
                if len(ok):
                    geo["rInnerUsed"] = float(radii[ok[0]])
                    geo["innerNote"] = (f"{shares[ok[0]]:.2f} of the circle bright (grey > {thr:.0f}) at r {radii[ok[0]]:.1f} "
                                        f"(ring's edge r {geo['rInner']:.1f}, {shares[0]:.2f} bright)")
                else:
                    geo["innerNote"] = (f"no circle within {INNER_SEARCH_PX:.0f} px reaches {self.innerShare.value():.2f} bright "
                                        f"(best {shares.max():.2f}); ring's edge r {geo['rInner']:.1f} kept")
            hk = (pa["gOtsuPct"], pa["gRimDepth"], PIN_SIDE["side"], round(geo["rInnerUsed"], 2))   # CHANGES 301
            if geo.get("headOvalKey") != hk:
                geo.setdefault("headRule", geo["head"])
                try:
                    ho = headV3(geo, pa)                                                # CHANGES 319
                    geo["head"], geo["axis"] = ho, (ho["end"] + 180) % 360
                except Exception as e:
                    traceback.print_exc()
                    geo["head"] = noHead(geo, geo["headRule"].get("how", "") + f" (head search failed: {e}) - no head (NOT OK)")
                geo["headOvalKey"] = hk
            regA, _ = regions(geo, pa["sector"], 0, 0)
            outer = ((pb["outN"], pb["outE"], pb["outW"], pb["outS"]) if pb["outerMethod"] == OUTER_METHODS[0] else None)
            _, regB = regions(geo, pb["sector"], pb["from"], pb["to"], outer)       # CHANGES 260
            self._t0steps = t0
            samFn = None
            if pa["cont"] == CONT_STEPS[1]:             # CHANGES 298: Step B - MobileSAM + YOLO on the picture from the seams
                u = self.params("S")
                cfg = dict(mode=u["samMode"], grid=int(u["samGrid"]), yoloConf=u["samConf"], yoloIou=u["yoloIou"],
                           yoloMaxDet=int(u["yoloMaxDet"]), yoloRetina=u["yoloRetina"], iouMin=u["samIou"], stabMin=u["samStab"],
                           minRegion=int(u["samMinRegion"]), minArea=int(u["samMinA"]), maxArea=int(u["samMaxA"]),
                           maxShare=u["samShare"], boxNms=u["samBoxNms"], useNms=u["samUseNms"], yoloOverlap=int(u["yoloOverlap"]))

                def samFn(bgr):
                    if self.models is None:
                        return [], {}
                    try:
                        key = ("stepB", geo["name"], round(geo["rInnerUsed"], 2), tuple(np.round(geo["innerCentre"], 2)),
                               pa["gOtsuPct"]) + tuple(sorted(u.items()))
                        return samMasks(bgr, regA, self.models[0], S.yoloModel() if cfg["mode"] != SAM_MODES[0] else None,
                                        cfg, key, centre=geo["cc"])
                    except Exception as e:
                        traceback.print_exc()
                        return [], dict(points=0, boxes=0, raw=0, kept=0, note=f"failed: {e}")
            samRes = None
            if False:                                   # CHANGES 284 - 297's MobileSAM before the steps (not used since 298)                               # the FluorescentBlue window's MobileSAM / YOLO defaults
                if self.models is None:
                    samRes = ([], {})
                else:
                    u = self.params("S")                # CHANGES 290: the window's MobileSAM / YOLO row (was UD["A"])
                    cfg = dict(mode=u["samMode"], grid=int(u["samGrid"]), yoloConf=u["samConf"], yoloIou=u["yoloIou"],
                               yoloMaxDet=int(u["yoloMaxDet"]), yoloRetina=u["yoloRetina"], iouMin=u["samIou"], stabMin=u["samStab"],
                               minRegion=int(u["samMinRegion"]), minArea=int(u["samMinA"]), maxArea=int(u["samMaxA"]),
                               maxShare=u["samShare"], boxNms=u["samBoxNms"], useNms=u["samUseNms"], yoloOverlap=int(u["yoloOverlap"]))
                    try:
                        # CHANGES 292: a copy of region A - bilateral, unsharp, bilateral (each from region A's pixels only)
                        pre1 = maskedBilateralColour(geo["crop"], regA, int(u["pre1D"]), float(u["pre1Sc"]), float(u["pre1Ss"]))
                        pre2 = maskedUnsharpColour(pre1, regA, float(u["usSigma"]), float(u["usAmount"]))
                        pre3 = maskedBilateralColour(pre2, regA, int(u["pre2D"]), float(u["pre2Sc"]), float(u["pre2Ss"]))
                        pa["samPre"] = dict(spre1=pre1, sunsharp=pre2, spre2=pre3)
                        pa["samPreValues"] = u
                        key = (geo["name"], pa["sector"], round(geo["rInnerUsed"], 2), tuple(np.round(geo["innerCentre"], 2))) + tuple(sorted(u.items()))
                        samRes = samMasks(pre3, regA, self.models[0], S.yoloModel() if cfg["mode"] != SAM_MODES[0] else None,
                                          cfg, key, centre=geo["cc"])
                    except Exception as e:
                        traceback.print_exc()
                        samRes = ([], dict(points=0, boxes=0, raw=0, kept=0, note=f"failed: {e}"))
            self.res = dict(A=runA(geo, regA, pa, samRes, samFn=samFn), B=runB(geo["crop"], regB, pb, geo), pa=pa, pb=pb)
            self.tSteps = time.perf_counter() - t0          # CHANGES 254: the steps' time (MobileSAM included unless cached)

        def applyLock(self):
            """CHANGES 261: "Allow changing defaults" unticked -> the value and choice boxes cannot be changed."""
            on = not self.allowChange.isChecked()
            self.lock.on = on
            for wdg in self.locked:
                if isinstance(wdg, QAbstractSpinBox):
                    wdg.setReadOnly(on)
                    wdg.setButtonSymbols(QAbstractSpinBox.NoButtons if on else QAbstractSpinBox.UpDownArrows)
                wdg.setFocusPolicy(Qt.NoFocus if on else Qt.StrongFocus)

        def _postToggled(self, _=None):
            """CHANGES 257: unticked while P1 / P2 is shown -> back to the result step."""
            self.step = min(self.step, len(self.sequence()) - 1)
            self.redraw(recompute=True)

        def sequence(self):
            """[(region, step key)] for A, then B, then ("R", "result") - CHANGES 241."""
            seq = ([("H", k) for k in H_STEPS]                                 # CHANGES 315: the head steps first
                   + [("A", k) for k in STEPS["A"]] + [("B", k) for k in STEPS["B"]] + [("R", "result")])
            if self.postBox.isChecked():                # CHANGES 257: the two steps after the result
                seq += [("P", "binary"), ("P", "components"), ("P", "overlay")]
            return seq

        def goto(self, step, direction=0):
            """Go to step; Next (+1) / Back (-1) pass over the steps of a mask out of the AND and the open when off."""
            if self.geo is None:
                return
            seq = self.sequence()
            step = int(np.clip(step, 0, len(seq) - 1))
            if direction:
                p = {"A": self.params("A"), "B": self.params("B")}
                while 0 <= step < len(seq) and seq[step][0] in ("A", "B") and stepSkipped(seq[step][0], seq[step][1], p[seq[step][0]]):
                    step += direction
                step = int(np.clip(step, 0, len(seq) - 1))
            self.step = step
            self.redraw(recompute=True)

        def setBorders(self, geo):
            """CHANGES 285: (a) the holding panel red when no washer was found (the picture stopped before the washer's
            outline and regions: holes / washer outline / scallop pattern / inner edge not found), else green; (b) the
            2nd, 3rd and 4th pictures green when a split pin head was found, else red (CHANGES 286; no washer = no head
            search = red)."""
            washer = geo is not None and geo.get("crop") is not None
            head = washer and bool((geo.get("head") or {}).get("found"))
            self.panels.setStyleSheet("QFrame#panels { border: 4px solid %s; }" % ("green" if washer else "red"))
            for pic in self.pics[1:]:
                pic.setBorder("green" if head else "red")      # CHANGES 286: head found = green

        def redraw(self, recompute=False):
            geo = self.geo
            if geo is None:
                return
            self.setBorders(geo)                        # CHANGES 285
            if geo.get("crop") is None:
                for pic in self.pics:
                    pic.show_(None)
                if geo.get("im") is not None:
                    self.pics[0].show_(geo["im"])
                self.assess = assessOK(None, None)      # CHANGES 303: no washer = NOT OK
                self.resultCaption.setText("NOT OK - no split pin washer")
                self.resultCaption.setStyleSheet("QLabel { font-weight: bold; color: white; background: red; }")
                if getattr(self, "soundKey", None) != (geo.get("name"), False):
                    self.soundKey = (geo.get("name"), False)
                    self.soundHow = verdictSound(False)
                self.text.setPlainText(geo["note"] + "\nASSESSMENT: NOT OK - no split pin washer")
                return
            if recompute or self.res is None:
                self.compute()
                self.setBorders(geo)                    # CHANGES 301: the head is found in compute()
            crop = geo["crop"]
            orig = crop.copy()
            if self.outlinesBox.isChecked():
                outlines(orig, geo)
            self.pics[0].show_(outlinePlot(geo) if self.polarBox.isChecked() else view(orig, geo))   # CHANGES 277
            seq = self.sequence()
            tagNow, keyNow = seq[self.step]
            nH, nA, nB = len(H_STEPS), len(STEPS["A"]), len(STEPS["B"])
            sA = self.step - nH if tagNow == "A" else (nA - 1 if tagNow in ("B", "R", "P") else -1)   # CHANGES 315: H first
            sB = self.step - nH - nA if tagNow == "B" else (nB - 1 if tagNow in ("R", "P") else -1)
            atResult = tagNow in ("R", "P")
            if tagNow == "H":                           # CHANGES 318: the head step in the FIRST picture
                self.pics[0].show_(view(headStepPicture(geo, keyNow), geo))
                self.pics[1].show_(view(crop, geo))
                self.pics[2].show_(view(crop, geo))
            else:
                if geo["head"].get("found") and geo["head"].get("oval") is not None and not self.polarBox.isChecked():
                    o0 = orig.copy()                    # CHANGES 318 step 17: the head, thick green, on the first picture
                    _drawOval(o0, geo["head"]["oval"], (0, 200, 0), HEAD3_GREEN_PX)
                    self.pics[0].show_(view(o0, geo))
                picA = stepPicture(crop, self.res["A"], STEPS["A"][sA], self.res["pa"])     # CHANGES 284: the strip unzoomed
                self.pics[1].show_(picA if STEPS["A"][sA] in STRIP_KEYS and "strip" in self.res["A"] else view(picA, geo))
                self.pics[2].show_(view(stepPicture(crop, self.res["B"], STEPS["B"][sB], self.res["pb"]) if sB >= 0 else crop, geo))
            tRes0 = time.perf_counter()
            if atResult:
                mA, mB = self.res["A"]["mask3"], self.res["B"]["mask3"]
                red = mA | mB
                self.redBefore = int(red.sum())
                self.bridgeInfo = None
                bridgeMask = np.zeros_like(red)
                if self.bridgeBox.isChecked():
                    past = radialPastOutline(geo)
                    L, W = self.bridgeLength.value(), self.bridgeWidth.value()
                    if self.bridgeMode.currentText() == "closest points":
                        bridgeMask, iC = bridgesClosest(mA, mB, L, W)
                        self.bridgeInfo = ("closest", iC, int((bridgeMask & ~(mA | mB)).sum()))
                    else:
                        bAB, iAB = bridges(mA, mB, past, True, L, W)       # washer legs' outer ends -> the seal's pieces
                        bBA, iBA = bridges(mB, mA, past, False, L, W)      # seal pieces' inner ends -> the washer's legs
                        bridgeMask = bAB | bBA
                        self.bridgeInfo = ("direction", (iAB, iBA), int((bridgeMask & ~(mA | mB)).sum()))
                    red = red | bridgeMask
                if self.joinBox.isChecked():
                    red = joinMasks(red, self.joinK())
                self.redAfter = int(red.sum())
                self.assess = assessOK(geo, red)        # CHANGES 303
                if self.finalZoom.isChecked():
                    final = drawAssessment(fill(crop, legsOverPlate(geo, red), MASK3_COLOUR, 0.55), self.assess)   # 348
                    for c in cv2.findContours((bridgeMask & ~(mA | mB)).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]:
                        cv2.polylines(final, [c], True, (255, 0, 255), 1)   # what the bridges added, magenta outline
                    final = view(final, geo)
                else:
                    full = np.zeros(geo["im"].shape[:2], bool)
                    full[geo["y0"]:geo["y0"] + crop.shape[0], geo["x0"]:geo["x0"] + crop.shape[1]] = legsOverPlate(geo, red)
                    final = fill(geo["im"], full, MASK3_COLOUR, 0.55)
                self.post = None
                if tagNow == "P":                       # CHANGES 257: P1 / P2 on the zoomed area, black and white
                    self.post = postProcess(red, int(self.postOpen.value()), self.postLarge.value(), self.postMin.value(),
                                            self.postFar.value(), int(self.postClose.value()))
                    kept = self.post["kept"]
                    if keyNow == "overlay":                 # CHANGES 258: P3 = the kept masks on the original, as the result
                        if self.finalZoom.isChecked():
                            final = view(fill(crop, kept, MASK3_COLOUR, 0.55), geo)
                        else:
                            full = np.zeros(geo["im"].shape[:2], bool)
                            full[geo["y0"]:geo["y0"] + crop.shape[0], geo["x0"]:geo["x0"] + crop.shape[1]] = kept
                            final = fill(geo["im"], full, MASK3_COLOUR, 0.55)
                    else:
                        blackW = np.zeros(crop.shape, np.uint8)
                        if keyNow == "binary":
                            blackW[self.post["opened"]] = 255
                        else:
                            blackW[self.post["removed"]] = 70           # removed blobs dark grey, kept white
                            blackW[kept] = 255
                        final = view(blackW, geo)
                self.pics[3].show_(final)
                self.pics[3].repaint()                  # CHANGES 262: painted now, so the time runs to the mask shown
                tRes = time.perf_counter() - tRes0      # CHANGES 254: the processing time, above the result picture
                tl, ts = geo.get("tLoad", 0.0), getattr(self, "tSteps", 0.0)
                # CHANGES 262: from the picture read to the full mask shown = holes, washer, edges + the steps + the result /
                # P steps and their display (the file read itself, tRead, left out)
                if self.step == len(seq) - 1:
                    self.procTime = tl + ts + tRes
                self.timeLine = (f"processing {tl + ts + tRes:.2f} s from the picture read to this mask shown (holes, washer, "
                                 f"edges {tl:.2f} s + steps {ts:.2f} s + result and display {tRes:.2f} s; read "
                                 f"{geo.get('tRead', 0.0):.2f} s not counted)")
                a = self.assess                         # CHANGES 303: the verdict above the result (not on it), and its sound
                self.resultCaption.setText(("OK" if a["ok"] else "NOT OK") + " - " + self.timeLine)
                self.resultCaption.setStyleSheet("QLabel { font-weight: bold; color: white; background: %s; }" % ("green" if a["ok"] else "red"))
                if self.step == len(seq) - 1 and getattr(self, "soundKey", None) != (geo["name"], a["ok"]):
                    self.soundKey = (geo["name"], a["ok"])
                    self.soundHow = verdictSound(a["ok"])
            else:
                self.resultCaption.setStyleSheet("QLabel { font-weight: bold; }")
                self.pics[3].show_(geo["im"])
                self.resultCaption.setText(f"Result (load {geo.get('tLoad', 0.0):.2f} s; Run all for the processing time)")
            name = (f"join A and B (open {self.joinK()} x {self.joinK()})" if tagNow == "R" else {"binary": "P1 bright masks, opened, closed", "components": "P2 connected components",
                                                     "overlay": "P3 kept masks on the original"}[keyNow]
                    if atResult else (f"H{H_STEPS.index(keyNow) + 1} head: {H_TITLES[keyNow]}" if tagNow == "H"
                                      else f"{tagNow}{sA if tagNow == 'A' else sB} {STEP_TITLES[keyNow]}"))
            self.stepLabel.setText(f"Step: {name}")
            lines = [f"{geo['name']} ({geo['label'] or '-'})  head {'at %.0f deg' % geo['head']['end'] if geo['head']['found'] else 'not found'},"
                     f" legs axis {geo['axis']:.0f} deg; scallops placed from neighbours "
                     f"{sum(not s['found'] for s in geo['outline']['segs'])} of {len(geo['outline']['segs'])}",
                     f"head end: {geo['head'].get('how', '-')}",          # CHANGES 268 (a)
                     f"head by the rules (before CHANGES 301): {(geo.get('headRule') or {}).get('how', '-')}",
                     outlineLine(geo.get("outlineCheck")),                 # CHANGES 271
                     fitLine(geo.get("outlineFit")),                       # CHANGES 277
                     f"inner edge: {geo.get('innerNote', '-')}"]
            if tagNow == "H":                           # CHANGES 315
                lines += headStepLines(geo, keyNow)
            else:
                lines += stepLines("A", self.res["A"], sA, self.res["pa"])
                lines += stepLines("B", self.res["B"], sB, self.res["pb"])
            if atResult:
                if self.bridgeInfo is not None:
                    mode, info, px = self.bridgeInfo
                    if mode == "closest":
                        lines.append(f"bridges (closest points, up to {self.bridgeLength.value()} px, {self.bridgeWidth.value()} px wide): "
                                     f"{len(info)}, {px} px added")
                        for ax, ay, bx, by, gap in info:
                            lines.append(f"   A ({ax}, {ay}) -> B ({bx}, {by}): gap {gap:.1f} px")
                    else:
                        iAB, iBA = info
                        lines.append(f"bridges (leg direction, {self.bridgeLength.value()} x {self.bridgeWidth.value()}): {len(iAB)} from the "
                                     f"washer's legs, {len(iBA)} from the seal's pieces, {px} px added")
                        for tag, inf in (("A->B", iAB), ("B->A", iBA)):
                            for ex, ey, ang, n in inf:
                                lines.append(f"   {tag} end ({ex:.0f}, {ey:.0f}) direction {ang:.0f} deg: {n} px")
                a = self.assess                         # CHANGES 303
                lines.append(f"ASSESSMENT: {'OK' if a['ok'] else 'NOT OK'}" + (f" - {'; '.join(a['reasons'])}" if a["reasons"] else "")
                             + (f"; C ({a['C'][0]:.1f}, {a['C'][1]:.1f}), scallop outline centre ({a['O'][0]:.1f}, {a['O'][1]:.1f}), A ({a['A'][0]:.1f}, {a['A'][1]:.1f}), region X: the outline + {A_PAST_PX:g} px for +- {REGION_X_ARC_DEG:g} deg, then lines at +- {REGION_X_EDGE_DEG:g} deg: "
                                f"red {a['inX']} px in it, {a['outX']} px outside (OK needs <= {OK_MAX_RED_IN_X} and >= {OK_MIN_RED})" if a.get("A") else ""))
                lines.append(self.timeLine)
                if tagNow == "P" and self.post is not None:       # CHANGES 257
                    po = self.post
                    lines.append(f"P1 black copy, the red masks white, open {int(self.postOpen.value())} x {int(self.postOpen.value())}, "
                                 f"close {int(self.postClose.value())} x {int(self.postClose.value())}: "
                                 f"{int(po['opened'].sum())} px")
                    if keyNow == "overlay":
                        lines.append(f"P3 kept masks on the original: {int(po['kept'].sum())} px")
                    if keyNow in ("components", "overlay"):
                        lines.append(f"P2 connected components: {len(po['comps'])}, largest {po['amax']} px; largest blobs >= "
                                     f"{self.postLarge.value():.2f} x it; kept {int(po['kept'].sum())} px")
                        for i, a, dmin, reason in sorted(po["comps"], key=lambda c: -c[1]):
                            lines.append(f"   blob {i}: {a} px, {dmin:.1f} px from the largest blobs - {reason}")
                lines.append(f"result: A | B {self.redBefore} px; " + (f"joined (white copy, masks black, open {self.joinK()} x "
                             f"{self.joinK()}): {self.redAfter} px red" if self.joinBox.isChecked() else "not joined"))
            self.text.setPlainText("\n".join(lines))

    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")       # CHANGES 239: spin boxes with the up / down arrows stacked at the right (Windows 11 style: side by side)
    try:
        from frontend.QtMessages import installQtMessageHandler   # Qt's own messages to the log, not the C stderr
        installQtMessageHandler()
    except Exception:
        pass
    side = S.arg("--side")                       # CHANGES 352: mandatory - LH / RH from the part, auto = both pin axes
    if side is None or side.upper() not in ("LH", "RH", "AUTO"):
        sys.exit("--side LH|RH|auto is required (the side of the component: the head search's step 1 keeps candidates on that "
                 "side's pin axis; auto = both axes) - e.g. --side LH")
    PIN_SIDE["side"] = "auto" if side.upper() == "AUTO" else side.upper()
    flagsWithValue = {S.arg(f) for f in ("--model", "--holes", "--sam", "--marker", "--side")}
    folder = next((a for a in sys.argv[1:] if not a.startswith("--") and a not in flagsWithValue), None)
    w = Window(folder)
    w.resize(1600, 1000)
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
