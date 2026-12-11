"""
Study_SplitPin_Steps_NoColour_v5 (CHANGES 456, Uddi 2026-12-11 21:03) = v4 (CHANGES 443 - 455) with one addition: when
the washer was found and v4's rules confirmed no head on either side tried (the three gammas gave no head mask), the
head's oval is looked for as v1 does - `headFromOvalOrRules(headByOval(geo, GUI_DEFAULTS, side), rules head)` (CHANGES
301 / 314: the oval ring slid round the 4 axis ends over the wire map, the rules head for "eye" / "only"). Only the oval
is found there; the filled oval then stands for the head's mask (direction 1, region X's head blob, cross-verify). The
functions are v2's, word for word v1's (headWireMap, headByOval, headFromOvalOrRules, findHeadBlue, runGuiPipeline,
GUI_DEFAULTS); the rules head is v2.geometry's `geo["head"]` (findHeadBlue), already made for every picture.

v4's description:
Study_SplitPin_Steps_NoColour_v4 (CHANGES 443, re-stated by Uddi 2026-12-11 16:36 -> CHANGES 444) - v3's split pin check
from one MobileSAM pass, made fast.

(1) MobileSAM + YOLO as SAMSegmentation_v0.996 on the disc r 250 round (644, 342) (in production: the hub centre from
    checkHub()) - bg norm 40 x 40, Final Bilateral on, Grid+ on, conf 0.02, IoU 0.5, masks 50 - 10000 px - on three
    pictures, gamma 0.75, 1.0 and 2.0, each on its own model set in its own thread (or one set in turn);
(2) the hub holes from the gamma-2.0 masks (checkHub()'s grouping and set filters, FindHubHoles' holes / bolts rules),
    their centre;
(3) from that centre (+ the washer's hub offset), each gamma's washer mask; the outer profile from them (median of their
    outermost radius per degree, the robust harmonic fit), then v2's profile steps and the inner profile;
(4) the washer centre - top left: the washer masks, the profiles, the centre;
(5) every gamma's masks in the disc r 80 round it, the washer's out; (6) unique masks: the same object (IoU) or a part of
    one kept (contained, and not much smaller) dropped - top right;
(7) the pin head by v3's rules (CHANGES 428 - 438) on the unique masks - bottom left: the ovals and the LH / RH centre
    line;
(8) the ring from the outer profile (+ 1 px) out to r 60: Otsu, open, spots <= 11 px cleared (connected components = the
    pixHMT with every Sel); the black pieces away from the head = the legs; the unique masks whose outer profile in the
    ring is largely legs overlaid - bottom right; the points in the head cross-verify it.
OK = head confirmed and (cross-verify required ->) a black piece's point inside the head's outer profile.

Speed: the YOLO boxes (and the grid points when they give under 5 masks) of a picture go to MobileSAM in one call
("one by one (as v3)" for comparison - the same masks); spots by connected components. Every stage timed.

Usage: python Study_SplitPin_Steps_NoColour_v5.py [folder] --side LH|RH|auto [--model DOST|DOSTPLUS] [--auto]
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
HOLES_GAMMA = 2.0                          # (2) the hub holes from this gamma's masks
DUP_IOU4 = 0.85                            # (6) the same object: IoU above this
SUBSET_IN = 0.90                           # (6) a part of a kept mask: at least this share of it inside the kept one ...
SUBSET_RATIO = 0.50                        # (6) ... and at least this share of the kept one's area (smaller parts stay)
DISC_R4 = 80                               # (5) the disc round the washer centre the masks are looked at in
INSIDE_MIN = 0.50                          # (5) a mask counts when at least this share of it lies in that disc
LEG_MATCH = 0.60                           # (8) a leg mask: at least this share of its outer profile in the ring is legs
WASHER_R_TOL = 8.0                         # (2) the washer mask's circle radius within this of v2's washer radius
WASHER_CENTRE_TOL = 20.0                   # (2) ... its centre within this of the expected washer centre
CAND_INNER_SHARE = 0.50                    # (3) ... at most this share of it inside the inner profile
CAND_WASHER_SHARE = 0.25                   # (3) ... covering at most this share of the washer (else it is the washer)
PEPPER_MAX4 = 11                           # (4) black spots of up to this many px cleared (Uddi: "raise it to 11")
CROSS_REQUIRED = ("yes", "no")             # (4) OK needs a black piece's point inside the head's outer profile
PAR_MODES = ("3 model sets in parallel", "1 model set, one gamma after another")
CALL_MODES = ("batched (one call for all boxes / points)", "one by one (as v3)")
STREAM_MODES = ("own CUDA stream per thread", "shared default stream")   # CHANGES 448 (a)
BOX_BATCH = 16                             # CHANGES 449 (b): boxes decoded this many a call (the last call padded)
GPU_MEM_CAP = 0.80                         # CHANGES 449 (d): PyTorch's share of the GPU's memory at most (0 = no cap)
WASHER_AREA = (0.4, 1.6)                   # CHANGES 448 (d): a washer mask's area within these times pi Rw^2 (ring ~0.65, disc ~1.1)
POINT_HEAD, POINT_LEG, POINT_OTHER = (0, 255, 255), (0, 220, 0), (0, 0, 255)
LEGS4_COLOUR = (255, 160, 0)
X_PAST = 5                                 # CHANGES 451 (a): E this many px beyond the scallop outline, opposite the head
X_ARC_DEG = 45                             # (b) E1 / E2: the outline (pushed out X_PAST) traced this far either side of E
X_EDGE_DEG = 95                            # (b) the lines from E1 / E2 at this angle to direction 1 (head -> washer centre)
X_BILATERAL = (5, 50, 75)
X_PEPPER = 9                               # CHANGES 453: black spots of up to this many px cleared - only those not touching
                                           # the ring's border (the legs and the head touch it and are never cleared)                  # (c) bilateral (d, sigmaColor, sigmaSpace) before Otsu in the ring
PICTURE_GAPS_S, PICTURE_GAP_S = (1, 2, 3, 4, 5), 2   # CHANGES 452: seconds between pictures in "Run pictures one after another"
X_OK_COLOUR, X_NOTOK_COLOUR = (0, 200, 0), (0, 0, 255)
WASHER_SHARE_MIN = 0.60                    # CHANGES 457: a washer mask counts when this share of its outline is on its circle ...
WASHER_AGREE_PX = 2.0                      # ... and the masks kept agree within this (radius and centre); see washerStage
FALLBACK_COLOUR = (255, 255, 0)            # CHANGES 456: the head oval of v1's search (cyan) in the head panel
FALLBACK_ON = ("yes", "no")                # CHANGES 456: v1's head oval when v4's rules find no head

OPTIONS = V3.OPTIONS                       # one dict: v3's head rules read it too
DEFAULTS = dict(V3.DEFAULTS)
DEFAULTS.update(pepperMax=PEPPER_MAX4, yoloConf=CONF4, yoloIou=IOU4, areaMin=AREA_MIN4, areaMax=AREA_MAX4,
                pointsPerSide=GRID_PER_SIDE, dupIou=DUP_IOU4, subsetIn=SUBSET_IN, subsetRatio=SUBSET_RATIO, discR=DISC_R4,
                insideMin=INSIDE_MIN, legMatch=LEG_MATCH, crossRequired=CROSS_REQUIRED[0],
                xPast=X_PAST, xPepper=X_PEPPER, legsSingle=V3.LEGS_SINGLE[1], fallbackOn=FALLBACK_ON[0], washerShareMin=WASHER_SHARE_MIN, washerAgree=WASHER_AGREE_PX, xArc=X_ARC_DEG, xEdge=X_EDGE_DEG,
                parMode=PAR_MODES[0], callMode=CALL_MODES[0], streamMode=STREAM_MODES[0], memCap=GPU_MEM_CAP)
OPTIONS.clear()
OPTIONS.update(DEFAULTS)

STEPS = (
    ("sam", "(1) MobileSAM input: disc r 250, background normalised, gamma 0.75 / 1.0 / 2.0, final bilateral"),
    ("gen", "(1) the masks of each gamma (0.75 top left, 1.0 top right, 2.0 bottom left)"),
    ("holes", "(2) the hub holes from the gamma-2.0 masks (green) and the hub centre (red)"),
    ("washer", "(3) (4) the washer masks (magenta), outer / inner profile, the washer centre (red; blue = hub + offset)"),
    ("unique", "(5) (6) the unique masks in the disc r 80 round the washer centre (the washer's masks out)"),
    ("head", "(7) the pin head: ovals (thick green = the head, red = not), the LH / RH centre line (grey)"),
    ("ring", "(8) the ring (outer profile + 1 px to r 60) through Otsu, inverted"),
    ("open", "(8) open, circular kernel"),
    ("pepper", "(8) black spots cleared (connected components)"),
    ("legs", "(8) the legs (dark blue), the leg masks overlaid (light blue), head (green), points"),
    ("xlegs", "(9) ring r 60 (outer profile + 1 px out): bilateral, Otsu, inverted, open, loose spots cleared (orange); the head's blob out (green) = the legs"),
    ("regionx", "(9) region X (green OK / red NOT OK), head mask green; legs in region X red / leg masks green"),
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
    stream = torch.cuda.Stream() if dev == "cuda" else None          # CHANGES 448 (a): its own CUDA stream
    return dict(k=k, pred=pred, yolo=yolo, device=dev, stream=stream)


def modelSets():
    with _LOAD_LOCK:
        if _MODELS["sets"] is None:
            t0 = time.perf_counter()
            import torch
            cap = float(OPTIONS.get("memCap", GPU_MEM_CAP))
            if torch.cuda.is_available() and cap > 0:
                # CHANGES 449 (d): PyTorch may not take more than this share of the card - past it, an out-of-memory error
                # (the picture fails, loudly) instead of a silent spill into system memory
                torch.cuda.set_per_process_memory_fraction(cap, 0)
                log(f"MODELS PyTorch capped at {cap:.0%} of the GPU's {torch.cuda.get_device_properties(0).total_memory / 1024 ** 3:.1f} GB")
            _MODELS["sets"] = [loadSet(k) for k in range(len(GAMMAS4))]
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
    cuda = mset["device"] == "cuda"
    import contextlib
    own = cuda and mset.get("stream") is not None and OPTIONS["streamMode"] == STREAM_MODES[0]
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


def gpuState():
    """CHANGES 448 (b): temperature, clocks, power, use, memory of the GPU (NVML if installed, else nvidia-smi), and
    PyTorch's memory in use / reserved. {} on a machine without a CUDA GPU."""
    import torch
    if not torch.cuda.is_available():
        return {}
    out = dict(alloc=torch.cuda.memory_allocated() / 1024 ** 3, reserved=torch.cuda.memory_reserved() / 1024 ** 3)
    try:
        import pynvml
        pynvml.nvmlInit()
        h = pynvml.nvmlDeviceGetHandleByIndex(0)
        out.update(temp=pynvml.nvmlDeviceGetTemperature(h, pynvml.NVML_TEMPERATURE_GPU),
                   sm=pynvml.nvmlDeviceGetClockInfo(h, pynvml.NVML_CLOCK_SM),
                   mem=pynvml.nvmlDeviceGetClockInfo(h, pynvml.NVML_CLOCK_MEM),
                   power=pynvml.nvmlDeviceGetPowerUsage(h) / 1000.0,
                   util=pynvml.nvmlDeviceGetUtilizationRates(h).gpu,
                   used=pynvml.nvmlDeviceGetMemoryInfo(h).used / 1024 ** 3,
                   throttle=pynvml.nvmlDeviceGetCurrentClocksThrottleReasons(h), src="NVML")
    except Exception:
        try:
            import subprocess
            q = "temperature.gpu,clocks.sm,clocks.mem,power.draw,utilization.gpu,memory.used,clocks_throttle_reasons.active"
            r = subprocess.run(["nvidia-smi", f"--query-gpu={q}", "--format=csv,noheader,nounits"], capture_output=True,
                               text=True, timeout=3)
            v = [x.strip() for x in r.stdout.strip().split("\n")[0].split(",")]
            num = lambda x: float(x) if x.replace(".", "", 1).isdigit() else None
            out.update(temp=num(v[0]), sm=num(v[1]), mem=num(v[2]), power=num(v[3]), util=num(v[4]),
                       used=(num(v[5]) or 0) / 1024, throttle=v[6], src="nvidia-smi")
        except Exception as e:
            out["src"] = f"not read ({e})"
    return out


