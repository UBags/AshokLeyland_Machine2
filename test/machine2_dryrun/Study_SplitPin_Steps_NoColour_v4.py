"""
Study_SplitPin_Steps_NoColour_v4 (CHANGES 443, Uddi 2026-12-11 13:52) - v3's split pin check, made fast.

One MobileSAM + YOLO pass, as SAMSegmentation_v0.996 (disc r 250 round (644, 342); in production the hub centre from
checkHub()), on three pictures at once - gamma 0.75, 1.0 and 2.0, each on its own model set in its own thread (or one
model set, one gamma after another, for comparison) - gives every mask needed:
  (1) the three gammas' masks, their union (the same mask from two gammas kept once, IoU > 0.90);
  (2) the washer: the union's mask that is the washer (round, the washer's radius, near the expected centre) seeds v2's
      profile steps - outer profile (fit, scallops) and inner profile, exactly as v2 / v3 from there on;
  (3) the pin head: every mask just outside the inner profile is a candidate; v3's head rules (CHANGES 428 - 438: legs
      as a V of thin masks, the filled outer profile / its oval, aspect, axis, direction, balance, gap to the spindle,
      the head line and the tie-break) choose the head;
  (4) the ring from the outer profile (+ 1 px) out to r 60 round the washer centre: Otsu, open (kernel 13), black spots
      of up to 11 px cleared (connected components - the same result as the pixHMT with every Sel, v3 checked it on
      every picture; 11 px would be millions of Sels); positive points in the black pieces; the points inside the head
      mask cross-verify the head, the points in the leg mask(s) / the black pieces at the other end are the legs.
OK = head confirmed and (cross-verify required ->) at least one black piece's point inside the head's outer profile.

Clean-ups for speed (exact - the same masks):
  - the YOLO boxes of a picture go to MobileSAM in one call (v3: one call per box), so do the grid points when the boxes
    give under 5 masks (v3: 64 calls); "one by one (as v3)" in the window for comparison;
  - the black spots by connected components (v3: 28,197 hit-miss Sels, 1 - 2.5 s on the processor).
Every stage is timed (the terminal's TIME line, the text, the status line).

Window: as v3 (pictures 2 x 2, the text on the left; nothing computed until an action button). Panels: (0,0) the steps,
(0,1) the union of the masks round the washer, (1,0) washer profiles + head (green confirmed / red not) + legs (blue),
(1,1) the ring after the black spots are cleared, with the points (yellow in the head, green in the legs, red others).

Usage: python Study_SplitPin_Steps_NoColour_v4.py [folder] --side LH|RH|auto [--model DOST|DOSTPLUS] [--auto]
       [--sequential] [--one-by-one]
"""
import concurrent.futures
import pathlib
import sys
import threading
import time
import traceback

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import Study_SplitPin_Steps_NoColour_v3 as V3   # v3's head rules, points, profiles, sounds (imports v2, Study_Washer_SAM)  # noqa: E402
V2, S = V3.V2, V3.S
import cv2                                                                                     # noqa: E402
import numpy as np                                                                             # noqa: E402
from Study_Legs_Profile_UI import picturesIn                                                   # noqa: E402

ROOT = HERE.parents[1]
SAM_CENTRE, SAM_R = (644, 342), 250        # (1) the disc MobileSAM sees (SAMSegmentation_v0.996's CX / CY / OutR)
GAMMAS4 = (0.75, 1.0, 2.0)                 # (1) one per model set; 255 (v / 255) ^ (1 / gamma): 2.0 brighter
BG_TILE4 = 40                              # (1) background normalisation sx = sy
FINAL_BILATERAL = (15, 30, 40)             # (1) SAMSegmentation's "Final Bilateral" (d, sigmaColor, sigmaSpace)
CONF4, IOU4 = 0.02, 0.50                   # (1) YOLO conf / IoU
AREA_MIN4, AREA_MAX4 = 50, 10000           # (1) masks kept by area, px
GRID_PER_SIDE = 32                         # (1) the generator's grid (8 x 8 points used) when the boxes give under 5 masks
DUP_IOU4 = 0.90                            # (1) the same mask from two gammas: IoU above this
WASHER_R_TOL = 8.0                         # (2) the washer mask's circle radius within this of v2's washer radius
WASHER_CENTRE_TOL = 20.0                   # (2) ... its centre within this of the expected washer centre
CAND_GAP_PX = 3.0                          # (3) a head candidate: within this of the spindle (inside of the inner profile)
CAND_INNER_SHARE = 0.50                    # (3) ... at most this share of it inside the inner profile
CAND_WASHER_SHARE = 0.25                   # (3) ... covering at most this share of the washer (else it is the washer)
PEPPER_MAX4 = 11                           # (4) black spots of up to this many px cleared (Uddi: "raise it to 11")
CROSS_REQUIRED = ("yes", "no")             # (4) OK needs a black piece's point inside the head's outer profile
PAR_MODES = ("3 model sets in parallel", "1 model set, one gamma after another")
CALL_MODES = ("batched (one call for all boxes / points)", "one by one (as v3)")
POINT_HEAD, POINT_LEG, POINT_OTHER = (0, 255, 255), (0, 220, 0), (0, 0, 255)
LEGS4_COLOUR = (255, 160, 0)
MASK_ZOOM = 110                            # (0,1): the SAM disc +- this round the washer

OPTIONS = V3.OPTIONS                       # one dict: v3's head rules read it too
DEFAULTS = dict(V3.DEFAULTS)
DEFAULTS.update(pepperMax=PEPPER_MAX4, yoloConf=CONF4, yoloIou=IOU4, areaMin=AREA_MIN4, areaMax=AREA_MAX4,
                pointsPerSide=GRID_PER_SIDE, dupIou=DUP_IOU4, candGap=CAND_GAP_PX, crossRequired=CROSS_REQUIRED[0],
                parMode=PAR_MODES[0], callMode=CALL_MODES[0])
OPTIONS.clear()
OPTIONS.update(DEFAULTS)
V3.MASK_DUP_IOU = DUP_IOU4

STEPS = (
    ("sam", "(1) MobileSAM input: disc r 250, background normalised, gamma 0.75 / 1.0 / 2.0, final bilateral"),
    ("gen", "(1) the masks of each gamma (3 pictures) and their union (bottom right)"),
    ("washer", "(2) the washer mask chosen from the union (green) and its circle (blue)"),
    ("prof", "(2) the washer's outer profile (green) and inner profile (yellow), v2's steps"),
    ("cands", "(3) head candidates: the masks just outside the inner profile"),
    ("head", "(3) the pin head: ovals (thick green = the head, red = not), legs (blue)"),
    ("ring", "(4) the ring (outer profile + 1 px to r 60) through Otsu, inverted"),
    ("open", "(4) open, circular kernel"),
    ("pepper", "(4) black spots cleared (connected components)"),
    ("points", "(4) points in the black pieces: yellow in the head, green in the legs, red others; cross-verify"),
)

