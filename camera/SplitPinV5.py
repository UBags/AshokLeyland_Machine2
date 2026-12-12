"""
SplitPinV5 - the split pin and washer check (state 20) as Study_SplitPin_Steps_NoColour_v5 makes it (CHANGES 459,
Uddi 2026-12-11: "the principles implemented in v5 faithfully reproduced in production").

Production copy of test/machine2_dryrun/Study_SplitPin_Steps_NoColour_v5.py (v4 of CHANGES 443 - 455 + v1's head oval
when no head mask is found, CHANGES 456, + the three gammas' washer masks agreeing, CHANGES 457), function by function and
value by value. v5's own functions are here; those it calls in v3, v2, Study_Washer_SAM, _legs_length and _legs_profile are
in camera/SplitPinV3.py, SplitPinV2.py, SplitPinWasherSAM.py, SplitPinLegsLength.py and SplitPinLegsProfile.py.
The study's stand-ins become arguments: v2's geometry gets the washer outline (the study stands in for
Study_Washer_SAM.processPicture), v3's hit-miss is v5's stand-in (the spots cleared by connected components).

Differences from the study, by decision (CHANGES 459):
 - The disc MobileSAM sees (r 250) is centred on this cycle's hub-check centre (ImageProcessor.hubCentre, checkHub()),
   rounded to the pixel, not on (644, 342). No hub-check centre -> NOT OK (Uddi 2026-12-11: "the hub centre is passed
   down; so use it"). The hub holes not found in the gamma-2.0 masks -> that centre (+ the washer's hub offset), as v5
   uses its disc centre.
 - The three model sets (own MobileSAM + predictor, own YOLO, own CUDA stream each) come from ModelManager.getModelSets,
   run by ModelManager.runParallel (v5's samStage threads and its out-of-memory re-run, CHANGES 450).
 - The GPU cap is ModelManager's models.gpu.memory.fraction (0.9 in production, Uddi; v5 0.8), for the whole worker.
 - The side (LH / RH / auto) comes from the QR code, as --side in the study.
 - The same float precision as the study: matrix products without TF32 during the check (ModelManager.load_models
   switches TF32 on for the worker's other checks; it is switched back afterwards).
 - Pictures and text: the production picture (markedPicture, outlines only); the GPU readings of v5's TIMING DETAIL
   (nvidia-smi) are not taken.

 (1) MobileSAM + YOLO as SAMSegmentation_v0.996 on the disc r 250 round the hub centre - bg norm 40 x 40, Final Bilateral,
     Grid+, conf 0.02, IoU 0.5, masks 50 - 10000 px - on three pictures, gamma 0.75, 1.0 and 2.0, each on its own model
     set in its own thread; boxes decoded 16 a call (the last call padded);
 (2) the hub holes from the gamma-2.0 masks (checkHub()'s grouping and set filters, FindHubHoles' holes / bolts rules);
 (3) from that centre (+ the washer's hub offset), each gamma's washer mask (radius / centre / area limits; the masks of
     the gammas must agree within 2 px); the outer profile from them, then v2's profile steps and the inner profile;
 (4) the washer centre; (5) every gamma's masks in the disc r 80 round it, the washer's out; (6) unique masks;
 (7) the pin head by v3's rules (both sides tried when the side is not known), else v1's head oval;
 (8) the ring from the outer profile (+ 1 px) out to r 60: Otsu, open, spots <= 11 px cleared; the legs; the points in the
     head cross-verify it;
 (9) region X opposite the head: any leg pixel in it -> NOT OK.
OK = head confirmed, cross-verified, and no leg in region X.
"""
import time
import traceback

import cv2
import numpy as np
from camera.VisionConfig import vBool, vFloat, vInt, vTuple

import camera.SplitPinV2 as V2
import camera.SplitPinV3 as V3
import camera.SplitPinWasherSAM as S
from logutils.Logger import MessageType
from logutils.SlaveLoggers import logBoth

SAM_R = vInt("vision.splitpinandwasher.v5.disc.r", 250)                                # (1) the disc MobileSAM sees (SAMSegmentation_v0.996's OutR), round the hub centre
GAMMAS4 = vTuple("vision.splitpinandwasher.v5.gammas", (0.75, 1.0, 2.0))                 # (1) one per model set; 255 (v / 255) ^ (1 / gamma): 2.0 brighter
BG_TILE4 = vInt("vision.splitpinandwasher.v5.bg.tile", 40)                              # (1) background normalisation sx = sy
FINAL_BILATERAL = vTuple("vision.splitpinandwasher.v5.final.bilateral", (15, 30, 40))             # (1) SAMSegmentation's "Final Bilateral" (d, sigmaColor, sigmaSpace)
CONF4 = vFloat("vision.splitpinandwasher.v5.yolo.conf", 0.02)                               # (1) YOLO conf
IOU4 = vFloat("vision.splitpinandwasher.v5.yolo.iou", 0.50)                                # (1) YOLO IoU
AREA_MIN4 = vInt("vision.splitpinandwasher.v5.mask.area.min", 50)                             # (1) masks kept by area, px
AREA_MAX4 = vInt("vision.splitpinandwasher.v5.mask.area.max", 10000)
GRID_PER_SIDE = vInt("vision.splitpinandwasher.v5.grid.per.side", 32)                         # (1) the generator's grid (8 x 8 points used) when the boxes give under 5 masks
HOLES_GAMMA = vFloat("vision.splitpinandwasher.v5.holes.gamma", 2.0)                          # (2) the hub holes from this gamma's masks
DUP_IOU4 = vFloat("vision.splitpinandwasher.v5.unique.same.iou", 0.85)                            # (6) the same object: IoU above this
SUBSET_IN = vFloat("vision.splitpinandwasher.v5.unique.subset.in", 0.90)                           # (6) a part of a kept mask: at least this share of it inside the kept one ...
SUBSET_RATIO = vFloat("vision.splitpinandwasher.v5.unique.subset.ratio", 0.50)                        # (6) ... and at least this share of the kept one's area (smaller parts stay)
DISC_R4 = vInt("vision.splitpinandwasher.v5.unique.disc.r", 80)                               # (5) the disc round the washer centre the masks are looked at in
INSIDE_MIN = vFloat("vision.splitpinandwasher.v5.unique.inside.min", 0.50)                          # (5) a mask counts when at least this share of it lies in that disc
LEG_MATCH = vFloat("vision.splitpinandwasher.v5.leg.match", 0.60)                           # (8) a leg mask: at least this share of its outer profile in the ring is legs
WASHER_R_TOL = vFloat("vision.splitpinandwasher.v5.washer.r.tol", 8.0)                         # (2) the washer mask's circle radius within this of v2's washer radius
WASHER_CENTRE_TOL = vFloat("vision.splitpinandwasher.v5.washer.centre.tol", 20.0)                   # (2) ... its centre within this of the expected washer centre
CAND_INNER_SHARE = vFloat("vision.splitpinandwasher.v5.cand.inner.share", 0.50)                    # (3) ... at most this share of it inside the inner profile
CAND_WASHER_SHARE = vFloat("vision.splitpinandwasher.v5.cand.washer.share", 0.25)                   # (3) ... covering at most this share of the washer (else it is the washer)
PEPPER_MAX4 = vInt("vision.splitpinandwasher.v5.ring.pepper.max", 11)                           # (4) black spots of up to this many px cleared (Uddi: "raise it to 11")
CROSS_REQUIRED = ("yes", "no")             # (4) OK needs a black piece's point inside the head's outer profile
CROSS_REQUIRED_ON = "yes"                  # CROSS_REQUIRED[0]: required
PARALLEL = vBool("vision.splitpinandwasher.v5.parallel", True)                            # v5's PAR_MODES[0]: 3 model sets in parallel (False: 1 model set, one gamma after another)
BATCHED = vBool("vision.splitpinandwasher.v5.batched", True)                             # v5's CALL_MODES[0]: batched, one call for all boxes / points (False: one by one, as v3)
OWN_STREAMS = vBool("vision.splitpinandwasher.v5.own.streams", True)                         # v5's STREAM_MODES[0]: own CUDA stream per thread (False: the shared default stream)
BOX_BATCH = vInt("vision.splitpinandwasher.v5.box.batch", 16)                             # CHANGES 449 (b): boxes decoded this many a call (the last call padded)
WASHER_AREA = vTuple("vision.splitpinandwasher.v5.washer.area", (0.4, 1.6))                   # CHANGES 448 (d): a washer mask's area within these times pi Rw^2 (ring ~0.65, disc ~1.1)
X_PAST = vInt("vision.splitpinandwasher.v5.x.past", 5)                                 # CHANGES 451 (a): E this many px beyond the scallop outline, opposite the head
X_ARC_DEG = vInt("vision.splitpinandwasher.v5.x.arc.deg", 45)                             # (b) E1 / E2: the outline (pushed out X_PAST) traced this far either side of E
X_EDGE_DEG = vInt("vision.splitpinandwasher.v5.x.edge.deg", 95)                            # (b) the lines from E1 / E2 at this angle to direction 1 (head -> washer centre)
X_BILATERAL = vTuple("vision.splitpinandwasher.v5.x.bilateral", (5, 50, 75))                  # (c) bilateral (d, sigmaColor, sigmaSpace) before Otsu in the ring
X_PEPPER = vInt("vision.splitpinandwasher.v5.x.pepper", 9)                               # CHANGES 453: black spots of up to this many px cleared - only those not touching
                                           # the ring's border (the legs and the head touch it and are never cleared)
