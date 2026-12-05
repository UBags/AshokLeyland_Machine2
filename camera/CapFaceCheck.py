# Copyright (c) 2025 Uddipan Bagchi. All rights reserved.
# See LICENSE in the project root for license information.

"""
CapFaceCheck - the silver (DOST) cap's face against its rim, run after the annulus seating said SEATED
(CHANGES 382, Uddi 2026-12-06 01:57).

  1. The picture exactly as Uddi's SAMSegmentation_v0.996 window prepares it (_run_full_pipeline, steps 1 - 9; his
     settings of 02:24): extract_annular_region (a disc of CROP_RADIUS round CROP_CENTRE, outside black, cropped to its
     box; RGB); background normalisation off; bilateral (BILATERAL, d 0 = off) then gamma GAMMA (LUT (i/255)^(1/gamma)
     x 255; 0.5 darkens); contrast normalisation off -> grey; final bilateral (FINAL_BILATERAL, d 0 = off); channel
     CHANNEL of the grey as RGB (all channels equal, so the grey); no invert; grey -> RGB for MobileSAM.
  2. The masks (Uddi 02:08: from the YOLO boxes, as in his window - Grid+ off): production's
     MobileSAMv2AutomaticMaskGenerator on the prepared crop with the object-aware YOLO (YOLO_CONF, YOLO_IOU, generator
     areas YOLO_AREA_MIN - AREA_MAX, grid points GRID / GRID_POINTS_PER_SIDE when under 5 masks - his window's
     MobileSAMv2AutomaticMaskGenerator, line for line). Without a YOLO model (the sandbox) the point prompts instead:
     PROMPT_RADIUS px round the cap's centre every PROMPT_STEP_DEG, each prompt's best mask. Then masks of
     AREA_MIN - AREA_MAX px kept that lie inside the annulus's inner edge (Uddi 02:24: common area / the smaller of the
     two areas > OVERLAP_MIN - drops the corners outside the disc and the hub face; the cap can come as a ring);
     with REQUIRE_CENTRE (off) also covering the cap's centre; one of two overlapping by more than DEDUPE_IOU dropped.
  3. 0 or 1 mask -> OK (nothing more to judge). 2 or more: ordered by the area inside each mask's outline (the cap
     can come as a ring whose own pixels are fewer than the face's) - the smallest = the face top, the largest = the cap.
  4. The cap's rim refined: from each point of the cap mask's outline, walking in (towards the centre) up to RIM_WALK
     px, the first of RIM_RUN consecutive pixels each brighter than RIM_BRIGHTER x the outline pixel (grey of the
     picture as taken) is the rim there; none found -> the outline point.
  5. Along rays from the centre every RAY_STEP_DEG: the face's outer edge against the refined rim. Sectors of 90 deg
     round east / south / west / north (image north = up). OK only if the face is within the rim (by at most
     SIDE_TOLERANCE px beyond it) on every east, south and west ray and no more than NORTH_ALLOWANCE px beyond it on
     every north ray.
"""

import math
from typing import Dict, Optional

import cv2
import numpy as np

from camera.VisionConfig import expectOneOf, vBool, vFloat, vInt, vStr, vTuple

