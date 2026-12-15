"""
_cap_annulus - the measure of Study_Cap_Annulus.py / Study_Cap_Annulus_UI.py (CHANGES 203, 204; Uddi 2026-11-27).
Since CHANGES 212 the annulus method and its verdict are production's (camera/CapAnnulus.py, the silver cap seating);
this module calls it, so the study and the cap check measure alike.

measure(picture, model) per cap picture:
  1. Steps 1 - 2 of CheckCap (production helpers, round vision.cap.center): R-B in the brass and silver circles,
     brightness within r 25 -> which cap (brass / silver / none) and whether it is the model's cap. The brightening
     step (needs the hub / top bearing / nut pictures of the same part) is not run.
  2. Hub centre: the hub's holes in this picture by the production routine (FindHubHoles.findHoles, check "cap") ->
     centre H and radius R of the circle through the hole centres.
  3. Cap mask, two ways (maskMethod):
     "boxes" (default, CHANGES 205): the steps of the production cap mask (CapMaskFinder.findCap, CHANGES 139 - 142):
       the picture brightened by gamma vision.cap.mask.gamma (2.0), a disc of r vision.cap.mask.disc.radius (160) cut
       round H, the object-aware YOLO's boxes on the disc as MobileSAM box prompts (MobileSAMv2), predicted IoU /
       stability filters and box merging, then masks mostly outside the disc, below area.min, the disc's own edge and
       above area.max dropped; the largest left is the cap. Only the disc's centre differs from production (H here,
       vision.cap.center there).
     "points" (CHANGES 203): MobileSAM with 24 positive points round H (r 30 / 60 / 90 px x angles 0, 45, ..., 315),
       one mask; the part connected to H.
     Then its outline (largest outer contour) and the two-stage ellipse fitted to it (CapMaskFinder.fitCapEllipse, the
     production cap ellipse fit).
  4. Annulus = between the cap outline and the hole circle. Diameters through H at 15, 30, ..., 180 deg (12); on each,
     the length inside the annulus on the + side and on the - side (R - distance from H to the cap outline along
     that ray, 0 if the outline is outside the circle). Ratio = longer / shorter (shorter floored at `floor` px).
     Score = sum of the 12 ratios: 12.0 for a cap centred on the hole circle.
     Computed twice: with the fitted ellipse as the outline ("ellipse") and with the mask's own outline ("mask").
"""
import math
import os
from typing import Optional
import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
os.environ.setdefault("COSTHETA_PLC_VENDOR", "siemens" if HERE.name.startswith("machine2") else "allenbradley")
MOBILESAM_DIR = ROOT / "models" / "MobileSAM"
if MOBILESAM_DIR.exists() and str(MOBILESAM_DIR) not in sys.path:
    sys.path.append(str(MOBILESAM_DIR))

import cv2
import numpy as np

import camera.CheckCap as CheckCapModule
from camera.CheckCap import CheckCap
from camera import CapMaskFinder
from camera.FindHubHoles import FindHubHoles
from camera import CapAnnulus          # the production method (CHANGES 212): prompts, mask, inner ellipse, widths, rule

CheckCapModule.logBoth = lambda *a, **k: None          # the study shows its own lines

PROMPT_RADII = (30, 60, 90)
PROMPT_ANGLES = tuple(range(0, 360, 45))
DIAMETER_ANGLES = tuple(range(15, 181, 15))            # 15, 30, ..., 180: 12 diameters
EXTENSIONS = (".jpg", ".jpeg", ".png", ".bmp")
MODELS = ("DOST", "DOSTPLUS")
MASK_METHODS = ("boxes", "points", "annulus")
# Since CHANGES 212 the annulus method's values are camera/CapAnnulus.py's (vision.dost.cap.annulus.* keys)
ANNULUS_INSET = CapAnnulus.PROMPT_INSET            # px: the annulus prompts lie on a circle this far inside the hole circle
ANNULUS_STEP_DEG = CapAnnulus.PROMPT_STEP_DEG      # one prompt every this many degrees on it ...
ANNULUS_HOLE_CLEARANCE = CapAnnulus.HOLE_CLEARANCE # px: ... except within this distance of a hole centre
ANNULUS_NEGATIVE_RADII = CapAnnulus.NEGATIVE_RADII # negative prompts on the cap: H, and r 30 / 60 x every 45 deg
MASK_GAMMA_DEFAULT = float(CapMaskFinder.GAMMA)        # production cap mask: 2.0

HEADER = (["file", "model", "mask_method", "prompts", "ann_area", "inner_points", "inliers", "inlier_share",
           "inlier_mean_dist", "ell_angle", "axis_ratio", "ell_hub_dist", "islands", "width_min", "width_max",
           "width_mean", "width_sd", "width_p90", "w_opp_max", "w_opp_mean", "verdict", "why", "widths", "holes_gamma", "mask_gamma", "yolo_conf", "yolo_iou", "max_det", "multimask", "stability_min", "iou_min", "merge_iou", "stages",
           "masks_in_circle", "cap_found", "right_cap", "rb_brass", "rb_silver", "brightness", "holes_found", "hub_x",
           "hub_y", "hole_r", "sam_score", "mask_area", "ell_cx", "ell_cy", "ell_a", "ell_b", "ell_minus_hub_dx",
           "ell_minus_hub_dy", "score_ellipse", "score_mask", "max_ratio_ellipse", "max_ratio_mask", "seconds", "note",
           "rough_dx", "rough_dy", "face_r", "face_dx", "face_dy", "face_offset", "face_resid", "width_min_rel"]
          + [f"ell_{d}" for d in DIAMETER_ANGLES] + [f"mask_{d}" for d in DIAMETER_ANGLES])


def configure(samPath: str | None = None, holes: str | None = None) -> None:
    """samPath: MobileSAM weights file (else ModelManager, as production). holes "morphology": the old dark-blob hole
    finder (where the YOLO weights are missing - the sandbox)."""
    if holes == "morphology":
        FindHubHoles.METHOD = "morphology"
    if samPath:
        cache = {}

        def _loadSam():
            if "m" not in cache:
                import torch
                from mobile_sam import sam_model_registry
                m = sam_model_registry["vit_t"](checkpoint=samPath)
                m.to("cuda" if torch.cuda.is_available() else "cpu").eval()
                cache["m"] = m
            return cache["m"]

        CheckCap.samModelProvider = staticmethod(_loadSam)
        FindHubHoles.samModelProvider = staticmethod(_loadSam)


# The boxes method's settings (CHANGES 207, 208). Defaults = production (CapMaskFinder: the properties values, YOLO's
# NMS 0.7 and 300 detections, one MobileSAM mask per box), so a run at the defaults gives the cap check's masks.
MASK_DEFAULTS = dict(conf=float(CapMaskFinder.YOLO_CONFIDENCE), yolo_iou=0.7, max_det=300, multimask=False,
                     iou=float(CapMaskFinder.IOU_MIN), stability=float(CapMaskFinder.STABILITY_MIN),
                     merge=float(CapMaskFinder.MERGE_IOU))
# Uddi's over-detection settings of 2026-11-27 09:09, as they map onto the box-prompt pipeline
MASK_OVERDETECT = dict(conf=0.10, yolo_iou=0.80, max_det=1000, multimask=True, iou=0.72, stability=0.78, merge=0.88)
# The study's defaults since CHANGES 210: Uddi's window values of 2026-11-27 11:00 (his Not OK run)
MASK_STUDY = dict(conf=0.05, yolo_iou=0.95, max_det=300, multimask=True, iou=0.15, stability=0.25, merge=0.90)
STUDY_METHOD = "annulus"
STUDY_HOLES_GAMMA = 1.0
STUDY_MASK_GAMMA = float(CapAnnulus.MASK_GAMMA)
INNER_TOLERANCE = CapAnnulus.INNER_TOLERANCE      # px: an inner edge point this close to the inner ellipse is on it
INNER_TRIES = CapAnnulus.INNER_TRIES              # RANSAC ellipses through 5 inner edge points (fixed seed)
WIDTH_STEP_DEG = CapAnnulus.WIDTH_STEP_DEG        # annulus width printed every this many degrees (36 values)