WASHER_SHARE_MIN = vFloat("vision.splitpinandwasher.v5.washer.share.min", 0.60)                    # CHANGES 457: a washer mask counts when this share of its outline is on its circle ...
WASHER_AGREE_PX = vFloat("vision.splitpinandwasher.v5.washer.agree.px", 2.0)                      # ... and the masks kept agree within this (radius and centre); see washerStage
FALLBACK_ON = ("yes", "no")                # CHANGES 456: v1's head oval when v4's rules find no head
FALLBACK_ON_VALUE = "yes"                  # FALLBACK_ON[0]: on
LEGS_SINGLE_VALUE = "both ends judged"     # v3's LEGS_SINGLE[1] (v5's default)

# the production picture (BGR) - outlines only, no values (CLAUDE.md section 5)
WASHER_COLOUR = (0, 100, 0)                # dark green
HEAD_COLOUR = (0, 200, 0)                  # green - the head is always green (CHANGES 467; dark blue outline before)
HEAD_ALPHA = 0.55                          # the head's mask painted over the picture (CHANGES 467)
LEGS_COLOUR = (0, 0, 255)                  # red - the legs of a NOT OK picture
LEGS_OK_COLOUR = (0, 200, 0)               # green - the legs of an OK picture (CHANGES 467)
LEGS_ALPHA = 0.55
LINE_COLOUR = (0, 220, 220)                # direction 1, the head -> washer centre -> E (yellow)
GREEN = (0, 200, 0)
RED = (0, 0, 255)
LINE_PX = 2

OPTIONS = V3.OPTIONS                       # one dict: v3's head rules read it too


def currentDefaults() -> dict:
    """v5's DEFAULTS: v3's with v5's values, from the values now in force (a key re-read live is used at the next check)."""
    d = V3.currentDefaults()
    d.update(pepperMax=PEPPER_MAX4, yoloConf=CONF4, yoloIou=IOU4, areaMin=AREA_MIN4, areaMax=AREA_MAX4,
             pointsPerSide=GRID_PER_SIDE, dupIou=DUP_IOU4, subsetIn=SUBSET_IN, subsetRatio=SUBSET_RATIO, discR=DISC_R4,
             insideMin=INSIDE_MIN, legMatch=LEG_MATCH, crossRequired=CROSS_REQUIRED_ON,
             xPast=X_PAST, xPepper=X_PEPPER, legsSingle=LEGS_SINGLE_VALUE, fallbackOn=FALLBACK_ON_VALUE,
             washerShareMin=WASHER_SHARE_MIN, washerAgree=WASHER_AGREE_PX, xArc=X_ARC_DEG, xEdge=X_EDGE_DEG)
    return d


DEFAULTS = currentDefaults()
OPTIONS.clear()
OPTIONS.update(DEFAULTS)
_LOG_SOURCE = "camera.SplitPinV5"


def log(message, level='logInfo', kind=MessageType.GENERAL):
    logBoth(level, _LOG_SOURCE, message, kind)


# ---------------------------------------------------------------------------------------------------- (1) masks
# ---------------------------------------------------------------------------------------------------- (1) masks
def samPictures(im, centre):
    """im (BGR 1280 x 720), centre (x, y) of the disc (the hub centre, whole px) -> dict(centre, origin (x, y) of the
    disc's crop, disc mask, bg, pictures {gamma: RGB}) - as SAMSegmentation_v0.996: the disc (outside 0), background
    normalisation, gamma, grey, final bilateral, RGB."""
    from utils.ImageNormalisationWithMask import extract_annular_region, pixBackgroundNorm_masked
    rgb = cv2.cvtColor(im, cv2.COLOR_BGR2RGB)
    ann, annMask = extract_annular_region(rgb, center=centre, outer_radius=SAM_R, inner_radius=0, fill_color=0)
    ox, oy = max(0, centre[0] - SAM_R), max(0, centre[1] - SAM_R)
    bg = pixBackgroundNorm_masked(ann, annMask.astype(bool), sx=BG_TILE4, sy=BG_TILE4)
    bg = np.clip(bg, 0, 255).astype(np.uint8)
    if bg.ndim == 3:
        bg = cv2.cvtColor(bg, cv2.COLOR_RGB2GRAY)
    pics = {}
    for g in GAMMAS4:
        lut = np.array([((i / 255.0) ** (1.0 / g)) * 255 for i in range(256)], dtype=np.uint8)
        d, sc, ss = FINAL_BILATERAL
        pics[g] = cv2.cvtColor(cv2.bilateralFilter(lut[bg], d=d, sigmaColor=sc, sigmaSpace=ss), cv2.COLOR_GRAY2RGB)
    return dict(centre=centre, origin=(ox, oy), disc=annMask.astype(bool), bg=bg, pics=pics)


def _overlaps(new, kept):
    """As MobileSAMv2AutomaticMaskGenerator._overlaps_existing: IoU > 0.5 with any kept mask."""
    na = new.sum()
    if na == 0:
        return True
    for m in kept:
        e = m["segmentation"]
        inter = (new & e).sum()
        if inter / (na + e.sum() - inter + 1e-6) > 0.5:
            return True
    return False