_MODELS = {"sets": None}
_LOAD_LOCK = threading.Lock()


def log(*a):
    print(*a, flush=True)


# ---------------------------------------------------------------------------------------------------- models
def loadSet(k):
    """One MobileSAM predictor + YOLO of its own (YOLO None where the weights are missing - grid points only)."""
    import torch
    from mobile_sam import SamPredictor, sam_model_registry
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    m = sam_model_registry["vit_t"](checkpoint=str(ROOT / "models" / "MobileSAM" / "weights" / "mobile_sam.pt"))
    m.to(dev).eval()
    pred = SamPredictor(m)
    yolo = None
    yp = ROOT / "models" / "MobileSAM" / "MobileSAMv2" / "weight" / "ObjectAwareModel.pt"
    if yp.is_file():
        try:
            from ultralytics import YOLO
            from camera.ModelManager import ModelManager
            yolo = YOLO(str(yp), task="detect")
            ModelManager.get_instance()._force_yolo_detection_mode(yolo)
            yolo.to(dev)
        except Exception as e:
            log(f"MODELS set {k}: YOLO not loaded ({e}) - grid points only")
    else:
        log(f"MODELS set {k}: no YOLO weights ({yp}) - grid points only")
    return dict(k=k, pred=pred, yolo=yolo, device=dev)


def modelSets():
    with _LOAD_LOCK:
        if _MODELS["sets"] is None:
            t0 = time.perf_counter()
            _MODELS["sets"] = [loadSet(k) for k in range(len(GAMMAS4))]
            import torch
            mem = f", GPU memory {torch.cuda.memory_allocated() / 1024 ** 3:.2f} GB" if torch.cuda.is_available() else ""
            log(f"MODELS {len(_MODELS['sets'])} sets (MobileSAM + YOLO) on {_MODELS['sets'][0]['device']} in "
                f"{time.perf_counter() - t0:.1f} s{mem}")
        return _MODELS["sets"]


# ---------------------------------------------------------------------------------------------------- (1) masks
def samPictures(im):
    """im (BGR 1280 x 720) -> dict(origin (x, y) of the disc's crop, disc mask, bg, pictures {gamma: RGB}) - as
    SAMSegmentation_v0.996: the disc (outside 0), background normalisation, gamma, grey, final bilateral, RGB."""
    from utils.ImageNormalisationWithMask import extract_annular_region, pixBackgroundNorm_masked
    rgb = cv2.cvtColor(im, cv2.COLOR_BGR2RGB)
    ann, annMask = extract_annular_region(rgb, center=SAM_CENTRE, outer_radius=SAM_R, inner_radius=0, fill_color=0)
    ox, oy = max(0, SAM_CENTRE[0] - SAM_R), max(0, SAM_CENTRE[1] - SAM_R)
    bg = pixBackgroundNorm_masked(ann, annMask.astype(bool), sx=BG_TILE4, sy=BG_TILE4)
    bg = np.clip(bg, 0, 255).astype(np.uint8)
    if bg.ndim == 3:
        bg = cv2.cvtColor(bg, cv2.COLOR_RGB2GRAY)
    pics = {}
    for g in GAMMAS4:
        lut = np.array([((i / 255.0) ** (1.0 / g)) * 255 for i in range(256)], dtype=np.uint8)
        d, sc, ss = FINAL_BILATERAL
        pics[g] = cv2.cvtColor(cv2.bilateralFilter(lut[bg], d=d, sigmaColor=sc, sigmaSpace=ss), cv2.COLOR_GRAY2RGB)
    return dict(origin=(ox, oy), disc=annMask.astype(bool), bg=bg, pics=pics)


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
    with torch.inference_mode():
        t0 = time.perf_counter()
        pred.set_image(rgb)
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
                tb = pred.transform.apply_boxes_torch(torch.as_tensor(boxes, dtype=torch.float, device=pred.device), pred.original_size)
                ms, sc, _ = pred.predict_torch(None, None, boxes=tb, multimask_output=False)
                ms, sc = ms[:, 0].cpu().numpy(), sc[:, 0].cpu().numpy()
            else:
                out = [pred.predict(point_coords=None, point_labels=None, box=np.asarray(b), multimask_output=False) for b in boxes]
                ms, sc = np.array([o[0][0] for o in out]), np.array([o[1][0] for o in out])
            for b, m, s in zip(boxes, ms, sc):
                a = int(m.sum())
                if lo <= a <= hi:
                    masks.append(dict(segmentation=m, area=a, predicted_iou=float(s), how="box"))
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
        tm["grid"] = time.perf_counter() - t3
        if mset["device"] == "cuda":
            torch.cuda.synchronize()
        tm["total"] = time.perf_counter() - t0
    return masks, tm


def samStage(im):
    """(1) the three gammas' masks (in parallel: one model set each, a thread each) and their union."""
    sets = modelSets()
    sp = samPictures(im)
    batched = OPTIONS["callMode"] == CALL_MODES[0]
    t0 = time.perf_counter()
    if OPTIONS["parMode"] == PAR_MODES[0]:
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(GAMMAS4)) as ex:
            futs = {g: ex.submit(generate, sets[i], sp["pics"][g], batched) for i, g in enumerate(GAMMAS4)}
            res = {g: f.result() for g, f in futs.items()}
    else:
        res = {g: generate(sets[0], sp["pics"][g], batched) for g in GAMMAS4}
    tWall = time.perf_counter() - t0
    t1 = time.perf_counter()
    union = []
    for g in GAMMAS4:
        for m in res[g][0]:
            V3.mergeMask(union, dict(mask=m["segmentation"].astype(bool), area=m["area"], iou=m["predicted_iou"]), g)
    sp.update(perGamma={g: res[g][0] for g in GAMMAS4}, timing={g: res[g][1] for g in GAMMAS4}, union=union, tSam=tWall,
              tUnion=time.perf_counter() - t1)
    return sp