# Uddi's verdict rule (CHANGES 211; islands NOT OK limit 230 -> 450 in CHANGES 212, Uddi 2026-11-27), annulus method,
# the limits from camera/CapAnnulus.py (production). 0 errors on his 116 distinct pictures of 13, 17 and 26 Nov (71 OK,
# 45 NOT OK). Stage 1: any -> NOT OK. Stage 2: any -> OK. Else NOT OK.
# Values are compared as printed (rounded as in the ANNULUS line); production compares the unrounded values - a value
# within the rounding of a limit can differ.
RULE_NOT_OK = (("centre offset", "ell_hub_dist", ">", CapAnnulus.NOT_OK_OFFSET),
               ("score_ellipse", "score_ellipse", ">", CapAnnulus.NOT_OK_SCORE),
               ("islands", "islands", ">", CapAnnulus.NOT_OK_ISLANDS),
               ("w_opp_max", "w_opp_max", ">", CapAnnulus.NOT_OK_OPPOSITE),
               ("width_p90", "width_p90", ">", CapAnnulus.NOT_OK_WIDTH_P90),
               ("width_max", "width_max", ">", CapAnnulus.NOT_OK_WIDTH_MAX))
RULE_OK = (("inlier_share", "inlier_share", ">", CapAnnulus.OK_INLIER_SHARE),
           ("width_sd", "width_sd", "<", CapAnnulus.OK_WIDTH_SD), ("islands", "islands", "<", CapAnnulus.OK_ISLANDS),
           ("w_opp_max", "w_opp_max", "<", CapAnnulus.OK_OPPOSITE),
           ("width_p90", "width_p90", "<", CapAnnulus.OK_WIDTH_P90),
           ("width_max", "width_max", "<", CapAnnulus.OK_WIDTH_MAX))
# ALTERNATIVE, recorded, not used (Uddi 2026-11-27; also in CapAnnulus's docstring): an AND rule that separated the same
# 116 pictures with 0 errors, each limit midway between the worst OK and the closest NOT OK value:
#   OK if centre offset < 6.5 and score_ellipse < 15.0 and w_opp_max < 13.8 and width_p90 < 47.7 and width_max < 49.6
#   (optionally also islands < 1000 and width_min > 25), else NOT OK.
#   Worst OK / closest NOT OK: offset 5.32 / 8.46, score 14.27 / 15.50, w_opp_max 13.5 / 14.0, p90 46.9 / 48.4,
#   width_max 48.8 / 50.5; every NOT OK picture fails at least 2 of the 5 (29 fail all 5). islands, width_sd and
#   inlier_share are left out: OK and NOT OK overlap on them.
# Study only (CHANGES 356, Uddi 2026-12-03): the windows may switch the islands conditions off (stage 1 and stage 2)
# and set the stage-1 width_max / width_p90 limits; the defaults here are production's, so Study_Cap_Annulus.py and
# every other caller judge as production unless setRuleLimits is called. Production (camera/CapAnnulus.py) is not
# touched. Since CHANGES 362 production's rule is the window's (stage 1 only, islands off, width_min / mean 0.70).
# CHANGES 362: production's rule (camera/CapAnnulus.py) is this window's rule of CHANGES 356 - 361; _rule starts as it.
_rule = dict(islands=bool(CapAnnulus.ISLANDS_CHECK), width_max=float(CapAnnulus.NOT_OK_WIDTH_MAX),
             width_p90=float(CapAnnulus.NOT_OK_WIDTH_P90), opposite=float(CapAnnulus.NOT_OK_OPPOSITE),
             width_min=float(CapAnnulus.NOT_OK_WIDTH_MIN) if CapAnnulus.widthMinMode() == "px" else None,
             stage2=bool(CapAnnulus.STAGE2),                       # CHANGES 360: width_min, stage2
             width_min_mode="rel" if CapAnnulus.widthMinMode() == "rel" else "px",
             width_min_rel=float(CapAnnulus.NOT_OK_WIDTH_MIN_REL) if CapAnnulus.widthMinMode() == "rel" else None)
# CHANGES 361: "rel" = width_min / width_mean against width_min_rel


def setRuleLimits(islands=None, widthMax=None, widthP90=None, opposite=None, widthMin=None, stage2=None,
                  widthMinMode=None) -> dict:
    """Study only: islands conditions on / off (both stages), the stage-1 width_max, width_p90 and w_opp_max limits,
    the new stage-1 width_min limit (CHANGES 360; "off" / None = not used - production has none) and stage 2 on / off
    (off: a picture passing stage 1 is OK). None leaves a value as it is (widthMin: pass "off" to switch it off).
    CHANGES 361: widthMinMode "px" (widthMin in px against width_min) or "rel" (widthMin a share, against width_min_rel =
    width_min / width_mean - the ring's narrowest point against its own mean, the same whatever the camera's scale).
    Returns the rule now used."""
    if islands is not None:
        _rule["islands"] = bool(islands)
    if widthMax is not None:
        _rule["width_max"] = float(widthMax)
    if widthP90 is not None:
        _rule["width_p90"] = float(widthP90)
    if opposite is not None:
        _rule["opposite"] = float(opposite)
    if widthMinMode is not None:
        _rule["width_min_mode"] = "rel" if str(widthMinMode).lower().startswith("rel") else "px"
    if widthMin is not None:
        value = None if str(widthMin).lower() == "off" else float(widthMin)
        if _rule["width_min_mode"] == "rel":
            _rule["width_min_rel"] = value
        else:
            _rule["width_min"] = value
    if stage2 is not None:
        _rule["stage2"] = bool(stage2)
    return dict(_rule)


def ruleNotOk() -> tuple:
    """RULE_NOT_OK with the study's settings (_rule)."""
    out = []
    for label, key, op, limit in RULE_NOT_OK:
        if key == "islands" and not _rule["islands"]:
            continue
        if key == "width_max":
            limit = _rule["width_max"]
        elif key == "width_p90":
            limit = _rule["width_p90"]
        elif key == "w_opp_max":
            limit = _rule["opposite"]
        out.append((label, key, op, limit))
    if _rule["width_min_mode"] == "rel":                     # CHANGES 361: narrowest point / mean width
        if _rule["width_min_rel"] is not None:
            out.append(("width_min / mean", "width_min_rel", "<", _rule["width_min_rel"]))
    elif _rule["width_min"] is not None:                     # CHANGES 360: the ring too narrow anywhere -> NOT OK
        out.append(("width_min", "width_min", "<", _rule["width_min"]))
    return tuple(out)


def ruleOk() -> tuple:
    """RULE_OK with the study's settings (islands left out when switched off)."""
    if not _rule["stage2"]:
        return ()
    return tuple(r for r in RULE_OK if _rule["islands"] or r[1] != "islands")


def ruleText() -> str:
    """The rule in use, for the log."""
    return ("stage 1 (any -> NOT OK): " + ", ".join(f"{l} {o} {v:g}" for l, _k, o, v in ruleNotOk()) +
            ("; stage 2 (any -> OK): " + ", ".join(f"{l} {o} {v:g}" for l, _k, o, v in ruleOk()) if _rule["stage2"]
             else "; stage 2 off (stage 1 passed -> OK)") +
            ("" if _rule["islands"] else "; islands not checked"))