def generate(mset, rgb, batched=True):
    """MobileSAMv2AutomaticMaskGenerator.generate (camera/HubAndBearingSegmenter) with the same rules: YOLO boxes ->
    one mask each (multimask off), kept by area; under 5 masks -> grid points (points_per_side 32, every 4th = 8 x 8),
    the best of 3 masks each, kept by area and when not overlapping a kept mask by IoU > 0.5. batched: every box / point
    of the picture in one predict_torch call. Returns (masks, timing dict)."""
    import torch
    pred, yolo = mset["pred"], mset["yolo"]
    lo, hi = int(OPTIONS["areaMin"]), int(OPTIONS["areaMax"])
    tm = {}
    cuda = mset["device"] == "cuda"
    import contextlib
    own = cuda and mset.get("stream") is not None and OWN_STREAMS
    # CHANGES 447: each part timed to its end on the GPU; CHANGES 448 (a): on the thread's own stream, synchronised alone
    # (the default stream is shared by the three threads: synchronising it waited for the others' work too)
    sync = (lambda: mset["stream"].synchronize()) if own else ((lambda: torch.cuda.synchronize()) if cuda else (lambda: None))
    ctx = torch.cuda.stream(mset["stream"]) if own else contextlib.nullcontext()
    tm["stream"] = "own" if own else ("shared" if cuda else "cpu")
    with torch.inference_mode(), ctx:
        t0 = time.perf_counter()
        tm["start"] = t0
        pred.set_image(rgb)
        sync()
        tm["embed"] = time.perf_counter() - t0
        t1 = time.perf_counter()
        boxes = np.zeros((0, 4))
        if yolo is not None:
            r = yolo.predict(rgb, conf=float(OPTIONS["yoloConf"]), iou=float(OPTIONS["yoloIou"]), verbose=False)
            if len(r) and r[0].boxes is not None:
                boxes = r[0].boxes.xyxy.cpu().numpy()
        tm["yolo"] = time.perf_counter() - t1
        t2 = time.perf_counter()
        masks = []
        if len(boxes):
            if batched:
                # CHANGES 449 (b): BOX_BATCH boxes a call, the last call padded with copies of its last box (dropped after),
                # so every call has the same tensor sizes - PyTorch's cache reuses its blocks instead of reserving bigger
                # ones for a picture with more boxes (on the 4 GB laptop GPU that spilled into system memory); the areas
                # measured on the GPU, only the masks in the area range copied to the processor
                tb = pred.transform.apply_boxes_torch(torch.as_tensor(boxes, dtype=torch.float, device=pred.device), pred.original_size)
                nb = len(tb)
                keepM, keepS, areasAll = [], [], []
                tDec = tCpu = 0.0
                for b0 in range(0, nb, BOX_BATCH):
                    chunk = tb[b0:b0 + BOX_BATCH]
                    real = len(chunk)
                    if real < BOX_BATCH:
                        chunk = torch.cat([chunk, chunk[-1:].expand(BOX_BATCH - real, -1)], 0)
                    td = time.perf_counter()
                    m_, s_, _ = pred.predict_torch(None, None, boxes=chunk, multimask_output=False)
                    m_, s_ = m_[:real, 0], s_[:real, 0]
                    a_ = m_.flatten(1).sum(dim=1)
                    inR = (a_ >= lo) & (a_ <= hi)
                    sync()
                    tDec += time.perf_counter() - td
                    tc_ = time.perf_counter()
                    areasAll += a_.cpu().tolist()
                    if bool(inR.any()):
                        keepM.append(m_[inR].cpu().numpy())
                        keepS.append(s_[inR].cpu().numpy())
                    tCpu += time.perf_counter() - tc_
                    del m_, s_, a_, inR
                tm["boxDecode"], tm["boxToCpu"] = tDec, tCpu
                tA = time.perf_counter()
                for mm, ss in zip(keepM, keepS):
                    for m, s in zip(mm, ss):
                        masks.append(dict(segmentation=m, area=int(m.sum()), predicted_iou=float(s), how="box"))
                tm["boxAreas"] = time.perf_counter() - tA
                tm["boxSmall"] = sum(a < lo for a in areasAll)
                tm["boxLarge"] = sum(a > hi for a in areasAll)
                tm["boxCalls"] = (nb + BOX_BATCH - 1) // BOX_BATCH
            else:
                out = [pred.predict(point_coords=None, point_labels=None, box=np.asarray(b), multimask_output=False) for b in boxes]
                ms, sc = np.array([o[0][0] for o in out]), np.array([o[1][0] for o in out])
                tA = time.perf_counter()
                areas = []
                for b, m, s in zip(boxes, ms, sc):
                    a = int(m.sum())
                    areas.append(a)
                    if lo <= a <= hi:
                        masks.append(dict(segmentation=m, area=a, predicted_iou=float(s), how="box"))
                tm["boxAreas"] = time.perf_counter() - tA
                tm["boxSmall"] = sum(a < lo for a in areas)
                tm["boxLarge"] = sum(a > hi for a in areas)
        tm["boxes"] = time.perf_counter() - t2
        tm["nBoxes"] = len(boxes)
        t3 = time.perf_counter()
        if len(masks) < 5:
            h, w = rgb.shape[:2]
            n = int(OPTIONS["pointsPerSide"])
            px, py = np.linspace(0, w, n + 2)[1:-1], np.linspace(0, h, n + 2)[1:-1]
            step = max(1, n // 8)
            pts = np.array([(x, y) for y in py[::step] for x in px[::step]], float)
            if batched:
                tc = pred.transform.apply_coords_torch(torch.as_tensor(pts[:, None, :], dtype=torch.float, device=pred.device), pred.original_size)
                tl = torch.ones((len(pts), 1), dtype=torch.int, device=pred.device)
                best = []
                for c0 in range(0, len(pts), 32):           # 32 points a call (memory: 3 masks of the picture's size each)
                    ms, sc, _ = pred.predict_torch(tc[c0:c0 + 32], tl[c0:c0 + 32], multimask_output=True)
                    k = sc.argmax(dim=1)
                    idx = torch.arange(len(k), device=k.device)
                    best += list(zip(ms[idx, k].cpu().numpy(), sc[idx, k].cpu().numpy()))
            else:
                best = []
                for p in pts:
                    ms, sc, _ = pred.predict(point_coords=np.array([p]), point_labels=np.array([1]), multimask_output=True)
                    k = int(np.argmax(sc))
                    best.append((ms[k], sc[k]))
            for m, s in best:
                a = int(m.sum())
                if lo <= a <= hi and not _overlaps(m, masks):
                    masks.append(dict(segmentation=m, area=a, predicted_iou=float(s), how="grid"))
            tm["nGrid"] = len(pts)
            tm["gridKept"] = sum(m["how"] == "grid" for m in masks)
        sync()
        tm["grid"] = time.perf_counter() - t3
        tm["total"] = time.perf_counter() - t0
        tm["end"] = time.perf_counter()
    return masks, tm


def samStage(im, centre):
    """(1) the three gammas' masks (in parallel: one model set each, a thread each; or one set in turn) -
    ModelManager.runParallel: every thread finished before anything is judged; a gamma whose thread ran out of GPU memory
    is run again on the first set once the others are done and PyTorch's cache is given back (v5, CHANGES 450 (a))."""
    from camera.ModelManager import ModelManager
    tp = time.perf_counter()
    sp = samPictures(im, centre)
    tPrep = time.perf_counter() - tp
    batched = BATCHED
    t0 = time.perf_counter()
    results, sp["oom"] = ModelManager.get_instance().runParallel(
        lambda mset, g: generate(mset, sp["pics"][g], batched), list(GAMMAS4), parallel=PARALLEL)
    if sp["oom"]:
        log(f"   {sp['oom']}", 'logWarning', MessageType.RISK)
    res = dict(zip(GAMMAS4, results))
    for g in GAMMAS4:                       # CHANGES 447: when each thread started / ended after the stage began
        res[g][1]["from"], res[g][1]["to"] = res[g][1]["start"] - t0, res[g][1]["end"] - t0
    sp.update(perGamma={g: res[g][0] for g in GAMMAS4}, timing={g: res[g][1] for g in GAMMAS4}, tSam=time.perf_counter() - t0,
              tPrep=tPrep)
    return sp


# -------------------------------------------------------------------------------------------- (2) hub holes
# ---------------------------------------------------------------------------------------------------- (2) hub holes
class _Disc:
    """Stands in for HubAndBearingSegmenter in its mask-grouping methods: the disc crop's centre is (r, r)."""
    annular_outer_radius = SAM_R


def holesStage(sp, model):
    """(2) checkHub()'s steps on the gamma-2.0 masks (as FindHubHoles._candidateSets after the generator: shape class,
    area ratio, circles / ellipses only, groups by distance then size, small groups out, centre envelope, sets of the
    model's count passing the equidistant and equal-angle filters), the best set of each group; the holes = the set with
    a circle of HOLES_CIRCLE_RADIUS and total area <= the model's limit (the smallest area); else the bolts' set (circle
    of BOLTS_CIRCLE_RADIUS) + the bolts-to-holes offset. Full-picture coordinates."""
    import camera.HubAndBearingSegmenter as H
    from camera.FindHubHoles import FindHubHoles as F
    seg = H.HubAndBearingSegmenter
    disc = _Disc()
    n = F.holeCount(model)
    ox, oy = sp["origin"]
    masks = [dict(segmentation=m["segmentation"], area=m["area"]) for m in sp["perGamma"][HOLES_GAMMA]]
    out = dict(found=False, reason="", sets=[], masks=masks, n=n)
    for m in masks:
        m["shape_info"] = seg._classify_mask_shape(disc, m["segmentation"])
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        ms = H.filter_valid_shapes_only(H.filter_masks_by_area_ratio(masks))
        if not ms:
            out["reason"] = "no round mask"
            return out
        groups = seg._subgroup_by_size(disc, ms, seg._group_by_distance_from_center(disc, ms))
        groups = H.filter_small_groups(groups, min_size=3)
        groups = H.filter_subgroups_by_center_envelope(ms, groups, SAM_R, SAM_R)
        passed = []
        for gid, idx in groups.items():
            if len(idx) < 4:
                continue
            cands = H._generate_all_polygon_candidates(ms, idx, SAM_R, SAM_R, K=4)
            if len(idx) >= 5:
                cands += H._generate_all_polygon_candidates(ms, idx, SAM_R, SAM_R, K=5)
            for c in cands:
                c["group_id"] = gid
            eq = H._filter_by_equidistant(cands, H.EQUISPACING_STRICT_TOLERANCE) or \
                H._filter_by_equidistant(cands, H.EQUISPACING_RELAXED_TOLERANCE)
            passed += H._filter_by_equal_angles(eq, H.HUB_EQUAL_ANGLE_TOLERANCE)
    ours = [c for c in passed if c["K"] == n]
    if not ours:
        out["reason"] = f"no set of {n} round masks equally spaced round the disc centre (of {len(ms)} round masks)"
        return out
    best = {}
    for c in ours:
        if c["group_id"] not in best or c["distance_variance"] < best[c["group_id"]]["distance_variance"]:
            best[c["group_id"]] = c
    sets = []
    for c in sorted(best.values(), key=lambda c: c["distance_variance"])[:max(1, int(F.CANDIDATES_MAX))]:
        pts = [(float(ms[i]["shape_info"]["center"][0]) + ox, float(ms[i]["shape_info"]["center"][1]) + oy) for i in c["indices"]]
        cx, cy, r, spread, gap = F._circleOf(pts)
        sets.append(dict(area=float(sum(ms[i]["area"] for i in c["indices"])), cx=cx, cy=cy, radius=r, spread=spread,
                         gap=gap, points=pts, idx=list(c["indices"])))
    out["sets"], out["round"] = sets, ms
    lo, hi = (float(v) for v in F.HOLES_CIRCLE_RADIUS)
    amax = float(F.HOLES_AREA_MAX_DOSTPLUS if model == "DOSTPLUS" else F.HOLES_AREA_MAX_DOST)
    holes = sorted([s for s in sets if lo <= s["radius"] <= hi and s["area"] <= amax], key=lambda s: s["area"])
    if holes:
        out.update(found=True, kind="holes", chosen=holes[0], cx=holes[0]["cx"], cy=holes[0]["cy"])
        return out
    blo, bhi = (float(v) for v in F.BOLTS_CIRCLE_RADIUS)
    bolts = [s for s in sets if blo <= s["radius"] <= bhi]
    if bolts:
        dx, dy = (float(v) for v in (F.SAM_SEED_BOLTS_OFFSET_DOSTPLUS if model == "DOSTPLUS" else F.SAM_SEED_BOLTS_OFFSET_DOST))
        out.update(found=True, kind="bolts", chosen=bolts[0], cx=bolts[0]["cx"] + dx, cy=bolts[0]["cy"] + dy)
        return out
    out["reason"] = "sets (area, r): " + ", ".join(f"({s['area']:.0f}, {s['radius']:.1f})" for s in sets) + " - neither holes nor bolts"
    return out


# ------------------------------------------------------------------------------------------------ (3) washer
# ---------------------------------------------------------------------------------------------------- (3) washer
def ransacCircleFast(xs, ys, tol=1.5, tries=300, seed=0):
    """CHANGES 448 (d): Study_Washer_SAM.ransacCircle vectorised - the same random triples (the same generator, seed and
    draws), each triple's circle in closed form (= circleFit through 3 points), the inliers of all tries at once, the
    first try with most inliers kept, the final least-squares circle on its inliers (circleFit). Same result."""
    n = len(xs)
    if n < 10:
        return None
    rng = np.random.default_rng(seed)
    tri = np.array([rng.choice(n, 3, replace=False) for _ in range(tries)])
    x1, x2, x3 = xs[tri[:, 0]], xs[tri[:, 1]], xs[tri[:, 2]]
    y1, y2, y3 = ys[tri[:, 0]], ys[tri[:, 1]], ys[tri[:, 2]]
    d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    ok = np.abs(d) > 1e-9
    d = np.where(ok, d, 1.0)
    s1, s2, s3 = x1 ** 2 + y1 ** 2, x2 ** 2 + y2 ** 2, x3 ** 2 + y3 ** 2
    cx = (s1 * (y2 - y3) + s2 * (y3 - y1) + s3 * (y1 - y2)) / d
    cy = (s1 * (x3 - x2) + s2 * (x1 - x3) + s3 * (x2 - x1)) / d
    r = np.hypot(x1 - cx, y1 - cy)
    ok &= (r > 5) & (r < 80)
    if not ok.any():
        return None
    inl = np.abs(np.hypot(xs[None, :] - cx[:, None], ys[None, :] - cy[:, None]) - r[:, None]) <= tol
    cnt = np.where(ok, inl.sum(axis=1), -1)
    k = int(np.argmax(cnt))                         # the first try with the most inliers (as ransacCircle's strict >)
    fx, fy, fr, sd = S.circleFit(xs[inl[k]], ys[inl[k]])
    return fx, fy, fr, sd, int(cnt[k]) / n


def washerStage(sp, model, hub):
    """(3) in each gamma's masks, the washer's: the outer contour's RANSAC circle of v2's washer radius (+- WASHER_R_TOL)
    centred within WASHER_CENTRE_TOL of the hub centre + the washer's hub offset; per gamma the one with most of its
    outline on the circle. Disc-crop coordinates."""
    from camera.CheckSplitPinAndWasher import CheckSplitPinAndWasher as SP
    off = tuple(SP.HUB_OFFSET_DOSTPLUS if model == "DOSTPLUS" else SP.HUB_OFFSET_DOST)
    ox, oy = sp["origin"]
    hx, hy = (hub["cx"], hub["cy"]) if hub.get("found") else sp["centre"]
    ex, ey = hx + off[0] - ox, hy + off[1] - oy
    Rw = S.R_WASHER[model]
    cands, chosen = [], {}
    nSeen = nNear = 0
    tRansac = 0.0
    for g in GAMMAS4:
        for i, m in enumerate(sp["perGamma"][g]):
            nSeen += 1
            if not (WASHER_AREA[0] * np.pi * Rw ** 2 <= m["area"] <= WASHER_AREA[1] * np.pi * Rw ** 2):
                continue                    # CHANGES 448 (d): not of a washer's area - no contour, no RANSAC
            seg = m["segmentation"]
            cs, _ = cv2.findContours(seg.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            if not cs:
                continue
            c = max(cs, key=cv2.contourArea)
            if len(c) < 20:
                continue
            p = c[:, 0, :].astype(float)
            if np.hypot(p[:, 0].mean() - ex, p[:, 1].mean() - ey) > Rw + WASHER_CENTRE_TOL:
                continue
            nNear += 1
            tr = time.perf_counter()
            rc = ransacCircleFast(p[:, 0], p[:, 1])
            tRansac += time.perf_counter() - tr
            if rc is None:
                continue
            fx, fy, fr, fsd, share = rc
            dC = float(np.hypot(fx - ex, fy - ey))
            ok = abs(fr - Rw) <= WASHER_R_TOL and dC <= WASHER_CENTRE_TOL
            d = dict(g=g, i=i, cx=fx, cy=fy, r=fr, sd=fsd, share=share, dC=dC, area=m["area"], ok=ok)
            cands.append(d)
    chosen, how = agreeingWasherMasks(cands)
    return dict(cands=cands, chosen=chosen, expected=(ex, ey), Rw=Rw, offset=off, nSeen=nSeen, nNear=nNear, tRansac=tRansac,
                agreeHow=how)


def agreeingWasherMasks(cands):
    """CHANGES 457 (Uddi 21:34 / 21:59; 28 Nov 16:23:46: gammas 2 and 1 gave washer masks cut short - circles r 39.9 /
    39.4, share 0.50 / 0.46 - beside gamma 0.75's whole washer, r 45.0, share 0.68; the median outline followed the two
    short ones and lost its scallops). Of the masks passing the radius / centre limits: those with at least washerShareMin
    of their outline on their circle; every one of them taken in turn as the reference, its group = per gamma the mask of
    the highest share within washerAgree px of it in radius and in centre; the largest group (most gammas) wins, ties to
    the reference of the higher share. None reaching washerShareMin -> the mask of the highest share alone (as before for
    that gamma). Returns ({gamma: mask}, note)."""
    ok = [c for c in cands if c["ok"]]
    if not ok:
        return {}, "no mask within the radius / centre limits"
    smin, tol = float(OPTIONS["washerShareMin"]), float(OPTIONS["washerAgree"])
    good = [c for c in ok if c["share"] >= smin]
    if not good:
        b = max(ok, key=lambda c: (c["share"], -c["sd"]))
        b["kept"] = "alone (no mask reaches the share minimum)"
        return {b["g"]: b}, f"no mask with share >= {smin:.2f}: the best one alone (gamma {b['g']:g}, share {b['share']:.2f})"
    best = None
    for ref in good:
        grp = {}
        for c in good:
            if abs(c["r"] - ref["r"]) <= tol and np.hypot(c["cx"] - ref["cx"], c["cy"] - ref["cy"]) <= tol:
                if c["g"] not in grp or (c["share"], -c["sd"]) > (grp[c["g"]]["share"], -grp[c["g"]]["sd"]):
                    grp[c["g"]] = c
        key = (len(grp), ref["share"], -ref["sd"])
        if best is None or key > best[0]:
            best = (key, ref, grp)
    _, ref, grp = best
    for c in grp.values():
        c["kept"] = "reference" if c is ref else "agrees"
    return grp, (f"{len(good)} of {len(ok)} masks with share >= {smin:.2f}; reference gamma {ref['g']:g} (r {ref['r']:.1f}, share "
                 f"{ref['share']:.2f}); {len(grp)} gamma(s) agree within {tol:g} px")


def washerGeometry(name, label, model, im, sp, wp):
    """(3) the outer profile from the washer masks of the three gammas: each mask's outermost radius per degree round
    their mean circle centre, the median over the masks, the robust harmonic fit (as Study_Washer_SAM.analyse); then
    v2.geometry's steps unchanged (ring, inner edge, the outline refined, checked, fitted, the scallops)."""
    ch = list(wp["chosen"].values())
    ox, oy = sp["origin"]
    fx = float(np.mean([c["cx"] for c in ch])) + ox
    fy = float(np.mean([c["cy"] for c in ch])) + oy
    H = S.CROP_HALF
    x0, y0 = int(round(fx)) - H, int(round(fy)) - H
    cc = np.array([fx - x0, fy - y0])
    Rn, Rw = S.R_NUT[model], S.R_WASHER[model]
    routs, Ms = [], []
    for c in ch:
        M500 = sp["perGamma"][c["g"]][c["i"]]["segmentation"]
        M = _sub(M500, x0 - ox, y0 - oy, 2 * H)
        M = cv2.morphologyEx(M.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8)).astype(bool)
        Ms.append(M)
        routs.append(S.polarOutermost(M, cc[0], cc[1], Rn * 0.7, Rw + 12)[1])
    tf = time.perf_counter()
    with np.errstate(all="ignore"):
        rout = np.nanmedian(np.vstack(routs), axis=0) if len(routs) > 1 else routs[0]
    fo, wo, co = S.robustFit(rout, [1, 2, 12, 24])
    M = np.logical_or.reduce(Ms)
    base = dict(x0=x0, y0=y0, hx=sp["centre"][0], hy=sp["centre"][1], hr=None, hpts=None, ex=fx, ey=fy, cc=cc, nut=None, prof=None)
    if fo is None:
        r, g = dict(fail="profile fit failed (too few angles)"), dict(base, M=M)
    else:
        r = dict(prof_r=co["c"])
        g = dict(base, M=M, fo=fo, eye=None, Rn=Rn, prof=(cc[0] + co["a1"] + x0, cc[1] + co["b1"] + y0))
    tFit = time.perf_counter() - tf
    tg = time.perf_counter()
    geo = V2.geometry(name, label, model, (r, g), im.copy())        # v2.geometry from here on, with this washer
    geo["tFit"], geo["tV2"] = tFit, time.perf_counter() - tg
    return geo


def _sub(m500, sx0, sy0, n):
    """An n x n window of a disc-crop array starting at (sx0, sy0) (outside the disc crop: False)."""
    out = np.zeros((n, n), bool)
    ys0, ys1 = max(sy0, 0), min(sy0 + n, m500.shape[0])
    xs0, xs1 = max(sx0, 0), min(sx0 + n, m500.shape[1])
    if ys1 > ys0 and xs1 > xs0:
        out[ys0 - sy0:ys1 - sy0, xs0 - sx0:xs1 - sx0] = m500[ys0:ys1, xs0:xs1]
    return out


def toCrop(m500, sp, geo):
    ox, oy = sp["origin"]
    return _sub(m500, geo["x0"] - ox, geo["y0"] - oy, geo["crop"].shape[0])


# -------------------------------------------------------------------------------------------------- (4) ring
# ---------------------------------------------------------------------------------------------------- (4) ring
def ringSteps(geo):
    """v3's process (washer centre (4), circle, Otsu in the circle, ring from the outer profile out, inverted, open); the
    black spots of up to pepperMax px cleared by 8-connected components (= the pixHMT with every Sel)."""
    pm = OPTIONS["pepperMax"]
    res = V3.process(geo)                   # v3's hit-miss not run (V3.removePepperHMT is v5's stand-in; cleared below)
    t0 = time.perf_counter()
    black = res["opened"] == 0
    n, lab, st, _ = cv2.connectedComponentsWithStats(black.astype(np.uint8), 8)
    small = np.isin(lab, [q for q in range(1, n) if st[q, cv2.CC_STAT_AREA] <= int(pm)])
    res["cleaned"] = np.where(black & ~small, 0, 255).astype(np.uint8)
    res["pepper"], res["pepperCC"], res["tHmt"] = small, small, time.perf_counter() - t0
    return res


# -------------------------------------------------------------------------------------------- (5) (6) masks
# ---------------------------------------------------------------------------------------------------- (5) (6) masks
def uniqueStage(geo, res, sp):
    """(5) every gamma's masks inside the disc of discR (80) round the washer centre (at least insideMin of a mask in
    it), the washer's masks out (the masks chosen as the washer, and any covering more than CAND_WASHER_SHARE of the
    washer with most of itself inside the outer profile); (6) unique: largest first, a mask is dropped when it is the
    same object as one kept (IoU > dupIou) or a part of one kept (>= subsetIn of it inside that one, and at least
    subsetRatio of its area - a much smaller part, such as the head within a whole-pin mask, stays)."""
    h, w = res["cleaned"].shape
    yy, xx = np.mgrid[0:h, 0:w]
    cx, cy = res["centre"]
    disc = np.hypot(xx - cx, yy - cy) <= float(OPTIONS["discR"])
    # CHANGES 457: every mask within the washer's radius / centre limits is the washer's (also those not kept for the profile)
    washerIds = {(c["g"], c["i"]) for c in geo["wp"]["chosen"].values()} | {(c["g"], c["i"]) for c in geo["wp"]["cands"] if c["ok"]}
    wsum = max(int(res["washer"].sum()), 1)
    inside, dropped = [], []
    for g in GAMMAS4:
        for i, m in enumerate(sp["perGamma"][g]):
            mk = toCrop(m["segmentation"], sp, geo)
            a = int(mk.sum())
            if a == 0 or (mk & disc).sum() / a < float(OPTIONS["insideMin"]):
                continue
            if (g, i) in washerIds:
                dropped.append((a, g, "the washer"))
                continue
            if (mk & res["washer"]).sum() / wsum > CAND_WASHER_SHARE and (mk & res["insideOuter"]).sum() / a > 0.5:
                dropped.append((a, g, "washer-like"))
                continue
            inside.append(dict(mask=mk & disc, area=int((mk & disc).sum()), iou=m["predicted_iou"], gamma=g, gammas=[g], held=[]))
    inside.sort(key=lambda m: -m["area"])
    kept, merged = [], []
    for m in inside:
        same = None
        for k in kept:
            inter = int((m["mask"] & k["mask"]).sum())
            if not inter:
                continue
            iou = inter / (m["area"] + k["area"] - inter)
            if iou > float(OPTIONS["dupIou"]):
                same = (k, "same object", iou)
                break
            if inter / m["area"] >= float(OPTIONS["subsetIn"]) and m["area"] / k["area"] >= float(OPTIONS["subsetRatio"]):
                same = (k, "part of it", inter / m["area"])
                break
        if same:
            if m["gamma"] not in same[0]["gammas"]:
                same[0]["gammas"].append(m["gamma"])
            merged.append((m["area"], m["gamma"], same[1], same[0]["area"]))
        else:
            kept.append(m)
    res.update(discR=disc, inside=inside, unique=kept, uniqueMerged=merged, washerDropped=dropped)
    return res


# -------------------------------------------------------------------------------------------------- (7) head
# ---------------------------------------------------------------------------------------------------- (7) head
def headStage(geo, res):
    """(7) v3's confirmHead on the unique masks (each measured on its filled outer profile; legs as a V of thin masks;
    the head rules; pickHead with the side's head line). Side auto: LH and RH both tried, a confirmed head kept."""
    res["shortlist"] = [m for m in res["unique"] if (m["mask"] & res["insideInner"]).sum() / max(m["area"], 1) <= CAND_INNER_SHARE]
    side = V2.PIN_SIDE.get("side", "auto")
    tries = [side] if side in V2.PIN_AXES else ["LH", "RH"]
    outs = []
    for sd in tries:
        V2.PIN_SIDE["side"] = sd
        try:
            ax = float(OPTIONS["headLineLH"] if sd == "LH" else OPTIONS["headLineRH"])
            res["sides"] = dict(axis=ax, headDeg=ax, head=[], legs=[], how=f"side {sd}", pieces=[])
            tc = time.perf_counter()
            outs.append((sd, V3.confirmHead(res), dict(res["sides"])))
            res.setdefault("tConfirm", {})[sd] = time.perf_counter() - tc
        finally:
            V2.PIN_SIDE["side"] = side
    conf = [o for o in outs if o[1]["confirmed"]]
    sd, hd, sides = (min(conf, key=lambda o: o[1]["best"]["dLine"]) if conf else outs[0])
    res["head"], res["sides"], res["sideUsed"] = hd, sides, sd
    res["headTries"] = [dict(side=s_, head=h_, sides=x_, fates=_maskFates(res, h_, x_)) for s_, h_, x_ in outs]
    res["fallback"] = None
    if not conf and OPTIONS["fallbackOn"] == FALLBACK_ON[0]:
        fb = fallbackHead(geo, res, side)
        if fb is not None:
            res["head"], res["sides"], res["sideUsed"] = fb
    cx, cy = res["centre"]
    u = (np.cos(np.radians(sides["axis"])), np.sin(np.radians(sides["axis"])))
    res["headSign"] = None
    if hd["confirmed"]:
        b = hd["best"]
        res["headSign"] = 1 if (b["cx"] - cx) * u[0] + (b["cy"] - cy) * u[1] >= 0 else -1
    elif hd.get("legsEnd"):
        res["headSign"] = -hd["legsEnd"]
    if res["headSign"] is not None:
        sides["headDeg"] = (sides["axis"] if res["headSign"] > 0 else sides["axis"] + 180) % 360
    return res


def _maskFates(res, hd, sides):
    """CHANGES 450 (b): what became of each unique mask in v3's head search for one side - not shortlisted (share inside
    the inner profile), taken as a leg, a head candidate (its checks are listed with the candidates), or not measured
    (at the legs' end, or no outline for headMetrics)."""
    cx, cy = res["centre"]
    u = (np.cos(np.radians(sides["axis"])), np.sin(np.radians(sides["axis"])))
    short = [m["mask"] for m in res["shortlist"]]
    out = []
    for k, m in enumerate(res["unique"], 1):
        mk = m["mask"]
        ys, xs = np.nonzero(mk)
        end, sg = "-", 0
        if len(xs):
            sg = 1 if (xs.mean() - cx) * u[0] + (ys.mean() - cy) * u[1] >= 0 else -1
            end = f"{(sides['axis'] if sg > 0 else sides['axis'] + 180) % 360:.0f} deg end"
        inner = (mk & res["insideInner"]).sum() / max(m["area"], 1)
        if not any(mk is s_ for s_ in short):
            why = f"not a candidate: {inner:.2f} of it inside the inner profile (> {CAND_INNER_SHARE:.2f})"
        elif any(mk is l_["mask"] for l_ in hd.get("legs", [])):
            why = "taken as a leg (aspect >= legAspect, touching the spindle)"
        elif any(mk is c["mask"] for c in hd.get("cands", [])):
            c = next(c for c in hd["cands"] if c["mask"] is mk)
            failed = [k_ for k_, v_ in c["checks"].items() if not v_]
            why = "head candidate - " + ("passes every rule" if not failed else "fails " + ", ".join(failed))
        elif hd.get("legsEnd") and sg == hd["legsEnd"]:
            why = "not a candidate: at the legs' end"
        else:
            why = "not measured (no outline for headMetrics)"
        out.append(f"unique mask {k}: {m['area']} px (gamma {V3._gam(m)}), {end} - {why}")
    return out


def fallbackHead(geo, res, side):
    """CHANGES 456 (Uddi 20:46 / 21:03): the washer found and no head confirmed by v4's rules on either side -> v1's head
    oval: headByOval (the oval ring at the 4 axis ends, or the side's 2, over the wire map made with v1's GUI_DEFAULTS)
    combined with the rules head (v2.geometry's findHeadBlue) by headFromOvalOrRules, exactly as v1. Found -> (head,
    sides, side) with the filled oval as the head's mask; not found -> None (NOT OK, as before). res["fallback"] keeps
    v1's result, its time and the note."""
    t0 = time.perf_counter()
    fb = dict(found=False, note="", t=0.0)
    res["fallback"] = fb
    try:
        ho = V2.headFromOvalOrRules(V2.headByOval(geo, dict(V2.GUI_DEFAULTS), side if side in V2.PIN_AXES else "auto"),
                                    geo.get("head"))
    except Exception as e:
        log(traceback.format_exc(), 'logWarning', MessageType.RISK)
        fb.update(note=f"v1's oval search failed: {e}", t=time.perf_counter() - t0)
        return None
    fb.update(how=ho.get("how", ""), score=ho.get("score"), margin=ho.get("margin"), t=time.perf_counter() - t0)
    rules = geo.get("head") or {}
    fb["rules"] = rules.get("how", "-")
    if not ho.get("found"):
        fb["note"] = "v1's oval search: no head"
        return None
    cx, cy, a, b, e = ho["oval"]
    h, w = res["insideInner"].shape
    m8 = np.zeros((h, w), np.uint8)
    cv2.ellipse(m8, (int(round(cx)), int(round(cy))), (max(int(round(a)), 1), max(int(round(b)), 1)), e, 0, 360, 1, -1)
    mask = m8 > 0
    outline, _ = cv2.findContours(m8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    sd = ho["side"]
    ax = float(OPTIONS["headLineLH"] if sd == "LH" else OPTIONS["headLineRH"])
    best = dict(mask=mask, outline=outline, cx=float(cx), cy=float(cy), a=float(a), b=float(b), theta=float(e) % 180,
                area=int(mask.sum()), ovalArea=float(np.pi * a * b), fallback=True, name=f"v1's oval at the {ho['end']:.0f} deg end")
    hd = dict(confirmed=True, best=best, cands=[], legs=[], legsEnd=None, legsHow="-", fallback=True,
              note=f"head from v1's oval search (fallback): {sd} head at {ho['end']:.0f} deg, score {ho['score']:.2f}, "
                   f"margin {ho['margin']:.2f}")
    fb.update(found=True, note=hd["note"], end=ho["end"], side=sd, oval=ho["oval"])
    return hd, dict(axis=ax, headDeg=ax, head=[], legs=[], how=f"side {sd} (v1's oval)", pieces=[]), sd


# -------------------------------------------------------------------------------------------------- (8) legs
# ---------------------------------------------------------------------------------------------------- (8) legs
def legsStage(geo, res):
    """(8) the black pieces of the cleared ring (outer profile + 1 px to r 60): those not inside the head's outer profile
    and on the legs' end of the axis (the end away from the head; unknown -> all) = the legs; the unique masks whose
    filled outer profile, where it lies in the ring, is at least legMatch black legs = the leg masks, overlaid. The
    points of v3's prompts in the head's outer profile cross-verify the head."""
    tq = time.perf_counter()
    pr = V3.prompts(geo, res)
    res["tPrompts"] = time.perf_counter() - tq
    res["prompts"] = pr
    tq = time.perf_counter()
    h, w = res["cleaned"].shape
    yy, xx = np.mgrid[0:h, 0:w]
    cx, cy = res["centre"]
    hd, sides = res["head"], res["sides"]
    u = (np.cos(np.radians(sides["axis"])), np.sin(np.radians(sides["axis"])))
    t = (xx - cx) * u[0] + (yy - cy) * u[1]
    headFill = np.zeros((h, w), bool)
    if hd.get("confirmed"):
        tmp = np.zeros((h, w), np.uint8)
        cv2.drawContours(tmp, hd["best"]["outline"], -1, 1, -1)
        headFill = tmp > 0
    black = (res["cleaned"] == 0) & res["ring"]
    legEnd = (t * res["headSign"] < 0) if res.get("headSign") else np.ones((h, w), bool)
    legsBlack = black & ~headFill & legEnd
    legMasks = []
    for m in res["unique"]:
        if hd.get("confirmed") and m["mask"] is hd["best"].get("mask"):
            continue
        cs, _ = cv2.findContours(m["mask"].astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        f = np.zeros((h, w), np.uint8)
        cv2.drawContours(f, cs, -1, 1, -1)
        f = f > 0
        inRing = f & res["ring"]
        n = int(inRing.sum())
        if n < 10:
            continue
        share = float((inRing & legsBlack).sum() / n)
        if share >= float(OPTIONS["legMatch"]) and not (f & headFill).sum() > 0.5 * f.sum():
            legMasks.append(dict(mask=f, area=int(f.sum()), share=share, inRing=n, gammas=m["gammas"], outline=cs))
    res["tLegMasks"] = time.perf_counter() - tq
    kinds = []
    for x, y, *_ in pr["pos"]:
        xi, yi = int(round(x)), int(round(y))
        kinds.append("head" if headFill[yi, xi] else "leg" if legsBlack[yi, xi] else "other")
    res.update(legsBlack=legsBlack, legMasks=legMasks, pointKinds=kinds, headPoints=kinds.count("head"),
               legPoints=kinds.count("leg"))
    res["crossVerified"] = res["headPoints"] > 0
    need = OPTIONS["crossRequired"] == CROSS_REQUIRED[0]
    res["ok"] = bool(hd.get("confirmed")) and (res["crossVerified"] or not need)
    return res


# ---------------------------------------------------------------------------------------------- (9) region X
# ---------------------------------------------------------------------------------------------------- (9) region X
def regionXStage(geo, res):
    """CHANGES 451 (Uddi 19:30). (a) direction 1: from the centre of the head's mask (the mask, not its oval) to the
    washer centre (the centre of the scallop profile); E = where that line, carried on, leaves the scallop outline on the
    far side, plus xPast px. (b) E1 / E2: the outline pushed out xPast px, traced xArc deg round the washer centre either
    side of E; from E1 and E2 a line at xEdge deg to direction 1, each turned away from the axis on its own side. Region X
    = beyond the arc E1 - E - E2 and beyond those two lines (the side away from the washer). (c) the circle of circleR round
    the washer centre without the inside of the outer profile and 1 px beyond it; bilateral X_BILATERAL; Otsu on the
    ring's pixels; inverted (bright = black); open with openK (the white holes in the legs filled); the black blobs touching
    the head's mask out - the rest = the legs. (d) any leg pixel in region X -> NOT OK."""
    t0 = time.perf_counter()
    hd = res["head"]
    out = dict(built=False, note="")
    res["regionX"] = out
    crop = geo["crop"]
    h, w = crop.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    cx, cy = res["centre"]
    # (c) the legs (built whether or not the head was found - shown either way)
    grey = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    circle = np.hypot(xx - cx, yy - cy) <= float(OPTIONS["circleR"])
    outer1 = cv2.dilate(res["insideOuter"].astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))) > 0
    ring = circle & ~outer1
    d_, sc_, ss_ = X_BILATERAL
    blur = cv2.bilateralFilter(grey, d_, sc_, ss_)
    t, _ = cv2.threshold(blur[ring].reshape(-1, 1), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    inv = np.full((h, w), 255, np.uint8)
    inv[ring] = np.where(blur[ring] > t, 0, 255).astype(np.uint8)
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(OPTIONS["openK"]), int(OPTIONS["openK"])))
    opened = cv2.morphologyEx(inv, cv2.MORPH_OPEN, ker, borderType=cv2.BORDER_CONSTANT, borderValue=255)
    black = opened == 0
    # CHANGES 453 (Uddi 19:51): the pixHMT of xPepper px on the black blobs not touching the ring's border: those of up to
    # xPepper px are pepper, cleared; a blob touching the border (the legs, the head) is kept whatever its size. As step
    # 9's spots, by 8-connected components (= the pixHMT with every Sel). CHANGES 454: the border is the ring's inner edge
    # only (the outer profile + 1 px), where the legs and the head come out from the washer - in 453 also the outer circle
    # r 60, which kept a 1 px spot on that circle (28 Nov 15:54:29: in region X -> NOT OK).
    n, lab, st, _ = cv2.connectedComponentsWithStats(black.astype(np.uint8), 8)
    border = cv2.dilate(outer1.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    touching = set(np.unique(lab[border & black])) - {0}
    pepIds = [q for q in range(1, n) if q not in touching and st[q, cv2.CC_STAT_AREA] <= int(OPTIONS["xPepper"])]
    pepper = np.isin(lab, pepIds)
    black = black & ~pepper
    out.update(pepper=pepper, pepperN=len(pepIds), pepperPx=int(pepper.sum()), borderBlobs=len(touching))
    n, lab, st, _ = cv2.connectedComponentsWithStats(black.astype(np.uint8), 8)
    headMask = hd["best"]["mask"] if hd.get("confirmed") else np.zeros((h, w), bool)
    near = cv2.dilate(headMask.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))) > 0
    headIds = sorted(set(np.unique(lab[near & black])) - {0})
    headBlob = np.isin(lab, headIds)
    legs = black & ~headBlob
    out.update(ring=ring, otsuT=float(t), inv=inv, opened=opened, black=black, headBlob=headBlob, legs=legs,
               nBlobs=n - 1, headBlobs=len(headIds), legPx=int(legs.sum()),
               legBlobs=[int(st[q, cv2.CC_STAT_AREA]) for q in range(1, n) if q not in headIds])
    # the leg masks (best guess, for the OK picture): unique masks other than the head's whose part in the ring is at
    # least legMatch legs; none -> the leg blobs themselves are drawn
    legMasks = []
    for m in res["unique"]:
        if hd.get("confirmed") and (m["mask"] & headMask).sum() > 0.5 * m["area"]:
            continue
        inR = m["mask"] & ring
        nR = int(inR.sum())
        if nR >= 10 and (inR & legs).sum() / nR >= float(OPTIONS["legMatch"]):
            legMasks.append(m["mask"])
    out["legMasks"] = legMasks
    if not hd.get("confirmed"):
        out["note"] = "no pin head - region X not built"
        out["intrude"] = np.zeros((h, w), bool)
        res["ok"] = False
        out["t"] = time.perf_counter() - t0
        return res
    # (a) direction 1 and E
    ys, xs = np.nonzero(headMask)
    hx, hy = float(xs.mean()), float(ys.mean())
    v = np.array([cx - hx, cy - hy])
    v /= max(np.linalg.norm(v), 1e-9)
    th1 = float(np.degrees(np.arctan2(v[1], v[0])))
    pts = np.asarray(geo["outline"]["pts"], float)
    ang = np.degrees(np.arctan2(pts[:, 1] - cy, pts[:, 0] - cx)) % 360
    rad = np.hypot(pts[:, 0] - cx, pts[:, 1] - cy)
    o_ = np.argsort(ang)
    ang, rad = ang[o_], rad[o_]
    past = float(OPTIONS["xPast"])
    rAt = lambda deg: float(np.interp(deg % 360, ang, rad, period=360))
    at = lambda deg: np.array([cx + (rAt(deg) + past) * np.cos(np.radians(deg)), cy + (rAt(deg) + past) * np.sin(np.radians(deg))])
    arcDeg, edge = float(OPTIONS["xArc"]), float(OPTIONS["xEdge"])
    E = at(th1)
    arc = [at(th1 + a) for a in np.linspace(arcDeg, -arcDeg, int(round(2 * arcDeg)) + 1)]
    E1, E2 = arc[0], arc[-1]
    rot = lambda vec, deg: np.array([vec[0] * np.cos(np.radians(deg)) - vec[1] * np.sin(np.radians(deg)),
                                     vec[0] * np.sin(np.radians(deg)) + vec[1] * np.cos(np.radians(deg))])
    u1, u2 = rot(v, edge), rot(v, -edge)
    L = 4.0 * max(h, w)
    poly = np.array([E1 + L * u1 + L * v, E1 + L * u1] + arc + [E2 + L * u2, E2 + L * u2 + L * v])
    X = np.zeros((h, w), np.uint8)
    cv2.fillPoly(X, [np.round(poly).astype(np.int32)], 1)
    X = X > 0
    intrude = legs & X
    out.update(built=True, headCentre=(hx, hy), dir1=th1, E=E, E1=E1, E2=E2, u1=u1, u2=u2, arc=arc, X=X, intrude=intrude,
               intrudePx=int(intrude.sum()), t=time.perf_counter() - t0)
    need = OPTIONS["crossRequired"] == CROSS_REQUIRED[0]
    res["ok"] = bool(not intrude.any() and (res["crossVerified"] or not need))
    return res


