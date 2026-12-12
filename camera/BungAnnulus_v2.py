"""
BungAnnulus_v2 - the bung's last step (DOST since CHANGES 372, DOSTPLUS since CHANGES 373; Uddi 2026-12-05), in place
of the annulus check (camera/BungAnnulus.py, kept; its call in the checks commented out since CHANGES 373): the bung's
own mask must not cross, on its east, west or south face, the circle breach.circle.inset (3; CHANGES 375) px inside the
circle through the hub's holes. Run by CheckBung.checkBung (state 24) and CheckNoCapBung.checkNoCapBung (state 13) only
for a bung whose hole pattern and seating passed.

  a. a crop round the hub centre (the disc centre of the bung check - DOST: checkHub()'s centre of this cycle, else the
     hub-hole circle's; DOSTPLUS: the hub-hole circle's of this picture), radius breach.crop.radius (240); outside the circle black; no other preprocessing;
  b. YOLO + MobileSAM as in test/SAMSegmentation_v0.996.py's MobileSAMv2AutomaticMaskGenerator: YOLO boxes (conf
     breach.yolo.conf 0.3, NMS IoU breach.yolo.iou 0.7) -> one MobileSAM mask per box; when fewer than
     breach.grid.below (5) masks pass, points of a breach.grid.points.per.side (32) grid over the crop, every
     breach.grid.step-th (4) in x and y -> the best of MobileSAM's 3 masks, dropped when IoU > breach.grid.overlap.iou
     (0.5) with a kept mask;
  c. masks of breach.mask.area.min - max px (5000 - 90000) only;
  d. the bung: of the masks whose part over the hub centre, filled (stray bits elsewhere left out), holds every bung
     hole found by the hole step, the one with the lowest mean blue (B channel) - the bung is darker, its brown / copper face has little blue; its mean
     blue / the rest of the crop's must be <= breach.darkness.ratio.max; no such mask -> NOT OK;
  e. the red circle = the circle through the hub's holes in this picture (the seating step's), centre C, radius R: no
     pixel of the bung's filled mask farther than R - breach.circle.inset (3 px since CHANGES 375; 5 in CHANGES 373) from
     C on the east, west or south face; the north
     face (within breach.north.half.deg of north, as seen from C) may be crossed - 45 for both models (CHANGES 374, Uddi
     2026-12-05: only the east, west and south faces are checked; a seated bung sits north of the hub centre). More than breach.pixels.max (0) such pixels -> NOT OK.

Every value is a vision.<vendor>.<dost|dostplus>.bung.breach.* key (code defaults = Machine 1: check off).
"""
import math
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

from camera.VisionConfig import vBool, vFloat, vInt

CHECK_DOST = vBool("vision.dost.bung.breach.check", False)
CHECK_DOSTPLUS = vBool("vision.dostplus.bung.breach.check", False)
CROP_RADIUS_DOST = vInt("vision.dost.bung.breach.crop.radius", 240)
CROP_RADIUS_DOSTPLUS = vInt("vision.dostplus.bung.breach.crop.radius", 240)
YOLO_CONF_DOST = vFloat("vision.dost.bung.breach.yolo.conf", 0.3)
YOLO_CONF_DOSTPLUS = vFloat("vision.dostplus.bung.breach.yolo.conf", 0.3)
YOLO_IOU_DOST = vFloat("vision.dost.bung.breach.yolo.iou", 0.7)
YOLO_IOU_DOSTPLUS = vFloat("vision.dostplus.bung.breach.yolo.iou", 0.7)
GRID_BELOW_DOST = vInt("vision.dost.bung.breach.grid.below", 5)
GRID_BELOW_DOSTPLUS = vInt("vision.dostplus.bung.breach.grid.below", 5)
GRID_POINTS_PER_SIDE_DOST = vInt("vision.dost.bung.breach.grid.points.per.side", 32)
GRID_POINTS_PER_SIDE_DOSTPLUS = vInt("vision.dostplus.bung.breach.grid.points.per.side", 32)
GRID_STEP_DOST = vInt("vision.dost.bung.breach.grid.step", 4)
GRID_STEP_DOSTPLUS = vInt("vision.dostplus.bung.breach.grid.step", 4)
GRID_OVERLAP_IOU_DOST = vFloat("vision.dost.bung.breach.grid.overlap.iou", 0.5)
GRID_OVERLAP_IOU_DOSTPLUS = vFloat("vision.dostplus.bung.breach.grid.overlap.iou", 0.5)
MASK_AREA_MIN_DOST = vInt("vision.dost.bung.breach.mask.area.min", 5000)
MASK_AREA_MIN_DOSTPLUS = vInt("vision.dostplus.bung.breach.mask.area.min", 5000)
MASK_AREA_MAX_DOST = vInt("vision.dost.bung.breach.mask.area.max", 90000)
MASK_AREA_MAX_DOSTPLUS = vInt("vision.dostplus.bung.breach.mask.area.max", 90000)
DARKNESS_RATIO_MAX_DOST = vFloat("vision.dost.bung.breach.darkness.ratio.max", 0.8)
DARKNESS_RATIO_MAX_DOSTPLUS = vFloat("vision.dostplus.bung.breach.darkness.ratio.max", 0.8)
NORTH_HALF_DEG_DOST = vFloat("vision.dost.bung.breach.north.half.deg", 45.0)
NORTH_HALF_DEG_DOSTPLUS = vFloat("vision.dostplus.bung.breach.north.half.deg", 45.0)
INSET_DOST = vFloat("vision.dost.bung.breach.circle.inset", 3.0)        # px inside the hub-hole circle (CHANGES 375)
INSET_DOSTPLUS = vFloat("vision.dostplus.bung.breach.circle.inset", 3.0)
PIXELS_MAX_DOST = vInt("vision.dost.bung.breach.pixels.max", 0)
PIXELS_MAX_DOSTPLUS = vInt("vision.dostplus.bung.breach.pixels.max", 0)