RULE_AND_OK = (("centre offset", "ell_hub_dist", "<", 6.5), ("score_ellipse", "score_ellipse", "<", 15.0),
               ("w_opp_max", "w_opp_max", "<", 13.8), ("width_p90", "width_p90", "<", 47.7),
               ("width_max", "width_max", "<", 49.6))
_mask = dict(MASK_STUDY)


def maskParameters() -> dict:
    """The values the boxes method uses now."""
    return dict(_mask)


def setMaskParameters(conf=None, stability=None, iou=None, merge=None, yolo_iou=None, max_det=None,
                      multimask=None) -> dict:
    """Study only (CHANGES 207, 208): the boxes method's YOLO confidence, YOLO NMS IoU, YOLO maximum detections,
    MobileSAM masks per box (multimask: 3 nested masks instead of 1), MobileSAM's minimum predicted IoU and stability
    score, and the box overlap above which two masks are merged (1.0 = none). None leaves a value as it is. The
    properties file, CapMaskFinder and production are not touched. They change both the masks in the third panel and
    the cap mask chosen from them."""
    for name, value in (("conf", conf), ("stability", stability), ("iou", iou), ("merge", merge),
                        ("yolo_iou", yolo_iou)):
        if value is not None:
            _mask[name] = float(value)
    if max_det is not None:
        _mask["max_det"] = int(max_det)
    if multimask is not None:
        _mask["multimask"] = bool(multimask)
    return maskParameters()


def yoloSamMasksTunable(crop: np.ndarray, disc: np.ndarray, predictor, yolo):
    """CapMaskFinder.yoloSamMasks with every setting from _mask (CHANGES 208): YOLO conf / NMS IoU / max_det, MobileSAM
    multimask, predicted IoU / stability minimums, merge overlap. At MASK_DEFAULTS it is the production function's steps
    exactly (one mask per box). -> (list of dict(segmentation, predicted_iou, stability_score), counts)."""
    import torch
    from torchvision.ops import batched_nms
    from mobile_sam.utils.amg import batched_mask_to_box, calculate_stability_score
    rgb = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)
    results = yolo.predict(rgb, conf=float(_mask["conf"]), iou=float(_mask["yolo_iou"]), max_det=int(_mask["max_det"]),
                           verbose=False)
    boxes = (results[0].boxes.xyxy.cpu().numpy() if len(results) and results[0].boxes is not None
             else np.zeros((0, 4)))
    counts = dict(boxes=len(boxes))
    h, w = disc.shape
    if len(boxes):
        cxs = np.clip(((boxes[:, 0] + boxes[:, 2]) / 2).astype(int), 0, w - 1)
        cys = np.clip(((boxes[:, 1] + boxes[:, 3]) / 2).astype(int), 0, h - 1)
        boxes = boxes[disc[cys, cxs]]
    counts["onDisc"] = len(boxes)
    if len(boxes) == 0:
        counts.update(samMasks=0, passed=0, merged=0)
        return [], counts
    predictor.set_image(rgb)
    model = predictor.model
    multimask = bool(_mask["multimask"])
    allMasks, allIou, allStab = [], [], []
    with torch.inference_mode():
        for i in range(0, len(boxes), CapMaskFinder.BOX_BATCH):
            b = torch.as_tensor(boxes[i:i + CapMaskFinder.BOX_BATCH], dtype=torch.float, device=predictor.device)
            tb = predictor.transform.apply_boxes_torch(b, rgb.shape[:2])
            logits, iou, _ = predictor.predict_torch(point_coords=None, point_labels=None, boxes=tb,
                                                     multimask_output=multimask, return_logits=True)
            logits, iou = logits.flatten(0, 1), iou.flatten()       # B x 1 (or B x 3) masks -> one list
            allStab.append(calculate_stability_score(logits, model.mask_threshold, 1.0))
            allMasks.append(logits > model.mask_threshold)
            allIou.append(iou)
        masks, iou, stab = torch.cat(allMasks), torch.cat(allIou), torch.cat(allStab)
        counts["samMasks"] = len(masks)
        keep = (iou >= float(_mask["iou"])) & (stab >= float(_mask["stability"])) & (masks.flatten(1).sum(1) > 0)
        counts["passed"] = int(keep.sum())
        masks, iou, stab = masks[keep], iou[keep], stab[keep]
        if len(masks) and float(_mask["merge"]) < 1.0:
            mboxes = batched_mask_to_box(masks).float()
            k = batched_nms(mboxes, iou, torch.zeros(len(masks), device=masks.device), float(_mask["merge"]))
            masks, iou, stab = masks[k], iou[k], stab[k]
    found = [dict(segmentation=m.cpu().numpy(), predicted_iou=float(q), stability_score=float(st))
             for m, q, st in zip(masks, iou, stab)]
    counts["merged"] = len(found)
    return found, counts


def holeFinder() -> str:
    return str(FindHubHoles.METHOD)


def modelFor(choice: str, name: str) -> str:
    """choice DOST / DOSTPLUS, or anything else = from the file name (DOSTPLUS if it holds it, else DOST)."""
    if choice in MODELS:
        return choice
    return "DOSTPLUS" if "DOSTPLUS" in name.upper() else "DOST"


def pictures(folder) -> list:
    folder = pathlib.Path(folder)
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in EXTENSIONS)


# ---- CHANGES 360: STUDY ONLY - a rough hub centre before the hole search ---------------------------------------------
# NOT TO BE TAKEN TO PRODUCTION (Uddi, 2026-12-04): production's response time has to be as fast as possible. Here the
# brake disc's outer edge (a Hough circle of radius ROUGH_RADIUS, centre within ROUGH_WINDOW px of ROUGH_REFERENCE - the
# disc, not the hub recess: a cap pushed off the bore is a circle of the recess's size and was taken for it) gives how far
# the part sits from where the camera expects it; the hole search (FindHubHoles.findHoles, unchanged:
# checkHub()'s steps and the hole rules) is then started from hub.segment.center (and, for the dark-blob finder,
# vision.cap.center) moved by that much, and both are put back afterwards. Pictures from another camera position (the
# 3 Nov ones sit ~65 px right of today's) then have their holes found.
ROUGH_CENTRE = True                    # the window's "Rough hub centre first" box
ROUGH_RADIUS = (330, 365)              # px: the disc's outer edge (339 - 355 measured, current and 3 Nov pictures)
ROUGH_WINDOW = 100                     # px either way of ROUGH_REFERENCE
ROUGH_REFERENCE = (643.0, 362.0)       # the disc's centre at the camera position the values were set for (14 Nov - 3 Dec)


def roughShift(img: np.ndarray):
    """(dx, dy, (x, y, r)) - the disc circle's centre minus ROUGH_REFERENCE - or None when no circle is found."""
    grey = cv2.medianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), 5)
    circles = cv2.HoughCircles(grey, cv2.HOUGH_GRADIENT, 1.2, 40, param1=100, param2=30,
                               minRadius=int(ROUGH_RADIUS[0]), maxRadius=int(ROUGH_RADIUS[1]))
    if circles is None:
        return None
    cx, cy = ROUGH_REFERENCE
    for x, y, r in circles[0]:                               # strongest first
        if abs(x - cx) <= ROUGH_WINDOW and abs(y - cy) <= ROUGH_WINDOW:
            return float(x) - ROUGH_REFERENCE[0], float(y) - ROUGH_REFERENCE[1], (float(x), float(y), float(r))
    return None


