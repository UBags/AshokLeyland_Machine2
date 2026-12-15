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
  4. The cap's rim (CHANGES 384, Uddi 02:54): along rays from the centre every RAY_STEP_DEG, the cap mask's outer
     edge; from there, walking in up to RIM_WALK px, the first of RIM_RUN consecutive pixels each brighter than
     RIM_BRIGHTER x the edge pixel (grey of the picture as taken) is the rim point; none -> the edge point. Rim points
     within COINCIDENT_PX of the face top's own contour are dropped; a circle is fitted to the rest (least squares,
     then points off it by more than CIRCLE_TRIM x the median residual dropped and fitted again, twice); a circle is
     fitted to the face top's contour the same way. Under CIRCLE_POINTS_MIN rim points left -> OK (nothing to judge).
  5. The judgement on the two circles: the face circle's reach beyond the rim circle along each direction every
     RAY_STEP_DEG ((face centre - rim centre) . u + r_face - r_rim), sectors of 90 deg round east / south / west /
     north (image north = up). OK only if it is at most SIDE_TOLERANCE px on every east, south and west direction and
     at most NORTH_ALLOWANCE px on every north direction. For the picture: the face top's fitted ellipse and the rim
     circle (CheckCap draws only the hole circle, the annulus's inner ellipse, these two).
"""
# !!! CHANGES 500 (Uddi 2026-12-15): these vision.<vendor>.dost.cap.face.* limits judge EVERY silver cap, whatever the
# !!! model - a DOSTPLUS silver cap too once DOSTPLUS.CapColour=silver (CheckCap.silverSeatingByAnnulus passes the model
# !!! only to the hole search). Measured on DOST's 4-hole hub; untested on DOSTPLUS's 5-hole hub. Check them on DOSTPLUS
# !!! silver caps before the switch, and make them per model if they do not fit (CheckCap.checkCap, "SWITCHING DOSTPLUS
# !!! TO A SILVER CAP").

import math
from typing import Dict, Optional

import cv2
import numpy as np

from camera import CapAnnulus, CapMaskFinder
from utils.ImageNormalisationWithMask import pixBackgroundNorm_masked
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
RIM_WALK = vInt("vision.dost.cap.face.rim.walk", 10)  # px walked in from the cap mask's outline (on the picture as taken; 8 in CHANGES 387)
RIM_RUN = vInt("vision.dost.cap.face.rim.run", 3)  # consecutive brighter pixels needed
RIM_BRIGHTER = vFloat("vision.dost.cap.face.rim.brighter", 1.25)  # x the outline pixel's grey ("brighter by > 25 %"; 1.5 until CHANGES 390)
RIM_IMAGE = vStr("vision.dost.cap.face.rim.image", "bgnorm")  # the walk's picture: "bgnorm" = background normalised (390); "original" = 384 - 389
RIM_WALK_CENTRE = vStr("vision.dost.cap.face.rim.walk.centre", "mask")  # rays and walk towards: "mask" = the cap mask's centre (391); "ellipse" = the annulus's inner ellipse (386 - 390)
RIM_BGNORM_SIZE = vTuple("vision.dost.cap.face.rim.bgnorm.size", (10, 10))  # sx, sy of pixBackgroundNorm_masked (SAMSegmentation's step 2)
COINCIDENT_PX = vFloat("vision.dost.cap.face.rim.coincident.px", 2.0)  # cap perimeter points this close to the face perimeter dropped (CHANGES 386)
FACE_DROP_PX = vFloat("vision.dost.cap.face.rim.face.drop.px", 2.0)  # fresh rim points this close to the face contour dropped (CHANGES 387; 2 since 388)
CIRCLE_METHOD = vStr("vision.dost.cap.face.rim.circle.method", "hough")  # rim: "hough" = smallest circle holding nearly the most points (393); "inliers" = 387 / 392; "ellipse" = 389 - 391; "lsq" = 384 - 386
HOUGH_WINDOW = vFloat("vision.dost.cap.face.rim.hough.centre.window", 25.0)  # px: centres searched +- this round the walk's centre (CHANGES 393)
HOUGH_CENTRE_STEP = vFloat("vision.dost.cap.face.rim.hough.centre.step", 1.0)  # px between the centres of the coarse grid
HOUGH_R_RANGE = vTuple("vision.dost.cap.face.rim.hough.r.range", (70, 140))  # px: the radii tried
HOUGH_R_STEP = vFloat("vision.dost.cap.face.rim.hough.r.step", 0.5)  # px between the radii of the coarse grid
HOUGH_SCORE = vStr("vision.dost.cap.face.rim.hough.score", "count")  # CHANGES 395: "contiguous" = the longest run of neighbouring points on the circle; "count" = the most points
HOUGH_CONTIG_GAP_DEG = vFloat("vision.dost.cap.face.rim.hough.contiguous.gap.deg", 6.0)  # two neighbouring points further apart (deg round the walk's centre) break a run
HOUGH_FINE_STEP = vFloat("vision.dost.cap.face.rim.hough.fine.step", 0.25)  # px: centre step of the exact search inside a coarse cell (radius step 0.1)
HOUGH_MAX_CELLS = vInt("vision.dost.cap.face.rim.hough.max.cells", 4000)  # coarse cells searched exactly at most (the best first); more -> logged
HOUGH_KEEP_SHARE = vFloat("vision.dost.cap.face.rim.hough.keep.share", 1.0)  # circles holding >= this x the most points: the smallest taken (1.0 since CHANGES 394: the most points only)
ELLIPSE_INLIER_PX = vFloat("vision.dost.cap.face.rim.ellipse.inlier.px", 1.0)  # a point within this of the ellipse lies on it (CHANGES 389)
ELLIPSE_TRIES = vInt("vision.dost.cap.face.rim.ellipse.tries", 1500)  # ellipses through 5 points tried (fixed seed), then a local search
CIRCLE_INLIER_PX = vFloat("vision.dost.cap.face.rim.circle.inlier.px", 1.0)  # a point within this of the circle lies on it
CIRCLE_TRIALS = vInt("vision.dost.cap.face.rim.circle.trials", 3000)  # point triples tried when not all can be (fixed seed)
CIRCLE_TRIPLE_SPREAD = vFloat("vision.dost.cap.face.rim.circle.triple.spread", 10.0)  # px: triples with two points closer skipped
CIRCLE_TRIM = vFloat("vision.dost.cap.face.circle.trim", 2.5)  # points off the circle by more than this x the median residual dropped
CIRCLE_POINTS_MIN = vInt("vision.dost.cap.face.circle.points.min", 10)  # fewer rim points left -> nothing to judge (OK)
RAY_STEP_DEG = vInt("vision.dost.cap.face.ray.step.deg", 2)
SIDE_TOLERANCE = vFloat("vision.dost.cap.face.side.tolerance", 0.0)  # px the face may pass the rim east / south / west
NORTH_ALLOWANCE = vFloat("vision.dost.cap.face.north.allowance", 7.0)  # px the face may pass the rim north
RIM_R_MAX = vFloat("vision.dost.cap.face.rim.r.max", 102.6)  # CHANGES 398: a rim larger than this (px) -> NOT OK (a cap not pushed down sits higher, looks bigger); 0 = off
RIM_R_SCALE_HUB = vBool("vision.dost.cap.face.rim.r.max.scale.hub", False)  # True: the limit is scaled by the hub-hole circle's radius / RIM_R_HUB_REF
RIM_R_HUB_REF = vFloat("vision.dost.cap.face.rim.r.max.hub.ref", 149.15)  # px: the hub-hole radius the limit was measured with (5 Dec plant pictures)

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


def promptMasks(prepared: np.ndarray, centre, predictor, yolo=None, inner: Optional[np.ndarray] = None,
                trace: Optional[Dict] = None):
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
    notes = []                                       # trace (CHANGES 385): why each raw mask was kept or dropped
    for m, score in raw:
        area = int(m.sum())
        overlap = None
        if inner is not None:
            overlap = int((m & inner).sum()) / float(max(min(area, int(inner.sum())), 1))
        if not (AREA_MIN <= area <= AREA_MAX):
            notes.append((m, area, overlap, f"dropped: area {area} outside {AREA_MIN} - {AREA_MAX}"))
            continue
        if overlap is not None and overlap <= OVERLAP_MIN:
            notes.append((m, area, overlap, f"dropped: overlap with the annulus's inside {overlap:.2f} <= {OVERLAP_MIN:g}"))
            continue
        if REQUIRE_CENTRE and not (0 <= cy < h and 0 <= cx < w and m[cy, cx]):
            notes.append((m, area, overlap, "dropped: does not cover the cap's centre"))
            continue
        if any((m & k).sum() / float(area + k.sum() - (m & k).sum() + 1e-6) > DEDUPE_IOU for k, _ in kept):
            notes.append((m, area, overlap, f"dropped: overlaps a kept mask by IoU > {DEDUPE_IOU:g}"))
            continue
        notes.append((m, area, overlap, "kept"))
        kept.append((m, score))
    if trace is not None:
        trace.update(rawMasks=notes, prompts=how)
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


def fitCircle(points: np.ndarray):
    """The best circle through points (N x 2): algebraic least squares, then twice the points off it by more than
    CIRCLE_TRIM x the median residual dropped and fitted again. -> (cx, cy, r, points used) or None."""
    pts = np.asarray(points, dtype=np.float64).reshape(-1, 2)

    def lsq(p):
        if len(p) < 3:
            return None
        A = np.c_[2 * p[:, 0], 2 * p[:, 1], np.ones(len(p))]
        b = (p ** 2).sum(axis=1)
        sol, *_ = np.linalg.lstsq(A, b, rcond=None)
        cx, cy, k = sol
        r2 = k + cx * cx + cy * cy
        return None if r2 <= 0 else (float(cx), float(cy), float(math.sqrt(r2)))

    c = lsq(pts)
    for _ in range(2):
        if c is None:
            return None
        res = np.abs(np.hypot(pts[:, 0] - c[0], pts[:, 1] - c[1]) - c[2])
        keep = res <= max(float(CIRCLE_TRIM) * float(np.median(res)), 1.0)
        if keep.sum() < 3 or keep.all():
            break
        pts = pts[keep]
        c = lsq(pts)
    return None if c is None else (c[0], c[1], c[2], len(pts))


def fitCircleMaxInliers(points: np.ndarray):
    """CHANGES 387 (Uddi 2026-12-06 10:38): the circle through three of the points that has the most points within
    CIRCLE_INLIER_PX of it - most points on the circle, not the least squared error. Every triple when there are at most
    CIRCLE_TRIALS of them, else CIRCLE_TRIALS triples drawn with a fixed seed (same answer every run); triples with two
    points closer than CIRCLE_TRIPLE_SPREAD skipped; a tie goes to the smaller sum of the inliers' distances.
    -> ((cx, cy, r, inliers), inlier mask) or (None, None)."""
    pts = np.asarray(points, dtype=np.float64).reshape(-1, 2)
    n = len(pts)
    if n < 3:
        return None, None
    total = n * (n - 1) * (n - 2) // 6
    if total <= int(CIRCLE_TRIALS):
        import itertools
        tri = np.array(list(itertools.combinations(range(n), 3)), dtype=np.int64)
    else:
        rng = np.random.default_rng(0)
        tri = np.array([rng.choice(n, 3, replace=False) for _ in range(int(CIRCLE_TRIALS))], dtype=np.int64)
    a, b, c = pts[tri[:, 0]], pts[tri[:, 1]], pts[tri[:, 2]]
    spread = np.minimum(np.minimum(np.hypot(*(a - b).T), np.hypot(*(b - c).T)), np.hypot(*(a - c).T))
    d = 2 * (a[:, 0] * (b[:, 1] - c[:, 1]) + b[:, 0] * (c[:, 1] - a[:, 1]) + c[:, 0] * (a[:, 1] - b[:, 1]))
    good = (spread >= float(CIRCLE_TRIPLE_SPREAD)) & (np.abs(d) > 1e-9)
    if not good.any():
        return None, None
    a, b, c, d = a[good], b[good], c[good], d[good]
    sa, sb, sc = (a ** 2).sum(1), (b ** 2).sum(1), (c ** 2).sum(1)
    ux = (sa * (b[:, 1] - c[:, 1]) + sb * (c[:, 1] - a[:, 1]) + sc * (a[:, 1] - b[:, 1])) / d
    uy = (sa * (c[:, 0] - b[:, 0]) + sb * (a[:, 0] - c[:, 0]) + sc * (b[:, 0] - a[:, 0])) / d
    r = np.hypot(a[:, 0] - ux, a[:, 1] - uy)
    best, bestKey = None, None
    for start in range(0, len(r), 2000):                     # in blocks: (block x n) distances
        sl = slice(start, start + 2000)
        res = np.abs(np.hypot(pts[None, :, 0] - ux[sl, None], pts[None, :, 1] - uy[sl, None]) - r[sl, None])
        on = res <= float(CIRCLE_INLIER_PX)
        count = on.sum(1)
        cost = np.where(on, res, 0).sum(1)
        for k in np.lexsort((cost, -count))[:1]:
            key = (-int(count[k]), float(cost[k]))
            if bestKey is None or key < bestKey:
                bestKey, best = key, (float(ux[sl][k]), float(uy[sl][k]), float(r[sl][k]), on[k])
    cx, cy, rr, mask = best
    return (cx, cy, rr, int(mask.sum())), mask


def fitCircleHoughSmallest(points: np.ndarray, centre, info: Optional[Dict] = None):
    """CHANGES 393 (Uddi 2026-12-06 11:54): "the smallest possible circle that reasonably maximises the number of points
    on the circle". The Hough circle transform (Duda & Hart 1972) with an exact vote: every circle of a grid of centres
    (+- HOUGH_WINDOW round centre, HOUGH_CENTRE_STEP apart) and radii (HOUGH_R_RANGE, HOUGH_R_STEP apart) gets as votes
    the points within CIRCLE_INLIER_PX of it - the true best of the grid, not a random sample (387's RANSAC tried 3000
    triples). Then, of the circles with >= HOUGH_KEEP_SHARE x the most votes, the smallest radius (ties: more votes, then
    the smaller sum of the voters' distances). Then the same rule on a fine grid round it (centre +- 1 px every 0.25 px,
    radius +- 1 px every 0.1 px) with the keep share 1 (the most votes, the smallest of those). Since CHANGES 394 (Uddi
    12:03, "the smallest circle (radius wise) which maximises the number of points that lie on the circle") the keep
    share is 1.0 in both passes: the most points first, then the smallest radius among the circles holding that many.
    info (optional): receives per pass the most votes, how many circles hold them and their radius range.
    -> ((cx, cy, r, points on it), inlier mask) or (None, None)."""
    pts = np.asarray(points, dtype=np.float64).reshape(-1, 2)
    if len(pts) < 3:
        return None, None
    tol = float(CIRCLE_INLIER_PX)

    def best(cxs, cys, rs, share):
        gx, gy = np.meshgrid(cxs, cys)
        gx, gy = gx.ravel(), gy.ravel()
        d = np.hypot(pts[None, :, 0] - gx[:, None], pts[None, :, 1] - gy[:, None])     # centres x points
        ds = np.sort(d, axis=1)
        lo = np.stack([np.searchsorted(row, rs - tol, "left") for row in ds])            # centres x radii
        hi = np.stack([np.searchsorted(row, rs + tol, "right") for row in ds])
        votes = hi - lo
        top = int(votes.max())
        if top < 3:
            return None
        ok = votes >= max(3, int(math.ceil(float(share) * top)))
        ci, ri = np.nonzero(ok)
        if info is not None:
            tiedTop = votes == top
            info.setdefault("passes", []).append(dict(top=top, atTop=int(tiedTop.sum()), kept=int(ok.sum()),
                                                      rMin=float(rs[np.nonzero(tiedTop)[1]].min()),
                                                      rMax=float(rs[np.nonzero(tiedTop)[1]].max())))
        order = np.lexsort((-votes[ci, ri], rs[ri]))                                      # smallest r, then most votes
        r0 = rs[ri[order[0]]]
        tied = [k for k in order if rs[ri[k]] == r0 and votes[ci[k], ri[k]] == votes[ci[order[0]], ri[order[0]]]]
        if len(tied) > 1:                                                                 # then the smaller distance sum
            cost = [np.abs(d[ci[k]] - r0)[np.abs(d[ci[k]] - r0) <= tol].sum() for k in tied]
            k = tied[int(np.argmin(cost))]
        else:
            k = order[0]
        return float(gx[ci[k]]), float(gy[ci[k]]), float(rs[ri[k]])

    w, st = float(HOUGH_WINDOW), float(HOUGH_CENTRE_STEP)
    cxs = np.arange(centre[0] - w, centre[0] + w + 1e-9, st)
    cys = np.arange(centre[1] - w, centre[1] + w + 1e-9, st)
    rs = np.arange(float(HOUGH_R_RANGE[0]), float(HOUGH_R_RANGE[1]) + 1e-9, float(HOUGH_R_STEP))
    coarse = best(cxs, cys, rs, HOUGH_KEEP_SHARE)
    if coarse is None:
        return None, None
    cx, cy, r = coarse
    fine = best(np.arange(cx - 1.0, cx + 1.0 + 1e-9, 0.25), np.arange(cy - 1.0, cy + 1.0 + 1e-9, 0.25),
                np.arange(r - 1.0, r + 1.0 + 1e-9, 0.1), 1.0)
    if fine is not None:
        cx, cy, r = fine
    mask = np.abs(np.hypot(pts[:, 0] - cx, pts[:, 1] - cy) - r) <= tol
    return (cx, cy, r, int(mask.sum())), mask


def _longestRuns(on: np.ndarray, breakBefore: np.ndarray) -> np.ndarray:
    """Per row of on (circles x points in angular order, round), the longest run of True; a run also ends before a point
    whose breakBefore is True (a gap in angle)."""
    m, n = on.shape
    if n == 0:
        return np.zeros(m, dtype=np.int64)
    b2 = np.concatenate([on, on], axis=1)
    br2 = np.concatenate([breakBefore, breakBefore])
    idx = np.arange(2 * n)
    last = np.where(~b2, idx, np.where(br2[None, :], idx - 1, -1))
    last = np.maximum.accumulate(last, axis=1)
    return np.minimum((idx - last).max(axis=1), n)


def fitCircleHoughBest(points: np.ndarray, centre, score: Optional[str] = None, info: Optional[Dict] = None):
    """CHANGES 395 (Uddi 2026-12-06 12:37). The circle over centres +- HOUGH_WINDOW round centre and radii HOUGH_R_RANGE
    that scores best, found exactly (branch and bound), then the smallest radius among the best:
      score "count"      = the points within CIRCLE_INLIER_PX of it ("a smaller circle where more points can be fitted")
      score "contiguous" = the longest run of neighbouring points (in angle round centre; a gap > HOUGH_CONTIG_GAP_DEG
                           breaks it) all within CIRCLE_INLIER_PX of it; ties -> more points on it
    394 scored a 1 px / 0.5 px grid with the exact band and refined only round its winner: the true best circle lies
    between grid circles, loses points there, and was missed. Here every coarse cell (centre step HOUGH_CENTRE_STEP,
    radius step HOUGH_R_STEP) is scored with the band widened by the most a circle inside the cell can differ from the
    cell's circle (half the cell diagonal + half the radius step) - an upper bound; cells are searched exactly (centre
    every HOUGH_FINE_STEP, radius every 0.1 px) best bound first, until no cell's bound can beat or equal the best.
    -> ((cx, cy, r, points on it), inlier mask) or (None, None)."""
    pts = np.asarray(points, dtype=np.float64).reshape(-1, 2)
    n = len(pts)
    if n < 3:
        return None, None
    mode = str(HOUGH_SCORE if score is None else score).strip().lower()
    if not expectOneOf("vision.dost.cap.face.rim.hough.score", mode, ("contiguous", "count")):
        mode = "contiguous"
    tol = float(CIRCLE_INLIER_PX)
    ang = np.degrees(np.arctan2(pts[:, 1] - centre[1], pts[:, 0] - centre[0])) % 360.0
    order = np.argsort(ang)
    pts, ang = pts[order], ang[order]
    gaps = np.diff(np.r_[ang[-1] - 360.0, ang])
    breakBefore = gaps > float(HOUGH_CONTIG_GAP_DEG)

    def scores(cx, cy, rr, band):
        """(primary, points on it) for circles (cx, cy, rr) - arrays of the same length."""
        d = np.hypot(pts[None, :, 0] - cx[:, None], pts[None, :, 1] - cy[:, None])
        on = np.abs(d - rr[:, None]) <= band
        cnt = on.sum(axis=1)
        if mode == "count":
            return cnt, cnt
        return _longestRuns(on, breakBefore), cnt

    st, rst = float(HOUGH_CENTRE_STEP), float(HOUGH_R_STEP)
    w = float(HOUGH_WINDOW)
    cxs = np.arange(centre[0] - w, centre[0] + w + 1e-9, st)
    cys = np.arange(centre[1] - w, centre[1] + w + 1e-9, st)
    rs = np.arange(float(HOUGH_R_RANGE[0]), float(HOUGH_R_RANGE[1]) + 1e-9, rst)
    loose = tol + math.hypot(st, st) / 2.0 + rst / 2.0
    gx, gy = np.meshgrid(cxs, cys)
    gx, gy = gx.ravel(), gy.ravel()
    bound = np.zeros((len(gx), len(rs)), dtype=np.int64)
    dAll = np.hypot(pts[None, :, 0] - gx[:, None], pts[None, :, 1] - gy[:, None])   # centres x points, once
    if mode == "count":                                          # the coarse bound: points within loose of each circle
        ds = np.sort(dAll, axis=1)
        for i in range(len(gx)):
            bound[i] = np.searchsorted(ds[i], rs + loose, "right") - np.searchsorted(ds[i], rs - loose, "left")
    else:                                                        # the longest run within loose, one centre at a time
        cntB = np.zeros_like(bound)
        ds = np.sort(dAll, axis=1)
        for i in range(len(gx)):
            cntB[i] = np.searchsorted(ds[i], rs + loose, "right") - np.searchsorted(ds[i], rs - loose, "left")
        # a run is at most the count, so the count is a valid (looser) bound; the tighter run bound only where the count
        # is high enough to matter (exactness is kept either way)
        bound[:] = cntB
        need = cntB >= max(3, int(cntB.max() * 0.25))
        for i in np.nonzero(need.any(axis=1))[0]:
            js = np.nonzero(need[i])[0]
            on = np.abs(dAll[i][None, :] - rs[js][:, None]) <= loose
            bound[i, js] = _longestRuns(on, breakBefore)
    flat = np.argsort(-bound, axis=None, kind="stable")
    fs = float(HOUGH_FINE_STEP)
    offs = np.arange(-st / 2.0, st / 2.0 + 1e-9, fs)
    roffs = np.arange(-rst / 2.0, rst / 2.0 + 1e-9, 0.1)
    ox, oy, orr = np.meshgrid(offs, offs, roffs, indexing="ij")
    ox, oy, orr = ox.ravel(), oy.ravel(), orr.ravel()
    best, bestKey, searched, capped = None, None, 0, False
    for k in flat:
        i, j = divmod(int(k), len(rs))
        if bestKey is not None and bound[i, j] < -bestKey[0]:
            break                                                # no circle left can reach the best
        if searched >= int(HOUGH_MAX_CELLS):
            capped = True
            break
        searched += 1
        cx, cy, rr = gx[i] + ox, gy[i] + oy, rs[j] + orr
        keep = rr > 0
        prim, cnt = scores(cx[keep], cy[keep], rr[keep], tol)
        keys = np.stack([-prim, -cnt, rr[keep]], axis=1)         # best score, then more points, then the smaller radius
        m = np.lexsort((keys[:, 2], keys[:, 1], keys[:, 0]))[0]
        key = (int(keys[m, 0]), int(keys[m, 1]), float(keys[m, 2]))
        if bestKey is None or key < bestKey:
            bestKey, best = key, (float(cx[keep][m]), float(cy[keep][m]), float(rr[keep][m]))
    if best is None:
        return None, None
    cx, cy, r = best
    mask_sorted = np.abs(np.hypot(pts[:, 0] - cx, pts[:, 1] - cy) - r) <= tol
    mask = np.zeros(n, dtype=bool)
    mask[order] = mask_sorted
    if info is not None:
        info.update(score=mode, best=-bestKey[0], points=-bestKey[1], cellsSearched=searched, capped=capped,
                    cells=int(bound.size))
    return (cx, cy, r, int(mask.sum())), mask


def rimPoints(capOutline: np.ndarray, grey: np.ndarray, centre, trace: Optional[Dict] = None):
    """Step 4: the rim point on each ray every RAY_STEP_DEG (the cap's outer edge, then the walk in). -> (N x 2, moved)."""
    h, w = grey.shape
    filled = np.zeros((h, w), np.uint8)
    cv2.fillPoly(filled, [capOutline.astype(np.int32)], 1)
    out, moved = [], 0
    edges, movedFlags = [], []                       # trace (CHANGES 385)
    for deg in range(0, 360, int(RAY_STEP_DEG)):
        phi = math.radians(deg)
        ux, uy = math.cos(phi), math.sin(phi)
        r = rayReach(filled, centre, phi)
        if r <= 0:
            continue
        ex, ey = centre[0] + r * ux, centre[1] + r * uy
        ix, iy = int(round(ex)), int(round(ey))
        if not (0 <= ix < w and 0 <= iy < h):
            continue
        level = max(float(grey[iy, ix]), 1.0) * float(RIM_BRIGHTER)

        def brighter(k):
            qx, qy = int(round(ex - k * ux)), int(round(ey - k * uy))
            return 0 <= qx < w and 0 <= qy < h and float(grey[qy, qx]) > level

        found = next((k for k in range(1, int(RIM_WALK) + 1) if all(brighter(k + j) for j in range(int(RIM_RUN)))), None)
        edges.append((ex, ey)); movedFlags.append(found is not None)
        if found is None:
            out.append((ex, ey))
        else:
            out.append((ex - found * ux, ey - found * uy)); moved += 1
    if trace is not None:
        trace.update(edgePoints=np.array(edges, dtype=np.float64).reshape(-1, 2), movedFlags=np.array(movedFlags, bool))
    return np.array(out, dtype=np.float64).reshape(-1, 2), moved


def rimImage(image_bgr: np.ndarray, grey: np.ndarray) -> np.ndarray:
    """CHANGES 390 (Uddi 2026-12-06 11:19): the picture the rim walk reads - the crop (as prepare cuts it) background
    normalised by SAMSegmentation_v0.996's pixBackgroundNorm_masked with RIM_BGNORM_SIZE inside the crop's disc;
    RIM_IMAGE "original" = the grey crop as taken (grey)."""
    if not expectOneOf("vision.dost.cap.face.rim.image", RIM_IMAGE, ("bgnorm", "original")) \
            or str(RIM_IMAGE).strip().lower() == "original":
        return grey
    cx, cy, R = int(CROP_CENTRE[0]), int(CROP_CENTRE[1]), int(CROP_RADIUS)
    h, w = image_bgr.shape[:2]
    x0, x1, y0, y1 = max(0, cx - R), min(w, cx + R), max(0, cy - R), min(h, cy + R)
    yy, xx = np.ogrid[y0:y1, x0:x1]
    disc = (xx - cx) ** 2 + (yy - cy) ** 2 <= R * R
    rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)[y0:y1, x0:x1]
    rgb = np.where(disc[..., None], rgb, 0).astype(np.uint8)
    sx, sy = (int(v) for v in RIM_BGNORM_SIZE)
    return pixBackgroundNorm_masked(rgb, disc, sx=sx, sy=sy)