PER_MODEL_NAMES = ("CHECK", "CROP_RADIUS", "YOLO_CONF", "YOLO_IOU", "GRID_BELOW", "GRID_POINTS_PER_SIDE", "GRID_STEP", "GRID_OVERLAP_IOU", "MASK_AREA_MIN", "MASK_AREA_MAX", "DARKNESS_RATIO_MAX", "NORTH_HALF_DEG", "INSET", "PIXELS_MAX")


def values(model: str) -> Dict[str, Any]:
    """This model's values (DOSTPLUS or else DOST), by plain name - read at the call, so live reloads apply."""
    suffix = "DOSTPLUS" if model == "DOSTPLUS" else "DOST"
    here = globals()
    return {name: here[f"{name}_{suffix}"] for name in PER_MODEL_NAMES}

# Who supplies YOLO (dry runs without the weights set this to lambda: None - grid points only)
yoloProvider = None


def breachOn(model: str) -> bool:
    """True when this model's bung gets this check as its last step (vision.<model>.bung.breach.check)."""
    return bool(values(model)["CHECK"])


def _yolo():
    if yoloProvider is not None:
        return yoloProvider()
    from camera.ModelManager import ModelManager
    return ModelManager.get_instance().get_yolo_model()


def _predictor():
    from camera.BungSegmenter import _seating_predictor
    return _seating_predictor()