# ---------------------------------------------------------------------------------------------------- (2) washer
def pickWasher(sp, model):
    """The union's mask that is the washer (disc with the nut, or the ring): its outer contour's RANSAC circle of a radius
    within WASHER_R_TOL of v2's washer radius, centred within WASHER_CENTRE_TOL of the expected washer centre (the disc's
    centre + the hub offset); the one with most of its outline on the circle. Disc-crop coordinates."""
    from camera.CheckSplitPinAndWasher import CheckSplitPinAndWasher as SP
    import camera.CheckSplitPinAndWasher as SPM
    SPM.logBoth = lambda *a, **k: None
    off = tuple(SP.HUB_OFFSET_DOSTPLUS if model == "DOSTPLUS" else SP.HUB_OFFSET_DOST)
    ox, oy = sp["origin"]
    ex, ey = SAM_CENTRE[0] + off[0] - ox, SAM_CENTRE[1] + off[1] - oy
    Rw = S.R_WASHER[model]
    cands = []
    for i, m in enumerate(sp["union"]):
        cs, _ = cv2.findContours(m["mask"].astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        if not cs:
            continue
        c = max(cs, key=cv2.contourArea)
        if len(c) < 20:
            continue
        p = c[:, 0, :].astype(float)
        rc = S.ransacCircle(p[:, 0], p[:, 1])
        if rc is None:
            continue
        fx, fy, fr, fsd, share = rc
        dC = float(np.hypot(fx - ex, fy - ey))
        ok = abs(fr - Rw) <= WASHER_R_TOL and dC <= WASHER_CENTRE_TOL
        cands.append(dict(i=i, cx=fx, cy=fy, r=fr, sd=fsd, share=share, dC=dC, area=m["area"], ok=ok, gammas=m["gammas"]))
    good = [c for c in cands if c["ok"]]
    best = max(good, key=lambda c: (c["share"], -c["sd"])) if good else None
    return dict(cands=cands, best=best, expected=(ex, ey), Rw=Rw)


def washerGeometry(path, label, model, im, sp, wp):
    """(2) v2's profile steps from the chosen washer mask: the outer profile fit (as Study_Washer_SAM.analyse after its
    SAM prompts) and v2.geometry's steps (ring, inner edge, outline refined, checked, fitted, scallops)."""
    b = wp["best"]
    ox, oy = sp["origin"]
    fx, fy = b["cx"] + ox, b["cy"] + oy
    H = S.CROP_HALF
    x0, y0 = int(round(fx)) - H, int(round(fy)) - H
    M500 = sp["union"][b["i"]]["mask"]
    M = np.zeros((2 * H, 2 * H), bool)
    sx0, sy0 = x0 - ox, y0 - oy
    ys0, ys1 = max(sy0, 0), min(sy0 + 2 * H, M500.shape[0])
    xs0, xs1 = max(sx0, 0), min(sx0 + 2 * H, M500.shape[1])
    M[ys0 - sy0:ys1 - sy0, xs0 - sx0:xs1 - sx0] = M500[ys0:ys1, xs0:xs1]
    M = cv2.morphologyEx(M.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8)).astype(bool)
    cc = np.array([fx - x0, fy - y0])
    Rn, Rw = S.R_NUT[model], S.R_WASHER[model]
    rin, rout = S.polarOutermost(M, cc[0], cc[1], Rn * 0.7, Rw + 12)
    fo, wo, co = S.robustFit(rout, [1, 2, 12, 24])
    base = dict(x0=x0, y0=y0, hx=SAM_CENTRE[0], hy=SAM_CENTRE[1], hr=None, hpts=None, ex=fx, ey=fy, cc=cc, nut=None, prof=None)
    if fo is None:
        r = dict(fail="profile fit failed (too few angles)")
        g = dict(base, M=M)
    else:
        r = dict(prof_r=co["c"])
        g = dict(base, M=M, fo=fo, eye=None, Rn=Rn, prof=(cc[0] + co["a1"] + x0, cc[1] + co["b1"] + y0))
    orig = S.processPicture
    S.processPicture = lambda *a, **k: (r, g, im.copy())       # v2.geometry from here on, with this washer
    try:
        geo = V2.geometry(path, label, model, (None, None, None), im=im.copy())
    finally:
        S.processPicture = orig
    return geo


# ---------------------------------------------------------------------------------------------------- (4) ring
def ringSteps(geo):
    """v3's process (washer centre, circle, Otsu in the circle, ring from the outer profile out, inverted, open), the
    black spots of up to pepperMax px cleared by connected components (8-connected; = the pixHMT with every Sel)."""
    pm = OPTIONS["pepperMax"]
    hmt = V3.removePepperHMT
    V3.removePepperHMT = lambda black: (black.copy(), np.zeros_like(black))     # v3's hit-miss not run (cleared below)
    try:
        res = V3.process(geo)
    finally:
        V3.removePepperHMT = hmt
    t0 = time.perf_counter()
    black = res["opened"] == 0
    n, lab, st, _ = cv2.connectedComponentsWithStats(black.astype(np.uint8), 8)
    small = np.isin(lab, [q for q in range(1, n) if st[q, cv2.CC_STAT_AREA] <= int(pm)])
    res["cleaned"] = np.where(black & ~small, 0, 255).astype(np.uint8)
    res["pepper"], res["pepperCC"], res["tHmt"] = small, small, time.perf_counter() - t0
    return res


# ---------------------------------------------------------------------------------------------------- (3) head
def toCrop(m500, sp, geo):
    """A disc-crop mask in v2's 240 x 240 crop."""
    ox, oy = sp["origin"]
    H2 = geo["crop"].shape[0]
    sx0, sy0 = geo["x0"] - ox, geo["y0"] - oy
    out = np.zeros((H2, H2), bool)
    ys0, ys1 = max(sy0, 0), min(sy0 + H2, m500.shape[0])
    xs0, xs1 = max(sx0, 0), min(sx0 + H2, m500.shape[1])
    if ys1 > ys0 and xs1 > xs0:
        out[ys0 - sy0:ys1 - sy0, xs0 - sx0:xs1 - sx0] = m500[ys0:ys1, xs0:xs1]
    return out


def headStage(geo, res, sp):
    """(3) candidates = the union's masks just outside the inner profile (within candGap of the spindle, at most half
    inside it, not the washer); v3's confirmHead on them (legs from the masks, head rules, pickHead). Side auto: both
    axes tried, the one with a confirmed head (the smaller line deviation) kept."""
    gapMap = cv2.distanceTransform((~res["insideInner"]).astype(np.uint8), cv2.DIST_L2, 5)
    wsum = max(int(res["washer"].sum()), 1)
    cands, rejected = [], []
    for m in sp["union"]:
        mk = toCrop(m["mask"], sp, geo)
        a = int(mk.sum())
        if a == 0:
            continue
        gap = float(gapMap[mk].min())
        inner = float((mk & res["insideInner"]).sum() / a)
        wash = float((mk & res["washer"]).sum() / wsum)
        if gap <= float(OPTIONS["candGap"]) and inner <= CAND_INNER_SHARE and wash <= CAND_WASHER_SHARE:
            cands.append(dict(mask=mk, area=a, iou=m["iou"], gamma=m["gamma"], gammas=m["gammas"], held=[]))
        else:
            rejected.append((a, gap, inner, wash))
    res["shortlist"], res["candRejected"] = cands, rejected
    side = V2.PIN_SIDE.get("side", "auto")
    tries = [side] if side in V2.PIN_AXES else ["LH", "RH"]
    outs = []
    for sd in tries:
        V2.PIN_SIDE["side"] = sd
        try:
            ax = float(V2.PIN_AXES[sd])
            res["sides"] = dict(axis=ax, headDeg=ax, head=[], legs=[], how=f"the side {sd}" + (" (auto: both tried)" if side not in V2.PIN_AXES else ""), pieces=[])
            outs.append((sd, V3.confirmHead(res), dict(res["sides"])))
        finally:
            V2.PIN_SIDE["side"] = side
    conf = [o for o in outs if o[1]["confirmed"]]
    sd, hd, sides = (min(conf, key=lambda o: o[1]["best"]["dLine"]) if conf else outs[0])
    res["head"], res["sides"], res["sideUsed"] = hd, sides, sd
    if hd["confirmed"]:
        b = hd["best"]
        u = (np.cos(np.radians(sides["axis"])), np.sin(np.radians(sides["axis"])))
        cx, cy = res["centre"]
        sgn = 1 if (b["cx"] - cx) * u[0] + (b["cy"] - cy) * u[1] >= 0 else -1
        sides["headDeg"] = (sides["axis"] if sgn > 0 else sides["axis"] + 180) % 360
    elif hd.get("legsEnd"):
        sides["headDeg"] = (sides["axis"] if -hd["legsEnd"] > 0 else sides["axis"] + 180) % 360
    return res


