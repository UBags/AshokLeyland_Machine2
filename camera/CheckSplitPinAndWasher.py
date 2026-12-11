"""
CheckSplitPinAndWasher - state 20: the split pin's legs must be bent round onto the split pin washer (CHANGES 307).

Since CHANGES 459 (Uddi 2026-12-11) checkSplitPinAndWasher() runs study v5's check: camera/SplitPinV5.py
(Study_SplitPin_Steps_NoColour_v5 reproduced function by function - three gammas of MobileSAM + YOLO on three model sets
in parallel, the disc on this cycle's hub-check centre; see that module). METHOD (vision.<vendor>.splitpinandwasher.method)
"v5" = that (both machines); "v2" = measure() below, the check of CHANGES 307 - 458 (study v2), kept.

Unpainted legs: shiny metal on the shiny split pin washer. The steps and every default value are those of the study
window test/machine2_dryrun/Study_SplitPin_Steps_NoColour_v2.py as of CHANGES 352 (Uddi, 2026-12-03), run as its
"Run all" runs them with the window's defaults (CHANGES 337). The values are vision.<vendor>.splitpinandwasher.* keys
(vision.<vendor>.<dost|dostplus>.splitpinandwasher.* for the values of one model).

Model and side, both from the component's QR code (sideFromQRCode; CHANGES 352, 353):
 - The model (DOST / DOSTPLUS) chooses only the hub's hole count (4 / 5, step 1), the hub offset (step 1) and the washer
   and nut radii (step 2); every other step and value is the same for both models. Default: a QR code naming neither
   model -> DOST (as CheckCap), with a warning in the log.
 - The side (LH / RH, the QR code's LHS / RHS) is used only by step 7a's step 1 (the candidates within 8 deg of that
   side's pin axis). Default: a QR code naming no side -> "auto" = both pin axes (LH and RH), with a warning in the log.
   Nothing checks the side against the picture: a wrong side drops the real head in step 1 -> no head, NOT OK.
 - Not by side: rules 1 - 3e and part 2 of step 7a; the legs (opposite the head found); the earlier head search (step
   7, run only with head.top.fallback=True - default False), which looks at the 4 ends - both ends of the LH axis and
   of the RH axis.
 - measure() called directly (dry runs): a model other than DOSTPLUS is taken as DOST and a side other than LH / RH /
   auto as auto, each with a warning in the log; its defaults are model DOST, side auto.

All coordinates of steps 2 - 9 are in a 2 CROP_HALF x 2 CROP_HALF crop round the expected washer centre.

 1. The hub's holes in the picture (FindHubHoles.findHoles, check "splitpin") + HUB_OFFSET_<model> = the expected
    washer centre. Holes not found -> NOT OK.
 2. The washer by MobileSAM (Study_Washer_SAM.analyse without its nut and legs steps): five prompt sets round the
    expected centre (box, ring points, nut negative, seal negatives, bright points V >= 130 / S <= 110); of the masks
    of at least 100 px with less than 5 % beyond R + 10 px, the best IoU with the expected ring (or disc) + 0.1 x
    score; opened 2 x 2. Its outermost radius per degree, a robust fit (harmonics 1, 2, 12, 24) = the first outline.
    No mask -> NOT OK.
 3. The washer's inner edge (_legs_length.ring): Otsu inside the outline, two circular closings (4), the circle round
    the outline's centroid where the light share jumps most. Not found -> NOT OK.
 4. The pin head by the earlier rules (the loop's eye / only this end projects / the smaller projection / the larger
    bright blob) at the two ends of each axis, the axis with the strongest rule taken (that order; within a rule the
    larger eye / projection / blob), gives the legs' axis for the rough legs (R - G paint) that mark the scallops a
    leg hides.
 5. The outline scallop by scallop (each of the 12 shifted along its normal for the best bright-inside contrast),
    badly defined stretches replaced by a 360 deg fit (windows of 90 deg every 15 deg), then the final fitted curve
    (harmonics 1, 2, 12, 24, 36, 48). Its 12-fold amplitude below 0.7 px -> no split pin washer -> NOT OK.
 6. The inner edge used: the longest bright run on circles at the outermost outline radius minus 12 .. 16 px; at the
    largest drop (>= 0.10) between neighbouring circles; else step 3's edge.
 7. The head by its oval loop over the two washers: the wire map = phase 1's seams over the whole split pin washer
    (dilated 3 x 3) OR plain Otsu's bright on the plate washer (up to 32 px past the outline); at the 4 ends (both
    axes) an oval ring (semi-axes 8 x 6 .. 11 x 8) slid round the outline (-12 .. +25 px, +- 24 deg); score = the
    least covered quarter minus its eye's coverage; head found when it beats the next best end by 0.20 (used when
    step 7a finds no head). Legs' axis = the head's end + 180 deg. Region A = +- 75 deg round it between the inner edge and the outline; region B = +- 82 deg
    from the outline to the inner edge's circle + 30 (N) / 31 (E, W) / 33 (S) px (CHANGES 350).
7a. The head search of study v2 (headSearchV3 / headV3). Part 1, the head's top over the plate washer: the band past the
    scallops out to their mean radius rS + 30 px; white = grey >= max(78, 1.2 x Otsu in the band); dots up to 3 px
    removed, a 3 x 3 elliptical close; regions of >= 15 px measured; a 9 x 9 elliptical close joins only the pieces
    that may be the head's top (not linear, not too far out, not on the band's outer circle). A candidate is not
    linear (elongation < 5.0) and within the limits (box <= 1.2 rS, nearest point <= outermost scallop radius +
    0.07 rS, area 0.015 - 0.16 rS^2, <= 0.55 rS past the scallops, <= 55 deg, <= 10 % on the outer circle) and (step 1,
    CHANGES 352) the line from its centre to the washer's centre within 8 deg of the side's pin axis (LH 116.7 / RH 64.5
    deg, as a line; the side from the QR code; both axes when it names none).
    (1) exactly one candidate re-enters the scallop profile (2 contacts or more) -> it; (2) several -> the smallest
    outer-profile radius of curvature; (3) none: (3a) an axis of the ellipse on its perimeter within 20 deg of the line
    to the washer's centre (the fitted outline's centroid), (3b) touching once -> major / minor axis 2.25 - 4.25 or the
    contact spanning 17 - 35 deg (CHANGES 352),
    (3c) outer-profile radius above 6.0 px; (3d) all of those under 10.0 px -> the largest, (3e) else the smallest;
    none left -> no head here. The chosen region filled (11 x 11 close) = F1, C1 its centroid, sector S = +- 20 deg
    round C -> C1. Part 2, over the split pin washer (inside the outline, outside the inner edge's circle): bilateral
    5 / 50 / 75 (neighbours from the mask only), contrast norm 5 / 5 / 45, background norm 10 / 10 / 50 / 20 / 200 /
    2 / 2, Otsu in the mask -> black; within S; 7 x 7 close; 3 px along both edges cleared, pieces < 10 px dropped; 25 x
    25 close = F2; F1 | F2 closed 9 x 9; the blob touching F1 -> fitEllipse = the head's oval. The head's end = the
    nearest of the 4 axis ends to C1. No candidate at all in part 1, the head's outline under 5 points or the head
    search failing -> no head: NOT OK ("no split pin head"), never a default head (CHANGES 341). Candidates but none
    kept by (1) - (3e) -> no head, NOT OK (CHANGES 352; head.top.fallback=True: step 7's oval head, else the rules head
    of step 4 when it came from the loop's eye or a single projecting end).
 8. Phase 1 (region A; whole picture, region A as the mask): bilateral 5 / 50 / 75, contrast norm 10 / 10 / 40,
    unsharp 5 / 5.0, Otsu local blocks 50 x picture / 12 at 55 %, black = the seams beside the legs; black dots up to
    3 px removed (hit-miss); black runs starting within 2 px of the outer or the inner edge and less than 5 px deep
    removed (per ray). Step A: region A unwrapped (angle x radius), the seams dilated 3 x 1 along the angle, white runs
    of at most 8 px with a seam at both ends filled along both axes, wrapped back = region A's mask.
 9. Phase 2 (region B): grey, bilateral 3 / 50 / 25 (neighbours from region B only), bright above max(78, 120 % of
    Otsu); bright runs starting within 2 px of either edge and less than 5 px deep removed = region B's mask.
10. Red = A | B joined (a white copy, the masks black, opened 5 x 5). C = the head oval's centre; point A = 5 px past
    the outline where the line from C through the fitted scallop outline's centroid O leaves it; region X (CHANGES 348)
    = beyond the outline pushed out by 5 px (radially from O) for +- 45 deg round C -> A (CHANGES 350), then beyond the straight lines
    from that arc's ends at +- 120 deg to C -> A (its tangents there). OK = washer + head found, at most
    SPLITPIN_X_RED_MAX (5) px of red in region X and at least OK_MIN_RED (75) px of red outside it.

The picture returned (1280 x 720, outlines only, no text): the washer's final outline dark green 2 px, the head's oval
dark blue 2 px, the legs (red) filled as in the study but only over the plate washer (outside the scallop outline),
line C - A and region X's boundary (2 px; green OK / red NOT OK); no washer: a red border. Values and the reason go to the log.
"""

import math
import threading
import time
from typing import Dict, Optional, Tuple

import cv2
import numpy as np

from utils.RedisUtils import DOST, DOSTPLUS
from BaseUtils import getFullyQualifiedName
from Configuration import CosThetaConfigurator
from logutils.SlaveLoggers import logBoth
from logutils.Logger import MessageType
from utils.QRCodeHelper import getModel_LHSRHS_AndTonnage
from camera.FindHubHoles import FindHubHoles
from camera.VisionConfig import vBool, vFloat, vInt, vList, vPoints, vStr, vTuple
from utils.ImageNormalisationWithMask import (bilateral_filter_masked, pixContrastNorm_masked,
                                              pixUnsharpMaskingGray_masked, otsu_threshold_local_block_masked,
                                              removeDotsHMT, pixBackgroundNorm_masked, otsu_threshold_global_masked)

import warnings
warnings.filterwarnings('ignore', '.*h264.*', )

CosThetaConfigurator.getInstance()

NB = 360
T = np.deg2rad(np.arange(NB) + 0.5)

METHOD = vStr("vision.splitpinandwasher.method", "v5")   # CHANGES 459: "v5" = camera/SplitPinV5 (study v5); "v2" = measure() below
METHODS = ("v5", "v2")

