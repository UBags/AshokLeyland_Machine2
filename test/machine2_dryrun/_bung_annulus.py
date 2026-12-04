"""
_bung_annulus - the bung annulus check (dry runs; CHANGES 363 study, CHANGES 364 check): the annulus between the bung and
the hub's holes, found as the silver cap's (camera/CapAnnulus.py, CHANGES 212 / 362) - a DOST bung tilted on 3 Dec,
17-01-02-749326, passed the bung check. Production (CheckBung / CheckNoCapBung) is not changed.

THE CHECK (CHANGES 364, Uddi 2026-12-04 11:00) - the last step for a bung OK till then: the annulus present and complete
-> OK; not present (hub holes not found, no ring, ring < ANNULUS_AREA_MIN px) or broken anywhere (its outer perimeter
breached: on some ray from H, every BREACH_STEP_DEG all round, the longest unbroken stretch of ring between
R - BREACH_BAND and R is under BREACH_RUN_MIN px - the bung or a gap reaches the hole circle) -> NOT OK. Rays through a
hub hole (within asin((HOLE_RADIUS + BREACH_HOLE_MARGIN) / R) of its centre, ~5.7 deg DOST / ~6.9 deg DOSTPLUS) are not
judged: the holes sit on the ring's outer perimeter by design, and a seated DOST bung touches its north holes. The other values below are
recorded for the data.

Per bung picture (model DOST / DOSTPLUS - 4 / 5 hub holes):
  1. the hub's holes: FindHubHoles.findHoles(picture, model, check="bung") - production's finder (in the dry-run window the
     hub picture's centre, if one is chosen); hub centre H, hole circle radius R; not found -> no values;
  2. MobileSAM, one mask, on the picture brightened by GAMMA: positive prompts every PROMPT_STEP_DEG on a circle
     PROMPT_INSET px inside the hole circle (none within HOLE_CLEARANCE px of a hole centre), negative prompts on the bung
     (H, and NEGATIVE_RADII round it every 45 deg - the bung is r ~118 - 125, so r 90 is still on it); annulus = the parts
     of the mask inside the hole circle that hold a positive prompt (parts on the bung's top face - rusty bungs - left out;
     they count as islands);
  3. inner ellipse: along rays from H every EDGE_STEP_DEG, more than HOLE_RAY_DEG from every hole centre, the point
     where the ring ends walking in from R (gaps within HOLE_ZONE px of R passed over) - the inner edge points; the
     ellipse with the most of them within INNER_TOLERANCE px (CapAnnulus.maxInliersEllipse). (The cap's inner edge - the
     annulus pixels touching the region round H - is not used: on rusty bungs MobileSAM also covers parts of the bung's
     top face, joined to the ring here and there, A01);
  4. values:
       dx, dy, offset   - inner ellipse centre - H (a seated bung sits a few px north of H: its top is above the hub face)
       score, max_ratio - 12 diameters through H, longer / shorter length between the ellipse and the hole circle
                          (CapAnnulus.diameterScore; 12 = centred)
       axis_ratio       - ellipse b / a (a tilted bung's outline gets flatter)
       inlier_share     - inner edge points on the ellipse / all; islands - mask pixels well inside the ellipse
       w_*   (mask)     - the ring's width along rays from H every WIDTH_STEP_DEG, walking in from R (gaps within
                          HOLE_ZONE px of R passed over), only rays more than HOLE_RAY_DEG from every hole centre:
                          min, max, mean, sd, p90, min / mean, largest and mean |w(t) - w(t + 180)| (pairs with both rays used)
       e_*   (ellipse)  - R minus the distance from H to the ellipse along every ray: min, max, mean, largest opposite
                          difference
       r_*   (the cap's way) - offset, dx, dy, score, axis ratio of the ellipse through the mask pixels that touch the
                          region the whole mask encloses round H (CapAnnulus.innerEdgePoints); blank when the mask covers H
  The summary (labelled pictures: subfolders OK / NOT_OK, or GOOD / BAD) gives each value's OK and NOT OK range and a limit
  midway where they separate, and every picture's distance from the OK pictures' mean (dx, dy) ("off_ok_mean").
Study values (constants below; the window offers GAMMA).
"""
import csv
import math
import time
from typing import Dict, List, Optional

import cv2
import numpy as np