CHECK = vBool("vision.dost.cap.face.check", False)  # run after the annulus said SEATED (CHANGES 382)
CROP_CENTRE = vTuple("vision.dost.cap.face.crop.centre", (632, 360))  # the disc round which the picture is cropped
CROP_RADIUS = vInt("vision.dost.cap.face.crop.radius", 250)
BILATERAL = vTuple("vision.dost.cap.face.bilateral", (0, 30, 30))  # d, sigmaColor, sigmaSpace before the gamma (d 0 = off)
FINAL_BILATERAL = vTuple("vision.dost.cap.face.final.bilateral", (0, 30, 40))  # on the grey after the gamma (d 0 = off)
CHANNEL = vStr("vision.dost.cap.face.channel", "blue")  # his window's "Channel" (of the grey: no change)
GRID = vBool("vision.dost.cap.face.grid", True)  # grid point prompts when the YOLO boxes give under 5 masks (Grid+)
GRID_POINTS_PER_SIDE = vInt("vision.dost.cap.face.grid.points.per.side", 32)
OVERLAP_MIN = vFloat("vision.dost.cap.face.overlap.min", 0.8)  # common area with the inside of the annulus / smaller area
GAMMA = vFloat("vision.dost.cap.face.gamma", 0.5)  # after the bilateral filter (0.5 darkens)
PROMPTS = vStr("vision.dost.cap.face.prompts", "yolo")  # "yolo" = YOLO boxes (points when no YOLO model); "points"
YOLO_CONF = vFloat("vision.dost.cap.face.yolo.conf", 0.3)
YOLO_IOU = vFloat("vision.dost.cap.face.yolo.iou", 0.7)
YOLO_AREA_MIN = vInt("vision.dost.cap.face.yolo.area.min", 1000)  # the generator's own lower area limit (his window's "Area")
REQUIRE_CENTRE = vBool("vision.dost.cap.face.require.centre", False)  # only masks covering the cap's centre (off: the cap can be a ring)
PROMPT_RADIUS = vInt("vision.dost.cap.face.prompt.radius", 30)  # px round the cap's centre
PROMPT_STEP_DEG = vInt("vision.dost.cap.face.prompt.step.deg", 45)
AREA_MIN = vInt("vision.dost.cap.face.mask.area.min", 10000)
AREA_MAX = vInt("vision.dost.cap.face.mask.area.max", 75000)
DEDUPE_IOU = vFloat("vision.dost.cap.face.dedupe.iou", 0.9)  # two masks overlapping more than this: one kept (near-identical only)
RIM_WALK = vInt("vision.dost.cap.face.rim.walk", 10)  # px walked in from the cap mask's outline
RIM_RUN = vInt("vision.dost.cap.face.rim.run", 3)  # consecutive brighter pixels needed
RIM_BRIGHTER = vFloat("vision.dost.cap.face.rim.brighter", 1.5)  # x the outline pixel's grey ("more than 50 % brighter")
RAY_STEP_DEG = vInt("vision.dost.cap.face.ray.step.deg", 2)
SIDE_TOLERANCE = vFloat("vision.dost.cap.face.side.tolerance", 0.0)  # px the face may pass the rim east / south / west
NORTH_ALLOWANCE = vFloat("vision.dost.cap.face.north.allowance", 7.0)  # px the face may pass the rim north

SECTORS = ("east", "south", "west", "north")      # 0, 90, 180, 270 deg in the picture (y down)


def prepare(image_bgr: np.ndarray):
    """(prepared RGB crop, raw grey crop, (x0, y0) crop origin in the picture)."""
    cx, cy, R = int(CROP_CENTRE[0]), int(CROP_CENTRE[1]), int(CROP_RADIUS)
    h, w = image_bgr.shape[:2]
    yy, xx = np.ogrid[:h, :w]
    inside = (xx - cx) ** 2 + (yy - cy) ** 2 <= R * R
    x0, x1, y0, y1 = max(0, cx - R), min(w, cx + R), max(0, cy - R), min(h, cy + R)
    rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
    rgb = np.where(inside[..., None], rgb, 0).astype(np.uint8)[y0:y1, x0:x1]       # step 1 (extract_annular_region)
    grey = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)                                  # the picture as taken, for the rim walk
    x = rgb                                                                       # step 2: background normalisation off
    d, sc, ss = (int(v) for v in BILATERAL)
    if d > 0:                                                                     # step 3: bilateral (before the gamma)
        x = cv2.bilateralFilter(x, d, sc, ss)
    lut = np.array([((i / 255.0) ** (1.0 / float(GAMMA))) * 255 for i in range(256)], dtype=np.uint8)
    x = lut[x]                                                                    # step 4: gamma
    x = cv2.cvtColor(x, cv2.COLOR_RGB2GRAY)                                       # step 5: contrast norm off -> grey
    d, sc, ss = (int(v) for v in FINAL_BILATERAL)
    if d > 0:                                                                     # step 6: final bilateral
        x = cv2.bilateralFilter(x, d, sc, ss)
    x = cv2.cvtColor(x, cv2.COLOR_GRAY2RGB)
    ch = {"red": 0, "green": 1, "blue": 2}.get(str(CHANNEL).strip().lower())
    if ch is not None:                                                            # step 7: channel (of the grey)
        x = np.stack([x[:, :, ch]] * 3, axis=-1)
    return x, grey, (x0, y0)                                                      # steps 8 (no invert), 9 (RGB)


class _NoBoxes:
    """A YOLO stand-in with no boxes: the generator then uses its grid points only."""
    def predict(self, *args, **kwargs):
        return []


def extent(mask: np.ndarray) -> int:
    """The area enclosed by a mask's largest outline (a ring's outer outline counts as a disc)."""
    o = outline(mask)
    return 0 if o is None else int(cv2.contourArea(o.astype(np.int32)))