# ---- 2. washer by MobileSAM (Study_Washer_SAM.analyse)
CROP_HALF = vInt("vision.splitpinandwasher.crop.half", 120)                             # crop 240 x 240 round the centre
WASHER_RADIUS_DOST = vFloat("vision.dost.splitpinandwasher.washer.radius", 46.0)
WASHER_RADIUS_DOSTPLUS = vFloat("vision.dostplus.splitpinandwasher.washer.radius", 44.6)
NUT_RADIUS_DOST = vFloat("vision.dost.splitpinandwasher.nut.radius", 28.0)
NUT_RADIUS_DOSTPLUS = vFloat("vision.dostplus.splitpinandwasher.nut.radius", 30.0)
SAM_BRIGHT_V_MIN = vInt("vision.splitpinandwasher.washer.prompt.bright.v.min", 130)     # bright prompt points
SAM_BRIGHT_S_MAX = vInt("vision.splitpinandwasher.washer.prompt.bright.s.max", 110)
SAM_BOX_MARGIN = vInt("vision.splitpinandwasher.washer.prompt.box.margin", 6)           # box = washer R + this
SAM_SEAL_OFFSET = vInt("vision.splitpinandwasher.washer.prompt.seal.offset", 14)        # seal negatives at R + this
SAM_MASK_AREA_MIN = vInt("vision.splitpinandwasher.washer.mask.area.min", 100)
SAM_LEAK_MARGIN = vInt("vision.splitpinandwasher.washer.mask.leak.margin", 10)          # beyond R + this = leak
SAM_LEAK_MAX = vFloat("vision.splitpinandwasher.washer.mask.leak.max", 0.05)
SAM_NUT_INSET = vInt("vision.splitpinandwasher.washer.mask.nut.inset", 4)               # nut covered: d < Rn - this
SAM_DISC_NUT_COVER = vFloat("vision.splitpinandwasher.washer.mask.disc.nut.cover", 0.5)
SAM_SCORE_WEIGHT = vFloat("vision.splitpinandwasher.washer.mask.score.weight", 0.1)
WASHER_MASK_OPEN = vInt("vision.splitpinandwasher.washer.mask.open", 2)
PROFILE_INNER_FACTOR = vFloat("vision.splitpinandwasher.profile.inner.factor", 0.7)     # radii from this x Rn
PROFILE_OUTER_MARGIN = vInt("vision.splitpinandwasher.profile.outer.margin", 12)        # .. to R + this
PROFILE_HARMONICS = vList("vision.splitpinandwasher.profile.harmonics", [1, 2, 12, 24])
# ---- 3. inner edge (_legs_length.ring)
RING_WIDTH_FROM_TIPS = vFloat("vision.splitpinandwasher.ring.width.from.tips", 19.0)
RING_WIDTH_FROM_VALLEYS = vFloat("vision.splitpinandwasher.ring.width.from.valleys", 11.0)
RING_CLOSE_KERNEL = vInt("vision.splitpinandwasher.ring.close.kernel", 4)
RING_CLOSE_KERNEL_2 = vInt("vision.splitpinandwasher.ring.close.kernel2", 4)
RING_SEARCH = vFloat("vision.splitpinandwasher.ring.search", 4.0)
RING_STEP = vFloat("vision.splitpinandwasher.ring.step", 0.5)
# ---- 4. head by the rules (findHeadBlue) and the rough legs (_legs_profile.roughLegs)
PIN_AXIS_LH = vFloat("vision.splitpinandwasher.pin.axis.lh", 116.7)                     # image angles, y down; + 180
PIN_AXIS_RH = vFloat("vision.splitpinandwasher.pin.axis.rh", 64.5)
RULE_HEAD_V_MIN = vInt("vision.splitpinandwasher.headrule.v.min", 120)
RULE_HEAD_S_MAX = vInt("vision.splitpinandwasher.headrule.s.max", 100)
RULE_PAINT_RG = vInt("vision.splitpinandwasher.headrule.paint.rg", 10)                  # R - G from which = paint
RULE_HEAD_BAND = vTuple("vision.splitpinandwasher.headrule.band", (4, 30))              # px past the outline
RULE_HEAD_TOL = vInt("vision.splitpinandwasher.headrule.tol", 12)                       # deg round each end
RULE_HEAD_AREA_MIN = vInt("vision.splitpinandwasher.headrule.area.min", 15)
# (CHANGES 337: the side evidence step and its 6 values - headrule.paint.s.min / .v.min, headrule.side.tol / .band /
# .min / .ratio - are gone: the head rules are applied at the 4 ends)
LOOP_TOL = vInt("vision.splitpinandwasher.headrule.loop.tol", 20)
LOOP_IN = vInt("vision.splitpinandwasher.headrule.loop.in", 8)
LOOP_OUT = vInt("vision.splitpinandwasher.headrule.loop.out", 25)
LOOP_V_MIN = vInt("vision.splitpinandwasher.headrule.loop.v.min", 110)
LOOP_S_MAX = vInt("vision.splitpinandwasher.headrule.loop.s.max", 110)
LOOP_EYE_MIN = vInt("vision.splitpinandwasher.headrule.loop.eye.min", 25)
LOOP_EYE_OTHER = vInt("vision.splitpinandwasher.headrule.loop.eye.other", 10)
LOOP_OUT_MIN = vInt("vision.splitpinandwasher.headrule.loop.out.min", 15)
LOOP_OUT_NONE = vInt("vision.splitpinandwasher.headrule.loop.out.none", 5)
LOOP_EYE_AREA = vTuple("vision.splitpinandwasher.headrule.loop.eye.area", (8, 150))
LOOP_EYE_ELONG = vFloat("vision.splitpinandwasher.headrule.loop.eye.elong", 3.0)
ROUGH_SECTOR = vInt("vision.splitpinandwasher.rough.sector", 80)
ROUGH_REACH = vInt("vision.splitpinandwasher.rough.reach", 45)
ROUGH_AREA_MIN = vInt("vision.splitpinandwasher.rough.area.min", 25)
# ---- 5. outline: scallops, window check, final fit
SCALLOP_SHIFT = vFloat("vision.splitpinandwasher.scallop.shift", 15.0)
SCALLOP_STEP = vFloat("vision.splitpinandwasher.scallop.step", 0.5)
SCALLOP_GAP = vFloat("vision.splitpinandwasher.scallop.gap", 2.0)
SCALLOP_CONTRAST_MIN = vInt("vision.splitpinandwasher.scallop.contrast.min", 25)
SCALLOP_GOOD_SHARE = vFloat("vision.splitpinandwasher.scallop.good.share", 0.75)
SCALLOP_OBSCURED_SHARE = vFloat("vision.splitpinandwasher.scallop.obscured.share", 0.25)
SCALLOP_BLEND = vInt("vision.splitpinandwasher.scallop.blend", 6)
SCALLOP_CORNER_SEARCH = vInt("vision.splitpinandwasher.scallop.corner.search", 8)
OUTLINE_HARMONICS = vList("vision.splitpinandwasher.outline.check.harmonics", [1, 2, 12, 24, 36])
OUTLINE_WIN = vInt("vision.splitpinandwasher.outline.check.window", 90)
OUTLINE_STEP = vInt("vision.splitpinandwasher.outline.check.step", 15)
OUTLINE_RES = vFloat("vision.splitpinandwasher.outline.check.residual", 3.0)
OUTLINE_SHARE = vFloat("vision.splitpinandwasher.outline.check.share", 0.20)
OUTLINE_MEAN = vFloat("vision.splitpinandwasher.outline.check.mean", 2.0)
OUTLINE_PAD = vInt("vision.splitpinandwasher.outline.check.pad", 1)
OUTLINE_GROW = vFloat("vision.splitpinandwasher.outline.check.grow", 1.0)
OUTLINE_ROUNDS = vInt("vision.splitpinandwasher.outline.check.rounds", 3)
OUTLINE_FINAL_HARMONICS = vList("vision.splitpinandwasher.outline.final.harmonics", [1, 2, 12, 24, 36, 48])
WASHER_SCALLOP_MIN = vFloat("vision.splitpinandwasher.washer.scallop.min", 0.7)          # 12-fold amplitude, px
# ---- 6. inner edge used (longest bright run)
INNER_RUN_FROM = vInt("vision.splitpinandwasher.inner.run.from", 12)
INNER_RUN_TO = vInt("vision.splitpinandwasher.inner.run.to", 16)
INNER_RUN_MIN_DROP = vFloat("vision.splitpinandwasher.inner.run.min.drop", 0.10)
INNER_RUN_MAX_D = vInt("vision.splitpinandwasher.inner.run.max.d", 30)
# ---- 7. head by its oval loop; regions A and B
HEAD_OVAL_SIZES = vPoints("vision.splitpinandwasher.head.oval.sizes", [(8.0, 6.0), (9.0, 6.5), (10.0, 7.0), (11.0, 8.0)])
HEAD_OVAL_DEG = vInt("vision.splitpinandwasher.head.oval.deg", 24)
HEAD_OVAL_DEG_STEP = vInt("vision.splitpinandwasher.head.oval.deg.step", 2)
HEAD_OVAL_R = vTuple("vision.splitpinandwasher.head.oval.radius", (-12, 25))            # px from the outline
HEAD_OVAL_EYE = vFloat("vision.splitpinandwasher.head.oval.eye", 0.35)                  # eye = this x the oval
HEAD_PLATE_PX = vInt("vision.splitpinandwasher.head.plate.px", 32)
HEAD_WIRE_DILATE = vInt("vision.splitpinandwasher.head.wire.dilate", 3)
HEAD_OVAL_MARGIN = vFloat("vision.splitpinandwasher.head.oval.margin", 0.20)
HEAD_RULES_FALLBACK = ("eye", "only")       # the oval found no head: the rules head when it came from one of these rules
# ---- 7a. the head search of study v2 (headSearchV3, CHANGES 319 - 336): part 1 = the head's top over the plate washer
# (rS = the scallop profile's mean radius; the limits marked "x rS" are multiples of it)
HEAD_TOP_BAND_PX = vInt("vision.splitpinandwasher.head.top.band.px", 30)                # band: past the scallops, d <= rS + this
HEAD_TOP_OTSU_MIN = vInt("vision.splitpinandwasher.head.top.otsu.min", 78)              # white: grey >= max(this, factor x Otsu)
HEAD_TOP_OTSU_FACTOR = vFloat("vision.splitpinandwasher.head.top.otsu.factor", 1.2)
HEAD_TOP_DOTS_MAX = vInt("vision.splitpinandwasher.head.top.dots.max", 3)               # removeDotsHMT maxSize
HEAD_TOP_HOLES = vInt("vision.splitpinandwasher.head.top.holes.close", 3)               # elliptical close of the white
HEAD_TOP_JOIN = vInt("vision.splitpinandwasher.head.top.join.close", 9)                 # joinable pieces only (0 = none)
HEAD_TOP_REGION_MIN = vInt("vision.splitpinandwasher.head.top.region.min", 15)          # px: smaller pieces are no region
HEAD_TOP_LINEAR_ELONG = vFloat("vision.splitpinandwasher.head.top.linear.elong", 5.0)   # sqrt PCA eigenvalue ratio: linear
HEAD_TOP_TOUCH_PX = vFloat("vision.splitpinandwasher.head.top.touch.px", 2.0)           # touching the scallop profile
HEAD_TOP_TOUCH_GAP_DEG = vInt("vision.splitpinandwasher.head.top.touch.gap.deg", 6)     # separate contacts
HEAD_TOP_BOX_MAX = vFloat("vision.splitpinandwasher.head.top.box.max", 1.20)            # x rS: bounding box's longer side
HEAD_TOP_NEAR_C = vFloat("vision.splitpinandwasher.head.top.near.c", 0.07)              # x rS: nearest point <= outermost + this
HEAD_TOP_AREA_MAX = vFloat("vision.splitpinandwasher.head.top.area.max", 0.16)          # x rS^2
HEAD_TOP_AREA_MIN = vFloat("vision.splitpinandwasher.head.top.area.min", 0.015)         # x rS^2
HEAD_TOP_REACH_MAX = vFloat("vision.splitpinandwasher.head.top.reach.max", 0.55)        # x rS: past the scallop profile
HEAD_TOP_ANGSPAN_MAX = vInt("vision.splitpinandwasher.head.top.angspan.max", 55)        # deg round C
HEAD_TOP_OUTER_SHARE_MAX = vFloat("vision.splitpinandwasher.head.top.outer.share.max", 0.10)   # on the band's outer circle
HEAD_TOP_AXIS_TOL = vFloat("vision.splitpinandwasher.head.top.axis.tol", 20.0)          # rule 3a: an ellipse axis within this
HEAD_TOP_AXIS_RATIO = vTuple("vision.splitpinandwasher.head.top.axis.ratio", (2.25, 4.25))   # rule 3b (touching once)
HEAD_TOP_CONTACT_SPAN = vTuple("vision.splitpinandwasher.head.top.contact.span", (17.0, 35.0))   # rule 3b, or: contact deg
HEAD_TOP_AXIS_WINDOW = vFloat("vision.splitpinandwasher.head.top.axis.window", 8.0)        # step 1: deg off the side's pin axis
HEAD_TOP_FALLBACK = vBool("vision.splitpinandwasher.head.top.fallback", False)             # no part-1 head -> the earlier search
HEAD_TOP_RCURV_MIN = vFloat("vision.splitpinandwasher.head.top.rcurv.min", 6.0)         # rule 3c: outer-profile radius above
HEAD_TOP_RCURV_ALL_SMALL = vFloat("vision.splitpinandwasher.head.top.rcurv.all.small", 10.0)   # rule 3d: all under -> largest
HEAD_TOP_PROFILE_MIN = vInt("vision.splitpinandwasher.head.top.profile.min", 5)         # outer-profile points for a circle fit
HEAD_TOP_FILL = vInt("vision.splitpinandwasher.head.top.fill.close", 11)                # the head's top filled (elliptical close)
HEAD_TOP_SECTOR = vInt("vision.splitpinandwasher.head.top.sector", 20)                  # sector S: +- this round C -> C1
# part 2 = the head's outline over the split pin washer (between the inner edge and the scallop outline, sector S) -> oval
HEAD_OUTLINE_BILATERAL = vTuple("vision.splitpinandwasher.head.outline.bilateral", (5, 50.0, 75.0))   # d, sigmaColor, sigmaSpace
HEAD_OUTLINE_CONTRAST = vTuple("vision.splitpinandwasher.head.outline.contrast", (5, 5, 45))          # sx, sy, mindiff
HEAD_OUTLINE_BGNORM = vTuple("vision.splitpinandwasher.head.outline.bgnorm", (10, 10, 50, 20, 200, 2, 2))
# (sx, sy, thresh, mincount, bgval, smoothx, smoothy)
HEAD_OUTLINE_FILL = vInt("vision.splitpinandwasher.head.outline.fill.close", 7)          # close (fills white holes)
HEAD_OUTLINE_EDGE_STRIP = vInt("vision.splitpinandwasher.head.outline.edge.strip", 3)    # px cleared along both edges
HEAD_OUTLINE_SPECK = vInt("vision.splitpinandwasher.head.outline.speck", 10)             # px: smaller pieces dropped
HEAD_OUTLINE_CLOSE = vInt("vision.splitpinandwasher.head.outline.close", 25)             # F2
HEAD_OUTLINE_CLOSE_FINAL = vInt("vision.splitpinandwasher.head.outline.close.final", 9)  # F1 | F2
SECTOR_A = vInt("vision.splitpinandwasher.region.a.sector", 75)
SECTOR_B = vInt("vision.splitpinandwasher.region.b.sector", 82)
REGION_B_FROM = vInt("vision.splitpinandwasher.region.b.from", 0)                       # px past the outline
REGION_B_OUTER = vTuple("vision.splitpinandwasher.region.b.outer", (30, 31, 31, 33))    # N, E, W, S past the inner edge
# ---- 8. phase 1 (region A)
A_BILATERAL = vTuple("vision.splitpinandwasher.phase1.bilateral", (5, 50.0, 75.0))      # d, sigmaColor, sigmaSpace
A_CONTRAST = vTuple("vision.splitpinandwasher.phase1.contrast", (10, 10, 40))           # sx, sy, mindiff
A_UNSHARP = vTuple("vision.splitpinandwasher.phase1.unsharp", (5, 5.0))                 # halfwidth, fract
A_OTSU_BLOCK = vTuple("vision.splitpinandwasher.phase1.otsu.block", (50, 0))            # height, width (0 = picture / 12)
A_OTSU_PCT = vFloat("vision.splitpinandwasher.phase1.otsu.pct", 55.0)
A_DOT_MAX = vInt("vision.splitpinandwasher.phase1.dots.max", 3)
A_EDGE_DEPTH = vInt("vision.splitpinandwasher.phase1.edge.depth", 5)
EDGE_START_PX = vInt("vision.splitpinandwasher.edge.start", 2)                          # run starts this near an edge
EDGE_RAYS_PER_DEG = vInt("vision.splitpinandwasher.edge.rays.per.deg", 4)
LEG_SEAM_DILATE = vInt("vision.splitpinandwasher.legs.seam.dilate", 3)                  # along the angle
LEG_GAP = vInt("vision.splitpinandwasher.legs.gap", 8)
# ---- 9. phase 2 (region B)
B_BILATERAL = vTuple("vision.splitpinandwasher.phase2.bilateral", (3, 50.0, 25.0))
B_OTSU_PCT = vFloat("vision.splitpinandwasher.phase2.otsu.pct", 120.0)
B_MIN_THRESHOLD = vFloat("vision.splitpinandwasher.phase2.threshold.min", 78.0)
B_EDGE_DEPTH = vInt("vision.splitpinandwasher.phase2.edge.depth", 5)
# ---- 10. join and verdict
JOIN_KERNEL = vInt("vision.splitpinandwasher.join.kernel", 5)
A_PAST_PX = vFloat("vision.splitpinandwasher.region.x.past", 5.0)                    # px past the scallop outline
REGION_X_ARC_DEG = vFloat("vision.splitpinandwasher.region.x.arc", 45.0)               # follows the outline +- this round C -> A
REGION_X_EDGE_DEG = vFloat("vision.splitpinandwasher.region.x.edge", 120.0)            # then straight, at +- this to C -> A
SPLITPIN_X_RED_MAX = vInt("vision.splitpinandwasher.region.x.red.max", 5)
OK_MIN_RED = vInt("vision.splitpinandwasher.region.x.red.outside.min", 75)            # red px outside region X

