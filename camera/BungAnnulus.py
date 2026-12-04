"""
BungAnnulus - the bung annulus check (CHANGES 368, Uddi 2026-12-04; the window's check of CHANGES 364 - 367): the last
step of CheckBung.checkBung (state 24, cap press) and CheckNoCapBung.checkNoCapBung (state 13, component press) for a
bung OK till then. A DOST bung tilted on 3 Dec (17-01-02-749326) passed the bung check; the ring of hub face between the
bung and the hub's holes shows it.

  1. the hub's holes in the bung picture (FindHubHoles.findHoles(..., check="bung"); the caller's result when it has
     one): hub centre H, hole circle radius R; not found -> annulus not present, NOT OK;
  2. one MobileSAM mask on the picture brightened by annulus.gamma: positive prompts every annulus.prompt.step.deg on a
     circle annulus.prompt.inset px inside the hole circle (none within annulus.hole.clearance px of a hole centre),
     negative prompts on the bung (H, and annulus.negative.radii round it every 45 deg); the annulus = the parts of the
     mask inside the hole circle that hold a positive prompt (parts on the bung's top face - rusty bungs - left out);
  3. present: at least annulus.area.min px; else NOT OK;
  4. complete: on rays from H every annulus.breach.step.deg all round, the longest unbroken stretch of ring between
     R - annulus.breach.band and R; under annulus.breach.run.min px on any ray judged = broken (the bung or a gap
     reaches the hole circle), NOT OK. Rays through a hub hole - within asin((annulus.hole.radius +
     annulus.breach.hole.margin) / R) of its centre - are not judged: the holes sit on the ring's outer perimeter by
     design, and a seated DOST bung touches its north holes.

Every value is a vision.<vendor>.<dost|dostplus>.bung.annulus.* key (code defaults = Machine 1: check off).
The dry runs' study (test/machine*_dryrun/_bung_annulus.py) measures more values on the same ring.
"""
import math
from typing import Any, Dict, Optional

import cv2
import numpy as np

from camera.VisionConfig import vBool, vFloat, vInt, vTuple

# On / off per model (Machine 1: off; Machine 2: on)
CHECK_DOST = vBool("vision.dost.bung.annulus.check", False)
CHECK_DOSTPLUS = vBool("vision.dostplus.bung.annulus.check", False)
# The mask: picture brightened by this (on bungs 2.0 joined bung and hub face)
GAMMA_DOST = vFloat("vision.dost.bung.annulus.gamma", 1.0)
GAMMA_DOSTPLUS = vFloat("vision.dostplus.bung.annulus.gamma", 1.0)
PROMPT_INSET_DOST = vFloat("vision.dost.bung.annulus.prompt.inset", 5.0)            # px inside the hole circle
PROMPT_INSET_DOSTPLUS = vFloat("vision.dostplus.bung.annulus.prompt.inset", 5.0)
PROMPT_STEP_DEG_DOST = vInt("vision.dost.bung.annulus.prompt.step.deg", 5)
PROMPT_STEP_DEG_DOSTPLUS = vInt("vision.dostplus.bung.annulus.prompt.step.deg", 5)
HOLE_CLEARANCE_DOST = vFloat("vision.dost.bung.annulus.hole.clearance", 28.0)        # px round each hole: no positive prompt
HOLE_CLEARANCE_DOSTPLUS = vFloat("vision.dostplus.bung.annulus.hole.clearance", 28.0)
NEGATIVE_RADII_DOST = vTuple("vision.dost.bung.annulus.negative.radii", (0, 30, 60, 90))  # on the bung: H, these radii x 45 deg
NEGATIVE_RADII_DOSTPLUS = vTuple("vision.dostplus.bung.annulus.negative.radii", (0, 30, 60, 90))
# Present: the ring at least this many px
AREA_MIN_DOST = vInt("vision.dost.bung.annulus.area.min", 5000)
AREA_MIN_DOSTPLUS = vInt("vision.dostplus.bung.annulus.area.min", 5000)
# Complete: one ray every breach.step.deg; on each, the longest unbroken stretch of ring between R - breach.band and R
# must reach breach.run.min px
BREACH_STEP_DEG_DOST = vFloat("vision.dost.bung.annulus.breach.step.deg", 1.0)
BREACH_STEP_DEG_DOSTPLUS = vFloat("vision.dostplus.bung.annulus.breach.step.deg", 1.0)
BREACH_BAND_DOST = vFloat("vision.dost.bung.annulus.breach.band", 45.0)
BREACH_BAND_DOSTPLUS = vFloat("vision.dostplus.bung.annulus.breach.band", 45.0)
BREACH_RUN_MIN_DOST = vFloat("vision.dost.bung.annulus.breach.run.min", 4.0)
BREACH_RUN_MIN_DOSTPLUS = vFloat("vision.dostplus.bung.annulus.breach.run.min", 4.0)
# Rays through a hub hole are not judged: half-width asin((hole.radius + breach.hole.margin) / R)
HOLE_RADIUS_DOST = vFloat("vision.dost.bung.annulus.hole.radius", 11.0)
HOLE_RADIUS_DOSTPLUS = vFloat("vision.dostplus.bung.annulus.hole.radius", 14.0)
BREACH_HOLE_MARGIN_DOST = vFloat("vision.dost.bung.annulus.breach.hole.margin", 4.0)
BREACH_HOLE_MARGIN_DOSTPLUS = vFloat("vision.dostplus.bung.annulus.breach.hole.margin", 4.0)