def findHolesFromRoughCentre(picture: np.ndarray, model: str, shift):
    """FindHubHoles.findHoles with its starting points moved by shift (dx, dy) and put back afterwards (study only, see
    above); shift None = as production."""
    if shift is None:
        return FindHubHoles.findHoles(picture, model, None, check="cap")
    import camera.HubAndBearingSegmenter as H
    saved = (H.HUB_SEGMENT_CENTER_X, H.HUB_SEGMENT_CENTER_Y, CheckCap.CENTER)
    try:
        H.HUB_SEGMENT_CENTER_X = int(round(saved[0] + shift[0]))
        H.HUB_SEGMENT_CENTER_Y = int(round(saved[1] + shift[1]))
        CheckCap.CENTER = (int(round(saved[2][0] + shift[0])), int(round(saved[2][1] + shift[1])))
        return FindHubHoles.findHoles(picture, model, None, check="cap")
    finally:
        H.HUB_SEGMENT_CENTER_X, H.HUB_SEGMENT_CENTER_Y, CheckCap.CENTER = saved


# ---- CHANGES 360: STUDY ONLY - the cap's face against its rim (a tilt) ------------------------------------------------
# The face's outer crease (a thin dark line inside the rim) followed all round the inner ellipse (the rim): the picture
# unwrapped round the ellipse centre, each ray sampled from FACE_BAND[0] to FACE_BAND[1] of the rim's distance; the crease
# = the darkest line against its neighbourhood (grey minus a 15-sample mean along the ray), followed by a smooth path
# (dynamic programming, at most 2 samples per FACE_STEP_DEG, twice round for the wrap). A circle fitted to the path
# (r(t) = a + b cos t + c sin t): (b, c) = the face's centre minus the rim's centre; the residual sd tells how well the
# crease was followed. A tilted cap shifts its face against its rim; a seated one keeps them nearly concentric. Values
# only (text box, csv) - not in the verdict.
FACE_BAND = (0.60, 0.90)
FACE_SAMPLES = 120
FACE_STEP_DEG = 2


def faceAgainstRim(img: np.ndarray, e):
    """dict(r, dx, dy, offset, resid, points) for the inner ellipse e = (cx, cy, a, b, angle deg), or None."""
    if e is None:
        return None
    g = cv2.GaussianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32), (3, 3), 0)
    cx, cy = float(e[0]), float(e[1])
    angles = np.arange(0, 360, int(FACE_STEP_DEG))
    frac = np.linspace(FACE_BAND[0], FACE_BAND[1], int(FACE_SAMPLES))
    M = np.zeros((len(frac), len(angles)), np.float32)
    rims = []
    for j, d in enumerate(angles):
        phi = math.radians(d)
        R = rayToEllipse(cx, cy, phi, e) or float(e[2])
        rims.append(R)
        ts = frac * R
        xs = (cx + ts * math.cos(phi)).astype(np.float32)[None, :]
        ys = (cy + ts * math.sin(phi)).astype(np.float32)[None, :]
        M[:, j] = cv2.remap(g, xs, ys, cv2.INTER_LINEAR)[0]
    cost = M - cv2.blur(M, (1, 15))
    C = np.tile(cost, (1, 2))
    n, rows = C.shape[1], C.shape[0]
    acc, back = C[:, 0].copy(), np.zeros(C.shape, np.int32)
    idx = np.arange(rows)
    for j in range(1, n):
        best, arg = np.full(rows, np.inf), np.zeros(rows, np.int32)
        for sft in (-2, -1, 0, 1, 2):
            sh = np.roll(acc, sft)
            if sft > 0:
                sh[:sft] = np.inf
            elif sft < 0:
                sh[sft:] = np.inf
            pen = sh + 0.5 * abs(sft)
            m = pen < best
            best[m], arg[m] = pen[m], (idx - sft)[m]
        acc, back[:, j] = best + C[:, j], arg
    i = int(np.argmin(acc))
    path = [i]
    for j in range(n - 1, 0, -1):
        i = back[i, j]
        path.append(i)
    path = np.array(path[::-1])[len(angles):]                # the second lap
    r = frac[path] * np.array(rims)
    t = np.radians(angles)
    A = np.c_[np.ones_like(t), np.cos(t), np.sin(t)]
    coef, *_ = np.linalg.lstsq(A, r, rcond=None)
    pts = np.c_[cx + r * np.cos(t), cy + r * np.sin(t)]
    return dict(r=float(coef[0]), dx=float(coef[1]), dy=float(coef[2]), offset=float(math.hypot(coef[1], coef[2])),
                resid=float(np.std(r - A @ coef)), points=pts)


def steps12(img: np.ndarray, model: str, silverCentre=None, brassCentre=None):
    """CheckCap steps 1 - 2 with the production helpers: (cap found, right cap, R-B brass, R-B silver, brightness).
    CHANGES 359: the brass circle round brassCentre, the silver R-B and brightness circles round silverCentre (the hub
    centre from the holes + each cap's offset, CheckCap.capCentres); None = vision.cap.center."""
    rbBrass = CheckCap._compute_rb_difference(img, CheckCap._get_circular_mask(img.shape, CheckCap.RADIUS_DOSTPLUS_BRASS, brassCentre))
    rbSilver = CheckCap._compute_rb_difference(img, CheckCap._get_circular_mask(img.shape, CheckCap.RADIUS_DOST_SILVER, silverCentre))
    bright = float(np.mean(img[CheckCap._get_circular_mask(img.shape, CheckCap.SILVER_BRIGHTNESS_RADIUS, silverCentre) > 0]))
    if rbBrass > CheckCap.RB_THRESHOLD_DOSTPLUS_BRASS:
        found = "DOSTPLUS"
    elif rbSilver < CheckCap.RB_THRESHOLD_DOST_SILVER and bright >= CheckCap.SILVER_BRIGHTNESS_MIN:
        found = "DOST"
    else:
        found = None
    return found, found == model, rbBrass, rbSilver, bright


def promptPoints(hx: float, hy: float) -> np.ndarray:
    return np.array([[hx + r * math.cos(math.radians(a)), hy + r * math.sin(math.radians(a))]
                     for r in PROMPT_RADII for a in PROMPT_ANGLES], dtype=np.float32)


def capMask(img: np.ndarray, hx: float, hy: float, gamma: float = 1.0):
    """(mask connected to H, MobileSAM score) or (None, reason)."""
    import torch
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    if gamma != 1.0:
        rgb = CapMaskFinder.applyGamma(rgb, gamma)
    predictor = CheckCap._sam_predictor()
    predictor.set_image(rgb)
    pts = promptPoints(hx, hy)
    with torch.inference_mode():
        masks, scores, _ = predictor.predict(point_coords=pts, point_labels=np.ones(len(pts)), multimask_output=False)
    mask = np.asarray(masks[0]).astype(np.uint8)
    n, labels = cv2.connectedComponents(mask)
    ix, iy = int(round(hx)), int(round(hy))
    if n < 2 or not (0 <= iy < mask.shape[0] and 0 <= ix < mask.shape[1]) or labels[iy, ix] == 0:
        return None, "mask does not cover the hub centre"
    return labels == labels[iy, ix], float(scores[0])


def annulusPrompts(hx: float, hy: float, R: float, holePoints) -> np.ndarray:
    """CapAnnulus.prompts (production, CHANGES 212)."""
    return CapAnnulus.prompts(hx, hy, R, holePoints)


def annulusMask(img: np.ndarray, hx: float, hy: float, R: float, holePoints, gamma: float):
    """CHANGES 209 (Uddi 2026-11-27), production since CHANGES 212: CapAnnulus.annulusMask with this window's gamma.
    -> (annulus, cap, score, prompts incl. the 17 negatives) or (None, None, reason, positive prompts)."""
    ann, cap, samScore, pos, neg = CapAnnulus.annulusMask(img, hx, hy, R, holePoints, CheckCap._sam_predictor(), gamma)
    return ann, cap, samScore, (np.vstack([pos, neg]) if ann is not None else pos)