def _isOom(e):
    """CHANGES 450 (a): a CUDA out-of-memory error (torch.OutOfMemoryError; older PyTorch: a RuntimeError saying so)."""
    import torch
    return isinstance(e, getattr(torch, "OutOfMemoryError", ())) or "out of memory" in str(e).lower()


def samStage(im):
    """(1) the three gammas' masks (in parallel: one model set each, a thread each; or one set in turn)."""
    sets = modelSets()
    tp = time.perf_counter()
    sp = samPictures(im)
    tPrep = time.perf_counter() - tp
    batched = OPTIONS["callMode"] == CALL_MODES[0]
    t0 = time.perf_counter()
    sp["oom"] = None
    if OPTIONS["parMode"] == PAR_MODES[0]:
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(GAMMAS4)) as ex:
            futs = {g: ex.submit(generate, sets[i], sp["pics"][g], batched) for i, g in enumerate(GAMMAS4)}
        # CHANGES 450 (a): every thread finished before anything is judged. The three sets' MobileSAM encoders and mask
        # decoders at the same moment can pass the GPU share allowed (3.2 GB of the laptop's 4 GB): the gammas whose thread
        # ran out of memory are run again one after another on the first set once the others are done and PyTorch's cache
        # is given back (before: the exception ended the picture, the cache was never given back, and every later picture
        # ran out of memory too). Another exception is raised as before.
        errs = {g: f.exception() for g, f in futs.items()}
        bad = [g for g, e in errs.items() if e is not None and _isOom(e)]
        other = next((e for g, e in errs.items() if e is not None and g not in bad), None)
        if other is not None:
            raise other
        res = {g: f.result() for g, f in futs.items() if g not in bad}
        if bad:
            msg = str(errs[bad[0]]).split(". ")[0]
            for e in errs.values():
                if e is not None:
                    e.__traceback__ = None
            del futs, errs
            freeGpuCache({})
            tr = time.perf_counter()
            for g in bad:
                res[g] = generate(sets[0], sp["pics"][g], batched)
            sp["oom"] = (f"GPU out of memory with {len(GAMMAS4)} sets in parallel ({msg}) - gamma "
                         f"{', '.join(f'{g:g}' for g in bad)} run again on one set ({time.perf_counter() - tr:.2f} s)")
            log(f"   {sp['oom']}")
    else:
        res = {g: generate(sets[0], sp["pics"][g], batched) for g in GAMMAS4}
    for g in GAMMAS4:                       # CHANGES 447: when each thread started / ended after the stage began
        res[g][1]["from"], res[g][1]["to"] = res[g][1]["start"] - t0, res[g][1]["end"] - t0
    sp.update(perGamma={g: res[g][0] for g in GAMMAS4}, timing={g: res[g][1] for g in GAMMAS4}, tSam=time.perf_counter() - t0,
              tPrep=tPrep)
    return sp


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
    import camera.CheckSplitPinAndWasher as SPM
    SPM.logBoth = lambda *a, **k: None
    off = tuple(SP.HUB_OFFSET_DOSTPLUS if model == "DOSTPLUS" else SP.HUB_OFFSET_DOST)
    ox, oy = sp["origin"]
    hx, hy = (hub["cx"], hub["cy"]) if hub.get("found") else SAM_CENTRE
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