# -------------------------------------------------------------------------------------------- one picture
WARMUP_CENTRE = (640, 360)                 # warm-up only: the middle of a blank 1280 x 720 picture


def measure(anImage: np.ndarray, model: str = "DOST", side: str = "auto", hubCentre=None) -> dict:
    """The split pin and washer check on one picture, as study v5's loadOne / _loadOne with its default options.
    model DOST / DOSTPLUS, side LH / RH / auto (both tried), hubCentre = this cycle's checkHub() centre (dict cx, cy in the
    1280 x 720 picture). -> dict(ok, reason, values, im, geo, res, tm). PyTorch's GPU cache is given back before (the
    blocks earlier checks left reserved) and after the picture, also when it stops early or raises (v5, CHANGES 450 (a))."""
    result = dict(ok=False, reason="", values={}, im=None, geo=None, res=None, tm={})
    result["im"] = im = cv2.resize(anImage, (1280, 720))
    if not hubCentre or hubCentre.get("cx") is None or hubCentre.get("cy") is None:
        result["reason"] = "no hub centre from this cycle's hub check"
        return result
    centre = (int(round(float(hubCentre["cx"]))), int(round(float(hubCentre["cy"]))))
    S.refreshDerived()
    V2.refreshDerived()
    OPTIONS.clear()
    OPTIONS.update(currentDefaults())
    V2.PIN_SIDE["side"] = side if side in V2.PIN_AXES else "auto"
    tm = result["tm"]
    from camera.ModelManager import ModelManager
    tm["emptyCacheBefore"] = ModelManager.freeGpuCache()
    tf32 = _studyPrecision()
    try:
        _measure(im, model, centre, result, tm)
    finally:
        _restorePrecision(tf32)
        tm["emptyCache"] = ModelManager.freeGpuCache()
    return result