def promptsMode() -> str:
    """PROMPTS checked: "yolo" or "points" (an unknown value is reported once and "yolo" used)."""
    how = str(PROMPTS).strip().lower()
    if how not in ("yolo", "points"):
        expectOneOf("vision.dost.cap.face.prompts", PROMPTS, ("yolo", "points"))
        return "yolo"
    return how


def yoloMasks(prepared: np.ndarray, predictor, yolo):
    """The masks of the YOLO boxes (production's MobileSAMv2AutomaticMaskGenerator, no grid points): [(mask, score)]."""
    import torch
    import camera.HubAndBearingSegmenter as H
    gen = H.MobileSAMv2AutomaticMaskGenerator(
        sam_predictor=predictor, yolo_model=yolo, conf_threshold=float(YOLO_CONF), iou_threshold=float(YOLO_IOU),
        min_mask_region_area=int(YOLO_AREA_MIN), max_mask_region_area=int(AREA_MAX), use_grid_points=bool(GRID),
        points_per_side=int(GRID_POINTS_PER_SIDE))
    with torch.inference_mode():
        masks = gen.generate(prepared)
    return [(np.asarray(m["segmentation"]).astype(bool), float(m.get("predicted_iou", 0.0))) for m in masks]


def pointMasks(prepared: np.ndarray, centre, predictor):
    """The point prompts' masks: PROMPT_RADIUS px round centre every PROMPT_STEP_DEG, each prompt's best of 3."""
    import torch
    predictor.set_image(prepared)
    out = []
    for a in range(0, 360, int(PROMPT_STEP_DEG)):
        p = np.array([[centre[0] + PROMPT_RADIUS * math.cos(math.radians(a)),
                       centre[1] + PROMPT_RADIUS * math.sin(math.radians(a))]], dtype=np.float32)
        with torch.inference_mode():
            masks, scores, _ = predictor.predict(point_coords=p, point_labels=np.array([1]), multimask_output=True)
        b = int(np.argmax(scores))
        out.append((np.asarray(masks[b]).astype(bool), float(scores[b])))
    return out


def promptMasks(prepared: np.ndarray, centre, predictor, yolo=None, inner: Optional[np.ndarray] = None):
    """Step 2: (kept masks with their scores, smallest first; "yolo" / "points" = how they were made). inner: the
    inside of the annulus (crop size, bool) - a mask is kept only when common area / the smaller area > OVERLAP_MIN."""
    if promptsMode() == "yolo" and yolo is not None:
        raw, how = yoloMasks(prepared, predictor, yolo), "yolo"
    elif promptsMode() == "yolo" and GRID:          # no YOLO model (the sandbox): the generator's grid step alone
        raw, how = yoloMasks(prepared, predictor, _NoBoxes()), "grid only (no YOLO)"
    else:
        raw, how = pointMasks(prepared, centre, predictor), "points"
    h, w = prepared.shape[:2]
    cx, cy = int(round(centre[0])), int(round(centre[1]))
    kept = []
    for m, score in raw:
        area = int(m.sum())
        if not (AREA_MIN <= area <= AREA_MAX):
            continue
        if inner is not None:
            common = int((m & inner).sum())
            if common / float(max(min(area, int(inner.sum())), 1)) <= OVERLAP_MIN:
                continue
        if REQUIRE_CENTRE and not (0 <= cy < h and 0 <= cx < w and m[cy, cx]):
            continue
        if any((m & k).sum() / float(area + k.sum() - (m & k).sum() + 1e-6) > DEDUPE_IOU for k, _ in kept):
            continue
        kept.append((m, score))
    kept.sort(key=lambda t: extent(t[0]))            # by the area inside the outline: the cap can come as a ring
    return kept, how


def outline(mask: np.ndarray) -> Optional[np.ndarray]:
    """The largest external contour (N x 2, x / y) of a mask."""
    contours, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contours:
        return None
    return max(contours, key=cv2.contourArea).reshape(-1, 2)


def refineRim(capOutline: np.ndarray, grey: np.ndarray, centre):
    """Step 4: the refined rim points (N x 2, float) and how many moved."""
    h, w = grey.shape
    out, moved = [], 0
    for x, y in capOutline:
        dx, dy = centre[0] - x, centre[1] - y
        n = math.hypot(dx, dy)
        if n < 1:
            out.append((float(x), float(y))); continue
        ux, uy = dx / n, dy / n
        level = max(float(grey[y, x]), 1.0) * float(RIM_BRIGHTER)

        def brighter(k):
            qx, qy = int(round(x + k * ux)), int(round(y + k * uy))
            return 0 <= qx < w and 0 <= qy < h and float(grey[qy, qx]) > level

        found = None
        for k in range(1, int(RIM_WALK) + 1):
            if all(brighter(k + j) for j in range(int(RIM_RUN))):
                found = k
                break
        if found is None:
            out.append((float(x), float(y)))
        else:
            out.append((x + found * ux, y + found * uy)); moved += 1
    return np.array(out, dtype=np.float64), moved