from camera import CapAnnulus, CapMaskFinder
from camera.FindHubHoles import FindHubHoles

GAMMA = 1.0                        # picture brightened by this for the mask (cap: 2.0; on bungs 2.0 joined bung and hub face on A08)
PROMPT_INSET = 5                   # px inside the hole circle
PROMPT_STEP_DEG = 5
HOLE_CLEARANCE = 28                # px round each hole centre: no positive prompt
NEGATIVE_RADII = (0, 30, 60, 90)   # on the bung: H, and these radii x every 45 deg
INNER_TOLERANCE = 2.0
INNER_TRIES = 1500
WIDTH_STEP_DEG = 10
HOLE_ZONE = 12.0                   # px inside R where gaps in the mask are passed over (the ring is ~25 - 35 px wide here)
HOLE_RAY_DEG = 10.0                # rays within this of a hole centre's angle are not used (edge points, mask widths)
EDGE_STEP_DEG = 1.0                # inner edge points: one ray every this many degrees
GAMMA_CHOICES = ("1.0", "1.5", "2.0", "2.5")
# The annulus check (CHANGES 364, Uddi 2026-12-04 11:00) - the last step for a bung OK till then: the ring must be present
# and unbroken all round; breached (the bung or a gap reaching the hole circle) anywhere -> NOT OK
ANNULUS_AREA_MIN = 5000            # px: a smaller ring (or none) = annulus not present
BREACH_STEP_DEG = 1.0              # one ray from H every this many degrees, all round (the holes included)
BREACH_BAND = 45.0                 # px inside R looked at on each ray (the ring ~17 - 35 px; at a hole it lies inside it)
BREACH_RUN_MIN = 4.0               # px: the longest unbroken stretch of ring on a ray below this = breached there
# rays through a hub hole are not judged: the holes sit on the ring's outer perimeter (the hole circle) by design, and a
# seated DOST bung (~11 px north of H) touches its north holes - half-width asin((hole radius + margin) / R)
HOLE_RADIUS = {"DOST": 11.0, "DOSTPLUS": 14.0}
# The tuned DOSTPLUS rule (CHANGES 367, Uddi 2026-12-04 12:40; from his labelled CSVs of 12:06 - 12:32), in place of
# production's DOSTPLUS seating verdict: the bung's 2 holes found (production's hole step) and the top face's share
# outside the reference oval on H (production's seating measure) <= DOSTPLUS_OUTSIDE_MAX; production's hole-pattern
# region (e) and stage 2 are not used (the 2 holes' midpoint is 2.5 - 25 px from the bung's centre, by its rotation).
# Then the annulus check, as for DOST.
DOSTPLUS_OUTSIDE_MAX = 0.14
BREACH_HOLE_MARGIN = 4.0

VALUE_KEYS = ("ring_min_run", "breach_rays", "offset", "dx", "dy", "score", "max_ratio", "axis_ratio", "inlier_share", "islands",
              "w_min", "w_max", "w_mean", "w_sd", "w_p90", "w_min_rel", "w_opp_max", "w_opp_mean",
              "e_min", "e_max", "e_mean", "e_opp_max", "r_offset", "r_dx", "r_dy", "r_score", "r_axis_ratio")
HEADER = (["file", "label", "model", "final_verdict", "annulus_verdict", "annulus_reason", "ring_min_run",
           "ring_min_run_angle", "breach_rays", "breach_angles", "rays_judged", "hole_ray_half_deg",
           "seat_region_e", "seat_holes_dx", "seat_holes_dy", "seat_roundness", "seat_outside", "seat_face_r",
           "production_verdict", "rule_reason", "check_verdict", "check_reason", "holes_found", "hub_x", "hub_y", "hole_r",
           "prompts", "sam_score", "ann_area", "inner_points", "inliers", "ell_cx", "ell_cy", "ell_a", "ell_b",
           "ell_angle"] + list(VALUE_KEYS) + ["off_ok_mean", "rays_used", "gamma", "seconds", "note"])


def positivePrompts(hx: float, hy: float, R: float, holePoints) -> np.ndarray:
    holes = np.asarray(holePoints, dtype=np.float64).reshape(-1, 2) if holePoints is not None else np.zeros((0, 2))
    r = R - PROMPT_INSET
    pts = []
    for a in range(0, 360, int(PROMPT_STEP_DEG)):
        x, y = hx + r * math.cos(math.radians(a)), hy + r * math.sin(math.radians(a))
        if len(holes) and np.hypot(holes[:, 0] - x, holes[:, 1] - y).min() < HOLE_CLEARANCE:
            continue
        pts.append((x, y))
    return np.array(pts, dtype=np.float32).reshape(-1, 2)