def _studyPrecision():
    """The float precision study v5 runs in: PyTorch's default, matrix products without TF32. ModelManager.load_models
    (the other checks' models, loaded at the worker's start) switches TF32 on for the whole process on Ampere and later
    GPUs - both the laptop's RTX 3050 and the RTX 5060 Ti - which can change MobileSAM's masks by a pixel at their edges.
    Switched off for the split pin check (one check at a time in the worker) and back afterwards. -> the previous value."""
    import torch
    prev = torch.backends.cuda.matmul.allow_tf32
    torch.backends.cuda.matmul.allow_tf32 = False
    return prev


def _restorePrecision(prev):
    import torch
    torch.backends.cuda.matmul.allow_tf32 = prev


def _measure(im, model, centre, result, tm):
    t0 = time.perf_counter()
    values = result["values"]
    values["disc"] = f"centre {centre} (hub check)"
    sp = samStage(im, centre)
    tm["sam"] = sp["tSam"]
    values["masks"] = ", ".join(f"gamma {g:g} {len(sp['perGamma'][g])}" for g in GAMMAS4)
    t1 = time.perf_counter()
    hub = holesStage(sp, model)
    tm["holes"] = time.perf_counter() - t1
    values["holes"] = (f"{hub['kind']} centre ({hub['cx']:.1f}, {hub['cy']:.1f})" if hub.get("found")
                       else f"not found ({hub.get('reason')}) - the hub-check centre used")
    t2 = time.perf_counter()
    wp = washerStage(sp, model, hub)
    tm["washerPick"] = time.perf_counter() - t2
    values["washer"] = wp.get("agreeHow", "")
    base = dict(name="picture", label=None, im=im, model=model, sp=sp, hub=hub, wp=wp, tm=tm)
    if not wp["chosen"]:
        result["reason"] = (f"no washer mask in any gamma (radius {wp['Rw']:.0f} +- {WASHER_R_TOL:g}, centre within "
                            f"{WASHER_CENTRE_TOL:g} px of hub + offset" + ("" if hub.get("found") else "; hub holes not found - hub-check centre used") + ")")
        tm["total"] = time.perf_counter() - t0
        return
    t3 = time.perf_counter()
    geo = washerGeometry("picture", None, model, im, sp, wp)
    geo.update({k: v for k, v in base.items() if k not in ("name", "label")})
    result["geo"] = geo
    if geo.get("crop") is None or geo.get("outline") is None or geo.get("rInner") is None:
        tm["profile"] = time.perf_counter() - t3
        tm["total"] = time.perf_counter() - t0
        result["reason"] = geo.get("note") or "no washer profile"
        return
    ti = time.perf_counter()
    V3.innerProfile(geo)
    tm["inner"] = time.perf_counter() - ti
    tm["profile"] = time.perf_counter() - t3
    t4 = time.perf_counter()
    res = ringSteps(geo)
    tm["ring"] = time.perf_counter() - t4
    t5 = time.perf_counter()
    uniqueStage(geo, res, sp)
    tm["unique"] = time.perf_counter() - t5
    t6 = time.perf_counter()
    headStage(geo, res)
    tm["head"] = time.perf_counter() - t6
    if res.get("fallback"):
        tm["fallback"] = res["fallback"]["t"]
    t7 = time.perf_counter()
    legsStage(geo, res)
    tm["legs"] = time.perf_counter() - t7
    t8 = time.perf_counter()
    regionXStage(geo, res)
    tm["regionX"] = time.perf_counter() - t8
    tm["total"] = time.perf_counter() - t0
    res["tm"] = tm
    result["res"] = res
    result["ok"] = bool(res["ok"])
    hd, rx = res["head"], res["regionX"]
    values["head"] = f"side {res.get('sideUsed')}: {hd.get('note', '')}"
    if res.get("fallback"):
        values["head"] += f"; v1's oval: {res['fallback'].get('note')}"
    values["cross"] = f"{res.get('headPoints', 0)} point(s) in the head, {res.get('legPoints', 0)} on the legs"
    values["regionX"] = (f"{rx.get('intrudePx', 0)} leg px in region X ({rx.get('legPx', 0)} leg px, {rx.get('pepperN', 0)} spots "
                         f"cleared)" if rx.get("built") else rx.get("note", ""))
    if not result["ok"]:
        if not hd.get("confirmed"):
            result["reason"] = "no split pin head"
        elif rx.get("built") and rx.get("intrudePx", 0) > 0:
            result["reason"] = f"the legs reach into region X ({rx['intrudePx']} px)"
        elif not res.get("crossVerified"):
            result["reason"] = "the head is not cross-verified (no black piece's point inside it)"
        else:
            result["reason"] = "NOT OK"