def rayReach(filled: np.ndarray, centre, phi: float, limit: float = 250.0) -> float:
    """The farthest pixel of a filled shape along the ray from centre at phi (rad); 0 if none."""
    h, w = filled.shape
    c, s = math.cos(phi), math.sin(phi)
    last, t = 0.0, 0.0
    while t <= limit:
        x, y = int(round(centre[0] + t * c)), int(round(centre[1] + t * s))
        if 0 <= x < w and 0 <= y < h and filled[y, x]:
            last = t
        t += 0.5
    return last


def check(image_bgr: np.ndarray, centre, predictor, yolo=None, inner: Optional[np.ndarray] = None) -> Dict:
    """The face check on one picture; centre = the cap's centre in the picture (the annulus's inner ellipse centre);
    inner = the inside of the annulus's inner edge (picture size, bool; CapAnnulus.measure's "cap"), None = not used.
    -> dict(ok, reason, masks, face (contour, picture coords) or None, rim (contour) or None, beyond {sector: max px},
    moved, rimPoints)."""
    prepared, grey, (x0, y0) = prepare(image_bgr)
    c = (float(centre[0]) - x0, float(centre[1]) - y0)
    innerCrop = None
    if inner is not None:
        innerCrop = np.asarray(inner, dtype=bool)[y0:y0 + prepared.shape[0], x0:x0 + prepared.shape[1]]
    kept, how = promptMasks(prepared, c, predictor, yolo, innerCrop)
    res = dict(ok=True, masks=len(kept), face=None, rim=None, beyond={}, moved=0, rimPoints=0,
               areas=[int(m.sum()) for m, _ in kept], extents=[extent(m) for m, _ in kept], prompts=how)
    if len(kept) <= 1:
        res["reason"] = (f"face check: {len(kept)} mask(s) of {AREA_MIN} - {AREA_MAX} px ({how}) - nothing more to "
                         f"judge, OK")
        return res
    face, cap = kept[0][0], kept[-1][0]
    fo, co = outline(face), outline(cap)
    if fo is None or co is None:
        res["reason"] = "face check: no outline of the face or the cap mask - OK"
        return res
    rim, moved = refineRim(co, grey, c)
    shape = grey.shape
    faceFilled = np.zeros(shape, np.uint8); cv2.fillPoly(faceFilled, [fo.astype(np.int32)], 1)
    rimFilled = np.zeros(shape, np.uint8); cv2.fillPoly(rimFilled, [np.round(rim).astype(np.int32)], 1)
    beyond = {s: -1e9 for s in SECTORS}
    for deg in range(0, 360, int(RAY_STEP_DEG)):
        phi = math.radians(deg)
        d = rayReach(faceFilled, c, phi) - rayReach(rimFilled, c, phi)
        sector = SECTORS[int(round(deg / 90.0)) % 4]
        beyond[sector] = max(beyond[sector], d)
    bad = [f"{s} {beyond[s]:.1f} px beyond the rim > {SIDE_TOLERANCE:g}" for s in ("east", "south", "west")
           if beyond[s] > SIDE_TOLERANCE]
    if beyond["north"] > NORTH_ALLOWANCE:
        bad.append(f"north {beyond['north']:.1f} px beyond the rim > {NORTH_ALLOWANCE:g}")
    shift = np.array([x0, y0])
    res.update(ok=not bad, beyond=beyond, moved=moved, rimPoints=len(rim),
               face=(fo + shift).reshape(-1, 1, 2).astype(np.int32),
               rim=np.round(rim + shift).reshape(-1, 1, 2).astype(np.int32))
    most = ", ".join(f"{s} {beyond[s]:+.1f}" for s in SECTORS)
    res["reason"] = (f"face check: {'NOT OK - ' + '; '.join(bad) if bad else 'OK'} | {len(kept)} masks ({how}) "
                     f"(areas {', '.join(str(a) for a in res['areas'])}), face {res['areas'][0]} px, cap {res['areas'][-1]} px; "
                     f"rim refined at {moved} of {len(rim)} outline points; face beyond the rim (max px): {most}")
    return res