PER_MODEL_NAMES = ("CHECK", "GAMMA", "PROMPT_INSET", "PROMPT_STEP_DEG", "HOLE_CLEARANCE", "NEGATIVE_RADII", "AREA_MIN",
                   "BREACH_STEP_DEG", "BREACH_BAND", "BREACH_RUN_MIN", "HOLE_RADIUS", "BREACH_HOLE_MARGIN")


def values(model: str) -> Dict[str, Any]:
    """This model's values (DOSTPLUS or else DOST), by plain name - read at the call, so live reloads apply."""
    suffix = "DOSTPLUS" if model == "DOSTPLUS" else "DOST"
    here = globals()
    return {name: here[f"{name}_{suffix}"] for name in PER_MODEL_NAMES}


def annulusOn(model: str) -> bool:
    """True when this model's bung gets the annulus check (vision.<model>.bung.annulus.check)."""
    return bool(values(model)["CHECK"])


def positivePrompts(hx: float, hy: float, R: float, holePoints, v: Dict[str, Any]) -> np.ndarray:
    holes = np.asarray(holePoints, dtype=np.float64).reshape(-1, 2) if holePoints is not None else np.zeros((0, 2))
    r = R - float(v["PROMPT_INSET"])
    pts = []
    for a in range(0, 360, max(1, int(v["PROMPT_STEP_DEG"]))):
        x, y = hx + r * math.cos(math.radians(a)), hy + r * math.sin(math.radians(a))
        if len(holes) and np.hypot(holes[:, 0] - x, holes[:, 1] - y).min() < float(v["HOLE_CLEARANCE"]):
            continue
        pts.append((x, y))
    return np.array(pts, dtype=np.float32).reshape(-1, 2)


def negativePrompts(hx: float, hy: float, v: Dict[str, Any]) -> np.ndarray:
    return np.array([[hx + r * math.cos(math.radians(a)), hy + r * math.sin(math.radians(a))]
                     for r in (float(x) for x in v["NEGATIVE_RADII"]) for a in (range(0, 360, 45) if r else (0,))],
                    dtype=np.float32)


def ringRuns(hx: float, hy: float, R: float, ann: np.ndarray, v: Dict[str, Any]) -> np.ndarray:
    """Per ray from H (every breach.step.deg, all round): the longest unbroken stretch of ring (px, 0.5 px steps)
    between R - breach.band and R."""
    h, w = ann.shape
    angles = np.radians(np.arange(0.0, 360.0, float(v["BREACH_STEP_DEG"])))
    ts = np.arange(R - 0.5, R - float(v["BREACH_BAND"]), -0.5)
    xs = np.rint(hx + np.outer(np.cos(angles), ts)).astype(int)
    ys = np.rint(hy + np.outer(np.sin(angles), ts)).astype(int)
    inside = (xs >= 0) & (xs < w) & (ys >= 0) & (ys < h)
    on = np.zeros(xs.shape, dtype=bool)
    on[inside] = ann[ys[inside], xs[inside]]
    best = np.zeros(len(angles))
    cur = np.zeros(len(angles))
    for j in range(on.shape[1]):
        cur = np.where(on[:, j], cur + 0.5, 0.0)
        best = np.maximum(best, cur)
    return best


def angleRanges(angles, step: float = 1.0) -> str:
    """'12-15, 200' from a sorted list of degrees one step apart."""
    if not angles:
        return ""
    out, start, prev = [], angles[0], angles[0]
    for a in list(angles[1:]) + [None]:
        if a is not None and a - prev <= step + 1e-6:
            prev = a
            continue
        out.append(f"{start:g}" if start == prev else f"{start:g}-{prev:g}")
        if a is not None:
            start = prev = a
    return ", ".join(out)


def _predictor():
    from camera.BungSegmenter import _seating_predictor
    return _seating_predictor()