def timeLine(result) -> str:
    """Where the time went (study v5's timeLine / TIMING DETAIL, shortened)."""
    tm = result.get("tm") or {}
    sp = (result.get("geo") or {}).get("sp") or {}
    ms = lambda v: f"{v * 1000:.0f} ms"
    per = ", ".join(f"gamma {g:g} {t['total']:.2f} s (embed {t['embed']:.2f}, YOLO {t['yolo']:.2f}, {t.get('nBoxes', 0)} boxes "
                    f"{t['boxes']:.2f}, grid {t['grid']:.2f})" for g, t in (sp.get("timing") or {}).items())
    parts = [f"total {tm.get('total', 0):.2f} s", f"MobileSAM {tm.get('sam', 0):.2f} s ({'parallel' if PARALLEL else 'sequential'}"
             + (f"; {per}" if per else "") + ")"]
    for k, name in (("holes", "hub holes"), ("washerPick", "washer masks"), ("profile", "profiles"), ("ring", "ring"),
                    ("unique", "unique masks"), ("head", "head"), ("legs", "legs"), ("regionX", "region X")):
        if k in tm:
            parts.append(f"{name} {ms(tm[k])}")
    for k, name in (("emptyCacheBefore", "GPU cache freed before"), ("emptyCache", "after")):
        if tm.get(k):
            parts.append(f"{name}: reserved {tm[k][0]:.2f} -> {tm[k][1]:.2f} GB")
    return "; ".join(parts)


