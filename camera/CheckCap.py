"""
CheckCap - Detects presence of Cap by comparing with previous assembly stage images.

Detection Method:
    Step 0 (CHANGES 358, Uddi 2026-12-03; vision.cap.centre.source = "holes" - Machine 2): the hub's holes first, in the
            cap picture itself (FindHubHoles.findHoles, the part's model from the QR code: 4 holes DOST, 5 DOSTPLUS).
            Their circle's centre H plus the seated cap's offset from it gives where each cap sits - the silver cap at
            H + vision.<model>.cap.silver.seating.hub.distance.offset.cap, the brass cap at H + the model's
            ...cap.brass...offset.cap (CHANGES 493; the offsets measured on seated caps, CHANGES 165 / 170) - and every circle of steps 1 - 4 is centred there
            instead of on CENTER, so the check follows the part (and a camera nudge). Holes not found: CENTER, logged
            (the seating step then fails on the missing holes, as before). The camera server finds the holes once on the
            first of its three pictures and gives them to every call (hubHoles). "fixed" = CENTER (Machine 1, before).
            CHANGES 362 (Uddi 2026-12-04): the hole search starts from the hub centre checkHub() found in this cycle
            (vision.cap.holes.centre.source = "hubcheck" - Machine 2): the wide annulus is cut round it at once, no
            search over the picture first ("picture" = pass 1 round hub.segment.center, as before; no hub-check centre
            -> "picture", logged). The holes must be the model's count, evenly spaced (FindHubHoles' rules), so they
            also confirm the part. A part with a silver cap (DOST) without them is NOT OK at once (its seating by the
            annulus needs them).
    CHANGES 493 (Uddi 2026-12-15): the model's cap colour is a setting, <MODEL>.CapColour = silver | brass (DOST
            silver, DOSTPLUS brass by default), and the values of steps 0 - 4 below are the model's for each colour,
            vision.<vendor>.<model>.cap.<silver|brass>.* (radius, rb.threshold, delta.threshold.*, seating.radius.*,
            seating.hub.distance.offset.cap); the silver seating's other values (annulus, face check) stay DOST's keys.
    Step 1: Which cap - brass if mean R-B in the model's brass circle is above its brass R-B limit; else silver if mean
            R-B in its silver circle is below its silver R-B limit AND the mean brightness within the silver brightness
            radius reaches its minimum; else no cap.
    Step 2: The cap found must be the model's cap (<MODEL>.CapColour; the model from the QR code).
    Step 3 (limits of the cap found): Color Delta Analysis
        - Compare Cap image against 3 base images (Hub+Bottom Bearing, Top Bearing, Nut+Plate Washer)
        - For each pixel in circular mask, calculate (R_cap - R_base), (G_cap - G_base), (B_cap - B_base)
        - Clamp values to [0, 255] and average to get grayscale delta
        - All 3 averages must reach the limits of the cap found
    Step 4 (seating, Machine 2; vision.cap.seating.check): MobileSAM, one point prompt at CENTER (multimask):
        - brass cap: the cap face mask and the bore mask round it, both from the cap picture; the cap centre must be
          within seating.brass.offset.max of the bore centre (a cap pushed off-centre shows the bore on one side);
        - silver cap: the cap outline mask, then the top face (box = outline centre +- face.box.scale x its radius);
          the top face centre must be within seating.silver.face.offset.max of the outline centre (a tilted cup keeps
          its body in the bore but its top slides over and the side wall shows on one side), and the outline centre
          within seating.silver.outline.offset.max of CENTER (a cap pushed right off the bore; 0 = not checked).
        Masks are picked by radius (seating.*.radius.min/max). No mask found = NOT OK. Run only when steps 2 and 3 pass.
      Since CHANGES 212 the silver cap's seating is by default (vision.dost.cap.seating.method = annulus) the annulus
      method of camera/CapAnnulus.py (Uddi, 2026-11-27): hub centre and hole circle from the hub's holes in the cap
      picture; a MobileSAM mask of only the annulus between the cap and the holes; its inner ellipse with the most
      inner edge points on it; centre offset, diameter score, ring widths, islands; Uddi's verdict rule (since CHANGES
      362 the rule of the study window: stage 1 only, islands off, w_opp_max 15, p90 55, width_max 65, width_min / mean
      0.70 - CapAnnulus's docstring). The alternative AND rule that also separated his 116 pictures is recorded there. "colour" = the silver rules
      above, kept.
    Result OK = right cap AND all 3 comparisons pass AND (seating off or the cap is seated).

Parameters (per machine, vision.<vendor>.cap.* in ApplicationConfiguration.properties):
    CENTER: centre of the cap region (Machine 1: 635, 360)
    RADIUS: 100 for DOST, 70 for DOSTPLUS
    DELTA_THRESHOLD_HUB/TOP/NUT: Step 3 minimum brightening against each earlier picture, per cap
    RB_THRESHOLD: Step 1 R-B limits (silver: below -1, brass: above 15)
    SILVER_BRIGHTNESS_RADIUS / _MIN: Step 1 silver brightness test (radius 25; minimum 0 = off)
    SEATING_*: Step 4 (off on Machine 1)
"""

import cv2
import numpy as np
from typing import Dict, List, Tuple
import glob
import os
import threading
# from HandDetector import HandDetector
from camera.VisionConfig import vInt, vFloat, vTuple, vBool, vStr, vList, expectOneOf
from camera.FindHubHoles import FindHubHoles

# Try to import production modules, fall back to mocks for standalone testing
try:
    from utils.RedisUtils import *
    from BaseUtils import *
    from Configuration import *
    from utils.QRCodeHelper import getModel_LHSRHS_AndTonnage, UNKNOWN
    from logutils.SlaveLoggers import logBoth
    from logutils.Logger import MessageType

    CosThetaConfigurator.getInstance()
except ImportError:
    # Standalone testing mode - define mocks
    DOST = "DOST"
    DOSTPLUS = "DOSTPLUS"
    hubAndBottomBearingPictureKeyString = "hubAndBottomBearingPicture"
    topBearingPictureKeyString = "topBearingPicture"
    nutAndPlateWasherPictureKeyString = "nutAndPlateWasherPicture"

    def logBoth(level, source, msg, messageType=None):
        colours = {'logInfo': '\033[1;32m', 'logError': '\033[1;31m', 'logWarning': '\033[1;33m', 'logDebug': '\033[1;34m', 'logCritical': '\033[1;31m'}
        reset = '\033[0m'
        colour = colours.get(level, '')
        print(f"{colour}{msg}{reset}")

    class MessageType:
        GENERAL = 1
        SUCCESS = 2
        RISK = 3
        ISSUE = 4
        PROBLEM = 5

    def getModel_LHSRHS_AndTonnage(qrCode):
        return "DOST", "LHS", "Unknown"

    class CosThetaConfigurator:
        @staticmethod
        def getCapColour(model):
            return "brass" if str(model).upper() == "DOSTPLUS" else "silver"

    UNKNOWN = "Unknown"