def negativePrompts(hx: float, hy: float) -> np.ndarray:
    return np.array([[hx + r * math.cos(math.radians(a)), hy + r * math.sin(math.radians(a))]
                     for r in NEGATIVE_RADII for a in (range(0, 360, 45) if r else (0,))], dtype=np.float32)


def ringWidth(hx: float, hy: float, R: float, ann: np.ndarray, phi: float) -> float:
    """CapAnnulus.ringWidthAt with this study's HOLE_ZONE."""
    h, w = ann.shape
    c, s_ = math.cos(phi), math.sin(phi)
    t, last = R - 0.5, None
    while t > 0:
        x, y = int(round(hx + t * c)), int(round(hy + t * s_))
        if 0 <= x < w and 0 <= y < h and ann[y, x]:
            last = t
        elif R - t > HOLE_ZONE:
            break
        t -= 0.25
    return R - last if last is not None else 0.0


def ringRuns(hx: float, hy: float, R: float, ann: np.ndarray) -> np.ndarray:
    """Per ray from H (every BREACH_STEP_DEG, all round): the longest unbroken stretch of ring (px, 0.5 px steps) between
    R - BREACH_BAND and R."""
    h, w = ann.shape
    angles = np.radians(np.arange(0.0, 360.0, BREACH_STEP_DEG))
    ts = np.arange(R - 0.5, R - BREACH_BAND, -0.5)
    xs = np.rint(hx + np.outer(np.cos(angles), ts)).astype(int)
    ys = np.rint(hy + np.outer(np.sin(angles), ts)).astype(int)
    ok = (xs >= 0) & (xs < w) & (ys >= 0) & (ys < h)
    on = np.zeros(xs.shape, dtype=bool)
    on[ok] = ann[ys[ok], xs[ok]]
    best = np.zeros(len(angles))
    cur = np.zeros(len(angles))
    for j in range(on.shape[1]):
        cur = np.where(on[:, j], cur + 0.5, 0.0)
        best = np.maximum(best, cur)
    return best


def angleRanges(angles) -> str:
    """'12-15, 200' from a sorted list of whole degrees."""
    if not angles:
        return ""
    out, start, prev = [], angles[0], angles[0]
    for a in list(angles[1:]) + [None]:
        if a is not None and a - prev <= BREACH_STEP_DEG + 1e-6:
            prev = a
            continue
        out.append(f"{start:g}" if start == prev else f"{start:g}-{prev:g}")
        if a is not None:
            start = prev = a
    return ", ".join(out)


def annulusVerdict(v: Dict):
    """The annulus check (CHANGES 364): (ok, reason). Hub holes not found, no ring or a ring under ANNULUS_AREA_MIN ->
    not present, NOT OK; any ray with its longest stretch of ring under BREACH_RUN_MIN -> broken, NOT OK; else OK."""
    if not v.get("holes_found"):
        return False, "annulus not present: " + (v.get("note") or "hub holes not found")
    if v.get("annulus") is None or (v.get("ann_area") or 0) < ANNULUS_AREA_MIN:
        return False, f"annulus not present ({v.get('note') or 'ring ' + str(v.get('ann_area')) + ' px < ' + str(ANNULUS_AREA_MIN)})"
    if v.get("breach_rays"):
        return False, (f"annulus broken at {v['breach_rays']} of {v.get('rays_judged')} rays judged "
                       f"({v['breach_angles']} deg; ring stretch < {BREACH_RUN_MIN:g} px)")
    return True, (f"annulus complete ({v.get('rays_judged')} rays judged - not within {v.get('hole_ray_half_deg')} deg of "
                  f"a hole; narrowest ring stretch {v['ring_min_run']} px at {v['ring_min_run_angle']} deg)")