def washerGeometry(path, label, model, im, sp, wp):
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
    base = dict(x0=x0, y0=y0, hx=SAM_CENTRE[0], hy=SAM_CENTRE[1], hr=None, hpts=None, ex=fx, ey=fy, cc=cc, nut=None, prof=None)
    if fo is None:
        r, g = dict(fail="profile fit failed (too few angles)"), dict(base, M=M)
    else:
        r = dict(prof_r=co["c"])
        g = dict(base, M=M, fo=fo, eye=None, Rn=Rn, prof=(cc[0] + co["a1"] + x0, cc[1] + co["b1"] + y0))
    tFit = time.perf_counter() - tf
    orig = S.processPicture
    S.processPicture = lambda *a, **k: (r, g, im.copy())       # v2.geometry from here on, with this washer
    tg = time.perf_counter()
    try:
        geo = V2.geometry(path, label, model, (None, None, None), im=im.copy())
    finally:
        S.processPicture = orig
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


# ---------------------------------------------------------------------------------------------------- (4) ring
def ringSteps(geo):
    """v3's process (washer centre (4), circle, Otsu in the circle, ring from the outer profile out, inverted, open); the
    black spots of up to pepperMax px cleared by 8-connected components (= the pixHMT with every Sel)."""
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
        traceback.print_exc()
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


# ---------------------------------------------------------------------------------------------------- one picture
def freeGpuCache(tm):
    """CHANGES 449 (c): PyTorch's cached GPU blocks given back after each picture (not timed in the picture's total);
    the memory reserved before / after recorded."""
    import torch
    if torch.cuda.is_available():
        before = torch.cuda.memory_reserved() / 1024 ** 3
        t = time.perf_counter()
        torch.cuda.empty_cache()
        tm["emptyCache"] = (before, torch.cuda.memory_reserved() / 1024 ** 3, time.perf_counter() - t)


def loadOne(path, label, model):
    """CHANGES 450 (a): PyTorch's GPU cache given back after every picture, also when it stops early or raises (before:
    only after a picture through every step - an out-of-memory error left the cache full for the next picture)."""
    tm = {}
    try:
        return _loadOne(path, label, model, tm)
    finally:
        if "emptyCache" not in tm:
            freeGpuCache(tm)


def _loadOne(path, label, model, tm):
    t0 = time.perf_counter()
    im = cv2.imread(str(path))
    name = pathlib.Path(path).name
    if im is None:
        return dict(name=name, label=label, im=None, note="unreadable"), None
    im = cv2.resize(im, (1280, 720))
    gpuBefore = gpuState()
    sp = samStage(im)
    tm["sam"] = sp["tSam"]
    tm["gpuBefore"], tm["gpuAfter"] = gpuBefore, gpuState()
    t1 = time.perf_counter()
    hub = holesStage(sp, model)
    tm["holes"] = time.perf_counter() - t1
    t2 = time.perf_counter()
    wp = washerStage(sp, model, hub)
    tm["washerPick"] = time.perf_counter() - t2
    base = dict(name=name, label=label, im=im, model=model, sp=sp, hub=hub, wp=wp, tm=tm)
    if not wp["chosen"]:
        base["note"] = (f"no washer mask in any gamma (radius {wp['Rw']:.0f} +- {WASHER_R_TOL:g}, centre within "
                        f"{WASHER_CENTRE_TOL:g} px of hub + offset" + ("" if hub.get("found") else "; hub not found - disc centre used") + ")")
        tm["total"] = time.perf_counter() - t0
        return base, None
    t3 = time.perf_counter()
    geo = washerGeometry(path, label, model, im, sp, wp)
    geo.update({k: v for k, v in base.items() if k not in ("name", "label")})
    if geo.get("crop") is None or geo.get("outline") is None or geo.get("rInner") is None:
        tm["profile"] = time.perf_counter() - t3
        tm["total"] = time.perf_counter() - t0
        return geo, None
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
    freeGpuCache(tm)
    log(timeLine(geo))
    for line in detailLines(geo, res):
        log("   " + line)
    return geo, res


def detailLines(geo, res):
    """CHANGES 447 (Uddi 17:15: about 2.25 s with the head north of the washer, up to 5 s with it south - why?): where the
    time goes, part by part, with the counts that drive each part."""
    tm, sp, wp, hub = geo.get("tm") or {}, geo.get("sp") or {}, geo.get("wp") or {}, geo.get("hub") or {}
    ms = lambda v: f"{v * 1000:.0f} ms"
    out = ["TIMING DETAIL"]
    if res is not None and res.get("sides"):
        hd = res["head"]
        hdDeg = res["sides"].get("headDeg")
        where = "-" if hdDeg is None else ("south" if 0 < hdDeg % 360 < 180 else "north")     # image y down: 0 - 180 = south
        out.append(f"head {'found' if hd.get('confirmed') else 'NOT found'}, towards {hdDeg if hdDeg is None else round(hdDeg)} deg ({where} of the washer centre)")
    for k_, g_ in (("GPU before MobileSAM", tm.get("gpuBefore")), ("GPU after MobileSAM", tm.get("gpuAfter"))):
        if g_:
            f = lambda k, fmt: (fmt.format(g_[k]) if g_.get(k) is not None else "-")
            out.append(f"{k_}: {f('temp', '{:.0f}')} C, SM clock {f('sm', '{:.0f}')} MHz, memory clock {f('mem', '{:.0f}')} MHz, "
                       f"power {f('power', '{:.1f}')} W, use {f('util', '{:.0f}')} %, memory used {f('used', '{:.2f}')} GB "
                       f"(PyTorch {g_['alloc']:.2f} in use / {g_['reserved']:.2f} reserved), throttle {g_.get('throttle', '-')} ({g_.get('src')})")
    if tm.get("emptyCache"):
        b_, a_, t_ = tm["emptyCache"]
        out.append(f"PyTorch's GPU cache freed after the picture: reserved {b_:.2f} -> {a_:.2f} GB ({ms(t_)}, not in the total)")
    out.append(f"preparation (disc, background normalisation, 3 gamma pictures, bilateral): {ms(sp.get('tPrep', 0))}")
    for g, t in (sp.get("timing") or {}).items():
        out.append(f"gamma {g:g}: thread {t.get('from', 0):.2f} - {t.get('to', 0):.2f} s ({t.get('stream', '-')} stream); embed {ms(t['embed'])}, YOLO {ms(t['yolo'])} "
                   f"({t.get('nBoxes', 0)} boxes{', ' + str(t['boxCalls']) + ' calls of ' + str(BOX_BATCH) if 'boxCalls' in t else ''}), box masks {ms(t['boxes'])} (decode {ms(t.get('boxDecode', 0))}, to CPU "
                   f"{ms(t.get('boxToCpu', 0))}, areas {ms(t.get('boxAreas', 0))}; {t.get('boxSmall', 0)} under / {t.get('boxLarge', 0)} "
                   f"over the area range), grid {ms(t['grid'])}" + (f" ({t['nGrid']} points, {t.get('gridKept', 0)} kept)" if "nGrid" in t else " (not run)")
                   + f"; masks kept {len(sp['perGamma'][g])}")
    out.append(f"hub holes: {ms(tm.get('holes', 0))} ({len(hub.get('round') or [])} round masks, {len(hub.get('sets') or [])} sets)")
    out.append(f"washer masks: {ms(tm.get('washerPick', 0))} ({wp.get('nSeen', 0)} masks looked at, {wp.get('nNear', 0)} near the "
               f"washer -> RANSAC {ms(wp.get('tRansac', 0))})")
    out.append(f"profiles: {tm.get('profile', 0):.2f} s (outer profile fit {ms(geo.get('tFit', 0))}, v2's geometry {ms(geo.get('tV2', 0))}, "
               f"inner profile {ms(tm.get('inner', 0))})")
    if res is not None:
        out.append(f"ring: {ms(tm.get('ring', 0))}; unique masks: {ms(tm.get('unique', 0))} ({len(res.get('inside', []))} in the disc -> "
                   f"{len(res.get('unique', []))} unique)")
        tc = res.get("tConfirm") or {}
        out.append(f"head: {ms(tm.get('head', 0))} ({len(res.get('shortlist', []))} candidates; confirmHead "
                   + ", ".join(f"{k} {ms(v)}" for k, v in tc.items()) + f"; {len(res['head'].get('cands', []))} ovals measured)")
        out.append(f"legs: {ms(tm.get('legs', 0))} (points {ms(res.get('tPrompts', 0))} for {len(res['prompts']['pos'])} points in "
                   f"{int(res['prompts']['pieceLab'].max())} black pieces; leg masks {ms(res.get('tLegMasks', 0))})")
    acc = sum(tm.get(k, 0) for k in ("sam", "holes", "washerPick", "profile", "ring", "unique", "head", "legs")) + sp.get("tPrep", 0)
    out.append(f"total {tm.get('total', 0):.2f} s; the parts above {acc:.2f} s; reading / resizing the picture and the rest "
               f"{ms(tm.get('total', 0) - acc)}")
    return out