def residualPerimeter(capOutline: np.ndarray, faceOutline: np.ndarray):
    """CHANGES 386 step 1: the cap mask's perimeter without the points it shares with the face top's perimeter (within
    COINCIDENT_PX). -> (residual N x 2, dropped M x 2)."""
    cap = np.asarray(capOutline, dtype=np.float64).reshape(-1, 2)
    faceCurve = np.asarray(faceOutline, dtype=np.float32).reshape(-1, 1, 2)
    off = np.array([abs(cv2.pointPolygonTest(faceCurve, (float(x), float(y)), True)) for x, y in cap]) \
        if len(cap) else np.zeros(0)
    common = off <= float(COINCIDENT_PX)
    return cap[~common], cap[common]


def residualRimPoints(residual: np.ndarray, grey: np.ndarray, centre, trace: Optional[Dict] = None):
    """CHANGES 386 step 3: on each ray from centre every RAY_STEP_DEG, the residual perimeter's outermost point within
    +- RAY_STEP_DEG / 2 of the ray (none: the ray lies in the chunk taken out - skipped), then the walk in (up to RIM_WALK
    px towards centre, the nearest pixel >= RIM_BRIGHTER x the edge pixel with the next RIM_RUN - 1 pixels inward also >=
    it (CHANGES 391; > before); else the edge point). Since CHANGES 391 centre = the cap mask's centre. -> (N x 2, moved)."""
    h, w = grey.shape
    pts = np.asarray(residual, dtype=np.float64).reshape(-1, 2)
    out, moved, edges, movedFlags = [], 0, [], []
    if len(pts):
        ang = np.degrees(np.arctan2(pts[:, 1] - centre[1], pts[:, 0] - centre[0])) % 360.0
        rad = np.hypot(pts[:, 0] - centre[0], pts[:, 1] - centre[1])
    half = float(RAY_STEP_DEG) / 2.0
    for deg in range(0, 360, int(RAY_STEP_DEG)):
        if not len(pts):
            break
        near = np.abs((ang - deg + 180.0) % 360.0 - 180.0) <= half
        if not near.any():
            continue
        i = np.flatnonzero(near)[np.argmax(rad[near])]
        ex, ey = float(pts[i, 0]), float(pts[i, 1])
        phi = math.atan2(ey - centre[1], ex - centre[0])
        ux, uy = math.cos(phi), math.sin(phi)
        ix, iy = int(round(ex)), int(round(ey))
        if not (0 <= ix < w and 0 <= iy < h):
            continue
        level = max(float(grey[iy, ix]), 1.0) * float(RIM_BRIGHTER)

        def brighter(k):
            qx, qy = int(round(ex - k * ux)), int(round(ey - k * uy))
            return 0 <= qx < w and 0 <= qy < h and float(grey[qy, qx]) >= level   # CHANGES 391: >= (Uddi: 100 -> >= 125)

        found = next((k for k in range(1, int(RIM_WALK) + 1) if all(brighter(k + j) for j in range(int(RIM_RUN)))), None)
        edges.append((ex, ey)); movedFlags.append(found is not None)
        if found is None:
            out.append((ex, ey))
        else:
            out.append((ex - found * ux, ey - found * uy)); moved += 1
    if trace is not None:
        trace.update(edgePoints=np.array(edges, dtype=np.float64).reshape(-1, 2), movedFlags=np.array(movedFlags, bool))
    return np.array(out, dtype=np.float64).reshape(-1, 2), moved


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