def innerEdgePoints(ann: np.ndarray, cap: np.ndarray) -> np.ndarray:
    """CapAnnulus.innerEdgePoints (production, CHANGES 212)."""
    return CapAnnulus.innerEdgePoints(ann, cap)


def maxInliersEllipse(points: np.ndarray, tolerance: float = INNER_TOLERANCE, tries: int = INNER_TRIES,
                      seed: int = 0) -> Optional[dict]:
    """CHANGES 210, production since CHANGES 212: CapAnnulus.maxInliersEllipse (the ellipse with the MOST points within
    tolerance px; RANSAC through 5 points, then a local search)."""
    return CapAnnulus.maxInliersEllipse(points, tolerance, tries, seed)


def annulusWidths(hx: float, hy: float, R: float, ann: np.ndarray, stepDeg: int = WIDTH_STEP_DEG) -> list:
    """The ring's width along rays from H every stepDeg (see _ringWidthAt)."""
    return [_ringWidthAt(hx, hy, R, ann, math.radians(deg)) for deg in range(0, 360, stepDeg)]


def capMaskByBoxes(img: np.ndarray, hx: float, hy: float, gamma: float = MASK_GAMMA_DEFAULT):
    """The production cap mask's steps (CapMaskFinder.findCap) on a disc round H: (full-picture mask, info dict) or
    (None, info dict with reason). findCap returns no mask, so its steps are repeated here with its own functions and
    values; CapMaskFinder is not changed."""
    picture = CapMaskFinder.applyGamma(img, gamma)
    crop, disc, (x0, y0) = CapMaskFinder.cutDisc(picture, (hx, hy), CapMaskFinder.DISC_RADIUS)
    found, counts = yoloSamMasksTunable(crop, disc, CheckCap._sam_predictor(), CheckCap._yolo_model())
    allMasks = []                                      # every mask MobileSAM gave (after its filters and merging)
    for d in found:
        m = np.zeros(img.shape[:2], bool)
        seg = np.asarray(d["segmentation"]).astype(bool)
        m[y0:y0 + seg.shape[0], x0:x0 + seg.shape[1]] = seg
        allMasks.append(m)
    kept, outside, small, edge, large = [], 0, 0, 0, 0
    for d in found:
        seg = np.asarray(d["segmentation"]).astype(bool)
        inside = seg & disc
        n = int(inside.sum())
        if n * 2 < int(seg.sum()) or n == 0:
            outside += 1
            continue
        if n < CapMaskFinder.AREA_MIN:
            small += 1
            continue
        circle = CapMaskFinder.circleOfOutline(inside)
        if circle is not None and circle[2] > CapMaskFinder.DISC_EDGE_FRACTION * CapMaskFinder.DISC_RADIUS:
            edge += 1
            continue
        if n > CapMaskFinder.AREA_MAX:
            large += 1
            continue
        kept.append((d, inside, n))
    counts.update(outside=outside, small=small, edge=edge, large=large, kept=len(kept))
    info = dict(counts=counts, score=None, reason="", allMasks=allMasks)
    if not kept:
        info["reason"] = "no cap mask (no mask left after the filters)"
        return None, info
    d, inside, n = max(kept, key=lambda t: t[2])
    full = np.zeros(img.shape[:2], bool)
    full[y0:y0 + inside.shape[0], x0:x0 + inside.shape[1]] = inside
    info["score"] = float(d["predicted_iou"])
    info["stability"] = float(d["stability_score"])
    return full, info


def masksInCircle(allMasks: list, hx: float, hy: float, R: float, share: float = 0.5) -> list:
    """The masks with at least `share` of their area inside the hole circle, cut to the circle, largest first."""
    h, w = allMasks[0].shape if allMasks else (0, 0)
    yy, xx = np.ogrid[:h, :w]
    circle = (xx - hx) ** 2 + (yy - hy) ** 2 <= R * R
    out = []
    for m in allMasks:
        n = int(m.sum())
        inside = m & circle
        if n and inside.sum() >= share * n:
            out.append(inside)
    return sorted(out, key=lambda m: int(m.sum()), reverse=True)


PALETTE = [(230, 25, 75), (60, 180, 75), (255, 225, 25), (0, 130, 200), (245, 130, 48), (145, 30, 180),
           (70, 240, 240), (240, 50, 230), (210, 245, 60), (250, 190, 212), (0, 128, 128), (220, 190, 255),
           (170, 110, 40), (255, 250, 200), (128, 0, 0), (170, 255, 195), (128, 128, 0), (255, 215, 180)]