def timeLine(geo):
    tm = geo.get("tm") or {}
    sp = geo.get("sp") or {}
    per = ", ".join(f"gamma {g:g} {t['total']:.2f} s (embed {t['embed']:.2f}, YOLO {t['yolo']:.2f}, {t.get('nBoxes', 0)} boxes "
                    f"{t['boxes']:.2f}, grid {t['grid']:.2f})" for g, t in (sp.get("timing") or {}).items())
    ms = lambda k: f"{tm.get(k, 0) * 1000:.0f} ms"
    return (f"TIME {geo['name']}: {tm.get('total', 0):.2f} s - MobileSAM {tm.get('sam', 0):.2f} s ({OPTIONS['parMode']}, "
            f"{OPTIONS['callMode']}; {per}); hub holes {ms('holes')}; washer masks {ms('washerPick')}; profiles "
            f"{tm.get('profile', 0):.2f} s; ring {ms('ring')}; unique masks {ms('unique')}; head {ms('head')}"
            + (f" (v1's oval {tm['fallback'] * 1000:.0f} ms)" if tm.get("fallback") else "") + f"; legs {ms('legs')}; region X {ms('regionX')}")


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


def distinctColours(masks, minHueGap=0.12):
    """CHANGES 445 (as SAMSegmentation_v0.996, CHANGES 440 - 442): BGR colour per mask, painted largest first - each its
    own hue (golden-ratio hues), one overlapping a mask already painted gets the hue farthest from those it overlaps;
    shade by layer: a mask lying on a light one dark, on a dark one light (the mask showing under most of its pixels),
    on none light. Returns (paint order, colours)."""
    import colorsys
    order = sorted(range(len(masks)), key=lambda k: -int(masks[k].sum()))
    golden = [(k * 0.618033988749895) % 1.0 for k in range(96)]
    hd = lambda a, b: min(abs(a - b) % 1.0, 1.0 - abs(a - b) % 1.0)
    hues, layer, cols = {}, {}, [None] * len(masks)
    top = np.full(masks[0].shape, -1, np.int32) if masks else None
    for n_, i in enumerate(order):
        under = top[masks[i]]
        under = under[under >= 0]
        nbrs = set(int(v) for v in np.unique(under))
        h = golden[n_ % len(golden)]
        if nbrs and min(hd(h, hues[j]) for j in nbrs) < minHueGap:
            h = max(golden, key=lambda x: min(hd(x, hues[j]) for j in nbrs))
        hues[i] = h
        layer[i] = 1 + layer[int(np.bincount(under).argmax())] if len(under) else 0
        sat, val = (0.40, 1.00) if layer[i] % 2 == 0 else (1.00, 0.45)
        r, g, b = colorsys.hsv_to_rgb(h, sat, val)
        cols[i] = (int(b * 255), int(g * 255), int(r * 255))
        top[masks[i]] = i
    return order, cols