def check(image_bgr: np.ndarray, centre, predictor, yolo=None, inner: Optional[np.ndarray] = None,
          trace: Optional[Dict] = None, hubRadius: Optional[float] = None) -> Dict:
    """The face check on one picture; centre = the cap's centre in the picture (the annulus's inner ellipse centre);
    inner = the inside of the annulus's inner edge (picture size, bool; CapAnnulus.measure's "cap"), None = not used.
    -> dict(ok, reason, masks, face (contour, picture coords) or None, rim (contour) or None, beyond {sector: max px},
    moved, rimPoints)."""
    prepared, grey, (x0, y0) = prepare(image_bgr)
    c = (float(centre[0]) - x0, float(centre[1]) - y0)
    innerCrop = None
    if inner is not None:
        innerCrop = np.asarray(inner, dtype=bool)[y0:y0 + prepared.shape[0], x0:x0 + prepared.shape[1]]
    if trace is not None:                            # CHANGES 385: the step-by-step window's record (crop coordinates)
        trace.update(prepared=prepared, grey=grey, origin=(x0, y0), centre=c, innerCrop=innerCrop)
    kept, how = promptMasks(prepared, c, predictor, yolo, innerCrop, trace)
    res = dict(ok=True, masks=len(kept), face=None, rim=None, beyond={}, moved=0, rimPoints=0,
               areas=[int(m.sum()) for m, _ in kept], extents=[extent(m) for m, _ in kept], prompts=how)
    if len(kept) <= 1:
        res["reason"] = (f"face check: {len(kept)} mask(s) of {AREA_MIN} - {AREA_MAX} px ({how}) - nothing more to "
                         f"judge, OK")
        return res
    face, cap = kept[0][0], kept[-1][0]
    fo, co = outline(face), outline(cap)
    if trace is not None:
        trace.update(faceMask=face, capMask=cap, faceOutline=fo, capOutline=co)
    if fo is None or co is None:
        res["reason"] = "face check: no outline of the face or the cap mask - OK"
        return res
    # CHANGES 386 / 387 (Uddi 2026-12-06 10:38): 1 the cap perimeter without the points common with the face top's
    # perimeter; 2 the residual refined on rays every RAY_STEP_DEG (walk in up to RIM_WALK px on the picture as taken);
    # 3 the fresh points within FACE_DROP_PX of the face contour dropped; 4 the face circle; 5 the rim circle with the most
    # points on it; 6 the judgement
    residual, common = residualPerimeter(co, fo)
    if trace is not None:
        trace.update(residual=residual, common=common)
    walkGrey = rimImage(image_bgr, grey)            # CHANGES 390: the walk on the background-normalised crop
    if trace is not None:
        trace.update(rimGrey=walkGrey)
    walkCentre = c                                   # CHANGES 391 (Uddi 11:31): towards the centre of the cap mask
    if expectOneOf("vision.dost.cap.face.rim.walk.centre", RIM_WALK_CENTRE, ("mask", "ellipse")) \
            and str(RIM_WALK_CENTRE).strip().lower() == "mask":
        mom = cv2.moments(co.reshape(-1, 1, 2).astype(np.float32))
        if mom["m00"] > 0:
            walkCentre = (mom["m10"] / mom["m00"], mom["m01"] / mom["m00"])
    if trace is not None:
        trace.update(walkCentre=walkCentre)
    rim, moved = residualRimPoints(residual, walkGrey, walkCentre, trace)
    faceCurve = fo.reshape(-1, 1, 2).astype(np.float32)
    near = np.array([abs(cv2.pointPolygonTest(faceCurve, (float(x), float(y)), True)) <= float(FACE_DROP_PX)
                     for x, y in rim], dtype=bool) if len(rim) else np.zeros(0, bool)
    kept_rim = rim[~near] if len(rim) else rim
    shift = np.array([x0, y0], dtype=np.float64)
    fe = cv2.fitEllipse(fo.astype(np.float32)) if len(fo) >= 5 else None
    if fe is not None:
        (ex, ey), (ea, eb), ea_ = fe
        res["face"] = cv2.ellipse2Poly((int(round(ex + x0)), int(round(ey + y0))),
                                       (int(round(ea / 2)), int(round(eb / 2))), int(round(ea_)), 0, 360, 2).reshape(-1, 1, 2)
        res["faceEllipse"] = (ex + x0, ey + y0, ea / 2, eb / 2, ea_)
    res.update(moved=moved, rimPoints=len(rim), rimDropped=int(len(common)), rimNearFace=int(near.sum()))
    inliers, rc, re = None, None, None              # rc: a rim circle; re: the rim as (cx, cy, a, b, angle, points on it)
    method = str(CIRCLE_METHOD).strip().lower()
    if not expectOneOf("vision.dost.cap.face.rim.circle.method", CIRCLE_METHOD, ("hough", "ellipse", "inliers", "lsq")):
        method = "hough"
    if len(kept_rim) < int(CIRCLE_POINTS_MIN):
        pass
    elif method == "ellipse":                        # CHANGES 389 (Uddi 2026-12-06 11:02): most points on the ellipse
        fit = CapAnnulus.maxInliersEllipse(kept_rim, tolerance=float(ELLIPSE_INLIER_PX), tries=int(ELLIPSE_TRIES))
        if fit is not None:
            e = fit["e"]
            inliers = CapMaskFinder.ellipseDistances(kept_rim, e) <= float(ELLIPSE_INLIER_PX)
            re = (e[0], e[1], e[2], e[3], e[4], int(inliers.sum()))
    else:
        if method == "lsq":
            rc = fitCircle(kept_rim)
        elif method == "hough":
            houghInfo = {}
            rc, inliers = fitCircleHoughBest(kept_rim, walkCentre, info=houghInfo)    # CHANGES 395 (394: ...Smallest)
            if trace is not None:
                trace.update(houghInfo=houghInfo)
        else:
            rc, inliers = fitCircleMaxInliers(kept_rim)
        if rc is not None:
            re = (rc[0], rc[1], rc[2], rc[2], 0.0, rc[3])
    fc = fitCircle(fo)
    if trace is not None:
        trace.update(rimPointsAll=rim, rimNearFace=near, rimKept=kept_rim, rimInliers=inliers, rimCircleCrop=rc,
                     rimEllipseCrop=re, faceCircleCrop=fc,
                     faceEllipseCrop=cv2.fitEllipse(fo.astype(np.float32)) if len(fo) >= 5 else None)
    if re is None or fc is None:
        res["reason"] = (f"face check: {len(kept_rim)} rim points left ({res['rimDropped']} perimeter points common with the "
                         f"face dropped, then {res['rimNearFace']} fresh points within {FACE_DROP_PX:g} px of the face) "
                         f"(< {CIRCLE_POINTS_MIN}) or no rim / face fit - nothing to judge, OK")
        return res
    beyond = {s_: -1e9 for s_ in SECTORS}
    for deg in range(0, 360, int(RAY_STEP_DEG)):     # along each ray from the rim's centre: the face circle's reach - the rim's
        ux, uy = math.cos(math.radians(deg)), math.sin(math.radians(deg))
        phi = math.radians(deg - re[4])
        rimR = re[2] * re[3] / math.hypot(re[3] * math.cos(phi), re[2] * math.sin(phi))
        d = (fc[0] - re[0]) * ux + (fc[1] - re[1]) * uy + fc[2] - rimR
        sector = SECTORS[int(round(deg / 90.0)) % 4]
        beyond[sector] = max(beyond[sector], d)
    bad = [f"{s_} {beyond[s_]:.1f} px beyond the rim > {SIDE_TOLERANCE:g}" for s_ in ("east", "south", "west")
           if beyond[s_] > SIDE_TOLERANCE]
    if beyond["north"] > NORTH_ALLOWANCE:
        bad.append(f"north {beyond['north']:.1f} px beyond the rim > {NORTH_ALLOWANCE:g}")
    # CHANGES 398 (Uddi 2026-12-06 15:23): the rim's size - on the 5 Dec labelled runs seated caps read r 99.0 - 102.7,
    # caps tilted yet SEATED by the annulus 103.7 - 120.7 (the cap sits higher, nearer the camera)
    if float(RIM_R_MAX) > 0:
        limit = float(RIM_R_MAX)
        if RIM_R_SCALE_HUB and hubRadius:
            limit *= float(hubRadius) / float(RIM_R_HUB_REF)
        if re[2] > limit:
            bad.append(f"rim r {re[2]:.1f} px > {limit:.1f}")
    rimEllipse = (re[0] + x0, re[1] + y0, re[2], re[3], re[4])
    faceCircle = (fc[0] + x0, fc[1] + y0, fc[2])
    res.update(ok=not bad, beyond=beyond, rimEllipse=rimEllipse, faceCircle=faceCircle,
               rim=cv2.ellipse2Poly((int(round(rimEllipse[0])), int(round(rimEllipse[1]))),
                                    (int(round(rimEllipse[2])), int(round(rimEllipse[3]))), int(round(rimEllipse[4])),
                                    0, 360, 2).reshape(-1, 1, 2))
    if rc is not None:
        res["rimCircle"] = (rc[0] + x0, rc[1] + y0, rc[2])
    most = ", ".join(f"{s_} {beyond[s_]:+.1f}" for s_ in SECTORS)
    res["reason"] = (f"face check: {'NOT OK - ' + '; '.join(bad) if bad else 'OK'} | {len(kept)} masks ({how}) "
                     f"(areas {', '.join(str(a) for a in res['areas'])}); cap perimeter {len(co)} points, {res['rimDropped']} "
                     f"common with the face dropped; rim: {len(rim)} points every {RAY_STEP_DEG} deg on the rest "
                     f"({moved} moved by the walk), {res['rimNearFace']} within {FACE_DROP_PX:g} px of the face dropped, "
                     f"rim {method} ({rimEllipse[0]:.1f}, {rimEllipse[1]:.1f}) "
                     + (f"a {rimEllipse[2]:.1f} b {rimEllipse[3]:.1f} angle {rimEllipse[4]:.0f}" if method == "ellipse"
                        else f"r {rimEllipse[2]:.1f}")
                     + f" - {re[5]} of {len(kept_rim)} points {'used' if method == 'lsq' else 'on it'}; "
                     f"face circle ({faceCircle[0]:.1f}, {faceCircle[1]:.1f}) r {faceCircle[2]:.1f} from {fc[3]} points; "
                     f"face circle beyond the rim (max px): {most}")
    return res