# drawing (BGR)
WASHER_COLOUR = (0, 100, 0)          # dark green
HEAD_COLOUR = (139, 0, 0)            # dark blue
LEGS_COLOUR = (0, 0, 255)            # red, as in the study
LEGS_ALPHA = 0.55
LINE_COLOUR = (0, 220, 220)          # line C - A: yellow (BGR), as the study draws it
GREEN = (0, 200, 0)
RED = (0, 0, 255)
LINE_PX = 2

_OV_TH = np.linspace(0, 2 * np.pi, 64, endpoint=False)
_OV_Q = (((_OV_TH + np.pi / 4) % (2 * np.pi)) // (np.pi / 2)).astype(int)    # 0 / 2: the rounded ends, 1 / 3: the sides
_OV_EYE = _OV_TH[::5]


# ================================================================================================ helpers
def _otsu(vals) -> float:
    """Study's otsu (0 for no values)."""
    v = np.asarray(vals, np.uint8).reshape(-1, 1)
    if v.size == 0:
        return 0.0
    t, _ = cv2.threshold(v, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return float(t)


def _otsuClipped(vals) -> float:
    """_legs_profile._otsu (values clipped to 0 - 255; 255 for no values)."""
    v = np.clip(np.asarray(vals), 0, 255).astype(np.uint8).reshape(-1, 1)
    if v.size == 0:
        return 255.0
    t, _ = cv2.threshold(v, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return float(t)


def _bilinear(img, x, y):
    return cv2.remap(img, x.astype(np.float32).reshape(1, -1), y.astype(np.float32).reshape(1, -1),
                     cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).ravel()


def _polar(shape, cc):
    h, w = shape[:2]
    yy, xx = np.mgrid[:h, :w]
    d = np.hypot(xx - cc[0], yy - cc[1])
    a = np.degrees(np.arctan2(yy - cc[1], xx - cc[0])) % 360
    return yy, xx, d, a


def _rel(a, axis):
    return np.abs(((a - axis) + 180) % 360 - 180)


def _robustFit(r, harmonics, iters=8, k=2.0):
    X = np.column_stack([np.ones(NB)] + [f(h * T) for h in harmonics for f in (np.cos, np.sin)])
    ok = np.isfinite(r)
    w = ok.copy()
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


def _polarOutermost(mask, cx, cy, rlo, rhi):
    P = cv2.warpPolar(mask.astype(np.uint8) * 255, (int(rhi) + 2, NB), (cx, cy), int(rhi) + 2,
                      cv2.WARP_POLAR_LINEAR | cv2.INTER_NEAREST) > 127
    rout = np.full(NB, np.nan)
    for a in range(NB):
        idx = np.flatnonzero(P[a, int(rlo):int(rhi)])
        if idx.size:
            rout[a] = rlo + idx[-1]
    return rout


def _fill(img, mask, colour, alpha=0.45):
    if mask is None or not mask.any():
        return img.copy()
    over = img.copy()
    over[mask] = colour
    out = cv2.addWeighted(over, alpha, img, 1 - alpha, 0)
    for c in cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]:
        cv2.polylines(out, [c], True, colour, 1)
    return out


# ================================================================================================ the check
class CheckSplitPinAndWasher():

    logSource = getFullyQualifiedName(__file__)
    # ---- 1. expected washer centre = hub holes + offset (class attributes: the dry runs' --holes morphology sets them)
    HUB_OFFSET_DOST = vTuple("vision.dost.splitpinandwasher.hub.offset", (0.9, -3.6))      # washer centre - hole circle centre
    HUB_OFFSET_DOSTPLUS = vTuple("vision.dostplus.splitpinandwasher.hub.offset", (1.9, 2.1))
    samModelProvider = None          # tests: replaces ModelManager's MobileSAM model
    _local = threading.local()

    # ------------------------------------------------------------------------------------------ 2. washer by MobileSAM
    @staticmethod
    def _predictor():
        """This thread's MobileSAM predictor on the shared model (as FindHubHoles)."""
        pred = getattr(CheckSplitPinAndWasher._local, "predictor", None)
        if pred is None:
            from mobile_sam import SamPredictor
            if CheckSplitPinAndWasher.samModelProvider is not None:
                samModel = CheckSplitPinAndWasher.samModelProvider()
            else:
                from camera.ModelManager import ModelManager
                samModel = ModelManager.get_instance().get_sam_model()
            pred = SamPredictor(samModel)
            CheckSplitPinAndWasher._local.predictor = pred
        return pred

    @staticmethod
    def _washer(im: np.ndarray, model: str, centre) -> Dict:
        """The washer mask and its first outline (Study_Washer_SAM.analyse, STEPS nut / legs_study off)."""
        import torch
        ex, ey = centre
        x0, y0 = int(round(ex)) - CROP_HALF, int(round(ey)) - CROP_HALF
        crop = np.ascontiguousarray(cv2.cvtColor(im[y0:y0 + 2 * CROP_HALF, x0:x0 + 2 * CROP_HALF], cv2.COLOR_BGR2RGB))
        cc = np.array([ex - x0, ey - y0])
        out = dict(x0=x0, y0=y0, cc=cc, fo=None, reason="")
        hsv = cv2.cvtColor(im[y0:y0 + 2 * CROP_HALF, x0:x0 + 2 * CROP_HALF], cv2.COLOR_BGR2HSV).astype(int)
        Ss, Vv = hsv[..., 1], hsv[..., 2]
        yy, xx = np.mgrid[:2 * CROP_HALF, :2 * CROP_HALF]
        Rw = WASHER_RADIUS_DOSTPLUS if model == DOSTPLUS else WASHER_RADIUS_DOST
        Rn = NUT_RADIUS_DOSTPLUS if model == DOSTPLUS else NUT_RADIUS_DOST
        rmid = (Rw + Rn) / 2
        pred = CheckSplitPinAndWasher._predictor()
        with torch.inference_mode():
            pred.set_image(crop)
            d = np.hypot(xx - cc[0], yy - cc[1])
            ring = (d >= Rn + 1) & (d <= Rw)
            bright = (Vv >= SAM_BRIGHT_V_MIN) & (Ss <= SAM_BRIGHT_S_MAX)
            ang8 = np.deg2rad(np.arange(0, 360, 45) + 22.5)
            ang12 = np.deg2rad(np.arange(0, 360, 30) + 15)
            ringPts = lambda angs, r: [cc + r * np.array([math.cos(a), math.sin(a)]) for a in angs]
            brightPts = [p for p in ringPts(np.deg2rad(np.arange(0, 360, 15)), rmid)
                         if bright[int(round(p[1])), int(round(p[0]))]][:12]
            sealNeg = ringPts(np.deg2rad(np.arange(0, 360, 90) + 45), Rw + SAM_SEAL_OFFSET)
            box = np.array([*(cc - Rw - SAM_BOX_MARGIN), *(cc + Rw + SAM_BOX_MARGIN)])
            sets = [dict(box=box),
                    dict(box=box, point_coords=np.array(ringPts(ang8, rmid) + [cc]), point_labels=np.array([1] * 8 + [0])),
                    dict(point_coords=np.array(ringPts(ang12, rmid) + [cc]), point_labels=np.array([1] * 12 + [0]))]
            if len(brightPts) >= 3:
                sets.append(dict(box=box, point_coords=np.array(brightPts + [cc] + sealNeg),
                                 point_labels=np.array([1] * len(brightPts) + [0] * (1 + len(sealNeg)))))
            sets.append(dict(box=box, point_coords=np.array(ringPts(ang8, rmid) + [cc] + sealNeg),
                             point_labels=np.array([1] * 8 + [0] * (1 + len(sealNeg)))))
            best, bestScore = None, None
            for kw in sets:
                masks, scores, _ = pred.predict(multimask_output=True, **kw)
                for m, s in zip(masks, scores):
                    area = float(m.sum())
                    if area < SAM_MASK_AREA_MIN:
                        continue
                    nutZone = d < Rn - SAM_NUT_INSET
                    nutCov = float(m[nutZone].mean()) if nutZone.any() else 0.0
                    leak = float(m[d > Rw + SAM_LEAK_MARGIN].sum() / area)
                    disc = d <= Rw
                    shape = disc if nutCov >= SAM_DISC_NUT_COVER else ring
                    iou = float((m & shape).sum() / max((m | shape).sum(), 1))
                    if leak >= SAM_LEAK_MAX:
                        continue
                    score = iou + SAM_SCORE_WEIGHT * float(s)
                    if best is None or score > bestScore:     # the first of equal scores, as max() in the study
                        best, bestScore = m, score
        if best is None:
            out["reason"] = f"no washer mask with leak < {SAM_LEAK_MAX:g}"
            return out
        M = cv2.morphologyEx(best.astype(np.uint8), cv2.MORPH_OPEN,
                             np.ones((WASHER_MASK_OPEN, WASHER_MASK_OPEN), np.uint8)).astype(bool)
        rout = _polarOutermost(M, cc[0], cc[1], Rn * PROFILE_INNER_FACTOR, Rw + PROFILE_OUTER_MARGIN)
        fo, _, _ = _robustFit(rout, PROFILE_HARMONICS)
        if fo is None:
            out["reason"] = "washer profile fit failed (too few angles)"
            return out
        out["fo"] = fo
        return out

    # ------------------------------------------------------------------------------------------ 3. inner edge
    @staticmethod
    def _ring(crop: np.ndarray, fo: np.ndarray, cc) -> Dict:
        """_legs_length.ring (a) - (e): dict(found, reason, centroid, rInner, threshold)."""
        out = dict(found=False, reason="")
        cx0, cy0 = (float(v) for v in cc)
        h, w = crop.shape[:2]
        good = np.isfinite(fo)
        if good.sum() < 90:
            out["reason"] = "outline too short"
            return out
        pts = np.column_stack([cx0 + fo[good] * np.cos(T[good]), cy0 + fo[good] * np.sin(T[good])]).astype(np.float32)
        mo = cv2.moments(pts)
        if mo["m00"] == 0:
            out["reason"] = "outline has no area"
            return out
        cx, cy = mo["m10"] / mo["m00"], mo["m01"] / mo["m00"]
        outerMask = np.zeros((h, w), np.uint8)
        cv2.fillPoly(outerMask, [np.round(pts).astype(np.int32)], 1)
        outerMask = outerMask.astype(bool)
        rr = np.hypot(pts[:, 0] - cx, pts[:, 1] - cy)
        rTips, rValleys = float(np.percentile(rr, 98)), float(np.percentile(rr, 2))
        rEst = ((rTips - RING_WIDTH_FROM_TIPS) + (rValleys - RING_WIDTH_FROM_VALLEYS)) / 2
        grey = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        otsu, _ = cv2.threshold(grey[outerMask].reshape(-1, 1), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        thr = float(otsu) + 0.0
        light = (grey > thr) & outerMask
        for k in (int(RING_CLOSE_KERNEL), int(RING_CLOSE_KERNEL_2)):
            if k > 1:
                light = cv2.morphologyEx(light.astype(np.uint8), cv2.MORPH_CLOSE,
                                         cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))).astype(bool) & outerMask
        yy, xx = np.mgrid[:h, :w]
        d = np.hypot(xx - cx, yy - cy)
        radii = np.arange(rEst - RING_SEARCH - 2 * RING_STEP, rEst + RING_SEARCH + RING_STEP / 2, RING_STEP)
        share = []
        for r in radii:
            on = (np.abs(d - r) <= RING_STEP / 2 + 0.25) & outerMask
            share.append(float(light[on].mean()) if on.any() else 0.0)
        jumps = [(share[i] - (share[i - 1] + share[i - 2]) / 2, float(radii[i])) for i in range(2, len(radii))]
        _, rInner = max(jumps)
        out.update(found=True, centroid=(cx, cy), rInner=rInner, threshold=thr)
        return out

    # ------------------------------------------------------------------------------------------ 4. head by the rules
    @staticmethod
    def _loopFeatures(crop, cc, fr, e) -> Dict:
        hsv = cv2.cvtColor(cv2.GaussianBlur(crop, (3, 3), 0), cv2.COLOR_BGR2HSV).astype(int)
        metal = (hsv[..., 2] >= LOOP_V_MIN) & (hsv[..., 1] <= LOOP_S_MAX)
        _, _, d, a = _polar(crop.shape, cc)
        past = d - np.asarray(fr)[np.clip(a.astype(int), 0, NB - 1)]
        sec = _rel(a, e) <= LOOP_TOL
        band = (past >= -LOOP_IN) & (past <= LOOP_OUT) & sec
        dark = (band & ~metal).astype(np.uint8)
        n, lab, st, _ = cv2.connectedComponentsWithStats(dark, connectivity=4)
        edge = band & ~(cv2.erode(band.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0)
        touching = set(np.unique(lab[edge & (dark > 0)]).tolist())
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

    @staticmethod
    def _axes():
        return {"LH": PIN_AXIS_LH, "RH": PIN_AXIS_RH}

    @staticmethod
    def _headByRules(crop, cc, fr) -> Dict:
        """The study's findHeadBlue (CHANGES 312): the head rules at the two ends of each axis, the axis with the
        strongest rule taken. dict(found, end, side (the axis taken), oval=None, how)."""
        axes = CheckSplitPinAndWasher._axes()
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV).astype(int)
        bl = cv2.GaussianBlur(crop, (5, 5), 0).astype(int)
        _, _, d, a = _polar(crop.shape, cc)
        FR = fr[np.clip(a.astype(int), 0, NB - 1)]
        rg = bl[..., 2] - bl[..., 1]
        metal = (hsv[..., 2] >= RULE_HEAD_V_MIN) & (hsv[..., 1] <= RULE_HEAD_S_MAX) & (rg < RULE_PAINT_RG)
        cand = (d >= FR + RULE_HEAD_BAND[0]) & (d <= FR + RULE_HEAD_BAND[1]) & metal
        rank = {"eye": 0, "only": 1, "smaller": 2, "blob": 3}
        rules = {"eye": "the loop's eye", "only": "only this end projects", "smaller": "the smaller projection",
                 "blob": "the larger bright blob"}
        perAxis = []
        for side, ax in axes.items():
            e0, e1 = round(ax % 360, 1), round((ax + 180) % 360, 1)
            info = {}
            for e in (e0, e1):
                sec = _rel(a, e) <= RULE_HEAD_TOL
                n, lab, st, _ = cv2.connectedComponentsWithStats((cand & sec).astype(np.uint8), 8)
                k = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA])) if n > 1 else 0
                info[e] = dict(head=int(st[k, cv2.CC_STAT_AREA]) if k else 0)
                info[e].update(CheckSplitPinAndWasher._loopFeatures(crop, cc, fr, e))
            eyeHi, eyeLo = (e0, e1) if info[e0]["eye"] >= info[e1]["eye"] else (e1, e0)
            outHi, outLo = (e0, e1) if info[e0]["out"] >= info[e1]["out"] else (e1, e0)
            if info[eyeHi]["eye"] >= LOOP_EYE_MIN and info[eyeLo]["eye"] < LOOP_EYE_OTHER:
                head, key, strength = eyeHi, "eye", info[eyeHi]["eye"]
            elif info[outHi]["out"] >= LOOP_OUT_MIN and info[outLo]["out"] <= LOOP_OUT_NONE:
                head, key, strength = outHi, "only", info[outHi]["out"]
            elif info[outLo]["out"] >= LOOP_OUT_MIN:
                head, key, strength = outLo, "smaller", info[outLo]["out"]
            else:
                head = e0 if info[e0]["head"] >= info[e1]["head"] else e1
                key, strength = "blob", info[head]["head"]
            perAxis.append(dict(side=side, end=head, key=key, strength=strength, area=info[head]["head"]))
        best = min(perAxis, key=lambda x: (rank[x["key"]], -x["strength"], -x["area"]))
        found = best["key"] != "blob" or best["area"] >= RULE_HEAD_AREA_MIN
        both = ", ".join(f"{x['side']} axis {rules[x['key']]} at {x['end']:.0f} ({x['strength']})" for x in perAxis)
        return dict(found=found, end=best["end"], side=best["side"], oval=None, rule=best["key"],
                    how=f"4 ends ({both}); {rules[best['key']]}: head at {best['end']:.0f}")

    @staticmethod
    def _roughLegs(crop, cc, fr, rInner, centroid, legsAxis) -> np.ndarray:
        bl = cv2.GaussianBlur(crop, (5, 5), 0).astype(float)
        rg = bl[..., 2] - bl[..., 1]
        yy, xx, d, a = _polar(crop.shape, cc)
        FR = fr[np.clip(a.astype(int), 0, NB - 1)]
        din = np.hypot(xx - centroid[0], yy - centroid[1])
        roi = (_rel(a, legsAxis) <= ROUGH_SECTOR) & (din >= rInner) & (d <= FR + ROUGH_REACH)
        thr = max(_otsuClipped(rg[roi]), RULE_PAINT_RG)
        m = cv2.morphologyEx((roi & (rg > thr)).astype(np.uint8), cv2.MORPH_OPEN,
                             cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
        n, lab, st, _ = cv2.connectedComponentsWithStats(m, 8)
        keep = np.zeros(m.shape, bool)
        for k in range(1, n):
            if st[k, cv2.CC_STAT_AREA] >= ROUGH_AREA_MIN:
                keep |= lab == k
        return keep

    # ------------------------------------------------------------------------------------------ 5. outline
    @staticmethod
    def _corners(fo) -> list:
        f = np.where(np.isfinite(fo), fo, np.nanmedian(fo))
        fs = np.convolve(np.r_[f[-5:], f, f[:5]], np.ones(5) / 5, "same")[5:-5]
        ph = math.atan2(np.sum(fs * np.sin(12 * T)), np.sum(fs * np.cos(12 * T)))
        v = []
        for k in range(12):
            a0 = (math.degrees((ph + math.pi) / 12) + 30 * k) % 360
            idx = [(int(a0) - SCALLOP_CORNER_SEARCH + j) % NB for j in range(2 * SCALLOP_CORNER_SEARCH + 1)]
            v.append(idx[int(np.argmin(fs[idx]))])
        return sorted(set(v))

    @staticmethod
    def _refineOutline(crop, cc, fo, legsRough=None) -> Dict:
        """_legs_profile.refineOutline: dict(pts, fr, segs)."""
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
        V = CheckSplitPinAndWasher._corners(fo)
        n = len(V)
        shifts = np.arange(-SCALLOP_SHIFT, SCALLOP_SHIFT + SCALLOP_STEP / 2, SCALLOP_STEP)
        segs = []
        for i in range(n):
            a, b = V[i], V[(i + 1) % n]
            idx = np.arange(a, b if b > a else b + NB) % NB
            best = None
            for s in shifts:
                px, py = xs[idx] + s * nx[idx], ys[idx] + s * ny[idx]
                c = (_bilinear(grey, px - SCALLOP_GAP * nx[idx], py - SCALLOP_GAP * ny[idx])
                     - _bilinear(grey, px + SCALLOP_GAP * nx[idx], py + SCALLOP_GAP * ny[idx]))
                share = float(np.mean(c >= SCALLOP_CONTRAST_MIN))
                score = share + float(np.median(c)) / 255.0
                if best is None or score > best[0]:
                    best = (score, float(s), share, float(np.median(c)))
            obsc = float(onLegs[idx].mean())
            segs.append(dict(idx=idx, shift=best[1], share=best[2], contrast=best[3], obscured=obsc,
                             found=best[2] >= SCALLOP_GOOD_SHARE and obsc <= SCALLOP_OBSCURED_SHARE))
        cs = np.full(n, np.nan)
        for i in range(n):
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
        for i, sg in enumerate(segs):
            idx = sg["idx"]
            m = len(idx)
            c0, c1 = cs[i], cs[(i + 1) % n]
            if sg["found"]:
                k = max(min(SCALLOP_BLEND, m // 2), 1)
                sh = np.full(m, sg["shift"])
                sh = c0 + (sh - c0) * np.clip(np.arange(m) / k, 0, 1)
                sh = c1 + (sh - c1) * np.clip((m - 1 - np.arange(m)) / k, 0, 1)
            else:
                sh = c0 + (c1 - c0) * (np.arange(m) / max(m - 1, 1))
            per[idx] = sh
        pts = np.column_stack([xs + per * nx, ys + per * ny])
        ang = (np.degrees(np.arctan2(pts[:, 1] - cy, pts[:, 0] - cx)) % 360)
        rad = np.hypot(pts[:, 0] - cx, pts[:, 1] - cy)
        order = np.argsort(ang)
        fr = np.interp(np.arange(NB) + 0.5, ang[order], rad[order], period=360)
        return dict(pts=pts, fr=fr, segs=segs)

    @staticmethod
    def _checkOutlineOnce(outline, cc) -> Tuple[Dict, Dict]:
        fr = np.asarray(outline["fr"], float)
        nb = len(fr)
        fit, _, _ = _robustFit(fr.copy(), OUTLINE_HARMONICS)
        info = dict(fixed=0)
        if fit is None:
            info["note"] = "fit failed"
            return outline, info
        res = fr - fit
        off = np.abs(res) > OUTLINE_RES
        bad = np.zeros(nb, bool)
        for c0 in range(0, 360, OUTLINE_STEP):
            idx = np.arange(c0 - OUTLINE_WIN // 2, c0 + OUTLINE_WIN // 2) % nb
            share, mean = float(off[idx].mean()), float(np.abs(res[idx]).mean())
            if share > OUTLINE_SHARE or mean > OUTLINE_MEAN:
                bad[idx[off[idx]]] = True
        if not bad.any():
            return outline, info
        for _ in range(4):
            r = fr.copy()
            r[bad] = np.nan
            fit2, _, _ = _robustFit(r, OUTLINE_HARMONICS)
            if fit2 is None:
                info["note"] = "fit without the bad degrees failed"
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
        pad = np.zeros(nb, bool)
        for k in range(-OUTLINE_PAD, OUTLINE_PAD + 1):
            pad |= np.roll(bad, k)
        bad = pad
        r = fr.copy()
        r[bad] = np.nan
        fit2, _, _ = _robustFit(r, OUTLINE_HARMONICS)
        if fit2 is None:
            info["note"] = "fit without the bad degrees failed"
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
        info["fixed"] = int(bad.sum())
        out = dict(outline)
        out.update(pts=pts, fr=frNew)
        return out, info

    @staticmethod
    def _checkOutline(outline, cc) -> Tuple[Dict, int]:
        """Up to OUTLINE_ROUNDS rounds; -> (outline, degrees replaced)."""
        fixed = 0
        for _ in range(OUTLINE_ROUNDS):
            outline, one = CheckSplitPinAndWasher._checkOutlineOnce(outline, cc)
            if one.get("note") or not one["fixed"]:
                break
            fixed += one["fixed"]
        return outline, fixed

    @staticmethod
    def _fitOutline(outline, cc) -> Tuple[Dict, Optional[float]]:
        """-> (outline = the fitted curve all round, its 12-fold amplitude or None)."""
        fr = np.asarray(outline["fr"], float)
        fit, _, coef = _robustFit(fr.copy(), OUTLINE_FINAL_HARMONICS)
        if fit is None:
            return outline, None
        t = np.deg2rad(np.arange(len(fr)) + 0.5)
        pts = np.column_stack([cc[0] + fit * np.cos(t), cc[1] + fit * np.sin(t)])
        out = dict(outline)
        out.update(pts=pts, fr=fit)
        return out, float(np.hypot(coef["a12"], coef["b12"]))

    # ------------------------------------------------------------------------------------------ regions
    @staticmethod
    def _regions(geo, sector, fromPx, outer=None):
        """(region A, region B) (the study's regions(); B out to the inner edge's circle + outer = (n, e, w, s))."""
        crop, cc = geo["crop"], geo["cc"]
        h, w = crop.shape[:2]
        yy, xx = np.mgrid[:h, :w]
        a = np.degrees(np.arctan2(yy - cc[1], xx - cc[0])) % 360
        rel = np.abs(((a - geo["axis"]) + 180) % 360 - 180)
        sec = rel <= sector
        inside = np.zeros((h, w), np.uint8)
        cv2.fillPoly(inside, [np.round(geo["outline"]["pts"]).astype(np.int32)], 1)
        dist = cv2.distanceTransform((1 - inside).astype(np.uint8), cv2.DIST_L2, 5)
        ic = geo["innerCentre"]
        din = np.hypot(xx - ic[0], yy - ic[1])
        rIn = geo["rInnerUsed"]
        if outer is not None:
            n_, e_, w_, s_ = outer
            ang = np.arctan2(yy - ic[1], xx - ic[0])
            c, s = np.cos(ang), np.sin(ang)
            far = din <= rIn + c * c * np.where(c >= 0, e_, w_) + s * s * np.where(s >= 0, s_, n_)
        else:
            far = np.ones((h, w), bool)
        return sec & (din >= rIn) & (inside == 1), sec & (inside == 0) & (dist > fromPx - 0.5) & far

    # ------------------------------------------------------------------------------------------ 8. phase 1
    @staticmethod
    def _shallowRuns(mask, region, geo, minDepth, edge="outer", startPx=None):
        """The study's removeShallowOuterRuns: per ray from the inner edge's centre, the run of mask starting within
        startPx px of the region's outer / inner edge removed when shorter than minDepth px. -> (kept, removed)."""
        startPx = EDGE_START_PX if startPx is None else startPx
        mask = mask.astype(bool)
        removed = np.zeros_like(mask)
        if minDepth <= 0 or not mask.any():
            return mask, removed
        h, w = mask.shape
        ic = tuple(float(v) for v in geo["innerCentre"])
        ys, xs = np.nonzero(region)
        rMax = int(np.ceil(np.hypot(xs - ic[0], ys - ic[1]).max())) + 3
        rows = 360 * EDGE_RAYS_PER_DEG
        flags = cv2.WARP_POLAR_LINEAR | cv2.INTER_NEAREST | cv2.WARP_FILL_OUTLIERS
        P_reg = cv2.warpPolar(region.astype(np.uint8), (rMax, rows), ic, rMax, flags) > 0
        P_blk = cv2.warpPolar(mask.astype(np.uint8), (rMax, rows), ic, rMax, flags) > 0
        P_rem = np.zeros_like(P_blk)
        step = -1 if edge == "outer" else 1
        for k in np.nonzero(P_reg.any(axis=1))[0]:
            cols = np.nonzero(P_reg[k])[0]
            e = int(cols.max()) if edge == "outer" else int(cols.min())
            r = -1
            for o in range(int(startPx) + 1):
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
        removed = mask & back
        return mask & ~removed, removed

    @staticmethod
    def _seams(geo, region) -> np.ndarray:
        """Phase 1 (the study's runGuiPipeline, dark = 1): the seams in region A (crop coordinates)."""
        im, x0, y0 = geo["im"], geo["x0"], geo["y0"]
        h, w = region.shape
        full = np.zeros(im.shape[:2], bool)
        full[y0:y0 + h, x0:x0 + w] = region
        rgb = cv2.cvtColor(im, cv2.COLOR_BGR2RGB)
        s1 = bilateral_filter_masked(rgb, full, d=int(A_BILATERAL[0]), sigmaColor=float(A_BILATERAL[1]),
                                     sigmaSpace=float(A_BILATERAL[2]))
        s2 = pixContrastNorm_masked(s1, full, sx=int(A_CONTRAST[0]), sy=int(A_CONTRAST[1]), mindiff=int(A_CONTRAST[2]))
        s3 = pixUnsharpMaskingGray_masked(s2, full, halfwidth=int(A_UNSHARP[0]), fract=float(A_UNSHARP[1]))
        s4 = otsu_threshold_local_block_masked(s3, full, block_height=int(A_OTSU_BLOCK[0]), block_width=int(A_OTSU_BLOCK[1]),
                                               otsu_pct=float(A_OTSU_PCT))
        black = region & ~(s4[y0:y0 + h, x0:x0 + w] > 127)
        cleaned, _ = removeDotsHMT(black, int(A_DOT_MAX))
        afterOut, _ = CheckSplitPinAndWasher._shallowRuns(cleaned, region, geo, float(A_EDGE_DEPTH))
        afterRim, _ = CheckSplitPinAndWasher._shallowRuns(afterOut, region, geo, float(A_EDGE_DEPTH), edge="inner")
        return afterRim & region

    @staticmethod
    def _legsFromSeams(seams, region, geo, sector) -> np.ndarray:
        """Step A (the study's legsBySeamFill): region A's mask."""
        cc = geo["cc"]
        ys, xs = np.nonzero(region)
        dd = np.hypot(xs - cc[0], ys - cc[1])
        rIn, rOut = float(dd.min()), float(dd.max())
        sec = np.radians(sector)
        rMid = max((rIn + rOut) / 2.0, 1.0)
        stepA = 1.0 / rMid
        nA = int(np.ceil(2 * sec / stepA)) + 1
        a0 = np.radians(geo["axis"]) - sec
        r0 = int(np.floor(rIn)) - 1
        nR = int(np.ceil(rOut)) + 2 - r0
        th = a0 + np.arange(nA) * stepA
        rr = r0 + np.arange(nR, dtype=float)
        mx = (cc[0] + rr[:, None] * np.cos(th)[None, :]).astype(np.float32)
        my = (cc[1] + rr[:, None] * np.sin(th)[None, :]).astype(np.float32)
        sm = cv2.remap(region.astype(np.uint8), mx, my, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0) > 0
        sb = cv2.remap(seams.astype(np.uint8), mx, my, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0) > 0
        sd = (cv2.dilate(sb.astype(np.uint8), np.ones((1, LEG_SEAM_DILATE), np.uint8)) > 0) & sm

        def fillLines(B, M, F):
            for i in range(B.shape[0]):
                b, m = B[i], M[i]
                idx = np.nonzero(b)[0]
                for a, c in zip(idx[:-1], idx[1:]):
                    if 1 < c - a <= LEG_GAP + 1 and m[a + 1:c].all():
                        F[i, a + 1:c] = True
        fillS = np.zeros_like(sd)
        fillLines(sd, sm, fillS)
        fillT = np.zeros_like(sd.T)
        fillLines(sd.T, sm.T, fillT)
        legsS = sd | fillS | fillT.T
        h, w = region.shape
        yy, xx = np.mgrid[:h, :w]
        dx, dy = xx - cc[0], yy - cc[1]
        x = (((np.arctan2(dy, dx) - a0) % (2 * np.pi)) / stepA).astype(np.float32)
        y = (np.hypot(dx, dy) - r0).astype(np.float32)
        back = cv2.remap(legsS.astype(np.uint8), x, y, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0) > 0
        return back & region

    # ------------------------------------------------------------------------------------------ 7. head by its oval
    @staticmethod
    def _headByOval(geo) -> Dict:
        axes = CheckSplitPinAndWasher._axes()
        crop = geo["crop"]
        grey = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        whole, _ = CheckSplitPinAndWasher._regions(geo, 180, 0)       # the split pin washer all round
        seams = CheckSplitPinAndWasher._seams(geo, whole)
        inside = np.zeros(grey.shape, np.uint8)
        cv2.fillPoly(inside, [np.round(geo["outline"]["pts"]).astype(np.int32)], 1)
        yy, xx = np.mgrid[:grey.shape[0], :grey.shape[1]]
        dc = np.hypot(xx - geo["cc"][0], yy - geo["cc"][1])
        plate = (inside == 0) & (dc <= float(np.max(geo["outline"]["fr"])) + HEAD_PLATE_PX)
        t = _otsu(grey[plate]) if plate.any() else 255.0
        wire = ((plate & (grey > t)) | (cv2.dilate(seams.astype(np.uint8), np.ones((HEAD_WIRE_DILATE, HEAD_WIRE_DILATE), np.uint8)) > 0)).astype(np.float32)
        fr, cc = geo["outline"]["fr"], geo["cc"]
        ends = [(sd, round((axes[sd] + k) % 360, 1)) for sd in axes for k in (0, 180)]   # the 4 ends (CHANGES 337)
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
            eu, ev = HEAD_OVAL_EYE * C[:, 2:3] * np.cos(_OV_EYE)[None], HEAD_OVAL_EYE * C[:, 3:4] * np.sin(_OV_EYE)[None]
            qx = np.hstack([cx[:, None], cx[:, None] + eu * ex + ev * tx])
            qy = np.hstack([cy[:, None], cy[:, None] + eu * ey + ev * ty])
            ring = cv2.remap(wire, rx.astype(np.float32), ry.astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT) > 0.5
            eye = cv2.remap(wire, qx.astype(np.float32), qy.astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT) > 0.5
            quart = np.stack([ring[:, _OV_Q == q].mean(axis=1) for q in range(4)], 1)
            score = quart.min(axis=1) - eye.mean(axis=1)
            k = int(np.argmax(score))
            per[e] = dict(side=sd, score=float(score[k]), oval=(float(cx[k]), float(cy[k]), float(C[k, 2]), float(C[k, 3]), e))
        best = max(per, key=lambda e: per[e]["score"])
        second = max((v["score"] for e, v in per.items() if e != best), default=0.0)
        margin = per[best]["score"] - second
        return dict(found=margin >= HEAD_OVAL_MARGIN, end=best, side=per[best]["side"], score=per[best]["score"],
                    margin=margin, oval=per[best]["oval"], perEnd=per,
                    how=f"oval: {per[best]['side']} head at {best:.0f} deg, score {per[best]['score']:.2f}, margin {margin:.2f}")

    @staticmethod
    def _headFromOvalOrRules(ho, rules) -> Dict:
        """The study's headFromOvalOrRules (CHANGES 314): the oval's head when it found one; else the rules head when it
        came from a decisive rule (HEAD_RULES_FALLBACK), with the oval search's best oval at that end; else the oval's."""
        if ho.get("found") or not (rules or {}).get("found") or rules.get("rule") not in HEAD_RULES_FALLBACK:
            return ho
        per = (ho.get("perEnd") or {}).get(rules["end"])
        if per is None:
            return ho
        return dict(ho, found=True, end=rules["end"], side=per["side"], score=per["score"], oval=per["oval"],
                    how=f"rules head at {rules['end']:.0f} deg ({rules['rule']}; the oval search found none - {ho.get('how', '')})")

    # ------------------------------------------------------------------------------------------ 7a. head search (v2)
    @staticmethod
    def _ell(k):
        return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))

    @staticmethod
    def _bilateralInMask(grey, mask, d, sigmaColor, sigmaSpace):
        """The study's bilateralInMask: OpenCV's bilateral weights (round window d x d), neighbours outside the mask
        weighted 0; only the mask's pixels are written."""
        g = grey.astype(np.float32)
        rad = d // 2
        pad = np.pad(g, rad, mode="edge")
        pm = np.pad(mask, rad, mode="constant", constant_values=False)
        num = np.zeros_like(g)
        den = np.zeros_like(g)
        h, w = g.shape
        for dy in range(-rad, rad + 1):
            for dx in range(-rad, rad + 1):
                if dx * dx + dy * dy > rad * rad:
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

    @staticmethod
    def _outerProfileCurvature(m, d, a):
        """The study's outerProfileCurvature: region m's outer profile (per 1 px of arc round C, its pixel farthest from
        C) and the radius of the circle fitted to it by least squares. -> (radius, points, circle or None)."""
        ys, xs = np.nonzero(m)
        dm, am = d[ys, xs], a[ys, xs]
        ang0 = float(np.degrees(np.arctan2(np.sin(np.radians(am)).mean(), np.cos(np.radians(am)).mean())))
        rel = np.radians((am - ang0 + 180) % 360 - 180)
        b = np.round(rel * dm.mean()).astype(int)
        pts = []
        for q in np.unique(b):
            k = np.nonzero(b == q)[0]
            j = k[int(dm[k].argmax())]
            pts.append((float(xs[j]), float(ys[j])))
        P = np.asarray(pts)
        if len(P) < HEAD_TOP_PROFILE_MIN:
            return float("inf"), P, None
        A = np.c_[2 * P[:, 0], 2 * P[:, 1], np.ones(len(P))]
        sol, *_ = np.linalg.lstsq(A, (P ** 2).sum(1), rcond=None)
        cx, cy, c0 = sol
        r2 = c0 + cx * cx + cy * cy
        if not np.isfinite(r2) or r2 <= 0:
            return float("inf"), P, None
        r = float(np.sqrt(r2))
        return r, P, (float(cx), float(cy), r)

    @staticmethod
    def _sideAxes(side: str):
        """The pin axes to look on (CHANGES 352): the side's (LH / RH, from the QR code); both when the side is unknown."""
        return [PIN_AXIS_LH] if side == "LH" else [PIN_AXIS_RH] if side == "RH" else [PIN_AXIS_LH, PIN_AXIS_RH]

    @staticmethod
    def _pinAxisOff(x: float, y: float, wx: float, wy: float, side: str) -> float:
        """Step 1 (CHANGES 352): deg between the line from a region's centre to the split pin washer's centre and the
        nearest pin axis of the side, the axis taken as a line (the head may be at either end)."""
        ang = np.degrees(np.arctan2(y - wy, x - wx))
        return float(min(abs(((ang - ax) + 90) % 180 - 90) for ax in CheckSplitPinAndWasher._sideAxes(side)))

    @staticmethod
    def _contactSpan(tang: np.ndarray) -> float:
        """Rule 3b's alternative (CHANGES 352): the total angular span (deg) of a region's contacts with the scallop
        profile - its touching pixels' angles, split into contacts where HEAD_TOP_TOUCH_GAP_DEG or more apart."""
        if not len(tang):
            return 0.0
        gaps = np.diff(np.r_[tang, tang[0] + 360])
        cut = np.nonzero(gaps >= HEAD_TOP_TOUCH_GAP_DEG)[0]
        if not len(cut):
            return 360.0
        starts, ends = (cut + 1) % len(tang), np.r_[cut[1:], cut[0]]
        return float(sum((tang[e] - tang[b]) % 360 for b, e in zip(starts, ends)))

    @staticmethod
    def _rule3Keeps(x) -> bool:
        """Rule 3 (no region re-enters): (3a) an ellipse axis within HEAD_TOP_AXIS_TOL of the line to the washer's
        centre; (3b) touching the scallops once -> major / minor axis within HEAD_TOP_AXIS_RATIO, or (CHANGES 352) its
        contact spanning HEAD_TOP_CONTACT_SPAN deg; (3c) outer-profile radius above HEAD_TOP_RCURV_MIN."""
        lo, hi = HEAD_TOP_AXIS_RATIO
        sLo, sHi = HEAD_TOP_CONTACT_SPAN
        ratioOk = x["contacts"] != 1 or (x.get("axisRatio") is not None and lo <= x["axisRatio"] <= hi) \
            or sLo <= x.get("contactSpan", 0.0) <= sHi
        return bool(x["aligned"] and ratioOk and x["rCurv"] > HEAD_TOP_RCURV_MIN)

    @staticmethod
    def _headSearchV3(geo) -> Dict:
        """The study's headSearchV3: part 1 - the head's top over the plate washer (rules 1 - 3e); part 2 - its outline
        over the split pin washer; the oval fitted to it. dict(ok, why, C1, angle, oval)."""
        C = CheckSplitPinAndWasher
        ell = C._ell
        crop, cc, fr = geo["crop"], geo["cc"], np.asarray(geo["outline"]["fr"])
        _mo = cv2.moments(np.asarray(geo["outline"]["pts"], np.float32))         # the split pin washer's centre
        wx0, wy0 = _mo["m10"] / _mo["m00"], _mo["m01"] / _mo["m00"]               # = the fitted scallop outline's centroid
        side = geo.get("side", "auto")                                           # CHANGES 352: LH / RH / auto
        grey = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        h, w = grey.shape
        _, _, d, a = _polar(crop.shape, cc)
        inside = np.zeros((h, w), np.uint8)
        cv2.fillPoly(inside, [np.round(geo["outline"]["pts"]).astype(np.int32)], 1)
        # ---- part 1
        R = float(np.mean(fr)) + HEAD_TOP_BAND_PX
        band = (inside == 0) & (d <= R)
        t = _otsu(grey[band]) if band.any() else 255.0
        thr = max(HEAD_TOP_OTSU_MIN, t * HEAD_TOP_OTSU_FACTOR)
        white0 = band & (grey >= thr)
        white1, _ = removeDotsHMT(white0, HEAD_TOP_DOTS_MAX)
        white2 = (cv2.morphologyEx(white1.astype(np.uint8), cv2.MORPH_CLOSE, ell(HEAD_TOP_HOLES)) > 0) & band
        dist = cv2.distanceTransform((1 - inside).astype(np.uint8), cv2.DIST_L2, 3)            # from the scallop profile

        def measure(img):
            n, lab, cs_, _ = cv2.connectedComponentsWithStats(img.astype(np.uint8), 8)
            regs = []
            for q in range(1, n):
                if cs_[q, cv2.CC_STAT_AREA] < HEAD_TOP_REGION_MIN:
                    continue
                m = lab == q
                ys, xs = np.nonzero(m)
                P = np.c_[xs, ys].astype(float)
                P -= P.mean(0)
                ev = np.maximum(np.linalg.eigvalsh(np.cov(P.T)), 1e-6)
                elong = float(np.sqrt(ev[1] / ev[0]))
                ang = float(np.degrees(np.arctan2(ys.mean() - cc[1], xs.mean() - cc[0])) % 360)
                tang = np.sort(a[m & (dist <= HEAD_TOP_TOUCH_PX)])
                contacts = 0
                if len(tang):
                    gaps = np.diff(np.r_[tang, tang[0] + 360])
                    contacts = max(1, int((gaps >= HEAD_TOP_TOUCH_GAP_DEG).sum()))
                rel = (a[m] - ang + 180) % 360 - 180
                reach = float(dist[m].max())
                bbox = int(max(cs_[q, cv2.CC_STAT_WIDTH], cs_[q, cv2.CC_STAT_HEIGHT]))
                nearC = float(d[m].min())
                angSpan = float(rel.max() - rel.min())
                outer = float((d[m] >= R - 2).mean())
                rS = float(np.mean(fr))
                lim = dict(box=HEAD_TOP_BOX_MAX * rS, near=float(np.max(fr)) + HEAD_TOP_NEAR_C * rS,
                           aMax=HEAD_TOP_AREA_MAX * rS * rS, aMin=HEAD_TOP_AREA_MIN * rS * rS, reach=HEAD_TOP_REACH_MAX * rS)
                axisOff, axisRatio = None, None
                cs2, _ = cv2.findContours(m.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
                per = max(cs2, key=len) if cs2 else None
                if per is not None and len(per) >= 5:
                    (ex, ey), (ew, eh), ea = cv2.fitEllipse(per.astype(np.float32))
                    major = ea + 90 if ew < eh else ea
                    axisRatio = float(max(ew, eh) / max(min(ew, eh), 1e-6))
                    toW = float(np.degrees(np.arctan2(wy0 - ey, wx0 - ex)))
                    axisOff = float(abs((major - toW + 90) % 180 - 90))         # 0 = the major axis along the line
                aligned = axisOff is not None and min(axisOff, 90 - axisOff) <= HEAD_TOP_AXIS_TOL
                posOff = C._pinAxisOff(float(xs.mean()), float(ys.mean()), wx0, wy0, side)     # CHANGES 352: step 1
                contactSpan = C._contactSpan(tang)
                area = int(m.sum())
                fails = [f for f, bad in (("box", bbox > lim["box"]), ("nearest", nearC > lim["near"]),
                                          ("area max", area > lim["aMax"]), ("area min", area < lim["aMin"]),
                                          ("reach", reach > lim["reach"]), ("span", angSpan > HEAD_TOP_ANGSPAN_MAX),
                                          ("outer circle", outer > HEAD_TOP_OUTER_SHARE_MAX),
                                          ("pin axis", posOff > HEAD_TOP_AXIS_WINDOW)) if bad]
                rCurv, _, _ = C._outerProfileCurvature(m, d, a)
                regs.append(dict(mask=m, area=area, contacts=contacts, angle=ang, linear=elong >= HEAD_TOP_LINEAR_ELONG,
                                 fails=fails, aligned=aligned, axisRatio=axisRatio, rCurv=rCurv, posOff=posOff,
                                 contactSpan=contactSpan))
            return regs

        regs2 = measure(white2)                    # the join only for the pieces that may be the head's top
        joinable = np.zeros_like(white2)
        for x in regs2:
            if not x["linear"] and not any(f in ("nearest", "outer circle") for f in x["fails"]):
                joinable |= x["mask"]
        others = [x for x in regs2 if not (x["mask"] & joinable).any()]
        joined = ((cv2.morphologyEx(joinable.astype(np.uint8), cv2.MORPH_CLOSE, ell(HEAD_TOP_JOIN)) > 0) & band) \
            if HEAD_TOP_JOIN else joinable
        regs = measure(joined) + others
        curved = [x for x in regs if not x["linear"] and not x["fails"]]
        reent = [x for x in curved if x["contacts"] >= 2]
        if len(reent) == 1:                                                                  # rule 1
            head, why = reent[0], "the only region re-entering the scallop profile"
        elif reent or [x for x in curved if C._rule3Keeps(x)]:                               # rules 2 / 3
            pool = reent or [x for x in curved if C._rule3Keeps(x)]
            allSmall = not reent and all(x["rCurv"] < HEAD_TOP_RCURV_ALL_SMALL for x in pool)
            head = (max if allSmall else min)(pool, key=lambda x: x["rCurv"])
            why = ((f"{len(reent)} regions re-enter: the smallest" if reent else
                    "none re-enters: (3a - 3c) " + ("(3d) all small, the largest" if allSmall else "(3e) the smallest"))
                   + f" outer-profile radius, {head['rCurv']:.1f} px")
        elif not curved:                                       # (a) no candidate at all: NOT OK, no fallback head
            return dict(ok=False, fallback=False, why="no curved white region in the band within the limits")
        else:                                                  # (b) candidates, none kept: the earlier head search
            return dict(ok=False, why="none re-enters and no candidate passes rules 3a - 3c")
        img = np.zeros((h, w), np.uint8)
        img[head["mask"]] = 255
        filled = cv2.morphologyEx(img, cv2.MORPH_CLOSE, ell(HEAD_TOP_FILL))
        ys, xs = np.nonzero(filled)
        C1 = (float(xs.mean()), float(ys.mean()))
        ang = float(np.degrees(np.arctan2(C1[1] - cc[1], C1[0] - cc[0])) % 360)
        S = np.abs((a - ang + 180) % 360 - 180) <= HEAD_TOP_SECTOR
        F1black = filled > 0
        # ---- part 2: the split pin washer between the inner edge and the scallop outline
        ic = geo["innerCentre"]
        top = dict(cx=float(ic[0]), cy=float(ic[1]), r=float(geo["rInnerUsed"]))
        mask = (inside > 0) & (np.hypot(np.arange(w)[None, :] - top["cx"], np.arange(h)[:, None] - top["cy"]) >= top["r"])
        whiteW = np.full_like(grey, 255)
        whiteW[mask] = grey[mask]
        bd, bsc, bss = HEAD_OUTLINE_BILATERAL
        x1 = C._bilateralInMask(whiteW, mask, int(bd), float(bsc), float(bss))
        csx, csy, cmd = HEAD_OUTLINE_CONTRAST
        x2 = pixContrastNorm_masked(x1, mask, sx=int(csx), sy=int(csy), mindiff=int(cmd))
        gsx, gsy, gth, gmc, gbg, gmx, gmy = HEAD_OUTLINE_BGNORM
        x3 = pixBackgroundNorm_masked(x2, mask, sx=int(gsx), sy=int(gsy), thresh=int(gth), mincount=int(gmc),
                                      bgval=int(gbg), smoothx=int(gmx), smoothy=int(gmy))
        b = otsu_threshold_global_masked(x3, mask).copy()
        b[~mask] = 255
        black = (b == 0) & mask
        kept = black & S
        filled7 = (cv2.morphologyEx(kept.astype(np.uint8), cv2.MORPH_CLOSE, ell(HEAD_OUTLINE_FILL)) > 0) & mask & S
        distOut = cv2.distanceTransform(inside, cv2.DIST_L2, 3)
        distIn = np.hypot(np.arange(w)[None, :] - top["cx"], np.arange(h)[:, None] - top["cy"]) - top["r"]
        stripped = filled7 & (distOut > HEAD_OUTLINE_EDGE_STRIP) & (distIn > HEAD_OUTLINE_EDGE_STRIP)
        n, lab, cs_, _ = cv2.connectedComponentsWithStats(stripped.astype(np.uint8), 8)
        clean = np.zeros_like(stripped)
        for q in range(1, n):
            if cs_[q, cv2.CC_STAT_AREA] >= HEAD_OUTLINE_SPECK:
                clean |= lab == q
        F2 = cv2.morphologyEx(clean.astype(np.uint8), cv2.MORPH_CLOSE, ell(HEAD_OUTLINE_CLOSE)) > 0
        both = cv2.morphologyEx((F2 | F1black).astype(np.uint8), cv2.MORPH_CLOSE, ell(HEAD_OUTLINE_CLOSE_FINAL)) > 0
        n, lab, _, _ = cv2.connectedComponentsWithStats(both.astype(np.uint8), 8)
        ids = np.unique(lab[F1black])
        blob = np.isin(lab, ids[ids > 0])
        cs = cv2.findContours(blob.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]
        cMax = max(cs, key=cv2.contourArea)
        if len(cMax) < 5:
            return dict(ok=False, fallback=False, why="the head's outline has fewer than 5 points")
        (ex, ey), (ow, oh), oe = cv2.fitEllipse(cMax)
        return dict(ok=True, why=why, C1=C1, angle=ang, oval=(float(ex), float(ey), float(ow) / 2, float(oh) / 2, float(oe)))

    @staticmethod
    def _noHead(geo, how: str) -> Dict:
        """No split pin head (CHANGES 341): found=False, no oval -> _assess says "no split pin head" (NOT OK). The
        rules head's end is kept only so that the legs' regions can still be built for the picture and the log."""
        return dict(geo["headRule"], found=False, oval=None, score=0.0, margin=0.0, how=how)

    @staticmethod
    def _headV3(geo) -> Dict:
        """The study's headV3: the head by _headSearchV3, snapped to the nearest of the 4 axis ends. Candidates over
        the plate washer but none kept -> the earlier head search (the oval at the 4 ends, else the decisive rules
        head). No candidate at all, the head's outline under 5 points or the search failing -> no head (found=False:
        NOT OK), never a default head (CHANGES 341)."""
        C = CheckSplitPinAndWasher
        v1 = C._headFromOvalOrRules(C._headByOval(geo), geo["headRule"])
        try:
            r = C._headSearchV3(geo)
        except Exception as e:
            r = dict(ok=False, fallback=False, why=f"failed: {e}")
        if not r["ok"] and not r.get("fallback", True):
            return C._noHead(geo, f"head (v3): {r['why']} - no head (NOT OK)")
        if not r["ok"] and not HEAD_TOP_FALLBACK:                                # CHANGES 352: the earlier search off
            return C._noHead(geo, f"head (v3): {r['why']} - the earlier head search is off (head.top.fallback) - no head (NOT OK)")
        if not r["ok"]:
            return dict(v1, how=f"head (v3): {r['why']} - earlier head search: {v1.get('how', '')}")
        axes = C._axes()
        axisEnds = {round((axes[sd] + q) % 360, 1): sd for sd in axes for q in (0, 180)}
        end = min(axisEnds, key=lambda e: abs((e - r["angle"] + 180) % 360 - 180))
        return dict(found=True, end=end, side=axisEnds[end], score=0.0, margin=0.0, oval=r["oval"], mask=None, area=0,
                    perEnd=v1.get("perEnd"),
                    how=f"head (v3) at the {axisEnds[end]} axis end {end:.0f} deg (C1 at {r['angle']:.0f} deg; {r['why']})")

    # ------------------------------------------------------------------------------------------ 9. phase 2
    @staticmethod
    def _maskedBilateral(grey, mask, d, sigmaColor, sigmaSpace):
        """Bilateral with every neighbour from inside the mask only (the study's maskedBilateral)."""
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

    @staticmethod
    def _regionB(geo, region) -> Tuple[np.ndarray, float, float]:
        """-> (region B's mask, Otsu, threshold)."""
        grey = cv2.cvtColor(geo["crop"], cv2.COLOR_BGR2GRAY)
        filt = CheckSplitPinAndWasher._maskedBilateral(grey, region, int(B_BILATERAL[0]), float(B_BILATERAL[1]),
                                                       float(B_BILATERAL[2]))
        t0 = _otsu(filt[region]) if region.any() else 0.0
        t = max(float(B_MIN_THRESHOLD), t0 * float(B_OTSU_PCT) / 100.0)
        bright = region & (filt > t)
        if B_EDGE_DEPTH > 0 and bright.any():
            k1, _ = CheckSplitPinAndWasher._shallowRuns(bright, region, geo, float(B_EDGE_DEPTH), edge="outer")
            k2, _ = CheckSplitPinAndWasher._shallowRuns(k1, region, geo, float(B_EDGE_DEPTH), edge="inner")
        else:
            k2 = bright
        return k2, t0, t

    # ------------------------------------------------------------------------------------------ 10. verdict
    @staticmethod
    def _regionX(geo, d) -> Tuple[np.ndarray, np.ndarray]:
        """Region X (CHANGES 348, Uddi 2026-12-03): beyond the fitted scallop outline pushed out by A_PAST_PX px (radially
        from its centroid O) for +- REGION_X_ARC_DEG round d (the unit direction C -> A), then beyond the two straight
        lines from that arc's ends at +- REGION_X_EDGE_DEG to d (with 30 / 120 deg: the arc's tangents there).
        -> (mask (crop, uint8 0 / 1), the boundary to draw: 200 px of each line, the arc between)."""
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

    @staticmethod
    def _assess(geo, red) -> Dict:
        out = dict(ok=False, reasons=[], C=None, A=None, inX=0, outX=int(red.sum()))
        h = geo.get("head") or {}
        if not h.get("found") or h.get("oval") is None:
            out["reasons"].append("no split pin head")
            return out
        cx, cy = h["oval"][:2]
        mo = cv2.moments(np.asarray(geo["outline"]["pts"], np.float32))      # the fitted scallop outline's centroid
        wx, wy = mo["m10"] / mo["m00"], mo["m01"] / mo["m00"]
        d = np.array([wx - cx, wy - cy], float)
        if np.hypot(*d) < 1e-6:
            out["reasons"].append("head oval at the washer's centre")
            return out
        d /= np.hypot(*d)
        poly = np.round(geo["outline"]["pts"]).astype(np.float32).reshape(-1, 1, 2)
        A = None
        for t in np.arange(np.hypot(wx - cx, wy - cy), 400.0, 0.25):
            px, py = cx + t * d[0], cy + t * d[1]
            if cv2.pointPolygonTest(poly, (float(px), float(py)), False) < 0:
                A = (float(px + A_PAST_PX * d[0]), float(py + A_PAST_PX * d[1]))
                break
        if A is None:
            out["reasons"].append("point A not found")
            return out
        Xm, edge = CheckSplitPinAndWasher._regionX(geo, d)
        X = Xm > 0
        inX, outX = int((red & X).sum()), int((red & ~X).sum())
        out.update(C=(float(cx), float(cy)), A=A, inX=inX, outX=outX, dir=(float(d[0]), float(d[1])), edge=edge)
        if inX > SPLITPIN_X_RED_MAX:
            out["reasons"].append(f"{inX} px of red in region X (> {SPLITPIN_X_RED_MAX})")
        if outX < OK_MIN_RED:
            out["reasons"].append(f"only {outX} px of red outside region X (< {OK_MIN_RED})")
        out["ok"] = not out["reasons"]
        return out

    # ------------------------------------------------------------------------------------------ the whole check
    @staticmethod
    def measure(anImage: np.ndarray, model: str = DOST, side: str = "auto") -> Dict:
        """Every step on a BGR picture; side LH / RH (from the QR code) or auto (both pin axes) for the head search's
        step 1 (CHANGES 352; no side before). dict(ok, reason, values, geo)
        - geo: im (1280 x 720), x0, y0, crop, cc, outline, rInnerUsed, innerCentre, head, axis, regionA / regionB,
        maskA / maskB, red (crop coordinates), assessment."""
        C = CheckSplitPinAndWasher
        if model not in (DOST, DOSTPLUS) or side not in ("LH", "RH", "auto"):          # CHANGES 353: log the defaults
            _src = getFullyQualifiedName(__file__, CheckSplitPinAndWasher)
            if model not in (DOST, DOSTPLUS):
                logBoth('logWarning', _src, f"CheckSplitPinAndWasher: model {model!r} not DOST / DOSTPLUS - "
                                            f"taken as DOST (default)", MessageType.RISK)
            if side not in ("LH", "RH", "auto"):
                logBoth('logWarning', _src, f"CheckSplitPinAndWasher: side {side!r} not LH / RH / auto - taken as auto "
                                            f"(default: both pin axes)", MessageType.RISK)
        result = dict(ok=False, reason="", values={}, geo=None)
        im = cv2.resize(anImage, (1280, 720))
        geo = dict(im=im, side=side if side in ("LH", "RH") else "auto")
        result["geo"] = geo
        values = result["values"]
        holes = FindHubHoles.findHoles(im.copy(), DOSTPLUS if model == DOSTPLUS else DOST, check="splitpin")
        if not holes.get("found"):
            result["reason"] = f"the hub's holes not found ({holes.get('reason')})"
            return result
        dx, dy = C.HUB_OFFSET_DOSTPLUS if model == DOSTPLUS else C.HUB_OFFSET_DOST
        expected = (float(holes["cx"]) + float(dx), float(holes["cy"]) + float(dy))
        values["holes"] = f"({holes['cx']:.1f}, {holes['cy']:.1f}) r {holes['radius']:.1f}"
        w = C._washer(im, model, expected)
        if w["fo"] is None:
            result["reason"] = f"no split pin washer ({w['reason']})"
            return result
        x0, y0, cc = w["x0"], w["y0"], tuple(w["cc"])
        crop = im[y0:y0 + 2 * CROP_HALF, x0:x0 + 2 * CROP_HALF].copy()
        geo.update(x0=x0, y0=y0, crop=crop, cc=cc)
        R = C._ring(crop, w["fo"], cc)
        if not R["found"]:
            result["reason"] = f"no split pin washer (inner edge not found: {R['reason']})"
            return result
        head0 = C._headByRules(crop, cc, w["fo"])
        rough = C._roughLegs(crop, cc, w["fo"], R["rInner"], R["centroid"], (head0["end"] + 180) % 360) if head0["found"] else None
        outline = C._refineOutline(crop, cc, w["fo"], rough)
        outline, fixed = C._checkOutline(outline, cc)
        outline, scallop = C._fitOutline(outline, cc)
        values["outline"] = f"{fixed} deg replaced, scallop amplitude " + (f"{scallop:.2f}" if scallop is not None else "-")
        if scallop is None or scallop < WASHER_SCALLOP_MIN:
            result["reason"] = ("no split pin washer with its scallop pattern (" +
                                (f"12-fold amplitude {scallop:.2f} px < {WASHER_SCALLOP_MIN:g})" if scallop is not None
                                 else "outline fit failed)"))
            return result
        geo["outline"] = outline
        # 6. inner edge used: longest bright run below the outermost outline radius
        greyC = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        ang = np.deg2rad(np.arange(0, 360, 0.5))
        geo["rInnerUsed"], geo["innerCentre"], innerHow = R["rInner"], R["centroid"], "ring's edge"
        try:
            pts0 = np.asarray(outline["pts"], float)
            mo = cv2.moments(pts0.astype(np.float32))
            mcx, mcy = mo["m10"] / mo["m00"], mo["m01"] / mo["m00"]
            rMax = float(np.hypot(pts0[:, 0] - mcx, pts0[:, 1] - mcy).max())
            ds = np.arange(0, INNER_RUN_MAX_D + 1)
            runs = []
            for dd in ds:
                rr = rMax - dd
                xs = np.clip(np.round(mcx + rr * np.cos(ang)).astype(int), 0, crop.shape[1] - 1)
                ys = np.clip(np.round(mcy + rr * np.sin(ang)).astype(int), 0, crop.shape[0] - 1)
                b = greyC[ys, xs] > R["threshold"]
                runs.append(C._longestRun(b) / len(ang))
            runs = np.array(runs)
            d0, d1 = min(INNER_RUN_FROM, INNER_RUN_TO), max(INNER_RUN_FROM, INNER_RUN_TO)
            dsU, runsU = ds[d0:d1 + 1], runs[d0:d1 + 1]
            drops = runsU[:-1] - runsU[1:]
            if len(drops) and drops.max() >= INNER_RUN_MIN_DROP:
                k = int(np.argmax(drops))
                geo["rInnerUsed"], geo["innerCentre"] = float(rMax - dsU[k]), (mcx, mcy)
                innerHow = f"longest bright run, r {geo['rInnerUsed']:.1f}"
        except Exception as e:
            innerHow = f"ring's edge (longest bright run failed: {e})"
        values["inner"] = innerHow
        geo["head"] = C._headByRules(crop, cc, outline["fr"])              # its end kept for the axis when no head
        geo["headRule"] = geo["head"]
        geo["axis"] = (geo["head"]["end"] + 180) % 360
        try:
            geo["head"] = C._headV3(geo)                                    # the study's headV3 (study v2)
        except Exception as e:
            geo["head"] = C._noHead(geo, geo["headRule"]["how"] + f" (head search failed: {e}) - no head (NOT OK)")
        geo["axis"] = (geo["head"]["end"] + 180) % 360
        values["head"] = geo["head"]["how"] + ("" if geo["head"]["found"] else " - not found")
        regA, _ = C._regions(geo, SECTOR_A, 0)
        _, regB = C._regions(geo, SECTOR_B, REGION_B_FROM, tuple(REGION_B_OUTER))
        if regA.any():
            mA = C._legsFromSeams(C._seams(geo, regA), regA, geo, SECTOR_A)
        else:
            mA = np.zeros_like(regA)
        mB, otsuB, thrB = C._regionB(geo, regB)
        geo.update(regionA=regA, regionB=regB, maskA=mA, maskB=mB)
        red = mA | mB
        white = np.full(red.shape, 255, np.uint8)
        white[red] = 0
        red = cv2.morphologyEx(white, cv2.MORPH_OPEN, np.ones((JOIN_KERNEL, JOIN_KERNEL), np.uint8)) == 0
        geo["red"] = red
        values["masks"] = (f"A {int(mA.sum())} px, B {int(mB.sum())} px (threshold {thrB:.1f}, Otsu {otsuB:.0f}), "
                           f"joined {int(red.sum())} px")
        a = C._assess(geo, red)
        geo["assessment"] = a
        if a.get("A") is not None:
            values["regionX"] = f"red {a['inX']} px in region X, {a['outX']} px outside"
        result["ok"] = bool(a["ok"])
        result["reason"] = "; ".join(a["reasons"])
        return result

    @staticmethod
    def _longestRun(b: np.ndarray) -> int:
        if b.all():
            return len(b)
        if not b.any():
            return 0
        k = int(np.argmin(b))
        r = np.roll(b, -k)
        best = cur = 0
        for v in r:
            cur = cur + 1 if v else 0
            best = max(best, cur)
        return best

    @staticmethod
    def markedPicture(result: Dict) -> Optional[np.ndarray]:
        """Outlines only: washer dark green 2 px, head oval dark blue 2 px, the legs red where they lie over the plate
        washer (outside the scallop outline, CHANGES 348), line C - A and region X's boundary."""
        geo = result.get("geo") or {}
        im = geo.get("im")
        if im is None:
            return None
        if geo.get("outline") is None:
            marked = im.copy()
            cv2.rectangle(marked, (2, 2), (marked.shape[1] - 3, marked.shape[0] - 3), RED, 4)
            return marked
        x0, y0 = geo["x0"], geo["y0"]
        h, w = geo["crop"].shape[:2]
        full = np.zeros(im.shape[:2], bool)
        red = geo.get("red")
        if red is not None:
            inside = np.zeros((h, w), np.uint8)              # CHANGES 348: the legs only over the plate washer
            cv2.fillPoly(inside, [np.round(geo["outline"]["pts"]).astype(np.int32)], 1)
            full[y0:y0 + h, x0:x0 + w] = red & (inside == 0)
        marked = _fill(im, full, LEGS_COLOUR, LEGS_ALPHA)
        off = np.array([x0, y0], float)
        sh = lambda p: (int(round((p[0] + off[0]) * 4)), int(round((p[1] + off[1]) * 4)))   # 1/4 px (shift 2)
        pts = np.round((np.asarray(geo["outline"]["pts"], float) + off) * 4).astype(np.int32)
        cv2.polylines(marked, [pts], True, WASHER_COLOUR, LINE_PX, cv2.LINE_AA, shift=2)
        head = geo.get("head") or {}
        if head.get("found") and head.get("oval") is not None:
            cx, cy, a, b, e = head["oval"]
            ex, ey = np.cos(np.radians(e)), np.sin(np.radians(e))
            ov = np.stack([cx + a * np.cos(_OV_TH) * ex - b * np.sin(_OV_TH) * ey,
                           cy + a * np.cos(_OV_TH) * ey + b * np.sin(_OV_TH) * ex], 1)
            cv2.polylines(marked, [np.round((ov + off) * 4).astype(np.int32)], True, HEAD_COLOUR, LINE_PX, cv2.LINE_AA, shift=2)
        a = geo.get("assessment") or {}
        if a.get("A") is not None:
            (cx, cy), (ax, ay), (dx, dy) = a["C"], a["A"], a["dir"]
            cv2.line(marked, sh((cx, cy)), sh((ax, ay)), LINE_COLOUR, LINE_PX, cv2.LINE_AA, shift=2)
            col = GREEN if a["ok"] else RED
            if a.get("edge") is not None:                    # CHANGES 348: the arc along the outline and the two lines
                cv2.polylines(marked, [np.round((np.asarray(a["edge"], float) + off) * 4).astype(np.int32)], False, col,
                              LINE_PX, cv2.LINE_AA, shift=2)
        return marked

    @staticmethod
    def sideFromQRCode(componentQRCode: Optional[str]) -> Tuple[str, str]:
        """(model, side): DOST / DOSTPLUS (an unknown model is taken as DOST, as CheckCap) and LH / RH ("auto" when
        the QR code names no side); each default with a warning in the log (CHANGES 353)."""
        modelName, lhsRhs, _ = getModel_LHSRHS_AndTonnage(componentQRCode)
        model = DOSTPLUS if modelName == DOSTPLUS else DOST
        side = {"LHS": "LH", "RHS": "RH"}.get(str(lhsRhs).strip().upper(), "auto")
        if modelName not in (DOST, DOSTPLUS) or side == "auto":
            _src = getFullyQualifiedName(__file__, CheckSplitPinAndWasher)
            if modelName not in (DOST, DOSTPLUS):
                logBoth('logWarning', _src, f"CheckSplitPinAndWasher: QR code {componentQRCode!r} gives model "
                                            f"{modelName!r} - taken as DOST (default)", MessageType.RISK)
            if side == "auto":
                logBoth('logWarning', _src, f"CheckSplitPinAndWasher: QR code {componentQRCode!r} gives side "
                                            f"{lhsRhs!r} - taken as auto (default: both pin axes)", MessageType.RISK)
        return model, side

    @staticmethod
    def checkSplitPinAndWasher(anImage: np.ndarray, currentPictures: Dict[str, np.ndarray | None] = None,
                               componentQRCode: str = DOST, gamma: float = 2.0,
                               hubCentre: Optional[Dict] = None) -> Tuple[np.ndarray | None, bool]:
        """hubCentre: this cycle's checkHub() centre (ImageProcessor.hubCentre) - the v5 method's disc is centred on it;
        none -> NOT OK (CHANGES 459)."""
        _src = getFullyQualifiedName(__file__, CheckSplitPinAndWasher)
        if componentQRCode is None:
            logBoth('logError', _src, "CheckSplitPinAndWasher: NOT OK - no QR code for the component", MessageType.ISSUE)
            return anImage, False
        if anImage is None:
            logBoth('logError', _src, "CheckSplitPinAndWasher: NOT OK - no picture", MessageType.ISSUE)
            return anImage, False
        model, side = CheckSplitPinAndWasher.sideFromQRCode(componentQRCode)
        started = time.perf_counter()
        method = str(METHOD).strip().lower()
        if method not in METHODS:
            logBoth('logWarning', _src, f"CheckSplitPinAndWasher: method {METHOD!r} not one of {METHODS} - v5 used",
                    MessageType.RISK)
            method = "v5"
        if method == "v5":                                             # CHANGES 459: study v5
            import camera.SplitPinV5 as V5
            result = V5.measure(anImage, model, side, hubCentre)
            marked = V5.markedPicture(result)
            logBoth('logInfo', _src, f"CheckSplitPinAndWasher (v5) time: {V5.timeLine(result)}", MessageType.GENERAL)
        else:
            result = CheckSplitPinAndWasher.measure(anImage, model, side)   # CHANGES 352: the side for the head search's step 1
            marked = CheckSplitPinAndWasher.markedPicture(result)
        elapsed = time.perf_counter() - started
        values = "; ".join(f"{k} {v}" for k, v in result["values"].items())
        if result["ok"]:
            logBoth('logInfo', _src, f"CheckSplitPinAndWasher: OK in {elapsed:.3f} s ({model}, QR side {side}, {method}) - {values}",
                    MessageType.SUCCESS)
        else:
            logBoth('logError', _src, f"CheckSplitPinAndWasher: NOT OK in {elapsed:.3f} s ({model}, QR side {side}, {method}) - "
                                      f"{result['reason']}; {values}", MessageType.ISSUE)
        return (marked if marked is not None else anImage), bool(result["ok"])