def masksPicture(img: np.ndarray, hub, masks: list) -> np.ndarray:
    """Every mask in the hole circle coloured (BGR, distinct colours), the largest painted first and each smaller one
    over it, blended 60 / 40 with the picture; the hole circle (blue). No values."""
    out = img.copy()
    paint = img.copy()
    for i, m in enumerate(masks):
        r, g, b = PALETTE[i % len(PALETTE)]
        paint[m] = (b, g, r)
    covered = np.zeros(img.shape[:2], bool)
    for m in masks:
        covered |= m
    out[covered] = (0.6 * paint[covered] + 0.4 * img[covered]).astype(np.uint8)
    for m in masks:                                       # thin dark edge round each mask so neighbours separate
        cs, _ = cv2.findContours(m.astype(np.uint8) * 255, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        cv2.drawContours(out, cs, -1, (30, 30, 30), 1)
    if hub is not None:
        hx, hy, R = hub
        cv2.circle(out, (int(round(hx)), int(round(hy))), int(round(R)), (255, 128, 0), 1)
    return out


def describeCounts(c: dict) -> str:
    return (f"YOLO boxes {c.get('boxes', 0)} ({c.get('onDisc', 0)} on the disc), {c.get('samMasks', 0)} MobileSAM "
            f"masks, {c.get('passed', 0)} passed, "
            f"{c.get('merged', 0)} after merging; dropped {c.get('outside', 0)} outside / {c.get('small', 0)} small / "
            f"{c.get('edge', 0)} disc edge / {c.get('large', 0)} large; {c.get('kept', 0)} kept")


def rayToEllipse(hx, hy, phi, e):
    """Distance from H along direction phi (rad) to the ellipse e = (cx, cy, a, b, angle deg); None if no crossing."""
    cx, cy, a, b, ang = e
    c, s = math.cos(math.radians(ang)), math.sin(math.radians(ang))
    px, py = hx - cx, hy - cy
    px, py = c * px + s * py, -s * px + c * py
    vx, vy = math.cos(phi), math.sin(phi)
    vx, vy = c * vx + s * vy, -s * vx + c * vy
    A = vx * vx / (a * a) + vy * vy / (b * b)
    B = 2 * (px * vx / (a * a) + py * vy / (b * b))
    C = px * px / (a * a) + py * py / (b * b) - 1
    disc = B * B - 4 * A * C
    if disc < 0:
        return None
    t = (-B + math.sqrt(disc)) / (2 * A)
    return t if t > 0 else None


def rayToMask(hx, hy, phi, mask, limit):
    """Distance from H along phi to where the mask ends (first step outside it, 0.25 px steps), up to limit."""
    h, w = mask.shape
    t = 0.0
    while t <= limit:
        x, y = int(round(hx + t * math.cos(phi))), int(round(hy + t * math.sin(phi)))
        if not (0 <= x < w and 0 <= y < h) or not mask[y, x]:
            return t
        t += 0.25
    return limit


def score(dist, R, floor: float = 1.0):
    """dist(phi) -> distance to the outline. Returns (sum of ratios, [ratio per diameter], [(L+, L-) per diameter])."""
    ratios, lengths = [], []
    for deg in DIAMETER_ANGLES:
        sides = []
        for phi in (math.radians(deg), math.radians(deg + 180)):
            d = dist(phi)
            sides.append(0.0 if d is None else max(R - d, 0.0))
        ratios.append(max(sides) / max(min(sides), floor))
        lengths.append(tuple(sides))
    return sum(ratios), ratios, lengths


def measure(img: np.ndarray, model: str, floor: float = 1.0, maskMethod: str = STUDY_METHOD, holesGamma: float = 1.0,
            maskGamma: float = MASK_GAMMA_DEFAULT, inCircleShare: float = 0.5) -> dict:
    """holesGamma: gamma of the picture given to the hole finder (1 = as taken; FindHubHoles still tries its own
    gammas on it). maskGamma: gamma of the picture given to MobileSAM for the masks (every method; production cap
    mask 2.0)."""
    """Everything for one picture: the csv row values (HEADER keys) and, for drawing / showing, hub (hx, hy, R),
    pts, mask, ellipse, ratiosE / lengthsE, ratiosM / lengthsM."""
    t0 = time.perf_counter()
    res = dict.fromkeys(HEADER, "")
    mp = maskParameters()
    res.update(yolo_conf=mp["conf"], yolo_iou=mp["yolo_iou"], max_det=mp["max_det"], multimask=mp["multimask"],
               stability_min=mp["stability"], iou_min=mp["iou"], merge_iou=mp["merge"])
    res.update(holes_gamma=holesGamma, mask_gamma=maskGamma, annulus=None)
    res.update(model=model, mask_method=maskMethod, maskMethod=maskMethod, maskInfo="", masksPicture=None,
               masksInCircle="", hub=None, pts=np.zeros((0, 2)),
               mask=None, ellipse=None, ratiosE=None, lengthsE=None, ratiosM=None, lengthsM=None)
    # CHANGES 359 (as production since CHANGES 358): the holes first -> hub centre H; H + each cap's offset = where the
    # silver / brass cap sits; steps 1 - 2's circles there (vision.cap.center when the holes are not found)
    shift = roughShift(img) if ROUGH_CENTRE else None         # CHANGES 360: study only, not for production
    if shift is not None:
        res.update(rough_dx=f"{shift[0]:+.1f}", rough_dy=f"{shift[1]:+.1f}", roughCircle=shift[2])
    holes = findHolesFromRoughCentre(CapMaskFinder.applyGamma(img, holesGamma), model, shift)
    res["holes_found"] = bool(holes.get("found"))
    silverCentre, brassCentre, centreHow = CheckCap.capCentres(holes)
    if not holes.get("found") and shift is not None:          # no holes: the circles on cap.center moved by the shift
        silverCentre = brassCentre = (float(CheckCap.CENTER[0]) + shift[0], float(CheckCap.CENTER[1]) + shift[1])
        centreHow = f"vision.cap.center moved by the rough hub centre ({shift[0]:+.1f}, {shift[1]:+.1f}) - holes not found"
    capCentre = brassCentre if model == "DOSTPLUS" else silverCentre
    res.update(cap_centre=capCentre, cap_centre_how=centreHow)
    found, right, rbB, rbS, bright = steps12(img, model, silverCentre, brassCentre)
    res.update(cap_found=found or "none", right_cap=right, rb_brass=f"{rbB:.1f}", rb_silver=f"{rbS:.1f}",
               brightness=f"{bright:.1f}")
    notes = [] if right else [f"steps 1-2 NOT OK (cap found {found or 'none'})"]
    if not holes.get("found"):
        notes.append(f"hub holes not found ({holes.get('reason')}) - steps 1-2 on vision.cap.center")
    else:
        hx, hy, R = float(holes["cx"]), float(holes["cy"]), float(holes["radius"])
        res.update(hub=(hx, hy, R), hub_x=f"{hx:.1f}", hub_y=f"{hy:.1f}", hole_r=f"{R:.1f}")
        if maskMethod == "points":
            res["pts"] = promptPoints(hx, hy)
            mask, samScore = capMask(img, hx, hy, maskGamma)
            if mask is None:
                notes.append(samScore)
            inCircle = masksInCircle([mask], hx, hy, R, inCircleShare) if mask is not None else []
        elif maskMethod == "annulus":
            ann, cap, samScore, res["pts"] = annulusMask(img, hx, hy, R, holes.get("points"), maskGamma)
            res["annulus"] = ann
            mask = None                                   # the annulus method draws and scores only the annulus
            if ann is None:
                notes.append(samScore)
                inCircle = []
            else:
                inCircle = [ann]
                measureAnnulus(res, hx, hy, R, ann, cap, samScore, floor)
                if res.get("ellipse") is None:
                    notes.append("no inner ellipse (too few inner edge points)")
                else:                                         # CHANGES 360: the face against the rim (values only)
                    face = faceAgainstRim(img, res["ellipse"])
                    if face is not None:
                        res.update(face_r=f"{face['r']:.1f}", face_dx=f"{face['dx']:+.1f}", face_dy=f"{face['dy']:+.1f}",
                                   face_offset=f"{face['offset']:.1f}", face_resid=f"{face['resid']:.1f}",
                                   facePoints=face["points"])
        else:
            mask, info = capMaskByBoxes(img, hx, hy, maskGamma)
            inCircle = masksInCircle(info["allMasks"], hx, hy, R, inCircleShare)
            c = info["counts"]
            res["stages"] = (f"{c.get('boxes', 0)}/{c.get('onDisc', 0)}/{c.get('samMasks', 0)}/{c.get('passed', 0)}/"
                             f"{c.get('merged', 0)}")
            res["maskInfo"] = describeCounts(info["counts"]) + (
                f"; predicted IoU {info['score']:.3f}, stability {info['stability']:.3f}" if mask is not None else "")
            samScore = info["score"]
            if mask is None:
                notes.append(info["reason"])
        res["masksPicture"] = masksPicture(img, res["hub"], inCircle)
        res["masksInCircle"] = ", ".join(str(int(m.sum())) for m in inCircle)
        res["masks_in_circle"] = len(inCircle)
        if mask is not None:
            res.update(mask=mask, sam_score=f"{samScore:.3f}", mask_area=int(mask.sum()))
            fit = CapMaskFinder.fitCapEllipse(mask, float(CapMaskFinder.ELLIPSE_TOLERANCE),
                                              int(CapMaskFinder.ELLIPSE_TRIES))
            if fit is None:
                notes.append("no ellipse (outline too short)")
            else:
                e = fit["e2"]
                res.update(ellipse=e, ell_cx=f"{e[0]:.1f}", ell_cy=f"{e[1]:.1f}", ell_a=f"{e[2]:.1f}",
                           ell_b=f"{e[3]:.1f}", ell_minus_hub_dx=f"{e[0] - hx:+.1f}", ell_minus_hub_dy=f"{e[1] - hy:+.1f}")
                sE, rE, lE = score(lambda phi: rayToEllipse(hx, hy, phi, e), R, floor)
                res.update(ratiosE=rE, lengthsE=lE, score_ellipse=f"{sE:.3f}", max_ratio_ellipse=f"{max(rE):.3f}",
                           **{f"ell_{d}": f"{r:.3f}" for d, r in zip(DIAMETER_ANGLES, rE)})
            sM, rM, lM = score(lambda phi: rayToMask(hx, hy, phi, mask, R + 5), R, floor)
            res.update(ratiosM=rM, lengthsM=lM, score_mask=f"{sM:.3f}", max_ratio_mask=f"{max(rM):.3f}",
                       **{f"mask_{d}": f"{r:.3f}" for d, r in zip(DIAMETER_ANGLES, rM)})
    res["seconds"] = f"{time.perf_counter() - t0:.2f}"
    res["note"] = "; ".join(notes)
    if maskMethod == "annulus":
        res["verdict"], res["why"] = verdict(res)
    return res


def measureAnnulus(res: dict, hx, hy, R, ann, cap, samScore, floor) -> None:
    """Annulus method (CHANGES 210): inner ellipse by the most inner edge points on it; scores on it ("ellipse") and on
    the ring's own inner edge along each ray ("mask" column = R minus the ring width); widths, islands; the ANNULUS
    line for the terminal."""
    inner = innerEdgePoints(ann, cap)
    fit = maxInliersEllipse(inner)
    widths = annulusWidths(hx, hy, R, ann)
    res.update(sam_score=f"{samScore:.3f}", mask_area=int(ann.sum()), ann_area=int(ann.sum()), inner_points=len(inner),
               width_min=f"{min(widths):.1f}", width_max=f"{max(widths):.1f}", width_mean=f"{np.mean(widths):.1f}",
               width_min_rel=f"{min(widths) / max(np.mean(widths), 1e-6):.3f}",
               width_sd=f"{np.std(widths):.2f}", widths=" ".join(f"{w:.0f}" for w in widths),
               width_p90=f"{np.percentile(widths, 90):.1f}",
               w_opp_max=f"{max(abs(widths[i] - widths[i + len(widths) // 2]) for i in range(len(widths) // 2)):.1f}",
               w_opp_mean=f"{np.mean([abs(widths[i] - widths[i + len(widths) // 2]) for i in range(len(widths) // 2)]):.2f}",
               prompts=len(res["pts"]) - 17)
    res["maskInfo"] = (f"annulus mask {int(ann.sum())} px from {len(res['pts']) - 17} prompts on r {R - ANNULUS_INSET:.1f}"
                       f" + 17 negative on the cap; {len(inner)} inner edge points")
    if fit is not None:
        e = fit["e"]
        res.update(ellipse=e, ell_cx=f"{e[0]:.1f}", ell_cy=f"{e[1]:.1f}", ell_a=f"{e[2]:.1f}", ell_b=f"{e[3]:.1f}",
                   ell_angle=f"{e[4]:.1f}", ell_minus_hub_dx=f"{e[0] - hx:+.1f}", ell_minus_hub_dy=f"{e[1] - hy:+.1f}",
                   ell_hub_dist=f"{math.hypot(e[0] - hx, e[1] - hy):.2f}", axis_ratio=f"{e[3] / e[2]:.3f}",
                   inliers=fit["inliers"], inlier_share=f"{fit['share']:.3f}", inlier_mean_dist=f"{fit['meanDist']:.2f}")
        h, w = ann.shape
        yy, xx = np.mgrid[:h, :w]
        c, s_ = math.cos(math.radians(e[4])), math.sin(math.radians(e[4]))
        u, v = c * (xx - e[0]) + s_ * (yy - e[1]), -s_ * (xx - e[0]) + c * (yy - e[1])
        m = INNER_TOLERANCE + 1.0                             # pixels on the edge (within tolerance) are not islands
        insideEllipse = (u / max(e[2] - m, 1)) ** 2 + (v / max(e[3] - m, 1)) ** 2 < 1.0
        res["islands"] = int((ann & insideEllipse).sum())     # mask pixels well inside the inner ellipse
        sE, rE, lE = score(lambda phi: rayToEllipse(hx, hy, phi, e), R, floor)
        res.update(ratiosE=rE, lengthsE=lE, score_ellipse=f"{sE:.3f}", max_ratio_ellipse=f"{max(rE):.3f}",
                   **{f"ell_{d}": f"{r:.3f}" for d, r in zip(DIAMETER_ANGLES, rE)})
    sM, rM, lM = score(lambda phi: R - _ringWidthAt(hx, hy, R, ann, phi), R, floor)
    res.update(ratiosM=rM, lengthsM=lM, score_mask=f"{sM:.3f}", max_ratio_mask=f"{max(rM):.3f}",
               **{f"mask_{d}": f"{r:.3f}" for d, r in zip(DIAMETER_ANGLES, rM)})


HOLE_ZONE = CapAnnulus.HOLE_ZONE   # px inside the hole circle where gaps in the ring (the holes) are passed over


def _ringWidthAt(hx, hy, R, ann, phi, holeZone: float = HOLE_ZONE) -> float:
    """CapAnnulus.ringWidthAt (production, CHANGES 212; holeZone = CapAnnulus.HOLE_ZONE)."""
    return CapAnnulus.ringWidthAt(hx, hy, R, ann, phi)


def _ruleHits(res: dict, rules) -> list:
    hits = []
    for label, key, op, limit in rules:
        v = res.get(key)
        if v in ("", None):
            continue
        v = float(v)
        if (v > limit) if op == ">" else (v < limit):
            hits.append(f"{label} {v:g} {op} {limit:g}")
    return hits


def verdict(res: dict):
    """Uddi's rule (RULE_NOT_OK, RULE_OK, with the study's settings of setRuleLimits - production's by default): ("OK" / "NOT OK", "stage 1: ..." / "stage 2: ..." / "stage 3: ..."), or
    ("", "") where the annulus values are missing (no holes / no annulus / no ellipse -> NOT OK, reason given)."""
    if res.get("annulus") is None or res.get("ellipse") is None:
        return "NOT OK", f"no annulus values ({res.get('note') or 'annulus method not run'})"
    bad = _ruleHits(res, ruleNotOk())
    if bad:
        return "NOT OK", "stage 1 (any -> NOT OK): " + "; ".join(bad)
    if not _rule["stage2"]:                                   # CHANGES 360: stage 1 passed -> OK
        return "OK", "stage 1 passed (stage 2 off)"
    good = _ruleHits(res, ruleOk())
    if good:
        return "OK", "stage 2 (any -> OK): " + "; ".join(good)
    return "NOT OK", "stage 3: no stage-1 and no stage-2 condition met"


def verdictAnd(res: dict):
    """The recorded AND alternative (RULE_AND_OK, not used): ("OK" / "NOT OK", the conditions failed)."""
    if res.get("annulus") is None or res.get("ellipse") is None:
        return "NOT OK", "no annulus values"
    failed = [f"{label} {float(res[key]):g} not {op} {limit:g}" for label, key, op, limit in RULE_AND_OK
              if res.get(key) not in ("", None) and not (float(res[key]) < limit)]
    return ("NOT OK", "AND rule: " + "; ".join(failed)) if failed else ("OK", "AND rule: all 5 met")


def annulusLine(name: str, res: dict) -> str:
    """One line per picture for the terminal (CHANGES 210): every annulus value, key=value, for Uddi to send back."""
    keys = ("model", "rb_silver", "brightness", "hub_x", "hub_y", "hole_r", "prompts", "sam_score", "ann_area",
            "inner_points", "inliers", "inlier_share", "inlier_mean_dist", "ell_cx", "ell_cy", "ell_a", "ell_b",
            "ell_angle", "axis_ratio", "ell_minus_hub_dx", "ell_minus_hub_dy", "ell_hub_dist", "islands", "width_min",
            "width_max", "width_mean", "width_sd", "width_p90", "w_opp_max", "w_opp_mean", "score_ellipse", "max_ratio_ellipse", "score_mask", "max_ratio_mask",
            "seconds")
    parts = [f"{k}={res.get(k, '')}" for k in keys]
    return (f"ANNULUS file={name} " + " ".join(parts) + f" widths10=[{res.get('widths', '')}] note={res.get('note', '')!r}"
            f" verdict={res.get('verdict', '')!r} why={res.get('why', '')!r}")


def marked(img: np.ndarray, res: dict) -> np.ndarray:
    """Outlines only, no values: hole circle and hub centre (blue), prompt points (cyan; points / annulus methods),
    annulus mask edges (magenta; annulus method), cap mask outline (green),
    ellipse (yellow), diameters (thin grey)."""
    out = img.copy()
    if res.get("hub") is None:
        return out
    hx, hy, R = res["hub"]
    for deg in DIAMETER_ANGLES:
        phi = math.radians(deg)
        p1 = (int(round(hx + R * math.cos(phi))), int(round(hy + R * math.sin(phi))))
        p2 = (int(round(hx - R * math.cos(phi))), int(round(hy - R * math.sin(phi))))
        cv2.line(out, p1, p2, (160, 160, 160), 1)
    cv2.circle(out, (int(round(hx)), int(round(hy))), int(round(R)), (255, 128, 0), 1)
    cv2.drawMarker(out, (int(round(hx)), int(round(hy))), (255, 128, 0), cv2.MARKER_CROSS, 16, 2)
    negatives = 17 if res.get("annulus") is not None else 0      # annulus method: the last 17 prompts are negative
    for i, (x, y) in enumerate(res["pts"]):
        colour = (0, 0, 255) if i >= len(res["pts"]) - negatives else (255, 255, 0)
        cv2.circle(out, (int(round(x)), int(round(y))), 2, colour, -1)
    if res.get("annulus") is not None:                   # annulus method: the annulus mask's edges (magenta)
        cs, _ = cv2.findContours(res["annulus"].astype(np.uint8) * 255, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
        cv2.drawContours(out, cs, -1, (255, 0, 255), 1)
    if res.get("mask") is not None:
        cs, _ = cv2.findContours(res["mask"].astype(np.uint8) * 255, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        cv2.drawContours(out, cs, -1, (0, 255, 0), 1)
    if res.get("ellipse") is not None:
        cv2.drawContours(out, [CapMaskFinder.ellipseContour(res["ellipse"])], -1, (0, 255, 255), 2)
    if res.get("facePoints") is not None:                 # CHANGES 360: the face's crease followed (orange, thin)
        cv2.polylines(out, [np.round(res["facePoints"]).astype(np.int32).reshape(-1, 1, 2)], True, (0, 140, 255), 1)
    return out


def detailLines(name: str, res: dict) -> list:
    """The text lines of one picture (values go here, never on the picture)."""
    lines = [f"{name}  {res['model']}  {res['seconds']} s  (gamma: holes {res.get('holes_gamma')}, masks {res.get('mask_gamma')})",
             f"  steps 1-2: cap found {res['cap_found']}, right cap {res['right_cap']}, R-B brass {res['rb_brass']} / "
             f"silver {res['rb_silver']}, brightness r25 {res['brightness']}, circles at "
             f"({res['cap_centre'][0]:.1f}, {res['cap_centre'][1]:.1f}) from {res.get('cap_centre_how')}"
             if res.get('cap_centre') else
             f"  steps 1-2: cap found {res['cap_found']}, right cap {res['right_cap']}, R-B brass {res['rb_brass']} / "
             f"silver {res['rb_silver']}, brightness r25 {res['brightness']}"]
    if res.get("rough_dx"):
        lines.append(f"  rough hub centre (study only): disc circle {tuple(round(v, 1) for v in res['roughCircle'])}, "
                     f"shift ({res['rough_dx']}, {res['rough_dy']}) from the reference {ROUGH_REFERENCE}")
    if res.get("hub") is not None:
        lines.append(f"  hub centre ({res['hub_x']}, {res['hub_y']}), hole circle r {res['hole_r']} ({holeFinder()})")
    if res.get("face_offset"):
        lines.append(f"  face against rim (study only): face r {res['face_r']}, face centre - rim centre "
                     f"({res['face_dx']}, {res['face_dy']}) = {res['face_offset']} px, residual sd {res['face_resid']}")
    if res.get("mask") is not None:
        lines.append(f"  cap mask ({res['maskMethod']}) area {res['mask_area']}, SAM score {res['sam_score']}")
    if res.get("maskInfo"):
        lines.append(f"  {res['maskInfo']}")
    if res.get("masks_in_circle") not in ("", None):
        lines.append(f"  masks in the hole circle: {res['masks_in_circle']} (areas, largest first: {res['masksInCircle']})")
    if res.get("mask_method") == "boxes":
        lines.append(f"  YOLO conf {res['yolo_conf']}, iou {res['yolo_iou']}, max_det {res['max_det']}; MobileSAM "
                     f"multimask_output {res['multimask']}, pred_iou_thresh {res['iou_min']}, stability_score_thresh "
                     f"{res['stability_min']}, box_nms_thresh {res['merge_iou']}")
    if res.get("annulus") is not None and res.get("inliers") not in ("", None):
        lines.append(f"  inner ellipse: {res['inliers']} of {res['inner_points']} inner edge points within "
                     f"{INNER_TOLERANCE} px ({res['inlier_share']}), mean distance {res['inlier_mean_dist']} px; angle "
                     f"{res['ell_angle']}, axis ratio {res['axis_ratio']}, centre - hub distance {res['ell_hub_dist']} px; "
                     f"mask inside it {res['islands']} px")
    if res.get("annulus") is not None:
        lines.append(f"  ring width min / mean / max / sd / p90 {res['width_min']} / {res['width_mean']} / {res['width_max']} / "
                     f"{res['width_sd']} / {res['width_p90']} px, opposite sides max / mean {res['w_opp_max']} / {res['w_opp_mean']}; every {WIDTH_STEP_DEG} deg from 0: {res['widths']}")
    if res.get("ellipse") is not None:
        lines.append(f"  ellipse centre ({res['ell_cx']}, {res['ell_cy']}), axes {res['ell_a']} / {res['ell_b']}, "
                     f"ellipse - hub {res['ell_minus_hub_dx']} / {res['ell_minus_hub_dy']} px")
    maskLabel = "ring's inner edge" if res.get("annulus") is not None else "mask"
    for label, ratios, lengths, total in (("ellipse", res.get("ratiosE"), res.get("lengthsE"), res["score_ellipse"]),
                                          (maskLabel, res.get("ratiosM"), res.get("lengthsM"), res["score_mask"])):
        if ratios is None:
            continue
        lines.append(f"  score ({label}) {total} - per diameter (deg): L+ / L- (px) = longer / shorter")
        lines.append("    " + "  ".join(f"{d:3d}: {a:4.1f}/{b:4.1f}={r:.2f}" for d, (a, b), r
                                        in list(zip(DIAMETER_ANGLES, lengths, ratios))[:6]))
        lines.append("    " + "  ".join(f"{d:3d}: {a:4.1f}/{b:4.1f}={r:.2f}" for d, (a, b), r
                                        in list(zip(DIAMETER_ANGLES, lengths, ratios))[6:]))
    if res["note"]:
        lines.append(f"  note: {res['note']}")
    if res.get("verdict"):
        lines.append(f"  VERDICT {res['verdict']} - {res['why']}")
    return lines


def summaryLines(rows: list) -> list:
    lines = ["Summary (pictures with a score):"]
    verdicts = [r.get("verdict") for r in rows if r.get("verdict")]
    if verdicts:
        lines.append(f"  verdicts: OK {verdicts.count('OK')}, NOT OK {verdicts.count('NOT OK')}")
    for key in ("score_ellipse", "score_mask", "max_ratio_ellipse", "max_ratio_mask"):
        v = np.array([float(r[key]) for r in rows if r.get(key) not in ("", None)])
        if len(v):
            lines.append(f"  {key:<18} n {len(v):3d}  min {v.min():7.3f}  p10 {np.percentile(v, 10):7.3f}  median "
                         f"{np.median(v):7.3f}  p90 {np.percentile(v, 90):7.3f}  max {v.max():7.3f}")
    lines.append(f"  with a note (steps 1-2 NOT OK / no holes / no mask): {sum(1 for r in rows if r.get('note'))}")
    return lines


def writeCsv(path, rows: list) -> None:
    import csv
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=HEADER, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