def generateMasks(crop_rgb: np.ndarray, predictor=None, yolo=None, model: str = "DOST"
                  ) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Step b / c: the masks of the crop (list of dict(segmentation, area, score, prompt)) and counts."""
    import torch
    v = values(model)
    predictor = _predictor() if predictor is None else predictor
    yolo = _yolo() if yolo is None else yolo
    lo, hi = int(v["MASK_AREA_MIN"]), int(v["MASK_AREA_MAX"])
    masks, counts = [], dict(boxes=0, box_masks=0, grid_points=0, grid_masks=0)
    predictor.set_image(crop_rgb)
    with torch.inference_mode():
        if yolo is not None:
            results = yolo.predict(crop_rgb, conf=float(v["YOLO_CONF"]), iou=float(v["YOLO_IOU"]), verbose=False)
            boxes = (results[0].boxes.xyxy.cpu().numpy() if len(results) and results[0].boxes is not None
                     else np.zeros((0, 4)))
            counts["boxes"] = len(boxes)
            for box in boxes:
                m, sc, _ = predictor.predict(point_coords=None, point_labels=None, box=np.asarray(box, np.float32),
                                             multimask_output=False)
                area = int(m[0].sum())
                if lo <= area <= hi:
                    masks.append(dict(segmentation=m[0].astype(bool), area=area, score=float(sc[0]), prompt="box"))
            counts["box_masks"] = len(masks)
        if len(masks) < int(v["GRID_BELOW"]):
            h, w = crop_rgb.shape[:2]
            n = int(v["GRID_POINTS_PER_SIDE"])
            step = max(1, int(v["GRID_STEP"]))
            xs = np.linspace(0, w, n + 2)[1:-1][::step]
            ys = np.linspace(0, h, n + 2)[1:-1][::step]
            for y in ys:
                for x in xs:
                    if not crop_rgb[int(y), int(x)].any():          # outside the crop circle (black)
                        continue
                    counts["grid_points"] += 1
                    m, sc, _ = predictor.predict(point_coords=np.array([[x, y]], np.float32),
                                                 point_labels=np.array([1]), multimask_output=True)
                    i = int(np.argmax(sc))
                    seg = m[i].astype(bool)
                    area = int(seg.sum())
                    if not lo <= area <= hi:
                        continue
                    if any((seg & k["segmentation"]).sum() / (area + k["area"] - (seg & k["segmentation"]).sum() + 1e-6)
                           > float(v["GRID_OVERLAP_IOU"]) for k in masks):
                        continue
                    masks.append(dict(segmentation=seg, area=area, score=float(sc[i]), prompt="grid"))
                    counts["grid_masks"] += 1
    return masks, counts


def _filledPart(seg: np.ndarray, point: Tuple[float, float]) -> Optional[np.ndarray]:
    """The part of the mask round a point, filled (its holes - the bung holes - included): the outer outline that
    holds the point; None when the point lies in no part. Stray bits of the mask elsewhere (on a bolt) are left out."""
    cs, _ = cv2.findContours(seg.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    for c in cs:
        if cv2.pointPolygonTest(c, (float(point[0]), float(point[1])), False) >= 0:
            out = np.zeros(seg.shape, np.uint8)
            cv2.drawContours(out, [c], -1, 1, thickness=cv2.FILLED)
            return out.astype(bool)
    return None


def check(image_bgr: np.ndarray, centre: Tuple[float, float], hole_points: List[Tuple[float, float]],
          circle: Optional[Dict[str, Any]], model: str = "DOST", predictor=None, yolo=None) -> Dict[str, Any]:
    """The check on one bung picture (BGR). centre: the hub centre the bung check's disc was centred on; hole_points:
    the bung holes found by the hole step (full picture); circle: FindHubHoles' result for this picture (the red
    circle; found here when None / not found). Returns dict(ok, reason, centre, circle=(C x, C y, R) | None,
    bung (filled bool mask, full picture) | None, breach (bool mask, full picture) | None, faces {E, S, W: px},
    mean_b, rest_b, ratio, masks, shortlisted, counts, crop_box)."""
    v = values(model)
    out = dict(ok=False, reason="", centre=centre, circle=None, bung=None, breach=None, faces={}, mean_b=None,
               rest_b=None, ratio=None, masks=0, shortlisted=0, counts={}, crop_box=None, model=model)
    if circle is None or not circle.get("found"):
        from camera.FindHubHoles import FindHubHoles
        circle = FindHubHoles.findHoles(image_bgr, model, None, check="bung")
    if not circle.get("found"):
        out["reason"] = f"the hub's holes (the red circle) not found ({circle.get('reason')})"
        return out
    C = (float(circle["cx"]), float(circle["cy"]), float(circle["radius"]))
    out["circle"] = C
    # a. the crop round the hub centre, outside the circle black
    h, w = image_bgr.shape[:2]
    r = int(v["CROP_RADIUS"])
    cx, cy = int(round(centre[0])), int(round(centre[1]))
    x0, y0, x1, y1 = max(0, cx - r), max(0, cy - r), min(w, cx + r + 1), min(h, cy + r + 1)
    out["crop_box"] = (x0, y0, x1, y1)
    rgb = cv2.cvtColor(image_bgr[y0:y1, x0:x1], cv2.COLOR_BGR2RGB)
    yy, xx = np.ogrid[y0:y1, x0:x1]
    inside = (xx - cx) ** 2 + (yy - cy) ** 2 <= r * r
    crop = rgb.copy()
    crop[~inside] = 0
    # b, c. the masks
    masks, counts = generateMasks(crop, predictor, yolo, model)
    out.update(masks=len(masks), counts=counts)
    # d. the bung: holds every bung hole and the hub centre; the lowest mean blue
    hub = (centre[0] - x0, centre[1] - y0)
    must = [(px - x0, py - y0) for px, py in hole_points]
    blue = crop[:, :, 2].astype(np.float64)
    best = None
    shortlisted = 0
    for k in masks:
        filled = _filledPart(k["segmentation"], hub)            # the part over the hub centre only
        if filled is None:
            continue
        hh, ww = filled.shape
        if not all(0 <= int(round(py)) < hh and 0 <= int(round(px)) < ww and filled[int(round(py)), int(round(px))]
                   for px, py in must):
            continue
        shortlisted += 1
        mean_b = float(blue[k["segmentation"] & filled & inside].mean())
        if best is None or mean_b < best[0]:
            best = (mean_b, filled)
    out["shortlisted"] = shortlisted
    if best is None:
        out["reason"] = (f"no bung mask: none of {len(masks)} masks of {v['MASK_AREA_MIN']}-{v['MASK_AREA_MAX']} px "
                         f"holds the {len(hole_points)} bung holes and the hub centre ({counts})")
        return out
    mean_b, filled = best
    rest = inside & ~filled
    rest_b = float(blue[rest].mean()) if rest.any() else float("nan")
    ratio = mean_b / rest_b if rest_b and rest_b == rest_b else float("inf")
    bung = np.zeros((h, w), bool)
    bung[y0:y1, x0:x1] = filled
    out.update(bung=bung, mean_b=round(mean_b, 1), rest_b=round(rest_b, 1), ratio=round(ratio, 3))
    dark = f"mean blue {mean_b:.1f} / rest {rest_b:.1f} = {ratio:.3f}"
    if ratio > float(v["DARKNESS_RATIO_MAX"]):
        out["reason"] = (f"bung mask not darker than the rest ({dark} > {v['DARKNESS_RATIO_MAX']}); "
                         f"{shortlisted} of {len(masks)} masks held the holes and the hub centre")
        return out
    # e. the breach of the red circle on the east, west and south faces
    ys_, xs_ = np.nonzero(bung)
    dx, dy = xs_ - C[0], ys_ - C[1]
    beyond = np.hypot(dx, dy) > C[2] - float(v["INSET"])
    ang = (np.degrees(np.arctan2(dy, dx)) + 360.0) % 360.0          # 0 = east, 90 = south (picture y down)
    north = (np.abs(ang - 270.0) <= float(v["NORTH_HALF_DEG"])) if float(v["NORTH_HALF_DEG"]) > 0 else np.zeros_like(beyond)
    out_px = beyond & ~north
    faces = {"E": int((out_px & ((ang < 45) | (ang >= 315))).sum()), "S": int((out_px & (ang >= 45) & (ang < 135)).sum()),
             "W": int((out_px & (ang >= 135) & (ang < 225)).sum()), "N": int((out_px & (ang >= 225) & (ang < 315)).sum()),
             "N (allowed)": int((beyond & north).sum())}
    breach = np.zeros((h, w), bool)
    breach[ys_[out_px], xs_[out_px]] = True
    out.update(breach=breach, faces=faces)
    where = (f"red circle ({C[0]:.1f}, {C[1]:.1f}) r {C[2]:.1f}, judged at r {C[2] - float(v['INSET']):.1f}; "
             f"bung mask {int(bung.sum())} px, {dark}; "
             f"{shortlisted} of {len(masks)} masks held the holes and the hub centre")
    total = faces["E"] + faces["S"] + faces["W"] + faces["N"]
    if total > int(v["PIXELS_MAX"]):
        out["reason"] = (f"bung crosses the circle {float(v['INSET']):g} px inside the red circle: east {faces['E']} / south {faces['S']} / west {faces['W']} / north {faces['N']} px "
                         f"(> {v['PIXELS_MAX']}; north within {float(v['NORTH_HALF_DEG']):g} deg not judged: {faces['N (allowed)']} px); {where}")
        return out
    out.update(ok=True, reason=f"bung inside the circle {float(v['INSET']):g} px inside the red circle (north within {float(v['NORTH_HALF_DEG']):g} deg not judged: {faces['N (allowed)']} px "
                               f"there); {where}")
    return out


def draw(image_rgb: np.ndarray, result: Optional[Dict[str, Any]]) -> None:
    """On the result picture (RGB, in place, outlines only): the bung's outline green (OK) / red (NOT OK), the pixels
    beyond the red circle on the east / south / west faces red."""
    if not result or result.get("bung") is None:
        return
    cs, _ = cv2.findContours(result["bung"].astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    cv2.drawContours(image_rgb, cs, -1, (0, 200, 0) if result.get("ok") else (255, 0, 0), 2)
    if result.get("breach") is not None and result["breach"].any():
        image_rgb[result["breach"]] = (255, 0, 0)


# =============================================================================
# CHANGES 462 (Uddi 2026-12-12): the breach step made fast as study v5 makes its masks. New functions only; the ones
# above unchanged.
# =============================================================================

def generateMasksBatched(crop_rgb: np.ndarray, predictor, yolo, model: str = "DOST", boxBatch: int = 16,
                         pointBatch: int = 32, device: str = "cuda", stream=None
                         ) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """generateMasks' rules (YOLO boxes, one mask each, kept by area; under grid.below masks the grid's points inside the
    crop circle, the best of 3 masks each, kept by area and when not overlapping a kept mask by IoU > grid.overlap.iou)
    with study v5's speed: ModelManager.batchedMasks (boxes boxBatch, points pointBatch a decoder call, areas on the
    GPU). Same result and counts as generateMasks."""
    from camera.ModelManager import ModelManager
    v = values(model)
    mset = dict(pred=predictor, yolo=yolo, device=device, stream=stream)
    masks, c = ModelManager.batchedMasks(
        mset, crop_rgb, conf=float(v["YOLO_CONF"]), iou=float(v["YOLO_IOU"]), areaMin=int(v["MASK_AREA_MIN"]),
        areaMax=int(v["MASK_AREA_MAX"]), useGrid=True, gridBelow=int(v["GRID_BELOW"]),
        pointsPerSide=int(v["GRID_POINTS_PER_SIDE"]), gridStep=max(1, int(v["GRID_STEP"])),
        overlapIou=float(v["GRID_OVERLAP_IOU"]), skipBlackGridPoints=True, boxBatch=boxBatch, pointBatch=pointBatch)
    return ([dict(segmentation=m["segmentation"].astype(bool), area=m["area"], score=m["score"], prompt=m["prompt"])
             for m in masks],
            dict(boxes=c["boxes"], box_masks=c["yolo"], grid_points=c["grid_points"], grid_masks=c["grid"]))


def checkBatched(image_bgr: np.ndarray, centre: Tuple[float, float], hole_points: List[Tuple[float, float]],
                 circle: Optional[Dict[str, Any]], model: str = "DOST", predictor=None, yolo=None, boxBatch: int = 16,
                 pointBatch: int = 32, device: str = "cuda", stream=None) -> Dict[str, Any]:
    """CHANGES 462: check() with its masks from generateMasksBatched (study v5's speed); every other line as check()'s.
    The check on one bung picture (BGR). centre: the hub centre the bung check's disc was centred on; hole_points:
    the bung holes found by the hole step (full picture); circle: FindHubHoles' result for this picture (the red
    circle; found here when None / not found). Returns dict(ok, reason, centre, circle=(C x, C y, R) | None,
    bung (filled bool mask, full picture) | None, breach (bool mask, full picture) | None, faces {E, S, W: px},
    mean_b, rest_b, ratio, masks, shortlisted, counts, crop_box)."""
    v = values(model)
    out = dict(ok=False, reason="", centre=centre, circle=None, bung=None, breach=None, faces={}, mean_b=None,
               rest_b=None, ratio=None, masks=0, shortlisted=0, counts={}, crop_box=None, model=model)
    if circle is None or not circle.get("found"):
        from camera.FindHubHoles import FindHubHoles
        circle = FindHubHoles.findHoles(image_bgr, model, None, check="bung")
    if not circle.get("found"):
        out["reason"] = f"the hub's holes (the red circle) not found ({circle.get('reason')})"
        return out
    C = (float(circle["cx"]), float(circle["cy"]), float(circle["radius"]))
    out["circle"] = C
    # a. the crop round the hub centre, outside the circle black
    h, w = image_bgr.shape[:2]
    r = int(v["CROP_RADIUS"])
    cx, cy = int(round(centre[0])), int(round(centre[1]))
    x0, y0, x1, y1 = max(0, cx - r), max(0, cy - r), min(w, cx + r + 1), min(h, cy + r + 1)
    out["crop_box"] = (x0, y0, x1, y1)
    rgb = cv2.cvtColor(image_bgr[y0:y1, x0:x1], cv2.COLOR_BGR2RGB)
    yy, xx = np.ogrid[y0:y1, x0:x1]
    inside = (xx - cx) ** 2 + (yy - cy) ** 2 <= r * r
    crop = rgb.copy()
    crop[~inside] = 0
    # b, c. the masks
    masks, counts = generateMasksBatched(crop, predictor if predictor is not None else _predictor(),
                                         yolo if yolo is not None else _yolo(), model, boxBatch, pointBatch, device, stream)
    out.update(masks=len(masks), counts=counts)
    # d. the bung: holds every bung hole and the hub centre; the lowest mean blue
    hub = (centre[0] - x0, centre[1] - y0)
    must = [(px - x0, py - y0) for px, py in hole_points]
    blue = crop[:, :, 2].astype(np.float64)
    best = None
    shortlisted = 0
    for k in masks:
        filled = _filledPart(k["segmentation"], hub)            # the part over the hub centre only
        if filled is None:
            continue
        hh, ww = filled.shape
        if not all(0 <= int(round(py)) < hh and 0 <= int(round(px)) < ww and filled[int(round(py)), int(round(px))]
                   for px, py in must):
            continue
        shortlisted += 1
        mean_b = float(blue[k["segmentation"] & filled & inside].mean())
        if best is None or mean_b < best[0]:
            best = (mean_b, filled)
    out["shortlisted"] = shortlisted
    if best is None:
        out["reason"] = (f"no bung mask: none of {len(masks)} masks of {v['MASK_AREA_MIN']}-{v['MASK_AREA_MAX']} px "
                         f"holds the {len(hole_points)} bung holes and the hub centre ({counts})")
        return out
    mean_b, filled = best
    rest = inside & ~filled
    rest_b = float(blue[rest].mean()) if rest.any() else float("nan")
    ratio = mean_b / rest_b if rest_b and rest_b == rest_b else float("inf")
    bung = np.zeros((h, w), bool)
    bung[y0:y1, x0:x1] = filled
    out.update(bung=bung, mean_b=round(mean_b, 1), rest_b=round(rest_b, 1), ratio=round(ratio, 3))
    dark = f"mean blue {mean_b:.1f} / rest {rest_b:.1f} = {ratio:.3f}"
    if ratio > float(v["DARKNESS_RATIO_MAX"]):
        out["reason"] = (f"bung mask not darker than the rest ({dark} > {v['DARKNESS_RATIO_MAX']}); "
                         f"{shortlisted} of {len(masks)} masks held the holes and the hub centre")
        return out
    # e. the breach of the red circle on the east, west and south faces
    ys_, xs_ = np.nonzero(bung)
    dx, dy = xs_ - C[0], ys_ - C[1]
    beyond = np.hypot(dx, dy) > C[2] - float(v["INSET"])
    ang = (np.degrees(np.arctan2(dy, dx)) + 360.0) % 360.0          # 0 = east, 90 = south (picture y down)
    north = (np.abs(ang - 270.0) <= float(v["NORTH_HALF_DEG"])) if float(v["NORTH_HALF_DEG"]) > 0 else np.zeros_like(beyond)
    out_px = beyond & ~north
    faces = {"E": int((out_px & ((ang < 45) | (ang >= 315))).sum()), "S": int((out_px & (ang >= 45) & (ang < 135)).sum()),
             "W": int((out_px & (ang >= 135) & (ang < 225)).sum()), "N": int((out_px & (ang >= 225) & (ang < 315)).sum()),
             "N (allowed)": int((beyond & north).sum())}
    breach = np.zeros((h, w), bool)
    breach[ys_[out_px], xs_[out_px]] = True
    out.update(breach=breach, faces=faces)
    where = (f"red circle ({C[0]:.1f}, {C[1]:.1f}) r {C[2]:.1f}, judged at r {C[2] - float(v['INSET']):.1f}; "
             f"bung mask {int(bung.sum())} px, {dark}; "
             f"{shortlisted} of {len(masks)} masks held the holes and the hub centre")
    total = faces["E"] + faces["S"] + faces["W"] + faces["N"]
    if total > int(v["PIXELS_MAX"]):
        out["reason"] = (f"bung crosses the circle {float(v['INSET']):g} px inside the red circle: east {faces['E']} / south {faces['S']} / west {faces['W']} / north {faces['N']} px "
                         f"(> {v['PIXELS_MAX']}; north within {float(v['NORTH_HALF_DEG']):g} deg not judged: {faces['N (allowed)']} px); {where}")
        return out
    out.update(ok=True, reason=f"bung inside the circle {float(v['INSET']):g} px inside the red circle (north within {float(v['NORTH_HALF_DEG']):g} deg not judged: {faces['N (allowed)']} px "
                               f"there); {where}")
    return out