class CheckCap:
    """
    Checks for the presence of the Cap by comparing the current image
    with previously captured images using a circular mask and color analysis.
    """

    # Per machine (vision.allenbradley.cap.* / vision.siemens.cap.*), read through VisionConfig; a change in the
    # properties file is used from the next picture on.
    CENTER = vTuple("vision.cap.center", (635, 360))               # centre of the circle the check looks at
    # Step 0 (CHANGES 358): where the circles of steps 1 - 4 are centred - "fixed" = CENTER (as before; Machine 1);
    # "holes" = the hub's holes found first in the cap picture, their circle's centre plus each cap's seated offset
    # (the model's SEATING_HUB_DISTANCE_OFFSET_CAP_<MODEL>_SILVER / _BRASS, CHANGES 493); not found -> CENTER
    CENTRE_SOURCE = vStr("vision.cap.centre.source", "fixed")
    # Where step 0's hole search starts (CHANGES 362, Uddi 2026-12-04): "hubcheck" = the centre checkHub() found in this
    # cycle (ImageProcessor.hubCentre, from the hub + bottom bearing picture): the wide annulus (vision.hubholes.annulus.*)
    # cut round it at once - no search over the picture first; this cycle has no hub-check centre -> "picture", logged.
    # "picture" = FindHubHoles' pass 1 round hub.segment.center first (vision.hubholes.centre.source "picture", as before).
    HOLES_CENTRE_SOURCE = vStr("vision.cap.holes.centre.source", "picture")
    # CHANGES 493 (Uddi 2026-12-15): the cap's colour is the model's setting <MODEL>.CapColour (silver | brass;
    # CosThetaConfigurator.getCapColour - DOST silver, DOSTPLUS brass by default), and the values below are per model
    # AND colour: vision.<vendor>.<dost|dostplus>.cap.<silver|brass>.*. The colour the model is set to is the right cap;
    # the other colour's values of the same model find a wrong cap. Before 493 the brass values were DOSTPLUS's and the
    # silver values DOST's for every part (so <dost>.cap.brass.* = the former DOSTPLUS values, <dostplus>.cap.silver.* =
    # the former DOST values: the check unchanged with the default colours).
    # !!! CHANGES 500: <dostplus>.cap.silver.* are COPIES of DOST's silver values (not measured on DOSTPLUS), and the
    # !!! silver seating limits (CapAnnulus / CapFaceCheck) are DOST's for every model - see checkCap, "SWITCHING DOSTPLUS
    # !!! TO A SILVER CAP", before setting DOSTPLUS.CapColour=silver.
    # Steps 1 / 3: the circle round the cap
    RADIUS_DOST_SILVER = vInt("vision.dost.cap.silver.radius", 100)
    RADIUS_DOST_BRASS = vInt("vision.dost.cap.brass.radius", 70)
    RADIUS_DOSTPLUS_SILVER = vInt("vision.dostplus.cap.silver.radius", 100)
    RADIUS_DOSTPLUS_BRASS = vInt("vision.dostplus.cap.brass.radius", 70)
    # Step 1: silver if R-B below this (and bright enough), brass if R-B above this
    RB_THRESHOLD_DOST_SILVER = vFloat("vision.dost.cap.silver.rb.threshold", -1.0)
    RB_THRESHOLD_DOST_BRASS = vFloat("vision.dost.cap.brass.rb.threshold", 15.0)
    RB_THRESHOLD_DOSTPLUS_SILVER = vFloat("vision.dostplus.cap.silver.rb.threshold", -1.0)
    RB_THRESHOLD_DOSTPLUS_BRASS = vFloat("vision.dostplus.cap.brass.rb.threshold", 15.0)

    # Step 3: the cap picture must be brighter than each earlier picture of the same part by at least these
    DELTA_THRESHOLD_HUB_DOST_SILVER = vFloat("vision.dost.cap.silver.delta.threshold.hub", 30.0)
    DELTA_THRESHOLD_TOP_DOST_SILVER = vFloat("vision.dost.cap.silver.delta.threshold.top", 30.0)
    DELTA_THRESHOLD_NUT_DOST_SILVER = vFloat("vision.dost.cap.silver.delta.threshold.nut", 35.0)
    DELTA_THRESHOLD_HUB_DOST_BRASS = vFloat("vision.dost.cap.brass.delta.threshold.hub", 35.0)
    DELTA_THRESHOLD_TOP_DOST_BRASS = vFloat("vision.dost.cap.brass.delta.threshold.top", 50.0)
    DELTA_THRESHOLD_NUT_DOST_BRASS = vFloat("vision.dost.cap.brass.delta.threshold.nut", 35.0)
    DELTA_THRESHOLD_HUB_DOSTPLUS_SILVER = vFloat("vision.dostplus.cap.silver.delta.threshold.hub", 30.0)
    DELTA_THRESHOLD_TOP_DOSTPLUS_SILVER = vFloat("vision.dostplus.cap.silver.delta.threshold.top", 30.0)
    DELTA_THRESHOLD_NUT_DOSTPLUS_SILVER = vFloat("vision.dostplus.cap.silver.delta.threshold.nut", 35.0)
    DELTA_THRESHOLD_HUB_DOSTPLUS_BRASS = vFloat("vision.dostplus.cap.brass.delta.threshold.hub", 35.0)
    DELTA_THRESHOLD_TOP_DOSTPLUS_BRASS = vFloat("vision.dostplus.cap.brass.delta.threshold.top", 50.0)
    DELTA_THRESHOLD_NUT_DOSTPLUS_BRASS = vFloat("vision.dostplus.cap.brass.delta.threshold.nut", 35.0)

    # Silver cap test (after the brass test fails): mean brightness (B+G+R)/3 within this radius must reach the
    # minimum. A silver cap is bright in the middle; without a cap the bore and shaft end are dark there.
    # 0 = test off (every non-brass picture with a silver R-B counts as a silver cap, as before).
    SILVER_BRIGHTNESS_RADIUS = vInt("vision.dost.cap.brightness.radius", 25)
    SILVER_BRIGHTNESS_MIN = vFloat("vision.dost.cap.brightness.min", 0.0)

    # Step 4: seating (MobileSAM). Off = the check as before (Machine 1).
    SEATING_CHECK = vBool("vision.cap.seating.check", False)
    # the cap's radius accepted by the seating (brass: the fitted cap edge; silver: the cap outline mask), per model
    # and colour (CHANGES 493)
    SEATING_RADIUS_MIN_DOST_SILVER = vFloat("vision.dost.cap.silver.seating.radius.min", 95.0)
    SEATING_RADIUS_MAX_DOST_SILVER = vFloat("vision.dost.cap.silver.seating.radius.max", 112.0)
    SEATING_RADIUS_MIN_DOST_BRASS = vFloat("vision.dost.cap.brass.seating.radius.min", 75.0)
    SEATING_RADIUS_MAX_DOST_BRASS = vFloat("vision.dost.cap.brass.seating.radius.max", 95.0)
    SEATING_RADIUS_MIN_DOSTPLUS_SILVER = vFloat("vision.dostplus.cap.silver.seating.radius.min", 95.0)
    SEATING_RADIUS_MAX_DOSTPLUS_SILVER = vFloat("vision.dostplus.cap.silver.seating.radius.max", 112.0)
    SEATING_RADIUS_MIN_DOSTPLUS_BRASS = vFloat("vision.dostplus.cap.brass.seating.radius.min", 75.0)
    SEATING_RADIUS_MAX_DOSTPLUS_BRASS = vFloat("vision.dostplus.cap.brass.seating.radius.max", 95.0)
    SEATING_BORE_RADIUS_MIN = vFloat("vision.dostplus.cap.seating.bore.radius.min", 104.0)     # bore round a brass cap
    SEATING_BORE_RADIUS_MAX = vFloat("vision.dostplus.cap.seating.bore.radius.max", 120.0)
    SEATING_BRASS_OFFSET_MAX = vFloat("vision.dostplus.cap.seating.offset.max", 9.0)     # cap centre to bore centre
    SEATING_SILVER_FACE_OFFSET_MAX = vFloat("vision.dost.cap.seating.face.offset.max", 9.0)  # face to outline
    SEATING_FACE_BOX_SCALE = vFloat("vision.dost.cap.seating.face.box.scale", 0.8)
    # silver: the cap outline centre within this of CENTER (a cap pushed right off the bore); 0 = not checked
    SEATING_SILVER_OUTLINE_OFFSET_MAX = vFloat("vision.dost.cap.seating.outline.offset.max", 0.0)
    # brass seating by fitted circles (CHANGES 128)
    SEATING_BRASS_EDGE_BAND = vTuple("vision.dostplus.cap.seating.edge.band", (55, 112))    # radii searched for the brass cap's edge (brass -> not brass)
    SEATING_BORE_EDGE_BAND = vTuple("vision.dostplus.cap.seating.bore.edge.band", (106, 140))    # radii searched for the bore's edge round a brass cap
    SEATING_CIRCLE_FIT_TOLERANCE = vFloat("vision.cap.seating.circle.fit.tolerance", 2.0)    # px; an edge point within this of the circle counts as on it
    SEATING_BRASS_FIT_MIN = vFloat("vision.dostplus.cap.seating.fit.min", 0.5)    # share of the angles whose cap edge is on the fitted circle
    SEATING_BORE_FIT_MIN = vFloat("vision.dostplus.cap.seating.bore.fit.min", 0.3)    # share of the angles whose bore edge is on the fitted circle
    # silver seating by two rules (CHANGES 129). Rule 1: no part of the hub centre may be left uncovered - the hub circle
    # comes from this cycle's hub + bottom bearing picture (MobileSAM, ring of points round CENTER plus a box).
    SEATING_HUB_RING_RADIUS = vInt("vision.dost.cap.seating.hub.ring.radius", 95)    # px; radius of the ring of prompt points
    SEATING_HUB_BOX_HALF = vInt("vision.dost.cap.seating.hub.box.half", 125)    # px; half side of the prompt box
    SEATING_HUB_RADIUS_MIN = vFloat("vision.dost.cap.seating.hub.radius.min", 100.0)    # hub circle radius accepted
    SEATING_HUB_RADIUS_MAX = vFloat("vision.dost.cap.seating.hub.radius.max", 125.0)
    SEATING_HUB_CENTRE_INSET = vFloat("vision.dost.cap.seating.hub.centre.inset", 12.0)    # px; hub centre = hub circle less this
    SEATING_HUB_DARK_LEVEL = vInt("vision.dost.cap.seating.hub.dark.level", 60)    # HSV value below this = uncovered (dark) hub
    SEATING_HUB_DARK_OPEN = vInt("vision.dost.cap.seating.hub.dark.open", 9)    # px; dark parts narrower than this are shadow
    SEATING_HUB_VISIBLE_MAX = vInt("vision.dost.cap.seating.hub.visible.max", 400)    # px; uncovered hub centre allowed
    # Rule 2: the cap's top face must still be one circle (a tilted cap shows its side wall on one side and the face
    # edge stops lying on one circle). Face edge per angle: strongest fall of brightness outward between band.min and
    # the cap outline radius less edge.margin, round the cap outline centre; share of the angles on the fitted circle.
    SEATING_SILVER_FACE_BAND_MIN = vInt("vision.dost.cap.seating.face.band.min", 60)
    SEATING_SILVER_FACE_EDGE_MARGIN = vInt("vision.dost.cap.seating.face.edge.margin", 6)
    SEATING_SILVER_FACE_FIT_MIN = vFloat("vision.dost.cap.seating.face.fit.min", 0.64)
    # Hub-centre distance (CHANGES 143), brass and silver: the cap's centre - the stage-2 ellipse centre of the cap mask
    # (camera/CapMaskFinder.py, the method frozen in CHANGES 139 - 142) - must lie within hub.distance.max of the hub's
    # centre found by this cycle's hub check (circle through its 4 / 5 holes or bolts, ImageProcessor.hubCentre) moved
    # by the offset for what the hub check found (holes on the disc face, bolt tips higher up: the camera sees the
    # three heights - holes, bolt tips, cap face - from a slight angle). The part comes back to the same place for the
    # hub and cap pictures (servo, sensors; user, 2026-11-18). Without a hub centre the rule is not applied (logged).
    SEATING_HUB_DISTANCE_CHECK = vBool("vision.cap.seating.hub.distance.check", False)
    SEATING_HUB_DISTANCE_MAX = vFloat("vision.cap.seating.hub.distance.max", 5.0)    # px
    # px (x, y) added to the hub centre, per hub kind and per model (CHANGES 147): the silver and the brass cap face sit at
    # different heights, so the camera's slight angle moves each by its own amount against the holes and the bolt tips
    SEATING_HUB_DISTANCE_OFFSET_HOLES_DOST = vTuple("vision.dost.cap.seating.hub.distance.offset.holes", (0.0, 0.0))
    SEATING_HUB_DISTANCE_OFFSET_HOLES_DOSTPLUS = vTuple("vision.dostplus.cap.seating.hub.distance.offset.holes", (0.0, 0.0))
    SEATING_HUB_DISTANCE_OFFSET_BOLTS_DOST = vTuple("vision.dost.cap.seating.hub.distance.offset.bolts", (0.0, 0.0))
    SEATING_HUB_DISTANCE_OFFSET_BOLTS_DOSTPLUS = vTuple("vision.dostplus.cap.seating.hub.distance.offset.bolts", (0.0, 0.0))
    # Where the hub centre for the distance rule comes from (CHANGES 152):
    #   "cap"      - the circle through the hub's holes round the cap, in the cap picture itself (hubHoles): hub and cap in
    #                one picture, so where the part sits on the fixture and any camera move cancel out
    #   "hubcheck" - this cycle's hub check (ImageProcessor.hubCentre, CHANGES 143), with the offsets above
    # The hub picture is of the part at another moment and often from a part that sat elsewhere: against one fixed hub
    # picture the seated DOST caps spread over 12 px (three part positions), in their own picture within 3.3 px.
    SEATING_HUB_SOURCE = vStr("vision.cap.seating.hub.source", "cap")
    # The hub's holes round the cap: camera/FindHubHoles.py (CHANGES 164: YOLO + MobileSAM in a thin annulus round this
    # cycle's hub centre; the dark-blob finder and its values - keys vision.cap.seating.hub.holes.* - moved there)
    # px (x, y) added to the hole circle's centre (source "cap"), per model: the cap face and the holes are at different
    # heights, seen from a slight angle
    # per model and cap colour (CHANGES 493): where that colour's seated cap sits from the hole circle's centre
    SEATING_HUB_DISTANCE_OFFSET_CAP_DOST_SILVER = vTuple("vision.dost.cap.silver.seating.hub.distance.offset.cap", (0.0, 0.0))
    SEATING_HUB_DISTANCE_OFFSET_CAP_DOST_BRASS = vTuple("vision.dost.cap.brass.seating.hub.distance.offset.cap", (0.0, 0.0))
    SEATING_HUB_DISTANCE_OFFSET_CAP_DOSTPLUS_SILVER = vTuple("vision.dostplus.cap.silver.seating.hub.distance.offset.cap", (0.0, 0.0))
    SEATING_HUB_DISTANCE_OFFSET_CAP_DOSTPLUS_BRASS = vTuple("vision.dostplus.cap.brass.seating.hub.distance.offset.cap", (0.0, 0.0))
    # Silver (DOST) cap seating method (CHANGES 212): "annulus" = camera/CapAnnulus.py (Uddi, 2026-11-27: the annulus
    # between the cap and the hub's holes in the cap picture, its inner ellipse by the most edge points, ring widths,
    # Uddi's verdict rule; the AND-rule alternative is recorded in CapAnnulus's docstring); "colour" = the rules before
    # (_seatingByColour's silver face / hub-uncovered rules and hubCentreDistance), kept.
    SEATING_SILVER_METHOD = vStr("vision.dost.cap.seating.method", "annulus")

    # Cached circular masks, keyed on (image size, centre, radius)
    _circular_masks = {}

    # One MobileSAM predictor per thread, on the shared model (ModelManager); the model loads on first use.
    # samModelProvider can be replaced (tests); it returns a MobileSAM model.
    _samLocal = threading.local()
    samModelProvider = None
    # The object-aware YOLO model for the cap mask (ModelManager's); yoloModelProvider can be replaced (tests).
    yoloModelProvider = None

    SILVER, BRASS = "silver", "brass"

    @staticmethod
    def capColour(model: str | None) -> str:
        """The colour of the model's cap - the right cap (CHANGES 493: <MODEL>.CapColour; DOST silver, DOSTPLUS brass)."""
        return CosThetaConfigurator.getCapColour(DOSTPLUS if model == DOSTPLUS else DOST)

    @staticmethod
    def _colourOf(capOrModel: str | None) -> str | None:
        """'silver' / 'brass' / None; the names used before CHANGES 493 for the caps (DOST = silver, DOSTPLUS = brass)
        are still taken."""
        if capOrModel is None:
            return None
        c = str(capOrModel)
        if c in (CheckCap.SILVER, CheckCap.BRASS):
            return c
        return CheckCap.BRASS if c == DOSTPLUS else CheckCap.SILVER

    @staticmethod
    def capValues(model: str | None, colour: str | None = None) -> Dict:
        """This model's values for a cap of this colour (None = the model's own colour): radius, rb (step 1 threshold),
        deltas (hub, top, nut), seating radius (min, max), offset (the seated cap from the hole circle's centre)."""
        plus = model == DOSTPLUS
        colour = CheckCap._colourOf(colour) or CheckCap.capColour(model)
        c = CheckCap
        if colour == CheckCap.BRASS:
            if plus:
                return dict(radius=c.RADIUS_DOSTPLUS_BRASS, rb=c.RB_THRESHOLD_DOSTPLUS_BRASS,
                            deltas=(c.DELTA_THRESHOLD_HUB_DOSTPLUS_BRASS, c.DELTA_THRESHOLD_TOP_DOSTPLUS_BRASS,
                                    c.DELTA_THRESHOLD_NUT_DOSTPLUS_BRASS),
                            seating=(c.SEATING_RADIUS_MIN_DOSTPLUS_BRASS, c.SEATING_RADIUS_MAX_DOSTPLUS_BRASS),
                            offset=c.SEATING_HUB_DISTANCE_OFFSET_CAP_DOSTPLUS_BRASS)
            return dict(radius=c.RADIUS_DOST_BRASS, rb=c.RB_THRESHOLD_DOST_BRASS,
                        deltas=(c.DELTA_THRESHOLD_HUB_DOST_BRASS, c.DELTA_THRESHOLD_TOP_DOST_BRASS,
                                c.DELTA_THRESHOLD_NUT_DOST_BRASS),
                        seating=(c.SEATING_RADIUS_MIN_DOST_BRASS, c.SEATING_RADIUS_MAX_DOST_BRASS),
                        offset=c.SEATING_HUB_DISTANCE_OFFSET_CAP_DOST_BRASS)
        if plus:
            return dict(radius=c.RADIUS_DOSTPLUS_SILVER, rb=c.RB_THRESHOLD_DOSTPLUS_SILVER,
                        deltas=(c.DELTA_THRESHOLD_HUB_DOSTPLUS_SILVER, c.DELTA_THRESHOLD_TOP_DOSTPLUS_SILVER,
                                c.DELTA_THRESHOLD_NUT_DOSTPLUS_SILVER),
                        seating=(c.SEATING_RADIUS_MIN_DOSTPLUS_SILVER, c.SEATING_RADIUS_MAX_DOSTPLUS_SILVER),
                        offset=c.SEATING_HUB_DISTANCE_OFFSET_CAP_DOSTPLUS_SILVER)
        return dict(radius=c.RADIUS_DOST_SILVER, rb=c.RB_THRESHOLD_DOST_SILVER,
                    deltas=(c.DELTA_THRESHOLD_HUB_DOST_SILVER, c.DELTA_THRESHOLD_TOP_DOST_SILVER,
                            c.DELTA_THRESHOLD_NUT_DOST_SILVER),
                    seating=(c.SEATING_RADIUS_MIN_DOST_SILVER, c.SEATING_RADIUS_MAX_DOST_SILVER),
                    offset=c.SEATING_HUB_DISTANCE_OFFSET_CAP_DOST_SILVER)

    @classmethod
    def _get_radius_for_component(cls, componentType: str, colour: str | None = None) -> int:
        """The circle's radius for this model's cap of this colour (None = the model's own colour, CHANGES 493)."""
        model = DOSTPLUS if str(componentType).upper() == "DOSTPLUS" else DOST
        return int(cls.capValues(model, colour)["radius"])

    @classmethod
    def _get_circular_mask(cls, image_shape: tuple, radius: int, centre=None) -> np.ndarray:
        """
        Get the circular mask for the given image shape and radius, round centre (None = CENTER; CHANGES 358: the cap's
        place from the hub's holes). Creates it on first call or if parameters change, then reuses cached version.
        """
        c = (int(round(float(cls.CENTER[0] if centre is None else centre[0]))),
             int(round(float(cls.CENTER[1] if centre is None else centre[1]))))
        key = (tuple(image_shape[:2]), c, radius)      # the centre can change on a live reload / per picture
        mask = cls._circular_masks.get(key)
        if mask is None:
            h, w = image_shape[:2]
            mask = np.zeros((h, w), dtype=np.uint8)
            cv2.circle(mask, c, radius, 255, -1)
            if len(cls._circular_masks) > 16:
                cls._circular_masks.clear()
            cls._circular_masks[key] = mask

        return mask

    @staticmethod
    def _compute_clamped_delta_grayscale(cap_image: np.ndarray,
                                         base_image: np.ndarray,
                                         mask: np.ndarray) -> Tuple[np.ndarray, float]:
        """
        Compute the clamped color delta between cap and base image.

        For each pixel: delta = clamp(cap - base, 0, 255) for each channel
        Then average the 3 channels to get grayscale delta.
        """
        cap_float = cap_image.astype(np.float32)
        base_float = base_image.astype(np.float32)

        # Calculate delta for each channel: cap - base
        delta = cap_float - base_float

        # Clamp to [0, 255]
        delta = np.clip(delta, 0, 255)

        # Average across channels to get grayscale (B + G + R) / 3
        delta_grayscale = np.mean(delta, axis=2).astype(np.uint8)

        # Calculate average within the mask
        masked_pixels = delta_grayscale[mask > 0]
        average = float(np.mean(masked_pixels)) if len(masked_pixels) > 0 else 0.0

        return delta_grayscale, average

    @staticmethod
    def _compute_rb_difference(image: np.ndarray, mask: np.ndarray) -> float:
        """
        Compute the average R - B within the masked region.
        Simple subtraction, no absolute value, no clamping.
        """
        # OpenCV uses BGR order
        b_channel = image[:, :, 0].astype(np.float32)
        r_channel = image[:, :, 2].astype(np.float32)

        # Calculate R - B
        rb_diff = r_channel - b_channel

        # Get average within mask
        masked_pixels = rb_diff[mask > 0]
        average = float(np.mean(masked_pixels)) if len(masked_pixels) > 0 else 0.0

        return average

    @classmethod
    def _sam_predictor(cls):
        predictor = getattr(cls._samLocal, "predictor", None)
        if predictor is None:
            from mobile_sam import SamPredictor
            if cls.samModelProvider is not None:
                model = cls.samModelProvider()
            else:
                from camera.ModelManager import ModelManager
                model = ModelManager.get_instance().get_sam_model()
            predictor = SamPredictor(model)
            cls._samLocal.predictor = predictor
        return predictor

    @staticmethod
    def _ellipse_of(mask: np.ndarray):
        """Ellipse fitted to the largest outer contour of a mask: dict(cx, cy, radius, ratio, area, contour) or None."""
        cs, _ = cv2.findContours(mask.astype(np.uint8) * 255, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        if not cs:
            return None
        c = max(cs, key=cv2.contourArea)
        if len(c) < 5:
            return None
        (x, y), (a, b), _ = cv2.fitEllipse(c)
        major, minor = max(a, b) / 2.0, min(a, b) / 2.0
        if major <= 0:
            return None
        return dict(cx=float(x), cy=float(y), radius=(major + minor) / 2.0, ratio=minor / major,
                    area=float(cv2.contourArea(c)), contour=c)

    @staticmethod
    def _pick_by_radius(fits, low: float, high: float):
        """The mask with mean radius in [low, high] (closest to the middle if several)."""
        mid = (low + high) / 2.0
        ok = [f for f in fits if f is not None and low <= f["radius"] <= high]
        return min(ok, key=lambda f: abs(f["radius"] - mid)) if ok else None

    # ---- brass cap seating by fitted circles (CHANGES 128) ---------------------------------------------------------
    # MobileSAM's second mask at the cap centre was taken for the bore. On the 17 Nov production pictures it is the cap
    # plus the dark gap round it (radius 86-103 instead of the bore's 104-120, its outline leaking into the bearing), so
    # 31 of 36 seated brass caps were "bore not found". Now both circles come from the picture unwrapped round CENTER
    # (angle x radius): per angle the strongest fall of R-B (brass -> not brass) in SEATING_BRASS_EDGE_BAND and the
    # strongest fall of grey in SEATING_BORE_EDGE_BAND; a circle is fitted to each by RANSAC (deterministic).
    _POLAR_RADIUS = vInt("vision.cap.polar.radius", 170)
    _POLAR_ANGLES = vInt("vision.cap.polar.angles", 360)

    @staticmethod
    def _polar(anImage: np.ndarray, centre=None) -> np.ndarray:
        """The picture unwrapped round centre (None = CENTER): rows = angle (1 degree), columns = radius (1 px)."""
        cx, cy = CheckCap._centreOf(centre)
        return cv2.warpPolar(cv2.GaussianBlur(anImage, (5, 5), 0), (CheckCap._POLAR_RADIUS, CheckCap._POLAR_ANGLES),
                             (cx, cy), CheckCap._POLAR_RADIUS,
                             cv2.WARP_POLAR_LINEAR).astype(np.float64)

    @staticmethod
    def _edgePoints(profile: np.ndarray, band, centre=None) -> np.ndarray:
        """Per angle, the radius in band with the strongest fall outward; the weakest 30 % of the angles left out.
        Returns the points (x, y) in the picture (profile unwrapped round centre, None = CENTER)."""
        low, high = int(band[0]), int(band[1])
        fall = -np.gradient(cv2.GaussianBlur(profile, (1, 5), 0), axis=1)[:, low:high]
        radius = fall.argmax(1) + low
        strength = fall.max(1)
        keep = strength > np.percentile(strength, 30)
        angle = np.deg2rad(np.arange(profile.shape[0]) * 360.0 / profile.shape[0])[keep]
        r = radius[keep].astype(np.float64)
        cx, cy = CheckCap._centreOf(centre)
        return np.c_[cx + r * np.cos(angle), cy + r * np.sin(angle)]

    @staticmethod
    def _centreOf(centre=None):
        """(x, y) as floats: centre, or CENTER when None (CHANGES 358)."""
        if centre is None:
            return float(CheckCap.CENTER[0]), float(CheckCap.CENTER[1])
        return float(centre[0]), float(centre[1])

    @staticmethod
    def _fitCircle(points: np.ndarray, tolerance: float):
        """RANSAC circle (fixed seed, 300 tries), refined by least squares on its inliers: dict(cx, cy, radius,
        fit = share of the points on it, contour) or None."""
        if len(points) < 10:
            return None
        rng = np.random.default_rng(0)
        best = None
        for _ in range(300):
            s = points[rng.choice(len(points), 3, replace=False)]
            try:
                c = np.linalg.solve(np.c_[2 * s, np.ones(3)], (s ** 2).sum(1))
            except np.linalg.LinAlgError:
                continue
            r2 = c[2] + c[0] ** 2 + c[1] ** 2
            if r2 <= 0:
                continue
            inliers = np.abs(np.hypot(*(points - c[:2]).T) - np.sqrt(r2)) < tolerance
            if best is None or inliers.sum() > best.sum():
                best = inliers
        if best is None or best.sum() < 3:
            return None
        p = points[best]
        c = np.linalg.lstsq(np.c_[2 * p, np.ones(len(p))], (p ** 2).sum(1), rcond=None)[0]
        r = float(np.sqrt(max(c[2] + c[0] ** 2 + c[1] ** 2, 0.0)))
        contour = cv2.ellipse2Poly((int(round(c[0])), int(round(c[1]))), (int(round(r)), int(round(r))), 0, 0, 360, 2)
        return dict(cx=float(c[0]), cy=float(c[1]), radius=r, fit=float(best.mean()), contour=contour.reshape(-1, 1, 2))

    @staticmethod
    def brassCapAndBore(anImage: np.ndarray, centre=None, model: str | None = DOSTPLUS):
        """(cap circle, bore circle) of a brass cap, each None when not found (fit share below its minimum, or radius
        outside the model's brass seating.radius (CHANGES 493) / seating.bore.radius). The picture unwrapped round
        centre (None = CENTER)."""
        polar = CheckCap._polar(anImage, centre)
        rb = polar[..., 2] - polar[..., 0]
        grey = polar.mean(2)
        tol = float(CheckCap.SEATING_CIRCLE_FIT_TOLERANCE)
        cap = CheckCap._fitCircle(CheckCap._edgePoints(rb, CheckCap.SEATING_BRASS_EDGE_BAND, centre), tol)
        bore = CheckCap._fitCircle(CheckCap._edgePoints(grey, CheckCap.SEATING_BORE_EDGE_BAND, centre), tol)
        rMin, rMax = CheckCap.capValues(model, CheckCap.BRASS)["seating"]
        if cap is not None and not (cap["fit"] >= CheckCap.SEATING_BRASS_FIT_MIN and rMin <= cap["radius"] <= rMax):
            cap = None
        if bore is not None and not (bore["fit"] >= CheckCap.SEATING_BORE_FIT_MIN and
                                     CheckCap.SEATING_BORE_RADIUS_MIN <= bore["radius"] <= CheckCap.SEATING_BORE_RADIUS_MAX):
            bore = None
        return cap, bore

    # ---- silver cap seating (CHANGES 129) ----------------------------------------------------------------------------
    # The silver cap is wider than the hub centre, so a seated cap covers it completely (rule 1), and a seated cap's top
    # face projects as one circle (rule 2). The earlier test (top face centre to outline centre <= 9 px, MobileSAM face
    # mask) rejected seated 17 Nov caps: the embossed face gives ragged masks, and the face of a seated cap already sits
    # about 8 px from the outline centre (camera angle) - see silverFaceBySegmenter, kept.
    @staticmethod
    def hubCircle(hubImage: np.ndarray):
        """The hub circle in the hub + bottom bearing picture: dict(cx, cy, radius, ratio, area, contour) or None."""
        import torch
        cx, cy = float(CheckCap.CENTER[0]), float(CheckCap.CENTER[1])
        a = np.linspace(0, 2 * np.pi, 12, endpoint=False)
        rr, h = float(CheckCap.SEATING_HUB_RING_RADIUS), float(CheckCap.SEATING_HUB_BOX_HALF)
        points = np.c_[cx + rr * np.cos(a), cy + rr * np.sin(a)].astype(np.float32)
        predictor = CheckCap._sam_predictor()
        predictor.set_image(cv2.cvtColor(hubImage, cv2.COLOR_BGR2RGB))
        with torch.inference_mode():
            masks, _, _ = predictor.predict(point_coords=points, point_labels=np.ones(len(points)),
                                            box=np.array([cx - h, cy - h, cx + h, cy + h], dtype=np.float32),
                                            multimask_output=True)
        fits = [f for f in (CheckCap._ellipse_of(m) for m in masks) if f is not None and
                CheckCap.SEATING_HUB_RADIUS_MIN <= f["radius"] <= CheckCap.SEATING_HUB_RADIUS_MAX]
        return max(fits, key=lambda f: f["ratio"]) if fits else None

    @staticmethod
    def hubCentreVisible(anImage: np.ndarray, capMask: np.ndarray, hub: Dict) -> int:
        """Pixels of the hub centre (hub circle less the inset) that are dark in the cap picture and not under the cap
        mask, after removing dark parts narrower than hub.dark.open (the shadow line round a seated cap)."""
        h, w = anImage.shape[:2]
        disc = np.zeros((h, w), np.uint8)
        cv2.circle(disc, (int(round(hub["cx"])), int(round(hub["cy"]))),
                   max(int(round(hub["radius"] - CheckCap.SEATING_HUB_CENTRE_INSET)), 1), 1, -1)
        cap = cv2.dilate(capMask.astype(np.uint8), np.ones((5, 5), np.uint8))
        value = cv2.cvtColor(anImage, cv2.COLOR_BGR2HSV)[:, :, 2]
        dark = ((value < CheckCap.SEATING_HUB_DARK_LEVEL) & (disc > 0) & (cap == 0)).astype(np.uint8)
        k = max(int(CheckCap.SEATING_HUB_DARK_OPEN), 1)
        dark = cv2.morphologyEx(dark, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
        return int(dark.sum())

    @staticmethod
    def silverFaceCircle(anImage: np.ndarray, cap: Dict):
        """Circle fitted to the silver cap's top-face edge round the cap outline centre: dict(cx, cy, radius, fit,
        contour) or None. fit = share of the 360 angles whose face edge is on the circle."""
        cx, cy = float(cap["cx"]), float(cap["cy"])
        value = cv2.GaussianBlur(cv2.cvtColor(anImage, cv2.COLOR_BGR2HSV)[:, :, 2].astype(np.float32), (5, 5), 0)
        polar = cv2.warpPolar(value, (CheckCap._POLAR_RADIUS, CheckCap._POLAR_ANGLES), (cx, cy),
                              CheckCap._POLAR_RADIUS, cv2.WARP_POLAR_LINEAR)
        fall = polar[:, :-2] - polar[:, 2:]
        low = int(CheckCap.SEATING_SILVER_FACE_BAND_MIN)
        high = min(int(cap["radius"]) - int(CheckCap.SEATING_SILVER_FACE_EDGE_MARGIN), fall.shape[1])
        if high - low < 5:
            return None
        r = (fall[:, low:high].argmax(1) + low + 1).astype(np.float64)
        angle = np.deg2rad(np.arange(polar.shape[0]) * 360.0 / polar.shape[0])
        return CheckCap._fitCircle(np.c_[cx + r * np.cos(angle), cy + r * np.sin(angle)],
                                   float(CheckCap.SEATING_CIRCLE_FIT_TOLERANCE))

    @staticmethod
    def silverFaceBySegmenter(predictor, cap: Dict):
        """The silver cap's top face by MobileSAM (box prompt inside the outline; the test before CHANGES 129):
        dict(cx, cy, radius, ratio, area, contour) or None. Needs predictor.set_image(cap picture) done."""
        import torch
        r = cap["radius"] * CheckCap.SEATING_FACE_BOX_SCALE
        box = np.array([cap["cx"] - r, cap["cy"] - r, cap["cx"] + r, cap["cy"] + r], dtype=np.float32)
        with torch.inference_mode():
            masks, _, _ = predictor.predict(point_coords=np.array([[cap["cx"], cap["cy"]]], dtype=np.float32),
                                            point_labels=np.array([1]), box=box, multimask_output=True)
        faces = [f for f in (CheckCap._ellipse_of(m) for m in masks) if f is not None]
        return min(faces, key=lambda f: f["area"]) if faces else None

    @classmethod
    def _yolo_model(cls):
        if cls.yoloModelProvider is not None:
            return cls.yoloModelProvider()
        from camera.ModelManager import ModelManager
        return ModelManager.get_instance().get_yolo_model()

    @staticmethod
    def hubOffset(kind: str | None, model: str | None, colour: str | None = None):
        """The (dx, dy) added to the hub centre for this hub kind (holes / bolts from the hub check; "cap holes" from the
        cap picture) and model (DOST / DOSTPLUS); "cap holes" also per cap colour (None = the model's, CHANGES 493)."""
        plus = model == DOSTPLUS
        if kind == "cap holes":
            return CheckCap.capValues(model, colour)["offset"]
        if kind == "bolts":
            return CheckCap.SEATING_HUB_DISTANCE_OFFSET_BOLTS_DOSTPLUS if plus else CheckCap.SEATING_HUB_DISTANCE_OFFSET_BOLTS_DOST
        return CheckCap.SEATING_HUB_DISTANCE_OFFSET_HOLES_DOSTPLUS if plus else CheckCap.SEATING_HUB_DISTANCE_OFFSET_HOLES_DOST

    @staticmethod
    def findCapHoles(anImage: np.ndarray, componentQRCode: str | None, hubCentre: Dict | None = None) -> Dict | None:
        """Step 0 (CHANGES 358): the hub's holes in the cap picture (FindHubHoles.findHoles, check "cap", the part's
        model from the QR code - unknown -> DOST, as checkCap) with CENTRE_SOURCE "holes"; None with "fixed". The search
        starts from this cycle's hub-check centre (hubCentre, else FindHubHoles.hubCentreProvider) with HOLES_CENTRE_SOURCE
        "hubcheck" (CHANGES 362; none -> this picture's own centre, pass 1, logged). Never raises: a failure gives a
        not-found result."""
        expectOneOf("vision.cap.centre.source", CheckCap.CENTRE_SOURCE, ("fixed", "holes"))
        if str(CheckCap.CENTRE_SOURCE).strip().lower() != "holes" or anImage is None:
            return None
        modelName, _, _ = getModel_LHSRHS_AndTonnage(componentQRCode)
        model = DOSTPLUS if modelName == DOSTPLUS else DOST
        source = str(CheckCap.HOLES_CENTRE_SOURCE).strip().lower()
        if source not in ("picture", "hubcheck"):
            expectOneOf("vision.cap.holes.centre.source", CheckCap.HOLES_CENTRE_SOURCE, ("picture", "hubcheck"))
            source = "picture"
        try:
            holes = FindHubHoles.findHoles(anImage, model, hubCentre, check="cap", centreSource=source)
        except Exception as e:
            return dict(found=False, count=FindHubHoles.holeCount(model), reason=f"hole finder error: {e}")
        if source == "hubcheck" and FindHubHoles.NO_HUB_CHECK_CENTRE in f"{holes.get('seedFrom')} {holes.get('reason')}":
            logBoth('logWarning', getFullyQualifiedName(__file__, CheckCap),
                    "CheckCap: no hub centre from this cycle's hub check - the hub's holes searched from the picture "
                    "(pass 1 round hub.segment.center)", MessageType.RISK)
        return holes

    @staticmethod
    def _holesRequired(modelName: str) -> bool:
        """CHANGES 362: True for a part (DOST; since CHANGES 493 any model set to silver) whose silver cap's seating is by the annulus (seating on, method
        "annulus") - its cap cannot be judged without the hub's holes."""
        return (CheckCap.capColour(modelName) == CheckCap.SILVER and bool(CheckCap.SEATING_CHECK)
                and str(CheckCap.SEATING_SILVER_METHOD).strip().lower() == "annulus")

    @staticmethod
    def capCentres(holes: Dict | None, model: str | None = None):
        """Step 0 (CHANGES 358): (silver cap centre, brass cap centre, how) - the hole circle's centre plus each cap's
        seated offset when the holes were found; CENTER for both otherwise (holes None = source "fixed"). The offsets are
        the model's for each colour (CHANGES 493); model None = DOST's silver and DOSTPLUS's brass (as before 493)."""
        if holes and holes.get("found"):
            hx, hy = float(holes["cx"]), float(holes["cy"])
            sx, sy = CheckCap.hubOffset("cap holes", DOST if model is None else model, CheckCap.SILVER)
            bx, by = CheckCap.hubOffset("cap holes", DOSTPLUS if model is None else model, CheckCap.BRASS)
            return ((hx + float(sx), hy + float(sy)), (hx + float(bx), hy + float(by)),
                    f"hub holes ({hx:.1f}, {hy:.1f}) r {float(holes['radius']):.1f} + the cap's offset")
        c = CheckCap._centreOf(None)
        return c, c, "vision.cap.center" + ("" if holes is None else " (the hub's holes not found)")

    @staticmethod
    def hubCentreDistance(anImage: np.ndarray, hubCentre: Dict | None, model: str | None = DOST,
                          holes: Dict | None = None, centre=None, colour: str | None = None) -> Dict:
        """The hub-centre distance rule (CHANGES 143): dict(applied, ok, distance, limit, reason, cap (CapMaskFinder's
        result), target (hub centre + offset), hub (the hub centre used)). Hub source "cap" (CHANGES 152): the hub's holes
        in this picture - not found -> NOT seated; hubCentre is not used. holes: step 0's (CHANGES 358; None = found
        here); centre: where the cap mask's disc is cut (None = CENTER). Source "hubcheck": hubCentre from this cycle's
        hub check; applied False (ok True) without one. applied False also with the rule switched off."""
        from camera import CapMaskFinder
        out = dict(applied=False, ok=True, distance=None, limit=CheckCap.SEATING_HUB_DISTANCE_MAX, reason="",
                   cap=None, target=None, hub=None)
        if not CheckCap.SEATING_HUB_DISTANCE_CHECK:
            return out
        expectOneOf("vision.cap.seating.hub.source", CheckCap.SEATING_HUB_SOURCE, ("cap", "hubcheck"))
        if str(CheckCap.SEATING_HUB_SOURCE).strip().lower() == "cap":
            if holes is None:
                holes = FindHubHoles.findHoles(anImage, model, hubCentre)
            out["applied"] = True
            if not holes["found"]:
                out.update(ok=False, reason=f"cap to hub centre: the hub's {holes['count']} holes round the cap not found "
                                            f"({holes['reason']})")
                return out
            hubCentre = dict(cx=holes["cx"], cy=holes["cy"], radius=holes["radius"], kind="cap holes",
                             count=holes["count"], spread=holes["spread"], gap=holes["gap"], method=holes.get("method"))
            out["hub"] = hubCentre
        elif not hubCentre:
            out["reason"] = "cap to hub centre not checked (no hub centre from this cycle's hub check)"
            return out
        else:
            out["hub"] = hubCentre
        out["applied"] = True
        cap = CapMaskFinder.findCap(anImage, CheckCap._centreOf(centre), CheckCap._sam_predictor(), CheckCap._yolo_model())
        out["cap"] = cap
        if not cap["found"]:
            out.update(ok=False, reason=f"cap to hub centre: {cap['reason']} ({CapMaskFinder.describe(cap)})")
            return out
        dx, dy = CheckCap.hubOffset(hubCentre.get("kind"), model, colour)
        tx, ty = float(hubCentre["cx"]) + float(dx), float(hubCentre["cy"]) + float(dy)
        cx, cy = cap["centre"]
        distance = float(np.hypot(cx - tx, cy - ty))
        ok = distance <= CheckCap.SEATING_HUB_DISTANCE_MAX
        out.update(ok=ok, distance=distance, target=(tx, ty),
                   reason=(f"cap centre ({cx:.1f}, {cy:.1f}) to hub centre ({tx:.1f}, {ty:.1f}) {distance:.1f} px "
                           f"{'<=' if ok else '>'} {CheckCap.SEATING_HUB_DISTANCE_MAX} (hub from {hubCentre.get('count')} "
                           f"{hubCentre.get('kind')}{CheckCap._holesNote(hubCentre)}, {model} {CheckCap._colourOf(colour) or CheckCap.capColour(model)} offset ({float(dx):g}, {float(dy):g}), cap "
                           f"{cx - tx:+.1f} / {cy - ty:+.1f} px; {CapMaskFinder.describe(cap)})"))
        return out

    @staticmethod
    def _holesNote(hub: Dict) -> str:
        """' (circle r 151.2, spread 0.4, gap 2 deg)' for the holes found in the cap picture, else ''."""
        if hub.get("kind") != "cap holes":
            return ""
        return f" (circle r {hub['radius']:.1f}, spread {hub['spread']:.1f}, gap {hub['gap']:.0f} deg, {hub.get('method')})"

    @staticmethod
    def checkSeating(anImage: np.ndarray, cap_found: str, hubImage: np.ndarray | None = None,
                     hubCentre: Dict | None = None, holes: Dict | None = None, centre=None,
                     model: str | None = None) -> Dict:
        """Step 4: the seating by the cap's colour (brass / silver rules, _seatingByColour) and the hub-centre distance
        (hubCentreDistance); seated only when both say so. The distance values are added as hub_distance, hub_target,
        cap_ellipse (contour) and hub_centre. A silver cap with SEATING_SILVER_METHOD "annulus" (CHANGES 212):
        silverSeatingByAnnulus instead. holes / centre: step 0's hub holes and the cap's centre (CHANGES 358; None = found
        here / CENTER). cap_found: the cap's colour ("silver" / "brass"; DOST / DOSTPLUS = silver / brass, as before
        CHANGES 493); model: the part's model (None = the model whose cap that colour was before 493)."""
        colour = CheckCap._colourOf(cap_found)
        if model is None:
            model = DOSTPLUS if colour == CheckCap.BRASS else DOST
        if colour == CheckCap.SILVER:
            expectOneOf("vision.dost.cap.seating.method", CheckCap.SEATING_SILVER_METHOD, ("annulus", "colour"))
            if str(CheckCap.SEATING_SILVER_METHOD).strip().lower() == "annulus":
                return CheckCap.silverSeatingByAnnulus(anImage, hubCentre, holes, model)
        result = CheckCap._seatingByColour(anImage, colour, hubImage, centre, model)
        rule = CheckCap.hubCentreDistance(anImage, hubCentre, model, holes, centre, colour)
        if rule["reason"]:
            result["reason"] = (result["reason"] + "; " if result["reason"] else "") + rule["reason"]
        if rule["applied"]:
            from camera import CapMaskFinder
            result["seated"] = bool(result["seated"]) and rule["ok"]
            result["hub_distance"] = rule["distance"]
            result["hub_target"] = rule["target"]
            result["hub_centre"] = rule["hub"]
            hub = rule["hub"] or {}
            if hub.get("kind") == "cap holes":        # the hole circle in the cap picture (blue, thin)
                result["hub_holes"] = dict(contour=cv2.ellipse2Poly((int(round(hub["cx"])), int(round(hub["cy"]))),
                                                                    (int(round(hub["radius"])),) * 2, 0, 0, 360, 4)
                                           .reshape(-1, 1, 2).astype(np.int32))
            fit = (rule["cap"] or {}).get("fit")
            result["cap_ellipse"] = dict(contour=CapMaskFinder.ellipseContour(fit["e2"])) if fit else None
        return result

    @staticmethod
    def silverSeatingByAnnulus(anImage: np.ndarray, hubCentre: Dict | None = None, holes: Dict | None = None,
                               model: str | None = DOST) -> Dict:
        """Silver (DOST) cap seating by the annulus (camera/CapAnnulus.py, CHANGES 212): the hub's 4 holes in this
        picture (FindHubHoles.findHoles, check "cap"; hubCentre = this cycle's hub-check centre, the finder's fallback
        seed) give the hub centre and the hole circle; CapAnnulus measures the annulus and gives Uddi's verdict.
        Holes not found -> NOT seated. Returns checkSeating's dict (seated, reason, ...) with the contours for the
        marked picture: hub_holes (the hole circle), annulus (its edges), cap_ellipse (the inner ellipse), hub_target
        (the hub centre). holes: step 0's (CHANGES 358); None = found here (on the model's hub, CHANGES 493)."""
        from camera import CapAnnulus
        result = dict(seated=False, offset=None, limit=None, cap=None, bore=None, face=None, hub=None, reason="")
        if holes is None:
            holes = FindHubHoles.findHoles(anImage, DOSTPLUS if model == DOSTPLUS else DOST, hubCentre, check="cap")
        if not holes["found"]:
            result["reason"] = (f"annulus: the hub's {holes['count']} holes round the cap not found "
                                f"({holes['reason']})")
            return result
        hx, hy, R = float(holes["cx"]), float(holes["cy"]), float(holes["radius"])
        result["hub_holes"] = dict(contour=cv2.ellipse2Poly((int(round(hx)), int(round(hy))), (int(round(R)),) * 2,
                                                            0, 0, 360, 4).reshape(-1, 1, 2).astype(np.int32))
        result["hub_target"] = (hx, hy)
        values = CapAnnulus.measure(anImage, hx, hy, R, holes.get("points"), CheckCap._sam_predictor())
        seated, why = CapAnnulus.verdict(values)
        if values.get("annulus") is not None:
            contours, _ = cv2.findContours(values["annulus"].astype(np.uint8) * 255, cv2.RETR_LIST,
                                           cv2.CHAIN_APPROX_NONE)
            result["annulus"] = dict(contours=contours)
        if values.get("ellipse") is not None:
            from camera import CapMaskFinder
            result["cap_ellipse"] = dict(contour=CapMaskFinder.ellipseContour(values["ellipse"]))
            result["offset"] = values["offset"]
        result.update(seated=bool(seated), annulus_values=values,
                      reason=f"annulus: {why} | hub centre ({hx:.1f}, {hy:.1f}) r {R:.1f} from {holes['count']} holes "
                             f"({holes.get('method')}, search from {holes.get('seedFrom') or '-'}); "
                             f"{CapAnnulus.describe(values)} | rule: {CapAnnulus.ruleText()}")
        from camera import CapFaceCheck
        if seated and CapFaceCheck.CHECK and values.get("ellipse") is not None:
            # CHANGES 382 (Uddi 2026-12-06): the face top against the cap's rim, only after the annulus said SEATED
            try:
                yolo = CheckCap._yolo_model()
            except Exception:
                yolo = None
            e = values["ellipse"]
            face = CapFaceCheck.check(anImage, (e[0], e[1]), CheckCap._sam_predictor(), yolo, values.get("cap"),
                                      hubRadius=R)                       # CHANGES 398: for rim.r.max.scale.hub
            result["face_check"] = face
            result["seated"] = bool(face["ok"])
            result["reason"] += f" | {face['reason']}"
            if face.get("face") is not None:
                result["face"] = dict(contour=face["face"])        # the face top's fitted ellipse (kept; not drawn since 399)
            if face.get("faceCircle") is not None:                 # CHANGES 399: the face top's circle, thick yellow
                fx, fy, fr = face["faceCircle"]
                result["face_circle"] = dict(contour=cv2.ellipse2Poly((int(round(fx)), int(round(fy))),
                                                                      (int(round(fr)),) * 2, 0, 0, 360, 2).reshape(-1, 1, 2))
            if face.get("rim") is not None:
                result["cap"] = dict(contour=face["rim"])          # the cap rim's circle (CHANGES 384), thick black since 399
        return result

    @staticmethod
    def _seatingByColour(anImage: np.ndarray, cap_found: str, hubImage: np.ndarray | None = None, centre=None,
                         model: str | None = None) -> Dict:
        """Step 4. Returns dict(seated, offset, limit, reason, cap, bore, face, hub; silver also fit, fit_min, hub_visible)
        - contours for the marked picture. Brass: offset = cap centre to bore centre, limit its maximum. Silver: fit = share
        of the top-face edge on one circle (fit_min its minimum), offset = face centre to outline centre (logged only).
        hubImage: this cycle's hub + bottom bearing picture (silver rule 1; without it rule 1 is not applied).
        cap_found: the cap's colour (DOST / DOSTPLUS = silver / brass, as before CHANGES 493); model: the part's model
        (None = the model whose cap that colour was before 493) - its seating radius for the colour."""
        import torch
        result = dict(seated=False, offset=None, limit=None, reason="", cap=None, bore=None, face=None, hub=None)
        colour = CheckCap._colourOf(cap_found)
        if model is None:
            model = DOSTPLUS if colour == CheckCap.BRASS else DOST
        if colour == CheckCap.BRASS:
            # brass: circles fitted to the cap edge and the bore edge (CHANGES 128; no MobileSAM)
            cap, bore = CheckCap.brassCapAndBore(anImage, centre, model)
            result.update(cap=cap, bore=bore, limit=CheckCap.SEATING_BRASS_OFFSET_MAX)
            if cap is None or bore is None:
                result["reason"] = "brass cap edge or bore edge not found" + (
                    "" if cap is not None else " (cap)") + ("" if bore is not None else " (bore)")
                return result
            offset = float(np.hypot(cap["cx"] - bore["cx"], cap["cy"] - bore["cy"]))
            result["offset"] = offset
            result["seated"] = offset <= result["limit"]
            result["reason"] = f"cap centre to bore centre {offset:.1f} px {'<=' if result['seated'] else '>'} {result['limit']}"
            return result
        # silver (CHANGES 129): the cap outline (MobileSAM, point at CENTER), then rule 2 and rule 1
        predictor = CheckCap._sam_predictor()
        predictor.set_image(cv2.cvtColor(anImage, cv2.COLOR_BGR2RGB))
        cx0, cy0 = CheckCap._centreOf(centre)
        point = np.array([[cx0, cy0]], dtype=np.float32)
        with torch.inference_mode():
            masks, _, _ = predictor.predict(point_coords=point, point_labels=np.array([1]), multimask_output=True)
        fits = [CheckCap._ellipse_of(m) for m in masks]
        rMin, rMax = CheckCap.capValues(model, CheckCap.SILVER)["seating"]
        cap = CheckCap._pick_by_radius(fits, rMin, rMax)
        result.update(cap=cap, fit=None, fit_min=CheckCap.SEATING_SILVER_FACE_FIT_MIN)
        if cap is None:
            result["reason"] = "silver cap outline not found by the segmenter"
            return result
        capMask = masks[next(i for i, f in enumerate(fits) if f is cap)]
        face = CheckCap.silverFaceCircle(anImage, cap)
        result["face"] = face
        fit = face["fit"] if face is not None else 0.0
        result["fit"] = fit
        if face is not None:    # informative only (a seated cap's face already sits ~8 px from the outline centre)
            result["offset"] = float(np.hypot(face["cx"] - cap["cx"], face["cy"] - cap["cy"]))
        face_ok = fit >= CheckCap.SEATING_SILVER_FACE_FIT_MIN
        reasons = [f"top face edge on one circle {fit:.2f} {'>=' if face_ok else '<'} {CheckCap.SEATING_SILVER_FACE_FIT_MIN}"
                   + ("" if face is None else f" (face r {face['radius']:.1f}, {result['offset']:.1f} px from outline centre)")]
        hub_ok = True
        if hubImage is None:
            reasons.append("hub centre not checked (no hub picture)")
        else:
            hub = CheckCap.hubCircle(hubImage)
            result["hub"] = hub
            if hub is None:
                reasons.append("hub centre not checked (hub circle not found in the hub picture)")
            else:
                visible = CheckCap.hubCentreVisible(anImage, capMask, hub)
                result["hub_visible"] = visible
                hub_ok = visible <= CheckCap.SEATING_HUB_VISIBLE_MAX
                reasons.append(f"hub centre uncovered {visible} px {'<=' if hub_ok else '>'} "
                               f"{CheckCap.SEATING_HUB_VISIBLE_MAX} (hub r {hub['radius']:.1f}, cap outline "
                               f"{np.hypot(cap['cx'] - hub['cx'], cap['cy'] - hub['cy']):.1f} px from hub centre)")
        result["seated"] = face_ok and hub_ok
        result["reason"] = "; ".join(reasons)
        if CheckCap.SEATING_SILVER_OUTLINE_OFFSET_MAX > 0:
            outline = float(np.hypot(cap["cx"] - cx0, cap["cy"] - cy0))
            outline_ok = outline <= CheckCap.SEATING_SILVER_OUTLINE_OFFSET_MAX
            result["outline_offset"] = outline
            result["seated"] = result["seated"] and outline_ok
            result["reason"] += (f"; cap outline centre to cap centre {outline:.1f} px "
                                 f"{'<=' if outline_ok else '>'} {CheckCap.SEATING_SILVER_OUTLINE_OFFSET_MAX}")
        return result

    SILVER_PICTURE_THICK = 4                                 # px: the thick outlines of the silver cap's picture

    @staticmethod
    def drawSilverAnnulusPicture(image: np.ndarray, seating: Dict) -> np.ndarray:
        """CHANGES 399 (Uddi 2026-12-06 16:39): a silver cap judged by the annulus shows ONLY (a) the circle round the
        hub's holes, thick dark blue; (b) the annulus after the close, green; (c) the face top's circle, thick yellow;
        (d) the cap rim, thick black - whatever is found (the face and the rim only after the annulus said SEATED and
        the face check found 2 masks). Outlines only, no text. Used by _create_annotated_image and the dry-run windows."""
        out = image.copy()
        thick = int(CheckCap.SILVER_PICTURE_THICK)
        if seating.get("annulus") is not None:                    # first: its outer edge lies on the hub-hole circle
            cv2.drawContours(out, seating["annulus"]["contours"], -1, (0, 200, 0), 2)               # green
        if seating.get("hub_holes") is not None:
            cv2.drawContours(out, [seating["hub_holes"]["contour"]], -1, (139, 0, 0), thick)          # dark blue
        if seating.get("face_circle") is not None:
            cv2.drawContours(out, [seating["face_circle"]["contour"]], -1, (0, 255, 255), thick)      # yellow
        if seating.get("cap") is not None:
            cv2.drawContours(out, [seating["cap"]["contour"]], -1, (0, 0, 0), thick)                  # black
        return out

    @staticmethod
    def _create_annotated_image(image: np.ndarray,
                                is_cap_present: bool,
                                cap_found: str | None,
                                model_name: str,
                                step1_passed: bool,
                                delta_averages: list,
                                rb_average: float,
                                brightness: float,
                                radius: int,
                                seating: Dict | None = None,
                                centre=None) -> np.ndarray:
        """The picture for the frontend: shapes only, no text or values (those are logged - checkCap's summary line).
        Comparison circle (green = cap OK, red = NOT OK), silver brightness circle (cyan, thin); with the seating step:
        the bore round a brass cap or the hub circle from the hub picture round a silver cap (blue), the cap (green =
        seated, red = not seated), a silver cap's top-face circle (yellow); silver by the annulus (CHANGES 212): the hole
        circle and the annulus's edges (blue, thin), the inner ellipse (green = seated, red = not seated), the hub centre
        (blue cross)."""
        annotated = image.copy()
        cx0, cy0 = CheckCap._centreOf(centre)                          # CHANGES 358: the cap's place (None = CENTER)
        centre = (int(round(cx0)), int(round(cy0)))
        color = (0, 255, 0) if is_cap_present else (0, 0, 255)
        if seating is not None and seating.get("annulus_values") is not None:
            return CheckCap.drawSilverAnnulusPicture(annotated, seating)
        cv2.circle(annotated, centre, radius, color, 2)
        cv2.circle(annotated, centre, int(CheckCap.SILVER_BRIGHTNESS_RADIUS), (255, 255, 0), 1)
        if seating is not None:
            seat_color = (0, 255, 0) if seating["seated"] else (0, 0, 255)
            if seating.get("annulus") is not None:      # silver by the annulus (CHANGES 212): its edges, blue, thin
                cv2.drawContours(annotated, seating["annulus"]["contours"], -1, (255, 128, 0), 1)
            for key, col in (("bore", (255, 128, 0)), ("hub", (255, 128, 0)), ("cap", seat_color), ("face", (0, 255, 255)),
                             ("cap_ellipse", seat_color), ("hub_holes", (255, 128, 0))):
                if seating.get(key) is not None:
                    cv2.drawContours(annotated, [seating[key]["contour"]], -1, col, 1 if key == "hub_holes" else 2)
            if seating.get("hub_target") is not None:     # the hub's centre (+ offset): a blue cross, no text
                tx, ty = seating["hub_target"]
                cv2.drawMarker(annotated, (int(round(tx)), int(round(ty))), (255, 128, 0), cv2.MARKER_CROSS, 16, 2)
        return annotated

    @staticmethod
    def checkCap(anImage: np.ndarray,
                 currentPictures: Dict[str, np.ndarray | None] = None,
                 componentQRCode: str | None = DOST, gamma: float = 2.0,
                 runSeating: bool = True, hubCentre: Dict | None = None,
                 hubHoles: Dict | None = None) -> Tuple[np.ndarray | None, bool]:
        """
        Check for the presence of the Cap.

        runSeating False: steps 1-3 only (no MobileSAM) - the camera server runs them on each of its three pictures,
        then the whole check (with seating) once, on a picture that passed them (2026-11-15).
        hubCentre: this cycle's hub centre (ImageProcessor.hubCentre, from the hub check) for the seating step's
        hub-centre distance (CHANGES 143), used with hub source "hubcheck"; with source "cap" (CHANGES 152) the hub
        centre comes from the holes round the cap in anImage and hubCentre is not used.
        hubHoles (CHANGES 358): step 0's hub holes found by the caller (the camera server, once for its three pictures);
        None = found here (with vision.cap.centre.source "holes").

        Two-step verification:
        1. Compare with base images - cap should show significant brightness increase
        2. Verify cap color - R - B should be less than threshold

        Args:
            anImage: Current camera image to analyze (Cap image)
            currentPictures: Dictionary containing previously captured images
            componentQRCode: Component QR code for the assembly

        Returns:
            Tuple of:
                - Annotated image showing the detection result
                - Boolean indicating if Cap is present (True) or not (False)
        """
        # ==========================================================================================================
        # SWITCHING DOSTPLUS TO A SILVER CAP (CHANGES 493 built the switch; CHANGES 500, Uddi 2026-12-15: deferred until
        # the switchover happens in production). DOSTPLUS.CapColour=silver alone is NOT enough - two things are still
        # DOST's for a DOSTPLUS silver cap:
        #   1. The silver seating limits. Step 4 judges every silver cap, whatever the model, with silverSeatingByAnnulus:
        #      camera/CapAnnulus.py (vision.<vendor>.dost.cap.annulus.* - notok.offset, .opposite, width p90 / max / min,
        #      hole.zone, ...) then camera/CapFaceCheck.py (vision.<vendor>.dost.cap.face.* - rim.r.max, side tolerance,
        #      north limit, ...). They were measured on DOST's 4-hole hub with DOST caps; DOSTPLUS's hub has 5 holes and
        #      its own hole circle, so the ring between a silver cap and those holes differs - untested. The holes are
        #      DOSTPLUS's (FindHubHoles, model passed), the limits are not. Changing those keys changes DOST's verdicts too.
        #   2. vision.<vendor>.dostplus.cap.silver.* (radius, rb.threshold, delta.threshold.*, seating.radius.*,
        #      seating.hub.distance.offset.cap) are copies of DOST's silver values. offset.cap places the step 1 / 3
        #      circles round DOSTPLUS's hole circle (DOST's seated-cap offset on DOST's hub); the annulus does not use it.
        # Before the switch: (a) seated and tilted silver-capped DOSTPLUS parts photographed on the machine, labelled;
        # (b) laptop: DryRun_Cap_Seating_UI.py / DryRun_Cap_Steps_UI.py with Model = DOSTPLUS (--model DOSTPLUS, or file
        # names starting DOSTPLUS) - verdicts against the labels with DOST's limits; (c) offset.cap: DryRun_Hub_Holes_SAM.py
        # on seated DOSTPLUS silver caps with DOSTPLUS.CapColour=silver in the laptop's properties (it suggests the key of
        # the model's set colour); (d) if DOST's limits do not fit: per-model annulus / face keys (vision.<vendor>.<model>.
        # cap.annulus.* / .face.*), a vision logic change - reference commit, both manifests, the verifier ALL EQUIVALENT;
        # (e) then DOSTPLUS.CapColour=silver and the dostplus.cap.silver.* values in all six properties files (the plant
        # PC: upload the properties file), and the cap lines of a shift checked.
        # ==========================================================================================================
        _src = getFullyQualifiedName(__file__, CheckCap)

        logBoth('logDebug', _src,
                f"CheckCap.checkCap() called with "
                f"anImage = {anImage.shape if anImage is not None else 'None'}",
                MessageType.GENERAL)

        # Basic validation
        if componentQRCode is None:
            logBoth('logError', _src, "CheckCap: componentQRCode is None, returning False", MessageType.ISSUE)
            return anImage, False

        if anImage is None:
            logBoth('logError', _src, "CheckCap: anImage is None, returning False", MessageType.ISSUE)
            return anImage, False

        if currentPictures is None:
            logBoth('logError', _src, "CheckCap: currentPictures is None, returning False", MessageType.ISSUE)
            return anImage, False

        # =====================================================================
        # HAND DETECTION CHECK - First check before any other processing
        # Ensure no operator hands are still in the frame
        # =====================================================================
        # if HandDetector.detectHands(anImage):
        #     logBoth('logError', _src, "CheckCap: HAND DETECTION FAILED - Operator hands detected in image!", MessageType.PROBLEM)
        #     logBoth('logError', _src, "CheckCap: Please ensure hands are completely out of frame before capturing", MessageType.PROBLEM)
        #     return anImage, False
        #
        # logBoth('logInfo', _src, "CheckCap: Hand detection passed - No hands in frame", MessageType.SUCCESS)

        # Get component type from QR code
        modelName, lhs_rhs, _ = getModel_LHSRHS_AndTonnage(componentQRCode)
        logBoth('logDebug', _src, f"Got modelName as {modelName}", MessageType.GENERAL)
        if modelName == UNKNOWN:
            modelName = "DOST"

        # Get base images
        hub_bottom_bearing_image = currentPictures.get(hubAndBottomBearingPictureKeyString, None)
        top_bearing_image = currentPictures.get(topBearingPictureKeyString, None)
        nut_platewasher_image = currentPictures.get(nutAndPlateWasherPictureKeyString, None)

        base_images = [
            ("Hub+Bottom Bearing", hub_bottom_bearing_image),
            ("Top Bearing", top_bearing_image),
            ("Nut+Plate Washer", nut_platewasher_image)
        ]

        missing_images = [name for name, img in base_images if img is None]
        if missing_images:
            logBoth('logError', _src, f"CheckCap: Missing base images: {missing_images}, returning False", MessageType.ISSUE)
            return anImage, False

        try:
            # =====================================================================
            # STEP 0 (CHANGES 358): the hub's holes first - every circle below centred on where the cap sits
            # =====================================================================
            holes = hubHoles if hubHoles is not None else CheckCap.findCapHoles(anImage, componentQRCode, hubCentre)
            capModel = DOSTPLUS if modelName == DOSTPLUS else DOST           # CHANGES 493: values per model and colour
            rightColour = CheckCap.capColour(capModel)
            silver = CheckCap.capValues(capModel, CheckCap.SILVER)
            brass = CheckCap.capValues(capModel, CheckCap.BRASS)
            silverCentre, brassCentre, centreHow = CheckCap.capCentres(holes, capModel)
            if holes is not None and not holes.get("found") and CheckCap._holesRequired(modelName):
                # CHANGES 362: a DOST part's cap is judged by the annulus between the cap and the hub's 4 holes - without
                # them (holes covered, not the model's hub, the part elsewhere) the cap cannot be OK: NOT OK here
                logBoth('logError', _src, f"CheckCap summary: NOT OK - model {modelName}, the hub's {holes.get('count')} "
                        f"holes not found ({holes.get('reason')}) - the silver cap's seating needs them",
                        MessageType.ISSUE)
                return CheckCap._create_annotated_image(anImage, False, None, modelName, False, [], 0.0, 0.0,
                                                        CheckCap._get_radius_for_component(capModel)), False
            if holes is not None and not holes.get("found"):
                logBoth('logWarning', _src, f"CheckCap: the hub's {holes.get('count')} holes not found "
                        f"({holes.get('reason')}) - the circles on vision.cap.center {tuple(CheckCap.CENTER)} (default)",
                        MessageType.RISK)
            elif holes is not None:
                logBoth('logInfo', _src, f"CheckCap: cap centres from {centreHow}: silver ({silverCentre[0]:.1f}, "
                        f"{silverCentre[1]:.1f}), brass ({brassCentre[0]:.1f}, {brassCentre[1]:.1f})", MessageType.GENERAL)

            # =====================================================================
            # STEP 1: Which cap is on the part? Brass first, then silver, else none
            # =====================================================================
            brass_mask = CheckCap._get_circular_mask(anImage.shape, int(brass["radius"]), brassCentre)
            rb_brass = CheckCap._compute_rb_difference(anImage, brass_mask)
            silver_mask = CheckCap._get_circular_mask(anImage.shape, int(silver["radius"]), silverCentre)
            rb_silver = CheckCap._compute_rb_difference(anImage, silver_mask)
            brightness_mask = CheckCap._get_circular_mask(anImage.shape, CheckCap.SILVER_BRIGHTNESS_RADIUS, silverCentre)
            brightness = float(np.mean(anImage[brightness_mask > 0]))

            if rb_brass > brass["rb"]:
                cap_found = CheckCap.BRASS
                logBoth('logInfo', _src,
                        f"CheckCap: brass cap found - R-B={rb_brass:.1f} > {brass['rb']} (r{brass['radius']})",
                        MessageType.SUCCESS)
            elif rb_silver < silver["rb"] and brightness >= CheckCap.SILVER_BRIGHTNESS_MIN:
                cap_found = CheckCap.SILVER
                logBoth('logInfo', _src,
                        f"CheckCap: silver cap found - R-B={rb_silver:.1f} < {silver['rb']} (r{silver['radius']}), "
                        f"brightness={brightness:.1f} >= {CheckCap.SILVER_BRIGHTNESS_MIN} (r{CheckCap.SILVER_BRIGHTNESS_RADIUS})",
                        MessageType.SUCCESS)
            else:
                cap_found = None
                logBoth('logError', _src,
                        f"CheckCap: no cap found - not brass (R-B={rb_brass:.1f} <= {brass['rb']}, r{brass['radius']}), "
                        f"not silver (R-B={rb_silver:.1f} vs < {silver['rb']}, r{silver['radius']}; "
                        f"brightness={brightness:.1f} vs >= {CheckCap.SILVER_BRIGHTNESS_MIN}, r{CheckCap.SILVER_BRIGHTNESS_RADIUS})",
                        MessageType.ISSUE)

            # =====================================================================
            # STEP 2: Is it the cap this model needs? (<MODEL>.CapColour, CHANGES 493; DOST silver, DOSTPLUS brass)
            # =====================================================================
            right_cap = cap_found == rightColour
            if cap_found is not None and not right_cap:
                logBoth('logError', _src,
                        f"CheckCap: WRONG CAP - {cap_found} cap on a {modelName} part ({modelName}.CapColour = {rightColour})",
                        MessageType.ISSUE)

            # =====================================================================
            # STEP 3: The cap must brighten the circle against each earlier picture of the part (limits of the cap found)
            # =====================================================================
            delta_averages = []
            step1_passed = False
            judged = cap_found if cap_found is not None else rightColour
            radius = CheckCap._get_radius_for_component(capModel, judged)
            capCentre = brassCentre if judged == CheckCap.BRASS else silverCentre
            if cap_found is not None:
                mask = CheckCap._get_circular_mask(anImage.shape, radius, capCentre)
                thresholds = list(CheckCap.capValues(capModel, cap_found)["deltas"])
                step1_passed = True
                for (name, base_image), threshold in zip(base_images, thresholds):
                    _, delta_avg = CheckCap._compute_clamped_delta_grayscale(
                        anImage, base_image, mask
                    )
                    delta_averages.append(delta_avg)

                    if delta_avg < threshold:
                        step1_passed = False
                        logBoth('logError', _src,
                                f"CheckCap comparison: {name} delta={delta_avg:.1f} < threshold={threshold}",
                                MessageType.ISSUE)
                    else:
                        logBoth('logInfo', _src,
                                f"CheckCap comparison: {name} delta={delta_avg:.1f} >= threshold={threshold}",
                                MessageType.SUCCESS)

            # =====================================================================
            # STEP 4: Is the cap seated? (MobileSAM; only when steps 2 and 3 passed)
            # =====================================================================
            seating = None
            seated = True
            if CheckCap.SEATING_CHECK and runSeating and right_cap and step1_passed:
                try:
                    seating = CheckCap.checkSeating(anImage, cap_found, hub_bottom_bearing_image, hubCentre, holes,
                                                    capCentre, capModel)
                    seated = seating["seated"]
                except Exception as e:
                    seated = False
                    seating = dict(seated=False, offset=None, limit=None, cap=None, bore=None, face=None, hub=None,
                                   reason=f"segmenter error: {e}")
                logBoth('logInfo' if seated else 'logError', _src,
                        f"CheckCap seating: {'SEATED' if seated else 'NOT SEATED'} - {seating['reason']}",
                        MessageType.SUCCESS if seated else MessageType.ISSUE)

            # =====================================================================
            # Final Decision
            # =====================================================================
            is_cap_present = right_cap and step1_passed and seated

            if is_cap_present:
                logBoth('logInfo', _src, "CheckCap: CAP DETECTED - right cap, all comparisons passed", MessageType.SUCCESS)
            else:
                logBoth('logError', _src, "CheckCap: CAP NOT DETECTED - " +
                        ("no cap" if cap_found is None else "wrong cap" if not right_cap
                         else "comparisons failed" if not step1_passed else "cap not seated"),
                        MessageType.ISSUE)

            # One summary line with every value (the picture for the frontend carries no text)
            found = cap_found or "none"
            summary = (f"CheckCap summary: {'OK' if is_cap_present else 'NOT OK'} - model {modelName}, cap {rightColour} "
                       f"expected, cap found {found}, "
                       f"R-B r{brass['radius']} {rb_brass:.1f} / r{silver['radius']} {rb_silver:.1f}, "
                       f"brightness r{CheckCap.SILVER_BRIGHTNESS_RADIUS} {brightness:.0f}, circles at ({capCentre[0]:.1f}, "
                       f"{capCentre[1]:.1f}) from {centreHow}")
            if delta_averages:
                summary += ", brightening hub/top/nut " + "/".join(f"{d:.1f}" for d in delta_averages)
            if seating is not None:
                summary += f", seating: {seating['reason']}"
            logBoth('logInfo', _src, summary, MessageType.GENERAL)

            # Create annotated output image
            annotated_image = CheckCap._create_annotated_image(
                anImage, is_cap_present, cap_found, modelName, step1_passed,
                delta_averages, rb_brass if cap_found == CheckCap.BRASS else rb_silver, brightness, radius, seating,
                capCentre
            )

            return annotated_image, is_cap_present

        except Exception as e:
            logBoth('logCritical', _src, f"CheckCap: Exception during detection: {e}", MessageType.PROBLEM)
            import traceback
            traceback.print_exc()
            return anImage, False

    @staticmethod
    def test(directory_path: str):
        """
        Test the CheckCap algorithm on images in the specified directory.

        Args:
            directory_path: Path to directory containing test images
        """
        GREEN = "\033[1;32m"
        RED = "\033[1;31m"
        YELLOW = "\033[1;33m"
        CYAN = "\033[1;36m"
        RESET = "\033[0m"

        print(f"{CYAN}{'=' * 80}{RESET}")
        print(f"{CYAN}CheckCap Test Suite{RESET}")
        print(f"{CYAN}{'=' * 80}{RESET}")
        print(f"\nDirectory: {directory_path}")
        print(f"Parameters:")
        print(f"  Center: {CheckCap.CENTER}")
        if DOSTPLUS in directory_path:
            print("In DOSTPLUS path")
            v = CheckCap.capValues(DOSTPLUS)
            print(f"  Radius DOSTPLUS ({CheckCap.capColour(DOSTPLUS)}): {v['radius']}")
            print(f"  Delta Thresholds hub/top/nut: {v['deltas'][0]}/{v['deltas'][1]}/{v['deltas'][2]}")
            print(f"  R-B Threshold: {v['rb']}")
        else:
            print("In DOST path")
            v = CheckCap.capValues(DOST)
            print(f"  Radius DOST ({CheckCap.capColour(DOST)}): {v['radius']}")
            print(f"  Delta Thresholds hub/top/nut: {v['deltas'][0]}/{v['deltas'][1]}/{v['deltas'][2]}")
            print(f"  R-B Threshold: {v['rb']}")


        # Find all PNG files
        all_files = glob.glob(os.path.join(directory_path, "*.png"))

        # Categorize files into lists
        list_cap = sorted([f for f in all_files if "Cap" in os.path.basename(f)])
        # Test against previous stage image
        # list_cap = sorted([f for f in all_files if "Nut" in os.path.basename(f)])
        list_hub_and_bottom_bearing = sorted(
            [f for f in all_files if "Hub_and" in os.path.basename(f) or "Hub and" in os.path.basename(f)])
        list_top_bearing = sorted([f for f in all_files if "Top" in os.path.basename(f)])
        list_nut_and_plate_washer = sorted([f for f in all_files if "Nut" in os.path.basename(f)])

        print(f"\n{YELLOW}Found files:{RESET}")
        print(f"  Cap: {len(list_cap)}")
        print(f"  Hub and Bottom Bearing: {len(list_hub_and_bottom_bearing)}")
        print(f"  Top Bearing: {len(list_top_bearing)}")
        print(f"  Nut and Plate Washer: {len(list_nut_and_plate_washer)}")

        if not list_hub_and_bottom_bearing:
            print(f"{RED}No Hub and Bottom Bearing images found!{RESET}")
            return

        # Load all images
        print(f"\n{YELLOW}Loading images...{RESET}")

        cap_images = [(f, cv2.imread(f)) for f in list_cap]
        hub_images = [(f, cv2.imread(f)) for f in list_hub_and_bottom_bearing]
        top_images = [(f, cv2.imread(f)) for f in list_top_bearing]
        nut_images = [(f, cv2.imread(f)) for f in list_nut_and_plate_washer]

        # Use first image of each type as base for testing
        hub_base = hub_images[0][1] if hub_images else None
        top_base = top_images[0][1] if top_images else None
        nut_base = nut_images[0][1] if nut_images else None

        # =====================================================================
        # TEST 1: Cap images against all 3 base lists
        # =====================================================================
        if list_cap:
            print(f"\n{CYAN}{'=' * 80}{RESET}")
            print(f"{CYAN}TEST 1: Cap images (tested against Hub+Bottom, Top, Nut+Washer){RESET}")
            print(f"{CYAN}{'=' * 80}{RESET}")
            print(
                f"{YELLOW}Base images: {os.path.basename(hub_images[0][0])}, {os.path.basename(top_images[0][0])}, {os.path.basename(nut_images[0][0])}{RESET}\n")

            cap_pass = 0
            cap_fail = 0

            for cap_file, cap_img in cap_images:
                currentPictures = {
                    hubAndBottomBearingPictureKeyString: hub_base,
                    topBearingPictureKeyString: top_base,
                    nutAndPlateWasherPictureKeyString: nut_base
                }

                result = False
                if DOSTPLUS in directory_path:
                    _, result = CheckCap.checkCap(cap_img, currentPictures, "8201206$400112VA1C$11770$09.03.2025$C5211701$MEK$40Cr4 - B$1$SPDLASSY - KNULH$SNPL - MAT$")
                elif DOST in directory_path:
                    _, result = CheckCap.checkCap(cap_img, currentPictures, DOST)

                if result:
                    cap_pass += 1
                    print(f"  {os.path.basename(cap_file):45s} {GREEN}Cap Present{RESET}")
                else:
                    cap_fail += 1
                    print(f"  {os.path.basename(cap_file):45s} {RED}Cap Not Present{RESET}")

            print(f"\n  Summary: {GREEN}{cap_pass} Cap Present{RESET}, {RED}{cap_fail} Cap Not Present{RESET}")

        # =====================================================================
        # TEST 2: Nut+Plate Washer images against 2 base lists (Hub+Bottom, Top)
        # =====================================================================
        if list_nut_and_plate_washer and list_top_bearing:
            print(f"\n{CYAN}{'=' * 80}{RESET}")
            print(f"{CYAN}TEST 2: Nut+Plate Washer images (tested against Hub+Bottom, Top){RESET}")
            print(f"{CYAN}{'=' * 80}{RESET}")
            print(
                f"{YELLOW}Base images: {os.path.basename(hub_images[0][0])}, {os.path.basename(top_images[0][0])}{RESET}\n")

            nut_pass = 0
            nut_fail = 0

            for nut_file, nut_img in nut_images:
                currentPictures = {
                    hubAndBottomBearingPictureKeyString: hub_base,
                    topBearingPictureKeyString: top_base,
                    nutAndPlateWasherPictureKeyString: nut_base  # Use same nut base as reference
                }

                result = False
                if DOSTPLUS in directory_path:
                    _, result = CheckCap.checkCap(nut_img, currentPictures,
                                                  "8201206$400112VA1C$11770$09.03.2025$C5211701$MEK$40Cr4 - B$1$SPDLASSY - KNULH$SNPL - MAT$")
                elif DOST in directory_path:
                    _, result = CheckCap.checkCap(nut_img, currentPictures, "DOST")

                if result:
                    nut_pass += 1
                    print(f"  {os.path.basename(nut_file):45s} {GREEN}Cap Present{RESET}")
                else:
                    nut_fail += 1
                    print(f"  {os.path.basename(nut_file):45s} {RED}Cap Not Present{RESET}")

            print(f"\n  Summary: {GREEN}{nut_pass} Cap Present{RESET}, {RED}{nut_fail} Cap Not Present{RESET}")

        # =====================================================================
        # TEST 3: Top Bearing images against 1 base list (Hub+Bottom)
        # =====================================================================
        if list_top_bearing:
            print(f"\n{CYAN}{'=' * 80}{RESET}")
            print(f"{CYAN}TEST 3: Top Bearing images (tested against Hub+Bottom){RESET}")
            print(f"{CYAN}{'=' * 80}{RESET}")
            print(f"{YELLOW}Base image: {os.path.basename(hub_images[0][0])}{RESET}\n")

            top_pass = 0
            top_fail = 0

            for top_file, top_img in top_images:
                currentPictures = {
                    hubAndBottomBearingPictureKeyString: hub_base,
                    topBearingPictureKeyString: top_base,  # Use same top base as reference
                    nutAndPlateWasherPictureKeyString: nut_base  # Use same nut base as reference
                }

                if DOSTPLUS in directory_path:
                    _, result = CheckCap.checkCap(top_img, currentPictures,
                                                  "8201206$400112VA1C$11770$09.03.2025$C5211701$MEK$40Cr4 - B$1$SPDLASSY - KNULH$SNPL - MAT$")
                elif DOST in directory_path:
                    _, result = CheckCap.checkCap(top_img, currentPictures, "DOST")

                if result:
                    top_pass += 1
                    print(f"  {os.path.basename(top_file):45s} {GREEN}Cap Present{RESET}")
                else:
                    top_fail += 1
                    print(f"  {os.path.basename(top_file):45s} {RED}Cap Not Present{RESET}")

            print(f"\n  Summary: {GREEN}{top_pass} Cap Present{RESET}, {RED}{top_fail} Cap Not Present{RESET}")

        # =====================================================================
        # FINAL SUMMARY
        # =====================================================================
        print(f"\n{CYAN}{'=' * 80}{RESET}")
        print(f"{CYAN}FINAL SUMMARY{RESET}")
        print(f"{CYAN}{'=' * 80}{RESET}")

        if list_cap:
            print(f"  Cap images:              {cap_pass}/{len(list_cap)} detected as Cap Present")
        if list_nut_and_plate_washer:
            print(f"  Nut+Plate Washer images: {nut_pass}/{len(list_nut_and_plate_washer)} detected as Cap Present")
        if list_top_bearing:
            print(f"  Top Bearing images:      {top_pass}/{len(list_top_bearing)} detected as Cap Present")


# if __name__ == "__main__":
#     import sys
#
#     if len(sys.argv) > 1:
#         CheckCap.test(sys.argv[1])
#     else:
#         CheckCap.test("C:/AshokLeylandImages/DOSTPLUS/LHS")