def crossVerify(geo, res):
    """(4) the points of the black pieces: inside the head's outer profile, inside a leg mask, the others; the legs =
    the leg masks + the black pieces at the legs' end of the axis."""
    pr = V3.prompts(geo, res)
    res["prompts"] = pr
    hd, sides = res["head"], res["sides"]
    h, w = res["cleaned"].shape
    headFill = np.zeros((h, w), bool)
    if hd.get("best") is not None:
        tmp = np.zeros((h, w), np.uint8)
        cv2.drawContours(tmp, hd["best"]["outline"], -1, 1, -1)
        headFill = tmp > 0
    legMask = np.zeros((h, w), bool)
    for l_ in hd.get("legs", []):
        legMask |= l_["mask"]
    cx, cy = res["centre"]
    a = np.radians(sides.get("headDeg", sides["axis"]))
    u = (np.cos(a), np.sin(a))
    kinds = []
    for x, y, area, q in pr["pos"]:
        xi, yi = int(round(x)), int(round(y))
        if headFill[yi, xi]:
            kinds.append("head")
        elif legMask[yi, xi] or (hd.get("legsEnd") or hd.get("confirmed")) and ((x - cx) * u[0] + (y - cy) * u[1]) < 0:
            kinds.append("leg")
        else:
            kinds.append("other")
    black = (res["cleaned"] == 0) & res["ring"]
    legEnd = np.zeros_like(black)
    if hd.get("confirmed") or hd.get("legsEnd"):
        yy, xx = np.mgrid[0:h, 0:w]
        legEnd = black & (((xx - cx) * u[0] + (yy - cy) * u[1]) < 0)
    res["pointKinds"] = kinds
    res["headPoints"] = kinds.count("head")
    res["legPoints"] = kinds.count("leg")
    res["legsFinal"] = legMask | legEnd
    res["crossVerified"] = res["headPoints"] > 0
    need = OPTIONS["crossRequired"] == CROSS_REQUIRED[0]
    res["ok"] = bool(hd.get("confirmed")) and (res["crossVerified"] or not need)
    return res


# ---------------------------------------------------------------------------------------------------- one picture
def loadOne(path, label, model):
    t0 = time.perf_counter()
    im = cv2.imread(str(path))
    if im is None:
        return dict(name=pathlib.Path(path).name, label=label, im=None, note="unreadable"), None
    im = cv2.resize(im, (1280, 720))
    tm = {}
    sp = samStage(im)
    tm["sam"], tm["union"] = sp["tSam"], sp["tUnion"]
    t1 = time.perf_counter()
    wp = pickWasher(sp, model)
    tm["washerPick"] = time.perf_counter() - t1
    if wp["best"] is None:
        geo = dict(name=pathlib.Path(path).name, label=label, im=im, model=model, sp=sp, wp=wp,
                   note=f"no washer mask among the {len(sp['union'])} masks (radius {wp['Rw']:.0f} +- {WASHER_R_TOL:g}, "
                        f"centre within {WASHER_CENTRE_TOL:g} px of the expected)")
        geo["tm"] = tm
        return geo, None
    t2 = time.perf_counter()
    geo = washerGeometry(path, label, model, im, sp, wp)
    geo.update(sp=sp, wp=wp, model=model)
    if geo.get("crop") is None or geo.get("outline") is None or geo.get("rInner") is None:
        tm["profile"] = time.perf_counter() - t2
        geo["tm"] = tm
        return geo, None
    V3.innerProfile(geo)
    tm["profile"] = time.perf_counter() - t2
    t3 = time.perf_counter()
    res = ringSteps(geo)
    tm["ring"] = time.perf_counter() - t3
    t4 = time.perf_counter()
    headStage(geo, res, sp)
    tm["head"] = time.perf_counter() - t4
    t5 = time.perf_counter()
    crossVerify(geo, res)
    tm["points"] = time.perf_counter() - t5
    tm["total"] = time.perf_counter() - t0
    res["tm"], geo["tm"] = tm, tm
    log(timeLine(geo, res))
    return geo, res


def timeLine(geo, res):
    tm = geo.get("tm") or {}
    sp = geo.get("sp") or {}
    per = ", ".join(f"gamma {g:g} {t['total']:.2f} s (embed {t['embed']:.2f}, YOLO {t['yolo']:.2f}, {t.get('nBoxes', 0)} boxes "
                    f"{t['boxes']:.2f}, grid {t['grid']:.2f})" for g, t in (sp.get("timing") or {}).items())
    return (f"TIME {geo['name']}: {tm.get('total', 0):.2f} s - MobileSAM {tm.get('sam', 0):.2f} s ({OPTIONS['parMode']}, "
            f"{OPTIONS['callMode']}; {per}); union {tm.get('union', 0) * 1000:.0f} ms; washer chosen "
            f"{tm.get('washerPick', 0) * 1000:.0f} ms; v2's profiles {tm.get('profile', 0):.2f} s; ring (Otsu, open, spots) "
            f"{tm.get('ring', 0) * 1000:.0f} ms; head {tm.get('head', 0) * 1000:.0f} ms; points {tm.get('points', 0) * 1000:.0f} ms")