def markedPicture(result) -> np.ndarray:
    """The production picture (CLAUDE.md section 5: outlines only, no values): the washer's scallop outline dark green 2 px,
    the head green - its mask painted (CHANGES 467, Uddi 2026-12-12; the head's outline dark blue before), or, for a head
    found by v1's oval search (the fallback, no mask of its own), that oval's outline 2 px -, the legs where they lie
    outside the washer (region X's ring) green on an OK picture, red on a NOT OK one (CHANGES 467; always red before),
    direction 1 (the head -> the washer centre -> E), region X's boundary green OK / red NOT OK. No washer found: a red
    frame."""
    im = result.get("im")
    if im is None:
        return None
    geo, res = result.get("geo") or {}, result.get("res") or {}
    if geo.get("outline") is None or geo.get("crop") is None:
        marked = im.copy()
        cv2.rectangle(marked, (2, 2), (marked.shape[1] - 3, marked.shape[0] - 3), RED, 4)
        return marked
    x0, y0 = geo["x0"], geo["y0"]
    h, w = geo["crop"].shape[:2]
    rx = res.get("regionX") or {}
    marked = im.copy()
    legs = rx.get("legs")
    if legs is not None and legs.any():
        full = np.zeros(im.shape[:2], bool)
        full[y0:y0 + h, x0:x0 + w] = legs
        legsColour = LEGS_OK_COLOUR if res.get("ok") else LEGS_COLOUR
        marked[full] = (LEGS_ALPHA * np.array(legsColour) + (1 - LEGS_ALPHA) * marked[full]).astype(np.uint8)
    off = np.array([x0, y0], float)
    q = lambda p: (int(round((p[0] + off[0]) * 4)), int(round((p[1] + off[1]) * 4)))       # 1/4 px (shift 2)
    pts = np.round((np.asarray(geo["outline"]["pts"], float) + off) * 4).astype(np.int32)
    hd = res.get("head") or {}
    if hd.get("confirmed") and hd.get("best") is not None:
        best = hd["best"]
        mask = best.get("mask")
        if (hd.get("fallback") or best.get("fallback")) or mask is None or mask.shape != (h, w) or not mask.any():
            # v1's oval (the fallback: no mask of the head's own) - its outline, green
            for c in best["outline"]:
                cv2.polylines(marked, [np.round((c[:, 0, :].astype(float) + off) * 4).astype(np.int32)], True,
                              HEAD_COLOUR, LINE_PX, cv2.LINE_AA, shift=2)
        else:                                       # the head's mask, painted green
            full = np.zeros(im.shape[:2], bool)
            full[y0:y0 + h, x0:x0 + w] = mask
            marked[full] = (HEAD_ALPHA * np.array(HEAD_COLOUR) + (1 - HEAD_ALPHA) * marked[full]).astype(np.uint8)
    cv2.polylines(marked, [pts], True, WASHER_COLOUR, LINE_PX, cv2.LINE_AA, shift=2)   # the washer over the painted head
    if rx.get("built"):
        col = GREEN if res.get("ok") else RED
        cv2.line(marked, q(rx["headCentre"]), q(rx["E"]), LINE_COLOUR, LINE_PX, cv2.LINE_AA, shift=2)
        cv2.polylines(marked, [np.round((np.array(rx["arc"], float) + off) * 4).astype(np.int32)], False, col, LINE_PX,
                      cv2.LINE_AA, shift=2)
        seg = 2.0 * float(OPTIONS["circleR"])
        for E_, u_ in ((rx["E1"], rx["u1"]), (rx["E2"], rx["u2"])):
            cv2.line(marked, q(E_), q(E_ + seg * u_), col, LINE_PX, cv2.LINE_AA, shift=2)
    return marked


def warmUp() -> float:
    """The first MobileSAM / YOLO call of each model set on a GPU is slow (kernel set-up; ~2.2 s per YOLO on the laptop,
    study v4): the three sets run once on a blank picture, as a check does, before the worker reports ready. -> seconds."""
    t0 = time.perf_counter()
    from camera.ModelManager import ModelManager
    tf32 = _studyPrecision()
    try:
        samStage(np.zeros((720, 1280, 3), np.uint8), WARMUP_CENTRE)
    finally:
        _restorePrecision(tf32)
        ModelManager.freeGpuCache()
    return time.perf_counter() - t0