def check(image_bgr: np.ndarray, model: str, holes: Optional[Dict[str, Any]] = None, predictor=None,
          gamma: Optional[float] = None) -> Dict[str, Any]:
    """The annulus check on one bung picture (BGR). holes: FindHubHoles' result for this picture (found when the
    caller has it), else found here. Returns dict(ok, reason, holes, hub=(H x, H y, R) | None, positive, negative,
    annulus (bool mask) | None, area, ring_runs, ring_min_run, ring_min_run_angle, breached (degrees), breach_angles,
    rays_judged, hole_ray_half_deg, sam_score, mask (the whole mask inside the hole circle, for the dry runs))."""
    import torch
    v = values(model)
    out = dict(ok=False, reason="", holes=holes, hub=None, positive=None, negative=None, annulus=None, area=0,
               ring_runs=None, ring_min_run=None, ring_min_run_angle=None, breached=[], breach_angles="",
               rays_judged=0, hole_ray_half_deg=None, sam_score=None, model=model)
    if holes is None or not holes.get("found"):
        from camera.FindHubHoles import FindHubHoles
        holes = FindHubHoles.findHoles(image_bgr, model, None, check="bung")
        out["holes"] = holes
    if not holes.get("found"):
        out["reason"] = f"annulus not present: the hub's holes not found ({holes.get('reason')})"
        return out
    hx, hy, R = float(holes["cx"]), float(holes["cy"]), float(holes["radius"])
    points = holes.get("points")
    pos, neg = positivePrompts(hx, hy, R, points, v), negativePrompts(hx, hy, v)
    out.update(hub=(hx, hy, R), positive=pos, negative=neg)
    from camera.CapMaskFinder import applyGamma
    rgb = applyGamma(cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB), float(v["GAMMA"] if gamma is None else gamma))
    predictor = _predictor() if predictor is None else predictor
    predictor.set_image(rgb)
    with torch.inference_mode():
        masks, scores, _ = predictor.predict(point_coords=np.vstack([pos, neg]).astype(np.float32),
                                             point_labels=np.r_[np.ones(len(pos)), np.zeros(len(neg))],
                                             multimask_output=False)
    h, w = image_bgr.shape[:2]
    yy, xx = np.ogrid[:h, :w]
    full = np.asarray(masks[0]).astype(bool) & ((xx - hx) ** 2 + (yy - hy) ** 2 <= R * R)
    # the ring = the mask's parts that hold a positive prompt (parts on the bung's top face left out)
    _, comp = cv2.connectedComponents(full.astype(np.uint8))
    keep = {int(comp[int(round(y)), int(round(x))]) for x, y in pos
            if 0 <= int(round(y)) < h and 0 <= int(round(x)) < w and comp[int(round(y)), int(round(x))] > 0}
    ann = np.isin(comp, list(keep)) if keep else np.zeros_like(full)
    area = int(ann.sum())
    out.update(sam_score=round(float(scores[0]), 3), area=area, annulus=ann if area else None, mask=full)
    if area < int(v["AREA_MIN"]):
        out["reason"] = (f"annulus not present: ring {area} px < {int(v['AREA_MIN'])} px (hub ({hx:.1f}, {hy:.1f}) "
                         f"r {R:.1f})")
        return out
    step = float(v["BREACH_STEP_DEG"])
    runs = ringRuns(hx, hy, R, ann, v)
    degs = np.arange(0.0, 360.0, step)
    half = math.degrees(math.asin(min(1.0, (float(v["HOLE_RADIUS"]) + float(v["BREACH_HOLE_MARGIN"])) / R)))
    holeAngles = [math.degrees(math.atan2(py - hy, px - hx)) % 360
                  for px, py in np.asarray(points if points is not None else [], dtype=np.float64).reshape(-1, 2)]
    judged = np.array([all(min(abs(a - ha), 360 - abs(a - ha)) > half for ha in holeAngles) for a in degs])
    runMin = float(v["BREACH_RUN_MIN"])
    breached = [float(a) for a, r, j in zip(degs, runs, judged) if j and r < runMin]
    i = int(np.argmin(np.where(judged, runs, np.inf)))
    out.update(ring_runs=runs, ring_min_run=round(float(runs[i]), 1), ring_min_run_angle=float(degs[i]),
               breached=breached, breach_angles=angleRanges(breached, step), rays_judged=int(judged.sum()),
               hole_ray_half_deg=round(half, 1))
    where = f"hub ({hx:.1f}, {hy:.1f}) r {R:.1f}, ring {area} px"
    if breached:
        out["reason"] = (f"annulus broken at {len(breached)} of {int(judged.sum())} rays judged ({out['breach_angles']} "
                         f"deg; ring stretch < {runMin:g} px in R - {float(v['BREACH_BAND']):g} .. R); {where}")
        return out
    out.update(ok=True, reason=(f"annulus complete ({int(judged.sum())} rays judged - not within {half:.1f} deg of a "
                                f"hole; narrowest ring stretch {out['ring_min_run']} px at {out['ring_min_run_angle']:g} "
                                f"deg >= {runMin:g}); {where}"))
    return out


def draw(image_rgb: np.ndarray, result: Optional[Dict[str, Any]]) -> None:
    """The annulus on the result picture (RGB, in place, outlines only): the ring's edges green (complete) / red (broken
    or too small), and red marks across the band where it is breached."""
    if not result or result.get("annulus") is None:
        return
    cs, _ = cv2.findContours(result["annulus"].astype(np.uint8) * 255, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
    cv2.drawContours(image_rgb, cs, -1, (0, 200, 0) if result.get("ok") else (255, 0, 0), 2)
    if result.get("hub") is not None and result.get("breached"):
        hx, hy, R = result["hub"]
        band = float(values(result.get("model", "DOST"))["BREACH_BAND"])
        for a in result["breached"]:
            c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
            cv2.line(image_rgb, (int(round(hx + (R - band) * c)), int(round(hy + (R - band) * s))),
                     (int(round(hx + (R + 6) * c)), int(round(hy + (R + 6) * s))), (255, 0, 0), 2)