def _distinctLayer(img, masks, alpha=0.75):
    """The masks in distinctColours' colours, largest first, each outlined in its colour."""
    if not masks:
        return img.copy()
    order, cols = distinctColours(masks)
    out = img.copy()
    for j in order:                         # each mask filled then outlined, so a smaller one covers a larger one's outline
        col = np.array(cols[j], np.float32)
        out[masks[j]] = (alpha * col + (1 - alpha) * img[masks[j]].astype(np.float32)).astype(np.uint8)
        cs, _ = cv2.findContours(masks[j].astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        cv2.drawContours(out, cs, -1, cols[j], 1)
    return out


def _discBGR(geo):
    ox, oy = geo["sp"]["origin"]
    d = geo["sp"]["disc"]
    crop = geo["im"][oy:oy + d.shape[0], ox:ox + d.shape[1]].copy()
    crop[~d] = 0
    return crop


def _small(img, size=250):
    return cv2.resize(img, (size, size), interpolation=cv2.INTER_AREA)


def stepPicture(geo, res, key):
    """The steps' own pictures (top left before the washer; bottom right for the ring steps)."""
    sp = geo["sp"]
    if key == "sam":
        tiles = [cv2.cvtColor(sp["bg"], cv2.COLOR_GRAY2BGR)] + [cv2.cvtColor(sp["pics"][g], cv2.COLOR_RGB2BGR) for g in GAMMAS4]
        tiles = [_small(t) for t in tiles]
        return np.vstack([np.hstack(tiles[:2]), np.hstack(tiles[2:])])
    if key == "gen":
        disc = _discBGR(geo)
        tiles = [_small(_layer(disc, [m["segmentation"].astype(bool) for m in sp["perGamma"][g]])) for g in GAMMAS4]
        tiles.append(_small(disc))
        return np.vstack([np.hstack(tiles[:2]), np.hstack(tiles[2:])])
    if key == "holes":
        return holesPicture(geo)
    if key == "washer":
        return washerPicture(geo, res)
    if res is None:
        return None
    if key == "ring":
        return V3.view(geo, res, res["ringInv"])
    if key == "open":
        return V3.view(geo, res, res["opened"])
    if key == "pepper":
        return V3.view(geo, res, res["cleaned"])
    return None


def holesPicture(geo):
    """The gamma-2.0 masks; the round ones outlined, the chosen set green with its circle, the hub centre (cross)."""
    sp, hub = geo["sp"], geo["hub"]
    ox, oy = sp["origin"]
    img = _layer(_discBGR(geo), [m["segmentation"].astype(bool) for m in sp["perGamma"][HOLES_GAMMA]], alpha=0.35)
    ch = hub.get("chosen")
    if ch:
        for i in ch["idx"]:
            cs, _ = cv2.findContours(hub["round"][i]["segmentation"].astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            cv2.drawContours(img, cs, -1, (0, 255, 0), 2)
        cv2.circle(img, (int(round(ch["cx"] - ox)), int(round(ch["cy"] - oy))), int(round(ch["radius"])), (0, 255, 0), 1, cv2.LINE_AA)
    if hub.get("found"):
        cv2.drawMarker(img, (int(round(hub["cx"] - ox)), int(round(hub["cy"] - oy))), (0, 0, 255), cv2.MARKER_CROSS, 15, 2)
    return img


def washerPicture(geo, res):
    """(4) the washer masks of the gammas (outlines), the outer / inner profile, the washer centre (red cross), the
    expected centre from the hub (blue cross)."""
    sp, wp = geo["sp"], geo["wp"]
    if geo.get("crop") is None:
        img = _discBGR(geo)
        for c in wp["chosen"].values():
            cs, _ = cv2.findContours(sp["perGamma"][c["g"]][c["i"]]["segmentation"].astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            cv2.drawContours(img, cs, -1, (255, 0, 255), 1)
        return img
    ox, oy = sp["origin"]
    img = geo["crop"].copy()
    for c in wp["chosen"].values():
        mk = toCrop(sp["perGamma"][c["g"]][c["i"]]["segmentation"], sp, geo)
        cs, _ = cv2.findContours(mk.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        cv2.drawContours(img, cs, -1, (255, 0, 255), 1)
    if res is not None:
        img = V3.drawProfiles(geo, img, res["centre"])
        ex, ey = wp["expected"]
        cv2.drawMarker(img, (int(round(ex + ox - geo["x0"])), int(round(ey + oy - geo["y0"]))), (255, 0, 0), cv2.MARKER_TILTED_CROSS, 7, 1)
        return V3.view(geo, res, img)
    return img


def uniquePicture(geo, res):
    """(6) the unique masks (each its own colour, largest first), the disc of discR (grey), the washer outline."""
    img = V3.drawProfiles(geo, geo["crop"])
    img = _distinctLayer(img, [m["mask"] for m in res["unique"]])
    cx, cy = res["centre"]
    cv2.circle(img, (int(round(cx)), int(round(cy))), int(OPTIONS["discR"]), (160, 160, 160), 1, cv2.LINE_AA)
    return V3.view(geo, res, img, half=int(OPTIONS["discR"]) + 4)


def headPicture(geo, res):
    """(7) the candidates' ovals (thick green = the head, red = not) and the side's centre line through the washer
    centre (grey); leg masks of the head rules blue."""
    hd = res["head"]
    img = V3.drawProfiles(geo, geo["crop"])
    cx, cy = res["centre"]
    a = np.radians(res["sides"]["axis"])
    r = float(OPTIONS["discR"])
    cv2.line(img, (int(round(cx - r * np.cos(a))), int(round(cy - r * np.sin(a)))),
             (int(round(cx + r * np.cos(a))), int(round(cy + r * np.sin(a)))), (150, 150, 150), 1, cv2.LINE_AA)
    for l_ in hd.get("legs", []):
        cs, _ = cv2.findContours(l_["mask"].astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        cv2.drawContours(img, cs, -1, LEGS4_COLOUR, 1)
    best = hd.get("best") if hd.get("confirmed") else None
    if hd.get("fallback"):                  # CHANGES 456: v4's candidates of the side tried, red; v1's oval cyan, thick
        hd = dict(hd, cands=(res.get("headTries") or [{}])[0].get("head", {}).get("cands", []))
    for c in [c for c in hd.get("cands", []) if c is not best] + ([best] if best is not None else []):
        col, th = ((FALLBACK_COLOUR if c.get("fallback") else V3.HEAD_OK_COLOUR), 3) if c is best else (V3.HEAD_NOTOK_COLOUR, 1)
        cv2.drawContours(img, c["outline"], -1, col, 1)
        cv2.ellipse(img, (int(round(c["cx"])), int(round(c["cy"]))), (max(int(round(c["a"])), 1), max(int(round(c["b"])), 1)),
                    c["theta"], 0, 360, col, th, cv2.LINE_AA)
    return V3.view(geo, res, img, half=int(OPTIONS["discR"]) + 4)


def legsPicture(geo, res):
    """(8) the cleared ring: the legs' black pieces dark blue, the other black pieces black; the leg masks' outer
    profiles overlaid (light blue, 2 px); the head's outer profile green; the points (yellow head, green legs, red)."""
    img = cv2.cvtColor(res["cleaned"], cv2.COLOR_GRAY2BGR)
    img[res["legsBlack"]] = (140, 40, 0)
    for m in res["legMasks"]:
        cv2.drawContours(img, m["outline"], -1, LEGS4_COLOUR, 2)
    hd = res["head"]
    if hd.get("confirmed"):
        cv2.drawContours(img, hd["best"]["outline"], -1, V3.HEAD_OK_COLOUR, 1)
    for (x, y, *_), k in zip(res["prompts"]["pos"], res["pointKinds"]):
        col = POINT_HEAD if k == "head" else POINT_LEG if k == "leg" else POINT_OTHER
        cv2.circle(img, (int(round(x)), int(round(y))), 1, col, -1)
    return V3.view(geo, res, img)


def xLegsPicture(geo, res):
    """(9) the opened ring: the legs black, the head's blob green, the region outside the ring grey."""
    rx = res["regionX"]
    img = cv2.cvtColor(rx["opened"], cv2.COLOR_GRAY2BGR)
    img[~rx["ring"]] = (200, 200, 200)
    img[rx["pepper"]] = (0, 165, 255)          # CHANGES 453: the pepper cleared (orange)
    img[rx["headBlob"]] = X_OK_COLOUR
    return V3.view(geo, res, img, half=int(OPTIONS["circleR"]) + 8)


def regionXPicture(geo, res):
    """(9) the lines bounding region X (the arc E1 - E - E2 and the two lines from E1 / E2), green OK / red NOT OK; the
    head's mask green; NOT OK: the leg pixels in region X red; OK: the leg masks green (the leg blobs when no mask
    matched). Outlines and fills only."""
    rx, hd = res["regionX"], res["head"]
    img = V3.drawProfiles(geo, geo["crop"])
    ok = bool(res.get("ok"))
    col = X_OK_COLOUR if ok else X_NOTOK_COLOUR

    def fill(m, c, alpha=0.55):
        if m is None or not m.any():
            return
        img[m] = (alpha * np.array(c) + (1 - alpha) * img[m]).astype(np.uint8)
        cs, _ = cv2.findContours(m.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        cv2.drawContours(img, cs, -1, c, 1)

    if hd.get("confirmed"):
        fill(hd["best"]["mask"], X_OK_COLOUR)
    if rx.get("built"):
        if ok:
            for m in rx["legMasks"]:
                fill(m, X_OK_COLOUR)
            if not rx["legMasks"]:
                fill(rx["legs"], X_OK_COLOUR)
        else:
            img[rx["intrude"]] = X_NOTOK_COLOUR
        seg = 2.0 * float(OPTIONS["circleR"])
        p_ = lambda a: (int(round(a[0])), int(round(a[1])))
        cv2.polylines(img, [np.round(np.array(rx["arc"])).astype(np.int32)], False, col, 1, cv2.LINE_AA)
        cv2.line(img, p_(rx["E1"]), p_(rx["E1"] + seg * rx["u1"]), col, 1, cv2.LINE_AA)
        cv2.line(img, p_(rx["E2"]), p_(rx["E2"] + seg * rx["u2"]), col, 1, cv2.LINE_AA)
    return V3.view(geo, res, img, half=int(OPTIONS["circleR"]) + 8)


# ---------------------------------------------------------------------------------------------------- text
def stepLines(geo, res, upto):
    sp, wp, hub = geo.get("sp") or {}, geo.get("wp") or {}, geo.get("hub") or {}
    ok = res is not None and res.get("ok")
    lines = [f"{geo['name']} ({geo.get('label') or '-'}), model {geo.get('model')}, side {V2.PIN_SIDE.get('side')}: "
             + ("OK" if ok else "NOT OK"), timeLine(geo)] + ["   " + x for x in detailLines(geo, res)] + [""]
    yn = lambda b: "ok" if b else "FAIL"
    for n_, (k, title) in enumerate(STEPS[:upto + 1], 1):
        lines.append(f"{n_}. {title}")
        if k == "sam":
            lines.append(f"   disc r {SAM_R} round {SAM_CENTRE} (crop origin {sp.get('origin')}), background normalisation "
                         f"{BG_TILE4} x {BG_TILE4}, gamma {', '.join(f'{g:g}' for g in GAMMAS4)} (255 (v/255)^(1/gamma)), final "
                         f"bilateral {FINAL_BILATERAL}; YOLO conf {OPTIONS['yoloConf']:g}, IoU {OPTIONS['yoloIou']:g}; masks "
                         f"{OPTIONS['areaMin']:g} - {OPTIONS['areaMax']:g} px; grid {OPTIONS['pointsPerSide']:g} per side")
        elif k == "gen":
            if sp.get("oom"):
                lines.append(f"   {sp['oom']}")
            for g in GAMMAS4:
                ms, t = sp["perGamma"][g], sp["timing"][g]
                lines.append(f"   gamma {g:g}: {len(ms)} masks ({sum(m['how'] == 'box' for m in ms)} from {t.get('nBoxes', 0)} YOLO boxes, "
                             f"{sum(m['how'] == 'grid' for m in ms)} from the grid{' of ' + str(t['nGrid']) if 'nGrid' in t else ' - not run'}); "
                             f"{t['total']:.2f} s")
        elif k == "holes":
            if hub.get("found"):
                ch = hub["chosen"]
                lines.append(f"   hub centre ({hub['cx']:.1f}, {hub['cy']:.1f}) from the {hub['kind']}: {hub['n']} masks, circle r "
                             f"{ch['radius']:.1f}, spread {ch['spread']:.1f}, total area {ch['area']:.0f} px")
            else:
                lines.append(f"   hub holes NOT found ({hub.get('reason')}) - the disc centre {SAM_CENTRE} used")
            for s in hub.get("sets", []):
                lines.append(f"      set: circle r {s['radius']:.1f} round ({s['cx']:.1f}, {s['cy']:.1f}), area {s['area']:.0f} px, spread {s['spread']:.1f}")
        elif k == "washer":
            ox_, oy_ = sp.get("origin", (0, 0))
            if wp.get("agreeHow"):
                lines.append(f"   masks kept: {wp['agreeHow']}")
            for c in sorted(wp.get("cands", []), key=lambda c: (-c["ok"], -c["share"]))[:9]:
                kept = wp["chosen"].get(c["g"]) is c
                why = ("" if not c["ok"] else f" - kept ({c.get('kept')})" if kept else
                       f" - share under {OPTIONS['washerShareMin']:.2f}" if c["share"] < float(OPTIONS["washerShareMin"]) else
                       " - not in the agreeing group")
                lines.append(f"   {'>> ' if kept else '   '}gamma {c['g']:g} mask {c['area']} px: circle r "
                             f"{c['r']:.1f} (washer {wp['Rw']:.1f}) round ({c['cx'] + ox_:.1f}, {c['cy'] + oy_:.1f}), centre "
                             f"{c['dC']:.1f} px from hub + offset, {c['share']:.2f} of its outline on the circle"
                             f"{' - not the washer' if not c['ok'] else why}")
            if res is None:
                lines.append(f"   not processed - {geo.get('note')}")
                break
            fit = geo.get("outlineFit") or {}
            cx, cy = res["centre"]
            lines.append(f"   washer centre ({cx + geo['x0']:.1f}, {cy + geo['y0']:.1f}); outer profile from {len(wp['chosen'])} mask(s) "
                         f"(median per degree), {len(geo['outline']['pts'])} points, scallops {fit.get('scallop', 0):.2f} px; inner "
                         f"profile: {geo['innerNote']}")
        elif k == "unique":
            lines.append(f"   {len(res['inside'])} masks in the disc r {OPTIONS['discR']:g} (>= {OPTIONS['insideMin']:g} of each in it); "
                         f"washer out: {len(res['washerDropped'])}; unique {len(res['unique'])} (same object: IoU > {OPTIONS['dupIou']:g}; "
                         f"part: >= {OPTIONS['subsetIn']:g} inside a kept one and >= {OPTIONS['subsetRatio']:g} of its area)")
            for m in res["unique"]:
                lines.append(f"      {m['area']} px (gamma {V3._gam(m)})")
            for a, g, why, ka in res["uniqueMerged"]:
                lines.append(f"      dropped {a} px (gamma {g:g}): {why} of the {ka} px mask")
        elif k == "head":
            lines.append(f"   side used {res['sideUsed']} - HEAD {'CONFIRMED' if res['head'].get('confirmed') else 'NOT CONFIRMED'}; "
                         f"{len(res['shortlist'])} of {len(res['unique'])} unique masks shortlisted")
            fb = res.get("fallback")
            if fb is not None:                      # CHANGES 456
                lines.append(f"   FALLBACK (no head from v4's rules): {fb['note']} ({fb['t'] * 1000:.0f} ms)")
                if fb.get("how"):
                    lines.append(f"      oval search: {fb['how']}")
                lines.append(f"      rules head: {fb.get('rules', '-')}")
            for tr in res.get("headTries") or [dict(side=res["sideUsed"], head=res["head"], sides=res["sides"], fates=[])]:
                hd = tr["head"]                     # CHANGES 450 (b): every side tried (auto: LH and RH), every mask's fate
                lines.append(f"   side {tr['side']}, centre line {tr['sides']['axis']:.1f} deg: "
                             f"{'CONFIRMED' if hd.get('confirmed') else 'not confirmed'} - {hd.get('note', '-')}")
                lines.append(f"      legs (masks): " + (f"the {hd['legsDeg']:.0f} deg end - " if hd.get("legsEnd") else "") + hd.get("legsHow", "-"))
                for f_ in tr["fates"]:
                    lines.append(f"      {f_}")
                for c in hd.get("cands", []):
                    ck = c["checks"]
                    lines.append(f"      {'>> ' if c is hd.get('best') else '   '}{c['name']}: outer profile {c['area']} px / oval "
                                 f"{c['ovalArea']:.0f} = {c['fill']:.2f} {yn(ck['fill'])}; aspect {c['aspect']:.1f} {yn(ck['compact'])}; "
                                 f"{c['along']} axis {c['dAxis']:.0f} deg off {yn(ck['axis'])}; direction {c['dDir']:.0f} off "
                                 f"{yn(ck['direction'])}; balance {c['balance']:.2f} {yn(ck['balance'])}; gap {c['gap']:.1f} px "
                                 f"{yn(ck['touching'])}; off the line {c['dLine']:.1f} deg")
        elif k == "ring":
            lines.append(f"   Otsu {res['otsuT']:.0f} (circle r {OPTIONS['circleR']:g}); ring {int(res['ring'].sum())} px")
        elif k == "open":
            lines.append(f"   kernel {OPTIONS['openK']:g}: black {int((res['opened'] == 0).sum())} px")
        elif k == "pepper":
            lines.append(f"   spots of <= {OPTIONS['pepperMax']:g} px cleared: {int(res['pepper'].sum())} px "
                         f"({res['tHmt'] * 1000:.1f} ms); black left {int((res['cleaned'] == 0).sum())} px")
        elif k == "legs":
            lines.append(f"   legs (black, away from the head): {int(res['legsBlack'].sum())} px; leg masks (outer profile in the ring "
                         f">= {OPTIONS['legMatch']:g} legs): " + (", ".join(f"{m['area']} px ({m['share']:.2f}, gamma "
                         f"{'/'.join(f'{g:g}' for g in m['gammas'])})" for m in res["legMasks"]) or "none"))
            lines.append(f"   {len(res['prompts']['pos'])} points: {res['headPoints']} in the head, {res['legPoints']} in the legs; "
                         f"cross-verify {'yes' if res['crossVerified'] else 'NO black piece inside the head'} (required: "
                         f"{OPTIONS['crossRequired']}) -> {'OK' if res['ok'] else 'NOT OK'}")
        elif k == "xlegs":
            rx = res["regionX"]
            lines.append(f"   ring r {OPTIONS['circleR']:g} round the washer centre, outer profile + 1 px out; bilateral {X_BILATERAL}; "
                         f"Otsu {rx['otsuT']:.0f}; inverted; open k {OPTIONS['openK']:g}; spots <= {OPTIONS['xPepper']:g} px not "
                         f"touching the ring's border cleared: {rx['pepperN']} ({rx['pepperPx']} px; {rx['borderBlobs']} blobs touch "
                         f"it); {rx['nBlobs']} black blobs, "
                         f"{rx['headBlobs']} touching the head's mask (out); legs {rx['legPx']} px in blobs of "
                         f"{', '.join(str(a) for a in rx['legBlobs']) or 'none'} px")
        elif k == "regionx":
            rx = res["regionX"]
            if not rx.get("built"):
                lines.append(f"   {rx['note']} -> NOT OK")
            else:
                hx, hy = rx["headCentre"]
                lines.append(f"   direction 1 (head mask centre ({hx:.1f}, {hy:.1f}) -> washer centre): {rx['dir1'] % 360:.1f} deg; "
                             f"E ({rx['E'][0]:.1f}, {rx['E'][1]:.1f}) = outline + {OPTIONS['xPast']:g} px; E1 / E2 at +- "
                             f"{OPTIONS['xArc']:g} deg; lines at {OPTIONS['xEdge']:g} deg to direction 1")
                lines.append(f"   leg pixels in region X: {rx['intrudePx']}; leg masks (OK picture): {len(rx['legMasks'])}"
                             f"{'' if rx['legMasks'] else ' - the leg blobs drawn'}; cross-verify "
                             f"{'yes' if res['crossVerified'] else 'NO'} (required: {OPTIONS['crossRequired']}) -> "
                             f"{'OK' if res['ok'] else 'NOT OK'}")
    return lines


# ---------------------------------------------------------------------------------------------------- batch
def runAuto(folder, model):
    items = picturesIn(folder)
    only = S.arg("--only")                          # CHANGES 448 (c): pictures whose name holds this text only
    if only:
        items = [it for it in items if only in it[0].name]
    if "--reverse" in sys.argv:                     # CHANGES 448 (c): the last picture first
        items = items[::-1]
    log(f"{len(items)} pictures in {folder}; {OPTIONS['parMode']}; {OPTIONS['callMode']}; {OPTIONS['streamMode']}"
        + ("; reversed" if "--reverse" in sys.argv else "") + (f"; only '{S.arg('--only')}'" if S.arg("--only") else ""))
    done = oks = 0
    times = []
    for p, lab in items:
        try:
            geo, res = loadOne(p, lab, model)
        except Exception as e:
            traceback.print_exc()
            log(f"{p.name}: exception {e}")
            continue
        times.append((geo.get("tm") or {}).get("total", 0))
        if res is None:
            log(f"{p.name} ({lab or '-'}): not processed - {geo.get('note')}")
            continue
        done += 1
        oks += bool(res["ok"])
        log("\n".join(stepLines(geo, res, len(STEPS) - 1)) + "\n")
    t = f"; time per picture {np.mean(times):.2f} s (median {np.median(times):.2f}, max {max(times):.2f})" if times else ""
    log(f"RESULT {done} of {len(items)} pictures through every step; OK {oks}, NOT OK {len(items) - oks}{t}")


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
            self.setWindowTitle("Study_SplitPin_Steps_NoColour_v5 - v4 + v1's head oval when no head mask is found")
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
            pb = QPushButton("Choose picture...")          # CHANGES 458: any one picture, processed at once
            pb.clicked.connect(self.choosePicture)
            self.pictureBox = QComboBox()
            self.pictureBox.setMinimumWidth(260)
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
            # CHANGES 446 (Uddi 17:01): six lines - two of buttons, four of values - so the window fits the screen
            for wdg in (fb, pb, self.pictureBox, prev, nxt, self.nextRunAll, QLabel("Model"), self.model, QLabel("Side"), self.side):
                row.addWidget(wdg)
            row2 = QHBoxLayout()
            d = QPushButton("Defaults")
            d.clicked.connect(self.setDefaults)
            self.runPics = QPushButton("Run pictures one after another")
            self.runPics.clicked.connect(self.toggleRunPictures)
            self.gapBox = QComboBox()           # CHANGES 452: not a computing option - changing it re-runs nothing
            self.gapBox.addItems([f"{g} s" for g in PICTURE_GAPS_S])
            self.gapBox.setCurrentText(f"{PICTURE_GAP_S} s")
            self.gapBox.setToolTip("Run pictures one after another: wait this long after a picture's result (and its sound) "
                                   "before the next picture is started")
            gapLabel = QLabel("gap")
            self.countLabel = QLabel("")
            self.countLabel.setStyleSheet("QLabel { font-weight: bold; }")
            cr = QPushButton("Reset counts")
            cr.clicked.connect(lambda: (self.verdicts.clear(), self.showCounts()))
            for wdg in (self.nextButton, back, runAll, reset, self.stepLabel, self.runPics, gapLabel, self.gapBox, self.countLabel, cr, d):
                row2.addWidget(wdg)
            rows = [QHBoxLayout() for _ in range(5)]
            target = [rows[0]]
            self.valueBoxes = {}

            def combo(key, label, items):
                c = QComboBox()
                c.addItems(items)
                c.setCurrentText(OPTIONS[key])
                c.setMaximumWidth(170)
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
                sp.setMaximumWidth(78)
                target[0].addWidget(QLabel(f"{label} [{DEFAULTS[key]:g}]"))
                target[0].addWidget(sp)
                self.valueBoxes[key] = sp

            combo("parMode", "MobileSAM", PAR_MODES)
            combo("callMode", "calls", CALL_MODES)
            combo("streamMode", "GPU", STREAM_MODES)
            spin("yoloConf", "conf", 0.0, 1.0, 0.01, 2)
            spin("yoloIou", "IoU", 0.0, 1.0, 0.05, 2)
            spin("areaMin", "px from", 1, 5000, 5, 0)
            spin("areaMax", "to", 1, 100000, 100, 0)
            target[0] = rows[1]
            spin("discR", "disc r", 40, 120, 2, 0)
            spin("insideMin", "inside >=", 0.0, 1.0, 0.05, 2)
            spin("dupIou", "same IoU >", 0.5, 1.0, 0.01, 2)
            spin("subsetIn", "part in >=", 0.5, 1.0, 0.01, 2)
            spin("subsetRatio", "area >=", 0.0, 1.0, 0.05, 2)
            spin("legMatch", "leg mask >=", 0.0, 1.0, 0.05, 2)
            spin("headOvalMin", "tie oval >=", 0.0, 2000.0, 5.0, 0)
            target[0] = rows[2]
            spin("circleR", "ring to r", 30, 78, 1, 0)
            spin("openK", "open k", 1, 31, 2, 0)
            spin("pepperMax", "spots <= px", 0, 50, 1, 0)
            combo("crossRequired", "cross-check", CROSS_REQUIRED)
            spin("headFillMin", "head fill", 0.0, 2.0, 0.01, 2)
            spin("headFillMax", "to", 0.0, 2.0, 0.01, 2)
            spin("headAspect", "aspect <=", 1.0, 10.0, 0.1, 1)
            target[0] = rows[3]
            spin("headAxisTol", "axis tol", 0.0, 45.0, 1.0, 1)
            spin("headDirTol", "dir tol", 0.0, 90.0, 1.0, 1)
            spin("headBalance", "balance >=", 0.0, 1.0, 0.05, 2)
            spin("headGap", "gap <= px", 0.0, 60.0, 0.5, 1)
            spin("legAspect", "leg asp >=", 1.0, 20.0, 0.5, 1)
            spin("legSpread", "V >= deg", 0.0, 90.0, 1.0, 0)
            spin("headLineSig", "line sig", 0.0, 45.0, 0.5, 1)
            target[0] = rows[4]
            combo("legsSingle", "1 thin mask", V3.LEGS_SINGLE)
            combo("fallbackOn", "v1 head oval", FALLBACK_ON)
            spin("washerShareMin", "washer share >=", 0.0, 1.0, 0.02, 2)
            spin("washerAgree", "agree px", 0.5, 10.0, 0.5, 1)
            target[0] = rows[4]
            spin("xPast", "X: E past px", 0.0, 30.0, 1.0, 0)
            spin("xArc", "E1/E2 deg", 5.0, 90.0, 1.0, 0)
            spin("xEdge", "edge deg", 45.0, 135.0, 1.0, 0)
            spin("xPepper", "X: spots <= px", 0, 100, 1, 0)
            self.showCounts()
            for r_ in [row, row2] + rows:
                r_.addStretch(1)
                lay.addLayout(r_)
            mid = QFrame()
            grid = QGridLayout(mid)
            grid.setContentsMargins(0, 0, 0, 0)
            self.pics = [Picture(t) for t in ("(1) - (4) the steps, then the washer and its centre", "(6) unique masks",
                                              "(7) pin head, LH / RH centre line", "(8) legs, (9) region X")]
            self.captions = []
            for i, pic in enumerate(self.pics):
                box = QWidget()
                bl = QVBoxLayout(box)
                bl.setContentsMargins(0, 0, 0, 0)
                bl.setSpacing(2)
                cap = QLabel(pic.toolTip())
                cap.setStyleSheet("QLabel { font-weight: bold; }")
                cap.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)     # a long caption does not widen the window
                pic.setMaximumSize(560, 440)                                  # CHANGES 446: smaller panels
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
            self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            left = QWidget()
            ll = QVBoxLayout(left)
            ll.setContentsMargins(0, 0, 0, 0)
            ll.addWidget(self.text, 1)
            ll.addWidget(self.status)
            lower = QWidget()
            lw = QHBoxLayout(lower)
            lw.setContentsMargins(0, 0, 0, 0)
            lw.addWidget(left, 35)
            lw.addWidget(mid, 65)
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

        def setFolder(self, folder, show=True):
            self.verdicts = {}
            self.showCounts()
            self.folder = pathlib.Path(folder)
            self.items = picturesIn(folder)
            self.pictureBox.clear()
            self.pictureBox.addItems([f"{lab or '-'}  {p.name}" for p, lab in self.items])
            self.status.setText(f"{len(self.items)} pictures in {folder}")
            self.loadedKey = None
            if self.items and show:
                self.act(0)

        def choosePicture(self):
            """CHANGES 458 (Uddi 22:04): one picture chosen by its file; its folder becomes the window's list (the counts are
            kept when it is the folder already shown), the picture is selected and run through every step."""
            if self.busy:
                self.status.setText("still working - wait")
                return
            start = str(getattr(self, "folder", HERE))
            chosen, _ = QFileDialog.getOpenFileName(self, "Split pin picture", start,
                                                    "Pictures (" + " ".join(f"*{e}" for e in sorted(S.EXT)) + ");;All files (*)")
            if not chosen:
                return
            pic = pathlib.Path(chosen)
            if pathlib.Path(getattr(self, "folder", "")).resolve() != pic.parent.resolve():
                self.setFolder(pic.parent, show=False)
            idx = next((k for k, (q, _) in enumerate(self.items) if q.resolve() == pic.resolve()), None)
            if idx is None:                         # e.g. a picture beside OK / NOT OK subfolders: added to the list
                self.items.append((pic, ""))
                self.pictureBox.addItem(f"-  {pic.name}")
                idx = len(self.items) - 1
            self.pictureBox.setCurrentIndex(idx)
            self.act(len(STEPS) - 1)

        def readBoxes(self):
            for k, wdg in self.valueBoxes.items():
                OPTIONS[k] = wdg.currentText() if isinstance(wdg, QComboBox) else wdg.value()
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
            self.status.setText(f"{p.name}: MobileSAM ({OPTIONS['parMode']}), hub holes, washer, head, legs ...")
            threading.Thread(target=self._load, args=(p, lab, self.model.currentText()), daemon=True).start()

        def _load(self, p, lab, model):
            try:
                if _MODELS["sets"] is None:
                    self.bridge.status.emit(f"Loading {len(GAMMAS4)} MobileSAM + YOLO sets ...")
                out = loadOne(p, lab, model)
                if out[1] is not None:              # CHANGES 450 (b): every picture's steps in the log, as --auto
                    log("\n".join(stepLines(out[0], out[1], len(STEPS) - 1)) + "\n")
                else:
                    log(f"{p.name} ({lab or '-'}): not processed - {out[0].get('note')}")
                self.bridge.loaded.emit(out)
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
                self.goto(step)
            if self.autoRun:
                self.autoDone()
            else:                                   # CHANGES 445: OK sound when the pin head was found, else NOT OK
                V3.playHeadSound(bool(self.res is not None and self.res.get("ok")))   # CHANGES 451: the region X verdict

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
            V3.playHeadSound(bool(self.res is not None and self.res.get("ok")))   # CHANGES 451: the region X verdict
            if self.pictureBox.currentIndex() >= self.pictureBox.count() - 1:
                self.autoRun = False
                self.runPics.setText("Run pictures one after another")
                self.status.setText(self.status.text() + " - last picture")
                return
            # CHANGES 452 (Uddi 19:38): a NOT OK picture comes back in 1.3 - 1.4 s, shorter than BadComponent.wav - the next
            # picture's sound started over it. The next picture now starts the chosen gap after this one's result.
            QTimer.singleShot(int(self.gapBox.currentText().split()[0]) * 1000, self.autoStep)

        def setDefaults(self):
            for k, wdg in self.valueBoxes.items():
                (wdg.setCurrentText if isinstance(wdg, QComboBox) else wdg.setValue)(DEFAULTS[k])

        def goto(self, step):
            """Top left: the step's own picture up to the washer, then the washer; top right: unique masks; bottom left:
            the head; bottom right: the ring steps, then the legs."""
            if self.geo is None:
                return
            keys = [k for k, _ in STEPS]
            last = len(STEPS) - 1 if self.res is not None else keys.index("washer")
            self.step = max(0, min(step, last))
            key, title = STEPS[self.step]
            reached = set(keys[:self.step + 1])
            k0 = key if key in ("sam", "gen", "holes", "washer") else "washer"
            self.pics[0].show_(stepPicture(self.geo, self.res, k0))
            self.captions[0].setText(STEPS[keys.index(k0)][1])
            r = self.res
            self.pics[1].show_(uniquePicture(self.geo, r) if r is not None and "unique" in reached else None)
            self.pics[2].show_(headPicture(self.geo, r) if r is not None and "head" in reached else None)
            k3 = key if key in ("ring", "open", "pepper", "legs", "xlegs", "regionx") else ("legs" if "legs" in reached else None)
            pic3 = {"legs": legsPicture, "xlegs": xLegsPicture, "regionx": regionXPicture}
            self.pics[3].show_(None if r is None or k3 is None else (pic3[k3](self.geo, r) if k3 in pic3 else stepPicture(self.geo, r, k3)))
            if k3:
                self.captions[3].setText(STEPS[keys.index(k3)][1])
            self.stepLabel.setText(f"step {self.step + 1} / {len(STEPS)}")
            self.text.setPlainText("\n".join(stepLines(self.geo, self.res, self.step)))

    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    try:
        from frontend.QtMessages import installQtMessageHandler
        installQtMessageHandler()
    except Exception:
        pass
    flagsWithValue = {S.arg(f) for f in ("--model", "--side", "--only", "--mem-cap")}
    folder = next((a for a in sys.argv[1:] if not a.startswith("--") and a not in flagsWithValue), None)
    w = Window(folder or str(HERE / "splitpin_images_30nov"))
    scr = app.primaryScreen().availableGeometry()             # CHANGES 446: never larger than the screen
    w.resize(min(1600, scr.width() - 20), min(1000, scr.height() - 40))
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    side = (S.arg("--side") or "auto").upper()
    V2.PIN_SIDE["side"] = "auto" if side not in ("LH", "RH") else side
    if S.arg("--mem-cap") is not None:
        OPTIONS["memCap"] = float(S.arg("--mem-cap"))
    if "--shared-stream" in sys.argv:
        OPTIONS["streamMode"] = STREAM_MODES[1]
    if "--sequential" in sys.argv:
        OPTIONS["parMode"] = PAR_MODES[1]
    if "--one-by-one" in sys.argv:
        OPTIONS["callMode"] = CALL_MODES[1]
    if "--auto" in sys.argv:
        flagsWithValue = {S.arg(f) for f in ("--model", "--side", "--only", "--mem-cap")}
        folder = next((a for a in sys.argv[1:] if not a.startswith("--") and a not in flagsWithValue), None)
        runAuto(pathlib.Path(folder) if folder else HERE / "splitpin_images_30nov", S.arg("--model", "DOST").upper())
    else:
        main()