def dostplusTunedVerdict(seat: Optional[Dict]):
    """CHANGES 367: (ok, reason) of the tuned DOSTPLUS rule from production's seating result (None = its hole step
    failed, the seating was not run)."""
    if seat is None:
        return False, "tuned DOSTPLUS rule: NOT OK - the bung's hole pattern not found (seating not run)"
    if seat.get("outside") is None:
        return False, f"tuned DOSTPLUS rule: NOT OK - top face not measured ({seat.get('reason')})"
    out = float(seat["outside"])
    if out > DOSTPLUS_OUTSIDE_MAX:
        return False, f"tuned DOSTPLUS rule: NOT OK - {100 * out:.1f}% of the face outside the oval > {100 * DOSTPLUS_OUTSIDE_MAX:g}%"
    return True, (f"tuned DOSTPLUS rule: OK - 2 holes, {100 * out:.1f}% of the face outside the oval <= "
                  f"{100 * DOSTPLUS_OUTSIDE_MAX:g}% (region e {seat.get('region')}, roundness {seat.get('roundness')} not used)")


def findHoles(img: np.ndarray, model: str) -> Dict:
    return FindHubHoles.findHoles(img, model, None, check="bung")


def measure(img: np.ndarray, model: str, predictor, gamma: Optional[float] = None, holes: Optional[Dict] = None) -> Dict:
    """Every value for one bung picture (see the module docstring) and the annulus check's verdict (annulus_ok,
    annulus_verdict, annulus_reason). dict with the HEADER keys (numbers, '' when not measured) plus annulus / ellipse /
    hub / positive / negative / breached for drawing."""
    out = _measure(img, model, predictor, gamma, holes)
    ok, why = annulusVerdict(out)
    out.update(annulus_ok=ok, annulus_verdict="OK" if ok else "NOT OK", annulus_reason=why)
    return out