# ---------------------------------------------------------------------------------------------------- pictures
def _layer(img, masks, alpha=0.6):
    """Masks painted largest first, each its own reddish colour (v3's), outlines on top."""
    out = img.copy()
    order = sorted(range(len(masks)), key=lambda k: -int(masks[k].sum()))
    over = out.copy()
    for j in order:
        over[masks[j]] = V3._colour(j)
    out = cv2.addWeighted(over, alpha, out, 1 - alpha, 0)
    for j in order:
        cs, _ = cv2.findContours(masks[j].astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        cv2.drawContours(out, cs, -1, V3._colour(j), 1)
    return out


def _zoom500(geo, img):
    """The disc crop +- MASK_ZOOM round the washer."""
    sp, wp = geo["sp"], geo.get("wp") or {}
    b = wp.get("best")
    cx, cy = (b["cx"], b["cy"]) if b else wp.get("expected", (SAM_R, SAM_R))
    pad = MASK_ZOOM + 2
    big = cv2.copyMakeBorder(img, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=(0, 0, 0))
    x, y = int(round(cx)) + pad, int(round(cy)) + pad
    return big[y - MASK_ZOOM:y + MASK_ZOOM + 1, x - MASK_ZOOM:x + MASK_ZOOM + 1].copy()


def _discBGR(geo):
    ox, oy = geo["sp"]["origin"]
    d = geo["sp"]["disc"]
    crop = geo["im"][oy:oy + d.shape[0], ox:ox + d.shape[1]].copy()
    crop[~d] = 0
    return crop


def unionPicture(geo):
    sp = geo["sp"]
    return _zoom500(geo, _layer(_discBGR(geo), [m["mask"] for m in sp["union"]]))


def stepPicture(geo, res, key):
    sp = geo["sp"]
    if key == "sam":
        tiles = [cv2.cvtColor(sp["bg"], cv2.COLOR_GRAY2BGR)] + [cv2.cvtColor(sp["pics"][g], cv2.COLOR_RGB2BGR) for g in GAMMAS4]
        tiles = [_zoom500(geo, t) for t in tiles]
        return np.vstack([np.hstack(tiles[:2]), np.hstack(tiles[2:])])
    if key == "gen":
        disc = _discBGR(geo)
        tiles = [_zoom500(geo, _layer(disc, [m["segmentation"].astype(bool) for m in sp["perGamma"][g]])) for g in GAMMAS4]
        tiles.append(unionPicture(geo))
        return np.vstack([np.hstack(tiles[:2]), np.hstack(tiles[2:])])
    if key == "washer":
        img = _discBGR(geo)
        wp = geo["wp"]
        for c in wp["cands"]:
            m = sp["union"][c["i"]]["mask"]
            cs, _ = cv2.findContours(m.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            cv2.drawContours(img, cs, -1, (0, 255, 0) if wp["best"] is c else (0, 0, 255), 2 if wp["best"] is c else 1)
        b = wp["best"]
        if b:
            cv2.circle(img, (int(round(b["cx"])), int(round(b["cy"]))), int(round(b["r"])), (255, 0, 0), 1, cv2.LINE_AA)
        return _zoom500(geo, img)
    if res is None:
        return None
    if key == "prof":
        return V3.view(geo, res, V3.drawProfiles(geo, geo["crop"], res["centre"], circle=True))
    if key == "cands":
        img = V3.drawProfiles(geo, geo["crop"])
        return V3.view(geo, res, _layer(img, [c["mask"] for c in res["shortlist"]]) if res["shortlist"] else img)
    if key == "head":
        return headPicture(geo, res)
    if key == "ring":
        return V3.view(geo, res, res["ringInv"])
    if key == "open":
        return V3.view(geo, res, res["opened"])
    if key == "pepper":
        return V3.view(geo, res, res["cleaned"])
    if key == "points":
        return pointsPicture(geo, res)
    return None


def headPicture(geo, res):
    hd = res["head"]
    img = V3.drawProfiles(geo, geo["crop"])
    for l_ in hd.get("legs", []):
        cs, _ = cv2.findContours(l_["mask"].astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        cv2.drawContours(img, cs, -1, LEGS4_COLOUR, 2)
    best = hd.get("best") if hd.get("confirmed") else None
    for c in [c for c in hd.get("cands", []) if c is not best] + ([best] if best is not None else []):
        col, th = (V3.HEAD_OK_COLOUR, 3) if c is best else (V3.HEAD_NOTOK_COLOUR, 1)
        cv2.drawContours(img, c["outline"], -1, col, 1)
        cv2.ellipse(img, (int(round(c["cx"])), int(round(c["cy"]))), (max(int(round(c["a"])), 1), max(int(round(c["b"])), 1)),
                    c["theta"], 0, 360, col, th, cv2.LINE_AA)
    return V3.view(geo, res, img)


def pointsPicture(geo, res):
    img = cv2.cvtColor(res["cleaned"], cv2.COLOR_GRAY2BGR)
    hd = res["head"]
    if hd.get("best") is not None and hd.get("confirmed"):
        cv2.drawContours(img, hd["best"]["outline"], -1, V3.HEAD_OK_COLOUR, 1)
    cs, _ = cv2.findContours(res["legsFinal"].astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    cv2.drawContours(img, cs, -1, LEGS4_COLOUR, 1)
    for (x, y, *_), k in zip(res["prompts"]["pos"], res["pointKinds"]):
        col = POINT_HEAD if k == "head" else POINT_LEG if k == "leg" else POINT_OTHER
        cv2.circle(img, (int(round(x)), int(round(y))), 1, col, -1)
    return V3.view(geo, res, img)


# ---------------------------------------------------------------------------------------------------- text
def stepLines(geo, res, upto):
    sp, wp = geo.get("sp") or {}, geo.get("wp") or {}
    tm = geo.get("tm") or {}
    ok = res is not None and res.get("ok")
    lines = [f"{geo['name']} ({geo.get('label') or '-'}), model {geo.get('model')}, side {V2.PIN_SIDE.get('side')}: "
             + ("OK" if ok else "NOT OK"),
             timeLine(geo, res or {}), ""]
    for n_, (k, title) in enumerate(STEPS[:upto + 1], 1):
        lines.append(f"{n_}. {title}")
        if k == "sam":
            lines.append(f"   disc r {SAM_R} round {SAM_CENTRE} (crop origin {sp.get('origin')}), background normalisation "
                         f"{BG_TILE4} x {BG_TILE4}, gamma {', '.join(f'{g:g}' for g in GAMMAS4)} (255 (v/255)^(1/gamma)), final "
                         f"bilateral {FINAL_BILATERAL}; YOLO conf {OPTIONS['yoloConf']:g}, IoU {OPTIONS['yoloIou']:g}; masks "
                         f"{OPTIONS['areaMin']:g} - {OPTIONS['areaMax']:g} px; grid {OPTIONS['pointsPerSide']:g} per side")
        elif k == "gen":
            for g in GAMMAS4:
                ms, t = sp["perGamma"][g], sp["timing"][g]
                lines.append(f"   gamma {g:g}: {len(ms)} masks ({sum(m['how'] == 'box' for m in ms)} from {t.get('nBoxes', 0)} YOLO boxes, "
                             f"{sum(m['how'] == 'grid' for m in ms)} from the grid{' of ' + str(t['nGrid']) if 'nGrid' in t else ' - not run'}); "
                             f"{t['total']:.2f} s")
            lines.append(f"   union: {len(sp['union'])} distinct masks (IoU > {OPTIONS['dupIou']:g} = the same): "
                         + ", ".join(f"{m['area']} px (gamma {V3._gam(m)})" for m in sorted(sp["union"], key=lambda m: -m["area"])))
        elif k == "washer":
            for c in sorted(wp.get("cands", []), key=lambda c: -c["share"])[:8]:
                lines.append(f"   {'>> ' if wp.get('best') is c else '   '}mask {c['area']} px (gamma {'/'.join(f'{g:g}' for g in c['gammas'])}): "
                             f"circle r {c['r']:.1f} (washer {wp['Rw']:.1f}), centre {c['dC']:.1f} px from the expected, "
                             f"{c['share']:.2f} of its outline on the circle{'' if c['ok'] else ' - not the washer'}")
            if not wp.get("best"):
                lines.append(f"   no washer mask - {geo.get('note')}")
        elif k == "prof":
            if res is None:
                lines.append(f"   not processed - {geo.get('note')}")
                break
            fit = geo.get("outlineFit") or {}
            lines.append(f"   outer profile: {len(geo['outline']['pts'])} points, scallop amplitude {fit.get('scallop', 0):.2f} px; "
                         f"inner profile: {geo['innerNote']}")
        elif k == "cands":
            lines.append(f"   {len(res['shortlist'])} candidates (within {OPTIONS['candGap']:g} px of the spindle, <= "
                         f"{CAND_INNER_SHARE:g} inside it, <= {CAND_WASHER_SHARE:g} of the washer): "
                         + ", ".join(f"{c['area']} px (gamma {V3._gam(c)})" for c in res["shortlist"])
                         + f"; {len(res['candRejected'])} other masks")
        elif k == "head":
            hd = res["head"]
            lines.append(f"   side {res['sideUsed']}, pin axis {res['sides']['axis']:.1f} deg - HEAD "
                         f"{'CONFIRMED' if hd.get('confirmed') else 'NOT CONFIRMED'}: {hd.get('note', '-')}")
            lines.append(f"   legs: " + (f"the {hd['legsDeg']:.0f} deg end - " if hd.get("legsEnd") else "") + hd.get("legsHow", "-")
                         + (" (" + "; ".join(f"{l_['area']} px, aspect {l_['aspect']:.1f}" for l_ in hd.get("legs", [])) + ")" if hd.get("legs") else ""))
            yn = lambda b: "ok" if b else "FAIL"
            for c in hd.get("cands", []):
                ck = c["checks"]
                lines.append(f"   {'>> ' if c is hd.get('best') else '   '}{c['name']}: outer profile {c['area']} px / oval "
                             f"{c['ovalArea']:.0f} = {c['fill']:.2f} {yn(ck['fill'])}; aspect {c['aspect']:.1f} {yn(ck['compact'])}; "
                             f"{c['along']} axis {c['dAxis']:.0f} deg off {yn(ck['axis'])}; direction {c['dDir']:.0f} off "
                             f"{yn(ck['direction'])}; balance {c['balance']:.2f} {yn(ck['balance'])}; gap {c['gap']:.1f} px "
                             f"{yn(ck['touching'])}; off the head line {c['dLine']:.1f} deg")
        elif k == "ring":
            lines.append(f"   Otsu {res['otsuT']:.0f} (circle r {OPTIONS['circleR']:g}); ring {int(res['ring'].sum())} px")
        elif k == "open":
            lines.append(f"   kernel {OPTIONS['openK']:g}: black {int((res['opened'] == 0).sum())} px")
        elif k == "pepper":
            lines.append(f"   spots of <= {OPTIONS['pepperMax']:g} px cleared: {int(res['pepper'].sum())} px "
                         f"({res['tHmt'] * 1000:.1f} ms); black left {int((res['cleaned'] == 0).sum())} px")
        elif k == "points":
            lines.append(f"   {len(res['prompts']['pos'])} points: {res['headPoints']} in the head, {res['legPoints']} in the legs; "
                         f"legs {int(res['legsFinal'].sum())} px (leg masks + black pieces at the legs' end)")
            lines.append(f"   cross-verify: {'the head holds ' + str(res['headPoints']) + ' point(s)' if res['crossVerified'] else 'NO black piece inside the head'}"
                         f" (required: {OPTIONS['crossRequired']}) -> {'OK' if res['ok'] else 'NOT OK'}")
    return lines


# ---------------------------------------------------------------------------------------------------- batch
def runAuto(folder, model):
    items = picturesIn(folder)
    log(f"{len(items)} pictures in {folder}; {OPTIONS['parMode']}; {OPTIONS['callMode']}")
    done = oks = 0
    times = []
    for p, lab in items:
        try:
            geo, res = loadOne(p, lab, model)
        except Exception as e:
            traceback.print_exc()
            log(f"{p.name}: exception {e}")
            continue
        if res is None:
            log(f"{p.name} ({lab or '-'}): not processed - {geo.get('note')}")
            continue
        done += 1
        oks += bool(res["ok"])
        times.append(geo["tm"]["total"])
        log("\n".join(stepLines(geo, res, len(STEPS) - 1)) + "\n")
    t = f"; time per picture {np.mean(times):.2f} s (median {np.median(times):.2f}, max {max(times):.2f})" if times else ""
    log(f"RESULT {done} of {len(items)} pictures through every step; OK {oks}, NOT OK {done - oks}{t}")


# ---------------------------------------------------------------------------------------------------- window
def main():
    from PySide6.QtCore import Qt, QObject, Signal, QTimer
    from PySide6.QtGui import QImage, QPixmap
    from PySide6.QtWidgets import (QApplication, QComboBox, QDoubleSpinBox, QSpinBox, QFileDialog, QFrame, QGridLayout,
                                   QHBoxLayout, QLabel, QMainWindow, QPlainTextEdit, QPushButton, QSizePolicy, QVBoxLayout, QWidget)

    class Picture(QLabel):
        def __init__(self, title):
            super().__init__()
            self.setAlignment(Qt.AlignCenter)
            self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
            self.setStyleSheet("QLabel { background: black; }")
            self.setToolTip(title)
            self.bgr = None

        def show_(self, bgr):
            self.bgr = bgr
            self._draw()

        def _draw(self):
            if self.bgr is None:
                self.clear()
                return
            rgb = np.ascontiguousarray(cv2.cvtColor(V3._bgr(self.bgr), cv2.COLOR_BGR2RGB))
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
            self.setWindowTitle("Study_SplitPin_Steps_NoColour_v4 - one MobileSAM pass (3 gammas in parallel), washer, head, legs")
            self.items, self.geo, self.res, self.step, self.busy = [], None, None, -1, False
            self.afterLoadStep, self.loadedKey, self.verdicts = 0, None, {}
            self.autoRun = self.autoStarted = False
            self.bridge = Bridge()
            self.bridge.loaded.connect(self.onLoaded)
            self.bridge.status.connect(lambda s: self.status.setText(s))
            central = QWidget()
            lay = QVBoxLayout(central)
            row = QHBoxLayout()
            fb = QPushButton("Folder...")
            fb.clicked.connect(self.chooseFolder)
            self.pictureBox = QComboBox()
            self.pictureBox.setMinimumWidth(320)
            prev, nxt = QPushButton("< Picture"), QPushButton("Picture >")
            prev.clicked.connect(lambda: self.act(0, move=-1))
            nxt.clicked.connect(lambda: self.act(0, move=+1))
            self.nextRunAll = QPushButton("Load next Picture and Run all")
            self.nextRunAll.clicked.connect(lambda: self.act(len(STEPS) - 1, move=+1))
            self.model = QComboBox()
            self.model.addItems(["DOST", "DOSTPLUS"])
            self.model.setCurrentText(S.arg("--model", "DOST").upper())
            self.side = QComboBox()
            self.side.addItems(["LH", "RH", "auto"])
            self.side.setCurrentText(V2.PIN_SIDE["side"])
            self.nextButton, back, runAll, reset = QPushButton("Next Step"), QPushButton("Back"), QPushButton("Run all"), QPushButton("Reset")
            self.nextButton.clicked.connect(lambda: self.act(self.step + 1))
            back.clicked.connect(lambda: self.act(self.step - 1))
            runAll.clicked.connect(lambda: self.act(len(STEPS) - 1))
            reset.clicked.connect(lambda: self.act(0))
            self.stepLabel = QLabel("")
            for wdg in (fb, self.pictureBox, prev, nxt, self.nextRunAll, QLabel("Model"), self.model, QLabel("Side"), self.side,
                        self.nextButton, back, runAll, reset, self.stepLabel):
                row.addWidget(wdg)
            rows = [QHBoxLayout() for _ in range(3)]
            target = [rows[0]]
            self.valueBoxes = {}

            def combo(key, label, items):
                c = QComboBox()
                c.addItems(items)
                c.setCurrentText(OPTIONS[key])
                target[0].addWidget(QLabel(label))
                target[0].addWidget(c)
                self.valueBoxes[key] = c

            def spin(key, label, lo, hi, step, dec):
                sp = QDoubleSpinBox() if dec else QSpinBox()
                if dec:
                    sp.setDecimals(dec)
                sp.setRange(lo, hi)
                sp.setSingleStep(step)
                sp.setValue(OPTIONS[key])
                target[0].addWidget(QLabel(f"{label} [{DEFAULTS[key]:g}]"))
                target[0].addWidget(sp)
                self.valueBoxes[key] = sp

            combo("parMode", "MobileSAM", PAR_MODES)
            combo("callMode", "calls", CALL_MODES)
            spin("yoloConf", "conf", 0.0, 1.0, 0.01, 2)
            spin("yoloIou", "IoU", 0.0, 1.0, 0.05, 2)
            spin("areaMin", "mask px from", 1, 5000, 5, 0)
            spin("areaMax", "to", 1, 100000, 100, 0)
            spin("dupIou", "same mask IoU >", 0.5, 1.0, 0.01, 2)
            target[0] = rows[1]
            spin("candGap", "head candidate: gap to spindle <= px", 0.0, 30.0, 0.5, 1)
            spin("circleR", "ring to r", 30, 78, 1, 0)
            spin("openK", "open kernel", 1, 31, 2, 0)
            spin("pepperMax", "spots <= px", 0, 50, 1, 0)
            combo("crossRequired", "cross-verify required", CROSS_REQUIRED)
            self.runPics = QPushButton("Run pictures one after another")
            self.runPics.clicked.connect(self.toggleRunPictures)
            rows[1].addWidget(self.runPics)
            self.countLabel = QLabel("")
            self.countLabel.setStyleSheet("QLabel { font-weight: bold; }")
            rows[1].addWidget(self.countLabel)
            cr = QPushButton("Reset counts")
            cr.clicked.connect(lambda: (self.verdicts.clear(), self.showCounts()))
            rows[1].addWidget(cr)
            target[0] = rows[2]
            spin("headFillMin", "head: outer profile / oval from", 0.0, 2.0, 0.01, 2)
            spin("headFillMax", "to", 0.0, 2.0, 0.01, 2)
            spin("headAspect", "aspect <=", 1.0, 10.0, 0.1, 1)
            spin("headAxisTol", "axis tol", 0.0, 45.0, 1.0, 1)
            spin("headDirTol", "direction tol", 0.0, 90.0, 1.0, 1)
            spin("headBalance", "balance >=", 0.0, 1.0, 0.05, 2)
            spin("headGap", "gap <= px", 0.0, 60.0, 0.5, 1)
            spin("legAspect", "leg aspect >=", 1.0, 20.0, 0.5, 1)
            spin("legSpread", "V >= deg", 0.0, 90.0, 1.0, 0)
            spin("headLineSig", "line sig. deg", 0.0, 45.0, 0.5, 1)
            spin("headOvalMin", "tie-break oval >= px", 0.0, 2000.0, 5.0, 0)
            d = QPushButton("Defaults")
            d.clicked.connect(self.setDefaults)
            rows[2].addWidget(d)
            self.showCounts()
            row.addStretch(1)
            lay.addLayout(row)
            for r_ in rows:
                r_.addStretch(1)
                lay.addLayout(r_)
            mid = QFrame()
            grid = QGridLayout(mid)
            grid.setContentsMargins(0, 0, 0, 0)
            self.pics = [Picture(t) for t in ("Steps", "Union of the masks (3 gammas)", "Washer profiles, head, legs",
                                              "Ring: spots cleared, points")]
            self.captions = []
            for i, pic in enumerate(self.pics):
                box = QWidget()
                bl = QVBoxLayout(box)
                bl.setContentsMargins(0, 0, 0, 0)
                bl.setSpacing(2)
                cap = QLabel(pic.toolTip())
                cap.setStyleSheet("QLabel { font-weight: bold; }")
                self.captions.append(cap)
                bl.addWidget(cap)
                bl.addWidget(pic, 1)
                box.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
                grid.addWidget(box, i // 2, i % 2)
            for k in (0, 1):
                grid.setRowStretch(k, 1)
                grid.setColumnStretch(k, 1)
            self.text = QPlainTextEdit()
            self.text.setReadOnly(True)
            self.status = QLabel("")
            left = QWidget()
            ll = QVBoxLayout(left)
            ll.setContentsMargins(0, 0, 0, 0)
            ll.addWidget(self.text, 1)
            ll.addWidget(self.status)
            lower = QWidget()
            lw = QHBoxLayout(lower)
            lw.setContentsMargins(0, 0, 0, 0)
            lw.addWidget(left, 25)
            lw.addWidget(mid, 75)
            lay.addWidget(lower, 1)
            self.setCentralWidget(central)
            if folder:
                self.setFolder(pathlib.Path(folder))

        def chooseFolder(self):
            chosen = QFileDialog.getExistingDirectory(self, "Folder of split pin pictures", str(HERE))
            if chosen:
                self.setFolder(pathlib.Path(chosen))

        def showCounts(self):
            n, ok = len(self.verdicts), sum(self.verdicts.values())
            self.countLabel.setText(f"processed {n}: OK {ok}, NOT OK {n - ok}")

        def setFolder(self, folder):
            self.verdicts = {}
            self.showCounts()
            self.items = picturesIn(folder)
            self.pictureBox.clear()
            self.pictureBox.addItems([f"{lab or '-'}  {p.name}" for p, lab in self.items])
            self.status.setText(f"{len(self.items)} pictures in {folder}")
            self.loadedKey = None
            if self.items:
                self.act(0)

        def readBoxes(self):
            for k, wdg in self.valueBoxes.items():
                OPTIONS[k] = wdg.currentText() if isinstance(wdg, QComboBox) else wdg.value()
            V3.MASK_DUP_IOU = float(OPTIONS["dupIou"])
            V2.PIN_SIDE["side"] = self.side.currentText()

        def act(self, step, move=0):
            """Every action button: reads the boxes; anything changed since the shown result -> the picture run again."""
            if self.busy:
                self.status.setText("still working - wait")
                return
            if move:
                self.pictureBox.setCurrentIndex(max(0, min(self.pictureBox.currentIndex() + move, self.pictureBox.count() - 1)))
            self.readBoxes()
            key = (self.pictureBox.currentIndex(), self.model.currentText(), self.side.currentText(), tuple(sorted(OPTIONS.items())))
            if self.geo is None or key != self.loadedKey:
                self.afterLoadStep = step
                self.load(key)
            else:
                self.goto(step)

        def load(self, key):
            i = self.pictureBox.currentIndex()
            if not (0 <= i < len(self.items)):
                return
            self.busy = True
            self.nextButton.setEnabled(False)
            p, lab = self.items[i]
            self.pendingKey = key
            self.status.setText(f"{p.name}: MobileSAM ({OPTIONS['parMode']}), washer, head, legs ...")
            threading.Thread(target=self._load, args=(p, lab, self.model.currentText()), daemon=True).start()

        def _load(self, p, lab, model):
            try:
                if _MODELS["sets"] is None:
                    self.bridge.status.emit(f"Loading {len(GAMMAS4)} MobileSAM + YOLO sets ...")
                self.bridge.loaded.emit(loadOne(p, lab, model))
            except Exception as e:
                traceback.print_exc()
                self.bridge.loaded.emit((dict(name=p.name, label=lab, im=None, note=f"exception: {e}"), None))

        def onLoaded(self, out):
            self.busy = False
            self.nextButton.setEnabled(True)
            self.geo, self.res = out
            self.loadedKey = self.pendingKey
            self.verdicts[self.geo["name"]] = bool(self.res is not None and self.res.get("ok"))
            self.showCounts()
            tm = self.geo.get("tm") or {}
            self.status.setText(f"{self.geo['name']} ({self.geo.get('label') or '-'}) "
                                + ("OK" if self.res is not None and self.res.get("ok") else "NOT OK")
                                + (f" - {tm['total']:.2f} s (MobileSAM {tm.get('sam', 0):.2f} s)" if "total" in tm else "")
                                + (f" - {self.geo.get('note')}" if self.res is None else ""))
            if self.res is None and self.geo.get("sp") is None:
                for pic in self.pics:
                    pic.show_(None)
                im = self.geo.get("im")
                self.pics[0].show_(None if im is None else np.ascontiguousarray(im))
                self.text.setPlainText(f"{self.geo['name']}: not processed - {self.geo.get('note')}")
            else:
                step, self.afterLoadStep = self.afterLoadStep, 0
                self.goto(step if self.res is not None else min(step, 3))
            if self.autoRun:
                self.autoDone()

        def toggleRunPictures(self):
            if self.autoRun:
                self.autoRun = False
                self.runPics.setText("Run pictures one after another")
                return
            self.autoRun, self.autoStarted = True, False
            self.runPics.setText("Stop")
            self.autoStep()

        def autoStep(self):
            if not self.autoRun:
                return
            self.act(len(STEPS) - 1, move=+1 if self.autoStarted else 0)
            self.autoStarted = True
            if not self.busy:
                self.autoDone()

        def autoDone(self):
            V3.playHeadSound(bool(self.res is not None and self.res.get("ok")))
            if self.pictureBox.currentIndex() >= self.pictureBox.count() - 1:
                self.autoRun = False
                self.runPics.setText("Run pictures one after another")
                self.status.setText(self.status.text() + " - last picture")
                return
            QTimer.singleShot(400, self.autoStep)

        def setDefaults(self):
            for k, wdg in self.valueBoxes.items():
                (wdg.setCurrentText if isinstance(wdg, QComboBox) else wdg.setValue)(DEFAULTS[k])

        def goto(self, step):
            if self.geo is None:
                return
            last = len(STEPS) - 1 if self.res is not None else 2
            self.step = max(0, min(step, last))
            key, title = STEPS[self.step]
            self.pics[0].show_(stepPicture(self.geo, self.res, key))
            self.captions[0].setText(f"Step {self.step + 1} of {len(STEPS)}: {title}")
            reached = {k for k, _ in STEPS[:self.step + 1]}
            self.pics[1].show_(unionPicture(self.geo) if "gen" in reached else None)
            self.pics[2].show_(headPicture(self.geo, self.res) if self.res is not None and "head" in reached else None)
            self.pics[3].show_(pointsPicture(self.geo, self.res) if self.res is not None and "points" in reached else None)
            self.stepLabel.setText(f"step {self.step + 1} / {len(STEPS)}")
            self.text.setPlainText("\n".join(stepLines(self.geo, self.res, self.step)))

    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    try:
        from frontend.QtMessages import installQtMessageHandler
        installQtMessageHandler()
    except Exception:
        pass
    flagsWithValue = {S.arg(f) for f in ("--model", "--side")}
    folder = next((a for a in sys.argv[1:] if not a.startswith("--") and a not in flagsWithValue), None)
    w = Window(folder or str(HERE / "splitpin_images_30nov"))
    w.resize(1600, 1000)
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    side = (S.arg("--side") or "auto").upper()
    V2.PIN_SIDE["side"] = "auto" if side not in ("LH", "RH") else side
    if "--sequential" in sys.argv:
        OPTIONS["parMode"] = PAR_MODES[1]
    if "--one-by-one" in sys.argv:
        OPTIONS["callMode"] = CALL_MODES[1]
    if "--auto" in sys.argv:
        flagsWithValue = {S.arg(f) for f in ("--model", "--side")}
        folder = next((a for a in sys.argv[1:] if not a.startswith("--") and a not in flagsWithValue), None)
        runAuto(pathlib.Path(folder) if folder else HERE / "splitpin_images_30nov", S.arg("--model", "DOST").upper())
    else:
        main()