def _measure(img: np.ndarray, model: str, predictor, gamma: Optional[float] = None, holes: Optional[Dict] = None) -> Dict:
    import torch
    t0 = time.perf_counter()
    gamma = GAMMA if gamma is None else float(gamma)
    out = {k: "" for k in HEADER}
    out.update(model=model, gamma=gamma, annulus=None, ellipse=None, hub=None, positive=None, negative=None)
    if holes is None:
        holes = findHoles(img, model)
    out["holes_found"] = bool(holes.get("found"))
    if not holes.get("found"):
        out["note"] = f"hub holes not found ({holes.get('reason')})"
        out["seconds"] = round(time.perf_counter() - t0, 2)
        return out
    hx, hy, R = float(holes["cx"]), float(holes["cy"]), float(holes["radius"])
    points = holes.get("points")
    out.update(hub=(hx, hy, R), hub_x=round(hx, 1), hub_y=round(hy, 1), hole_r=round(R, 1))
    pos, neg = positivePrompts(hx, hy, R, points), negativePrompts(hx, hy)
    out.update(positive=pos, negative=neg, prompts=len(pos))
    rgb = CapMaskFinder.applyGamma(cv2.cvtColor(img, cv2.COLOR_BGR2RGB), gamma)
    predictor.set_image(rgb)
    with torch.inference_mode():
        masks, scores, _ = predictor.predict(point_coords=np.vstack([pos, neg]).astype(np.float32),
                                             point_labels=np.r_[np.ones(len(pos)), np.zeros(len(neg))],
                                             multimask_output=False)
    h, w = img.shape[:2]
    yy, xx = np.ogrid[:h, :w]
    circle = (xx - hx) ** 2 + (yy - hy) ** 2 <= R * R
    full = np.asarray(masks[0]).astype(bool) & circle
    # the ring = the mask's parts that hold a positive prompt; parts on the bung's top face (MobileSAM spreads onto it on
    # rusty bungs, A01) stay out of the annulus - they still count as islands
    nc, comp = cv2.connectedComponents(full.astype(np.uint8))
    keep = {int(comp[int(round(y)), int(round(x))]) for x, y in pos
            if 0 <= int(round(y)) < h and 0 <= int(round(x)) < w and comp[int(round(y)), int(round(x))] > 0}
    ann = np.isin(comp, list(keep)) if keep else np.zeros_like(full)
    if not ann.any():
        out["note"] = "annulus mask empty (no mask part on the positive prompts)"
        out["seconds"] = round(time.perf_counter() - t0, 2)
        return out
    out.update(annulus=ann, sam_score=round(float(scores[0]), 3), ann_area=int(ann.sum()))
    runs = ringRuns(hx, hy, R, ann)                       # the annulus check (CHANGES 364)
    degs = np.arange(0.0, 360.0, BREACH_STEP_DEG)
    half = math.degrees(math.asin(min(1.0, (HOLE_RADIUS.get(model, 11.0) + BREACH_HOLE_MARGIN) / R)))
    hAngles = [math.degrees(math.atan2(py - hy, px - hx)) % 360 for px, py in np.asarray(points).reshape(-1, 2)]
    judged = np.array([all(min(abs(a - ha), 360 - abs(a - ha)) > half for ha in hAngles) for a in degs])
    breached = [float(a) for a, r, j in zip(degs, runs, judged) if j and r < BREACH_RUN_MIN]
    jr = np.where(judged, runs, np.inf)
    i = int(np.argmin(jr))
    out.update(ring_runs=runs, ring_min_run=round(float(runs[i]), 1), ring_min_run_angle=float(degs[i]),
               breach_rays=len(breached), breach_angles=angleRanges(breached), breached=breached,
               rays_judged=int(judged.sum()), hole_ray_half_deg=round(half, 1))
    holeAngles = [math.degrees(math.atan2(py - hy, px - hx)) % 360 for px, py in np.asarray(points).reshape(-1, 2)]

    def awayFromHoles(a: float) -> bool:
        return all(min(abs(a - ha), 360 - abs(a - ha)) > HOLE_RAY_DEG for ha in holeAngles)

    # inner edge points: along rays every EDGE_STEP_DEG away from the holes, where the ring ends walking in from R (the
    # cap's "region round H" is not used - on rusty bungs the mask also covers parts of the bung's top face)
    inner = []
    for a in np.arange(0.0, 360.0, EDGE_STEP_DEG):
        if not awayFromHoles(a):
            continue
        wdt = ringWidth(hx, hy, R, ann, math.radians(a))
        if wdt > 0:
            inner.append((hx + (R - wdt) * math.cos(math.radians(a)), hy + (R - wdt) * math.sin(math.radians(a))))
    inner = np.array(inner, dtype=np.float64).reshape(-1, 2)
    out["inner_points"] = len(inner)
    # mask widths, rays away from the holes
    angles = list(range(0, 360, int(WIDTH_STEP_DEG)))
    used = {a: awayFromHoles(a) for a in angles}
    widths = {a: ringWidth(hx, hy, R, ann, math.radians(a)) for a in angles if used[a]}
    if widths:
        ws = np.array(list(widths.values()))
        opp = [abs(widths[a] - widths[(a + 180) % 360]) for a in angles if a < 180 and a in widths and (a + 180) % 360 in widths]
        out.update(w_min=round(float(ws.min()), 1), w_max=round(float(ws.max()), 1), w_mean=round(float(ws.mean()), 2),
                   w_sd=round(float(ws.std()), 2), w_p90=round(float(np.percentile(ws, 90)), 1),
                   w_min_rel=round(float(ws.min()) / max(float(ws.mean()), 1e-6), 3),
                   w_opp_max=round(max(opp), 1) if opp else "", w_opp_mean=round(float(np.mean(opp)), 2) if opp else "",
                   rays_used=len(widths))
    # the cap's way as well (r_*): the region the full mask encloses round H, its touching mask pixels, their ellipse -
    # only when H is not covered (on rusty bungs it often is)
    n, lab = cv2.connectedComponents((~full & circle).astype(np.uint8))
    ix, iy = int(round(hx)), int(round(hy))
    if n >= 2 and lab[iy, ix] != 0:
        rfit = CapAnnulus.maxInliersEllipse(CapAnnulus.innerEdgePoints(full, lab == lab[iy, ix]), INNER_TOLERANCE,
                                            INNER_TRIES)
        if rfit is not None:
            re_ = rfit["e"]
            out.update(r_dx=round(re_[0] - hx, 2), r_dy=round(re_[1] - hy, 2),
                       r_offset=round(math.hypot(re_[0] - hx, re_[1] - hy), 2),
                       r_score=round(CapAnnulus.diameterScore(hx, hy, R, re_)[0], 3), r_axis_ratio=round(re_[3] / re_[2], 4))
    fit = CapAnnulus.maxInliersEllipse(inner, INNER_TOLERANCE, INNER_TRIES)
    if fit is None:
        out["note"] = "no inner ellipse (too few inner edge points)"
        out["seconds"] = round(time.perf_counter() - t0, 2)
        return out
    e = fit["e"]
    score, ratios, _ = CapAnnulus.diameterScore(hx, hy, R, e)
    ew = []
    for a in angles:
        d = CapAnnulus.rayToEllipse(hx, hy, math.radians(a), e)
        ew.append(max(R - d, 0.0) if d is not None else 0.0)
    half = len(ew) // 2
    yy2, xx2 = np.mgrid[:h, :w]
    c, s_ = math.cos(math.radians(e[4])), math.sin(math.radians(e[4]))
    u, v = c * (xx2 - e[0]) + s_ * (yy2 - e[1]), -s_ * (xx2 - e[0]) + c * (yy2 - e[1])
    m = INNER_TOLERANCE + 1.0
    inside = (u / max(e[2] - m, 1)) ** 2 + (v / max(e[3] - m, 1)) ** 2 < 1.0
    out.update(ellipse=e, ell_cx=round(e[0], 1), ell_cy=round(e[1], 1), ell_a=round(e[2], 1), ell_b=round(e[3], 1),
               ell_angle=round(e[4], 1), dx=round(e[0] - hx, 2), dy=round(e[1] - hy, 2),
               offset=round(math.hypot(e[0] - hx, e[1] - hy), 2), score=round(score, 3), max_ratio=round(max(ratios), 3),
               axis_ratio=round(e[3] / e[2], 4), inliers=fit["inliers"], inlier_share=round(fit["share"], 3),
               islands=int((full & inside).sum()),
               e_min=round(min(ew), 1), e_max=round(max(ew), 1), e_mean=round(float(np.mean(ew)), 2),
               e_opp_max=round(max(abs(ew[i] - ew[i + half]) for i in range(half)), 1))
    out["seconds"] = round(time.perf_counter() - t0, 2)
    return out


def line(name: str, v: Dict) -> str:
    """One terminal line, key=value, for Uddi to send back."""
    keys = ["holes_found", "hub_x", "hub_y", "hole_r", "prompts", "sam_score", "ann_area", "inner_points", "ell_cx",
            "ell_cy", "ell_a", "ell_b", "ell_angle"] + list(VALUE_KEYS) + ["rays_used", "gamma", "seconds"]
    return (f"BUNGANNULUS file={name} model={v.get('model')} label={v.get('label', '')!r} check={v.get('check_verdict', '')!r} "
            f"annulus={v.get('annulus_verdict', '')!r} final={v.get('final_verdict', '')!r} "
            f"ring_min_run={v.get('ring_min_run', '')} at={v.get('ring_min_run_angle', '')} "
            f"breach_rays={v.get('breach_rays', '')} breach={v.get('breach_angles', '')!r} "
            + " ".join(f"{k}={v.get(k, '')}" for k in keys) + f" note={v.get('note', '')!r}")


def draw(image: np.ndarray, v: Dict) -> np.ndarray:
    """Outlines only (no values): the hole circle (blue, thin) and the prompts (positive cyan, negative red) whenever the
    hub's holes were found - so a picture shows the check ran even without a ring; the ring's edges green (complete) /
    red (broken, too small), the inner ellipse magenta, and red marks across the band where the ring is breached."""
    out = image.copy()
    if v.get("hub") is not None:
        hx, hy, R = v["hub"]
        cv2.circle(out, (int(round(hx)), int(round(hy))), int(round(R)), (255, 128, 0), 1)
        cv2.drawMarker(out, (int(round(hx)), int(round(hy))), (255, 128, 0), cv2.MARKER_CROSS, 16, 2)
    for key, colour in (("positive", (255, 255, 0)), ("negative", (0, 0, 255))):
        if v.get(key) is not None:
            for x, y in v[key]:
                cv2.circle(out, (int(round(x)), int(round(y))), 3, colour, -1)
    if v.get("annulus") is not None:                  # the ring: green complete, red broken / not present
        cs, _ = cv2.findContours(v["annulus"].astype(np.uint8) * 255, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
        cv2.drawContours(out, cs, -1, (0, 200, 0) if v.get("annulus_ok") else (0, 0, 255), 2)
    if v.get("ellipse") is not None:
        cv2.drawContours(out, [CapMaskFinder.ellipseContour(v["ellipse"])], -1, (255, 0, 255), 2)
    if v.get("hub") is not None and v.get("breached"):  # where the ring is breached: red marks across the band
        hx, hy, R = v["hub"]
        for a in v["breached"]:
            c, s_ = math.cos(math.radians(a)), math.sin(math.radians(a))
            cv2.line(out, (int(round(hx + (R - BREACH_BAND) * c)), int(round(hy + (R - BREACH_BAND) * s_))),
                     (int(round(hx + (R + 6) * c)), int(round(hy + (R + 6) * s_))), (0, 0, 255), 2)
    return out


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def finish(rows: List[Dict]) -> None:
    """off_ok_mean: each picture's (dx, dy) distance from the mean of the OK-labelled pictures' (dx, dy)."""
    ok = [(_num(r["dx"]), _num(r["dy"])) for r in rows if r.get("label") == "OK" and _num(r.get("dx")) is not None]
    if not ok:
        return
    mx, my = float(np.mean([p[0] for p in ok])), float(np.mean([p[1] for p in ok]))
    for r in rows:
        if _num(r.get("dx")) is not None:
            r["off_ok_mean"] = round(math.hypot(_num(r["dx"]) - mx, _num(r["dy"]) - my), 2)


def summaryLines(rows: List[Dict]) -> List[str]:
    """Per value: OK range, NOT OK range, and a limit midway where they separate (labelled pictures only)."""
    finish(rows)
    labelled = [r for r in rows if r.get("label") in ("OK", "NOT OK")]
    if not labelled:
        return []
    okN = sum(r["label"] == "OK" for r in labelled)
    out = [f"BUNG ANNULUS SUMMARY: {okN} OK / {len(labelled) - okN} NOT OK labelled pictures "
           f"({sum(r['label'] == 'OK' and r.get('ell_cx') == '' for r in labelled)} OK / "
           f"{sum(r['label'] == 'NOT OK' and r.get('ell_cx') == '' for r in labelled)} NOT OK without values)"]
    for title, key in (("annulus check", "annulus_verdict"), ("final (production + annulus)", "final_verdict")):
        if any(r.get(key) for r in labelled):
            okOK = sum(r["label"] == "OK" and r.get(key) == "OK" for r in labelled)
            badNOT = sum(r["label"] == "NOT OK" and r.get(key) == "NOT OK" for r in labelled)
            out.append(f"  {title}: OK-labelled judged OK {okOK}/{okN}, NOT OK-labelled judged NOT OK {badNOT}/"
                       f"{len(labelled) - okN}; wrong: " + (", ".join(f"{r['file']} ({r['label']} -> {r.get(key)})"
                                                                      for r in labelled if r.get(key) and r.get(key) != r["label"]) or "none"))
    oks = [r for r in labelled if r["label"] == "OK"]
    if oks and _num(oks[0].get("dx")) is not None:
        out.append(f"  OK mean (dx, dy) = ({np.mean([_num(r['dx']) for r in oks if _num(r['dx']) is not None]):+.2f}, "
                   f"{np.mean([_num(r['dy']) for r in oks if _num(r['dy']) is not None]):+.2f})")
    for key in list(VALUE_KEYS) + ["off_ok_mean"]:
        a = sorted(x for x in (_num(r.get(key)) for r in labelled if r["label"] == "OK") if x is not None)
        b = sorted(x for x in (_num(r.get(key)) for r in labelled if r["label"] == "NOT OK") if x is not None)
        if not a or not b:
            continue
        if a[-1] < b[0]:
            sep = f"separates: NOT OK above {(a[-1] + b[0]) / 2:.4g} (gap {b[0] - a[-1]:.4g})"
        elif b[-1] < a[0]:
            sep = f"separates: NOT OK below {(b[-1] + a[0]) / 2:.4g} (gap {a[0] - b[-1]:.4g})"
        else:
            hi = sum(x > a[-1] for x in b)
            lo = sum(x < a[0] for x in b)
            sep = f"overlap; NOT OK outside the OK range: {hi} above, {lo} below of {len(b)}"
        out.append(f"  {key:13s} OK {a[0]:.4g} - {a[-1]:.4g}   NOT OK {b[0]:.4g} - {b[-1]:.4g}   {sep}")
    return out


def writeCsv(path, rows: List[Dict]) -> None:
    finish(rows)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=HEADER, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in HEADER})
