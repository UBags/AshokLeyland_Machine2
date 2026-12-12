"""
DryRun_Bung_Check_Combined_UI - CHANGES 461: the new bung check (CheckBung.checkCapPressBung_Combined) on a folder of bung
pictures, next to the old one (CheckBung.checkCapPressBung_Old), one picture at a time or all of them. Machine settings from
ApplicationConfiguration.properties (vision.<vendor>.hubholes.bungcheck.*, vision.<vendor>.bung.*).

The new check (Uddi 2026-12-12):
  1. FindHubHoles.findHolesForBungCheck: the hub's holes, the hub centre and the bung's holes from ONE segmentation per
     gamma - SAMSegmentation_v0.996's picture (disc r 250 round the start centre, background normalisation 40 x 40,
     bilateral then gamma, grey) and generator (YOLO conf 0.02, IoU 0.95, masks 150 - 10000 px, grid when YOLO gives
     under 5 masks); gammas 2, 6, 3 together on the three model sets, then 4, 1, 7 if the hub's holes or the bung's
     pattern are still open; the masks judged by today's rules;
  2. after a bung pattern that passed: the seating (top-face prompts) and the breach step at the same time on two model
     sets, combined as today (the breach step counts only for a seated bung).
  The start centre: "checkHub() centre" in the window (or --hub-centre x,y) = this cycle's hub-check centre, as the camera
  server gives it; empty = none in this cycle -> vision.hubholes.bungcheck.default.centre (644, 342).

Window: Folder..., Prev / Next, Run (this picture), Run all, Stop; Model (auto = from hole_centres.json / the file name
DOST_ / DOSTPLUS_, else DOST); checkHub() centre; "Compare with old" (also runs checkCapPressBung_Old); "Parallel" (off = the
gammas one at a time and the seating / breach one after the other - the same results, for timing); "Masks of gamma".
Second line: "Seconds between pictures" (Run all waits that long after each picture: 0.5 - 5.0), "Sound" (OK beep /
NOT OK buzz on the new check's verdict, utils/VerdictSound.playVerdictSound - Windows), "Batched masks (v5)" (CHANGES 462:
the masks as study v5 makes them - boxes 16, grid points 32 a decoder call, areas on the GPU; the same masks; on by
default again since CHANGES 464 - the faster with gamma 2 alone first; --unbatched unticks it), "Gamma 2 alone first" (CHANGES 463: the first
gamma segmented alone, then the rest 3 at a time - the same result; off / --first-in-batch = 2, 6, 3 together).
"Press" (CHANGES 465: cap = CheckBung.checkCapPressBung_Combined / _Old, state 24; component = CheckNoCapBung.checkComponentPressBung_Combined /
_Old, state 13; --press). The text box's times line also has the breach step's stages (CHANGES 463): breach.setimage, .yolo, .boxes, .grid, .rest.
Pictures (no text on them, titles with the times above): left - the old check's result picture (the picture as taken
when "Compare with old" is off); middle - step 1, the hub's holes and the bung's holes: the SAM masks of the chosen
gamma on the picture SAM was given (each mask its own colour; the hub's holes found ringed blue, the bung's holes
green), its title the time of step 1 (preprocessing + segmentation + judging); right - step 2, the top face (seating)
and the breach step: the new check's result picture (the bung's holes, the reference oval, the bung's outline green /
red), its title the time of step 2 (seating and breach together, and each). Text box: per picture the verdicts, the deciding gammas, the times (preprocessing, segmentation,
judging, seating + breach, total - against 1.5 s ideal / 2 s average), the hub's holes, then the check's log lines.
Pictures in subfolders OK / NOT_OK (or GOOD / BAD) are labelled: the summary counts each check's verdicts against the
labels. <folder>/bung_results/bung_combined_<date-time>.csv, rewritten after every picture.

  python test/machine2_dryrun/DryRun_Bung_Check_Combined_UI.py [folder] [--model DOST|DOSTPLUS|auto]
         [--hub-centre x,y] [--no-old] [--sequential] [--unbatched] [--first-in-batch] [--press cap|component] [--run-all] [--auto [--limit N]] [--gpu-mem]
--gpu-mem (CHANGES 472): per picture two more lines (and gpu_* columns in the csv, a GPU block in the summary) - PyTorch's
memory at the start (the models), its peak, the card's memory in use (with the CUDA context, other programs and the cache),
and per stage (set_image, yolo, boxes, points, predict, hub-holes masks, seating, breach) its peak and how far it raised it;
with Parallel off the per-stage figures are clean (calls of different sets overlap otherwise). Production unchanged.
--run-all: the window starts Run all as it opens. --auto: no window - every picture of the folder, the lines on the terminal, the summary at the end.
Without the YOLO weights (the sandbox) a stand-in with no boxes: the generators use their grid points only, so the
verdicts there say nothing about the plant - only that the steps run.
"""
import csv
import json
import os
import pathlib
import queue
import sys
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
os.chdir(ROOT)
os.environ.setdefault("COSTHETA_PLC_VENDOR", "siemens" if HERE.name.startswith("machine2") else "allenbradley")

import cv2
import numpy as np

QR = {"DOST": "7204838$400112VA1D$11770$09.03.2025$C5211701$MEK$40cR4-B$1$SPDL ASSY-KNULH$SNPL-MAT$",
      "DOSTPLUS": "8201206$400112VA1C$22881$15.10.2026$C5211702$MEK$40cR4-B$1$SPDL ASSY-KNULH$SNPL-MAT$"}
LABELS = {"ok": "OK", "good": "OK", "not_ok": "NOT OK", "notok": "NOT OK", "bad": "NOT OK"}


def arg(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


# ----------------------------------------------------------------------------------------------------------- set-up

def setUp():
    """The models (a no-box YOLO stand-in where the weights are missing) and the log capture."""
    from camera.ModelManager import ModelManager
    mm = ModelManager.get_instance()
    if not os.path.isfile(mm.yolo_path):
        from mobile_sam import sam_model_registry, SamPredictor

        class _NoBoxes:
            def predict(self, *a, **k):
                return []
        print(f"No YOLO weights ({mm.yolo_path}): a stand-in with no boxes - grid points only", flush=True)
        if mm.sam_model is None:
            mm.sam_model = sam_model_registry["vit_t"](checkpoint=mm.mobile_sam_path).to(mm.device).eval()
            mm.sam_predictor = SamPredictor(mm.sam_model)
        mm.yolo_model = _NoBoxes()
        loadSet = mm._loadModelSet

        def loadSetNoYolo(k):
            s = loadSet(k)
            if s.get("yolo") is None:
                s["yolo"] = _NoBoxes()
            return s
        mm._loadModelSet = loadSetNoYolo
    import logutils.SlaveLoggers as SL
    import camera.CheckBung as CB
    import camera.BungSegmenter as BS
    import camera.BungAnnulus_v2 as V2
    import camera.CheckNoCapBung as CNB
    original = SL.logBoth
    captured = []

    def logBoth(level, src, text, *a, **k):
        captured.append(str(text))
        try:
            return original(level, src, text, *a, **k)
        except Exception:
            print(text, flush=True)
    for module in (SL, CB, BS, V2, CNB):
        if hasattr(module, "logBoth"):
            module.logBoth = logBoth
    return captured


def setParallel(on: bool):
    import camera.BungSegmenter as BS
    from camera.FindHubHoles import FindHubHoles
    FindHubHoles.BUNGCHECK_GAMMAS_PARALLEL = bool(on)
    BS.BUNG_CHECK_SEATING_BREACH_PARALLEL = bool(on)


def setBatched(on: bool):
    """CHANGES 462: the masks as study v5 makes them (batched decoder calls) or one decoder call per box / point."""
    import camera.BungSegmenter as BS
    from camera.FindHubHoles import FindHubHoles
    FindHubHoles.BUNGCHECK_BATCHED = bool(on)
    BS.BUNG_CHECK_BREACH_BATCHED = bool(on)


def setFirstAlone(on: bool):
    """CHANGES 463: the first gamma segmented alone, then the rest in batches (True), or batches from the first."""
    from camera.FindHubHoles import FindHubHoles
    FindHubHoles.BUNGCHECK_FIRST_GAMMA_ALONE = bool(on)


def setHubCentre(centre):
    """centre (x, y) = this cycle's checkHub() centre for every picture; None = none."""
    from camera.FindHubHoles import FindHubHoles
    FindHubHoles.hubCentreProvider = (staticmethod(lambda: {"cx": centre[0], "cy": centre[1], "count": 4, "kind": "holes"})
                                      if centre else None)


def pictures(folder: pathlib.Path):
    labels = {}
    for f in (folder / "hole_centres.json",):
        if f.is_file():
            labels = {k: v.get("model") for k, v in json.loads(f.read_text()).items()}
    files = sorted(p for p in folder.rglob("*") if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".bmp")
                   and "bung_results" not in p.parts)
    out = []
    for p in files:
        model = labels.get(p.stem) or ("DOSTPLUS" if p.name.upper().startswith("DOSTPLUS") else
                                       "DOST" if p.name.upper().startswith("DOST") else None)
        label = next((LABELS[q.name.lower()] for q in p.parents if q.name.lower() in LABELS), None)
        out.append(dict(path=p, model=model, label=label))
    return out


# ----------------------------------------------------------------------------------------------------------- GPU memory

class GpuMem:
    """CHANGES 472 (--gpu-mem): where the GPU's memory goes during the new check, per picture. PyTorch's numbers
    (torch.cuda.memory_allocated / max_memory_allocated / memory_reserved: inside the cap) and the card's (total - free of
    torch.cuda.mem_get_info: the CUDA context, other programs and the cache too - as nvidia-smi). The peak is reset at the
    start of each picture. Stages (wrapped here, production unchanged): set_image, yolo, boxes (batched box decoder calls),
    points (batched grid-point calls), predict (one-at-a-time SAM calls), and the steps hub-holes masks, seating, breach.
    Per stage: peak = PyTorch's peak at the end of the stage's calls, rise = how far the stage's calls raised the peak.
    With Parallel on, calls of different sets overlap and a rise can belong to a call running beside it - untick Parallel
    (or --sequential) for clean per-stage figures."""
    on = False
    active = False
    lock = threading.Lock()
    stages = {}
    deviceMax = 0.0

    MiB = 1024 ** 2

    @staticmethod
    def available():
        try:
            import torch
            return torch.cuda.is_available()
        except Exception:
            return False

    @staticmethod
    def device():
        import torch
        free, total = torch.cuda.mem_get_info(0)
        return (total - free) / GpuMem.MiB, total / GpuMem.MiB

    @staticmethod
    def install():
        """Wrap the stages; the window / --auto then calls start() and end() round each new check."""
        if not GpuMem.available():
            print("--gpu-mem: no CUDA device - nothing to measure", flush=True)
            return
        GpuMem.on = True
        from mobile_sam import SamPredictor
        import camera.BungSegmenter as BS
        from camera import BungAnnulus_v2 as V2
        from camera.FindHubHoles import FindHubHoles

        inner = threading.local()            # SamPredictor.predict calls predict_torch: only the outer call counts

        def wrap(fn, stageOf):
            def wrapped(*a, **k):
                stage = stageOf(a, k)
                low = not stage.startswith("step ")
                if not GpuMem.active or (low and getattr(inner, "busy", False)):
                    return fn(*a, **k)
                import torch
                before = torch.cuda.max_memory_allocated()
                if low:
                    inner.busy = True
                try:
                    return fn(*a, **k)
                finally:
                    if low:
                        inner.busy = False
                    GpuMem.record(stage, before)
            wrapped.__wrapped__ = fn
            return wrapped

        SamPredictor.set_image = wrap(SamPredictor.set_image, lambda a, k: "set_image")
        SamPredictor.predict_torch = wrap(SamPredictor.predict_torch,
                                          lambda a, k: "boxes" if k.get("boxes") is not None else "points")
        SamPredictor.predict = wrap(SamPredictor.predict, lambda a, k: "predict")
        try:
            from ultralytics.engine.model import Model
            Model.predict = wrap(Model.predict, lambda a, k: "yolo")
        except Exception as e:
            print(f"--gpu-mem: YOLO not wrapped ({e})", flush=True)
        V2.check = wrap(V2.check, lambda a, k: "step breach")
        V2.checkBatched = wrap(V2.checkBatched, lambda a, k: "step breach")
        BS.withSeatingPredictor = wrap(BS.withSeatingPredictor, lambda a, k: "step seating")
        FindHubHoles._bungCheckBatchedMasks = staticmethod(wrap(FindHubHoles._bungCheckBatchedMasks,
                                                                lambda a, k: "step hub-holes masks"))
        used, total = GpuMem.device()
        print(f"--gpu-mem: card {total:.0f} MiB, {used:.0f} MiB in use before the models (CUDA context of this "
              f"process + other programs)", flush=True)

    @staticmethod
    def record(stage, before):
        import torch
        peak = torch.cuda.max_memory_allocated()
        used, _ = GpuMem.device()
        with GpuMem.lock:
            s = GpuMem.stages.setdefault(stage, dict(calls=0, peak=0.0, rise=0.0))
            s["calls"] += 1
            s["peak"] = max(s["peak"], peak / GpuMem.MiB)
            s["rise"] = max(s["rise"], (peak - before) / GpuMem.MiB)
            GpuMem.deviceMax = max(GpuMem.deviceMax, used)

    @staticmethod
    def start():
        if not GpuMem.on:
            return None
        import torch
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
        with GpuMem.lock:
            GpuMem.stages = {}
            GpuMem.deviceMax = 0.0
        used, _ = GpuMem.device()
        GpuMem.active = True
        return dict(allocatedStart=torch.cuda.memory_allocated() / GpuMem.MiB, deviceStart=used)

    @staticmethod
    def end(started):
        if started is None:
            return None
        import torch
        torch.cuda.synchronize()
        GpuMem.active = False
        used, total = GpuMem.device()
        with GpuMem.lock:
            return dict(started, peak=torch.cuda.max_memory_allocated() / GpuMem.MiB,
                        reservedPeak=torch.cuda.max_memory_reserved() / GpuMem.MiB,
                        allocatedEnd=torch.cuda.memory_allocated() / GpuMem.MiB,
                        deviceMax=max(GpuMem.deviceMax, used), deviceEnd=used, total=total,
                        stages={k: dict(v) for k, v in GpuMem.stages.items()})

    ORDER = ("set_image", "yolo", "boxes", "points", "predict", "step hub-holes masks", "step seating", "step breach")

    @staticmethod
    def lines(g):
        if not g:
            return []
        st = g["stages"]
        parts = [f"{k.replace('step ', '')} peak {st[k]['peak']:.0f} rise +{st[k]['rise']:.0f} ({st[k]['calls']})"
                 for k in GpuMem.ORDER if k in st]
        return [f"     GPU MiB: PyTorch at start {g['allocatedStart']:.0f} (models), peak {g['peak']:.0f}, reserved peak "
                f"{g['reservedPeak']:.0f}, at end {g['allocatedEnd']:.0f}; card in use {g['deviceStart']:.0f} at start, "
                f"max {g['deviceMax']:.0f} of {g['total']:.0f} (incl. CUDA context, other programs, cache)",
                "     GPU MiB per stage: " + "; ".join(parts)]

    @staticmethod
    def csv(g):
        if not g:
            return {}
        row = dict(gpu_alloc_start=round(g["allocatedStart"]), gpu_peak=round(g["peak"]),
                   gpu_reserved_peak=round(g["reservedPeak"]), gpu_card_max=round(g["deviceMax"]))
        for k, v in g["stages"].items():
            name = k.replace("step ", "").replace(" ", "_").replace("-", "_")
            row[f"gpu_{name}_peak"] = round(v["peak"])
            row[f"gpu_{name}_rise"] = round(v["rise"])
        return row

    @staticmethod
    def summary(results):
        gs = [r["gpu"] for r in results if r.get("gpu")]
        if not gs:
            return []
        out = [f"  GPU MiB over {len(gs)} pictures: PyTorch peak max {max(g['peak'] for g in gs):.0f} (mean "
               f"{np.mean([g['peak'] for g in gs]):.0f}), reserved peak max {max(g['reservedPeak'] for g in gs):.0f}, card "
               f"in use max {max(g['deviceMax'] for g in gs):.0f} of {gs[0]['total']:.0f}"]
        for k in GpuMem.ORDER:
            vs = [g["stages"][k] for g in gs if k in g["stages"]]
            if vs:
                out.append(f"    {k.replace('step ', ''):<16} peak max {max(v['peak'] for v in vs):.0f}, rise max "
                           f"+{max(v['rise'] for v in vs):.0f}, calls per picture {np.mean([v['calls'] for v in vs]):.1f}")
        return out


# ----------------------------------------------------------------------------------------------------------- one run

PRESS = {"which": "cap"}       # CHANGES 465: "cap" = CheckBung (state 24), "component" = CheckNoCapBung (state 13)


def setPress(which: str):
    PRESS["which"] = "component" if str(which).lower().startswith("comp") else "cap"


def checks():
    """(new check, old check, class holding lastTrace) of the chosen press."""
    from camera.CheckBung import CheckBung
    from camera.CheckNoCapBung import CheckNoCapBung
    if PRESS["which"] == "component":
        return CheckNoCapBung.checkComponentPressBung_Combined, CheckNoCapBung.checkComponentPressBung_Old, CheckNoCapBung
    return CheckBung.checkCapPressBung_Combined, CheckBung.checkCapPressBung_Old, CheckBung


def runOne(item, modelChoice, compareOld, captured):
    newCheck, oldCheck, owner = checks()
    image = cv2.imread(str(item["path"]))
    model = item["model"] if modelChoice == "auto" and item["model"] else ("DOST" if modelChoice == "auto" else modelChoice)
    del captured[:]
    gpu = GpuMem.start()
    t = time.perf_counter()
    try:
        newPicture, newOk, newGamma = newCheck(image.copy(), QR[model], None)
    finally:
        newTime = time.perf_counter() - t
        gpu = GpuMem.end(gpu)
    trace = dict(owner.lastTrace)
    newLog = list(captured)
    old = None
    if compareOld:
        del captured[:]
        t = time.perf_counter()
        oldPicture, oldOk, oldGamma = oldCheck(image.copy(), QR[model], None)
        old = dict(picture=oldPicture, ok=bool(oldOk), gamma=oldGamma, time=time.perf_counter() - t, log=list(captured))
    return dict(item=item, model=model, image=image, new=dict(picture=newPicture, ok=bool(newOk), gamma=newGamma,
                                                               time=newTime, log=newLog, trace=trace), old=old, gpu=gpu)


def lines(r):
    tr = r["new"]["trace"]
    found = tr.get("found") or {}
    times = tr.get("times", {})
    hub = found.get("hub") or {}
    name = r["item"]["path"].name
    out = [f"NEW  {name}  {r['model']}  {PRESS['which']} press  {'OK' if r['new']['ok'] else 'NOT OK'}  bung gamma {r['new']['gamma']}  "
           f"{r['new']['time']:.2f} s  (label {r['item']['label'] or '-'})",
           f"     reason: {tr.get('reason', '')}",
           "     times: " + ", ".join(f"{k} {v:.2f} s" for k, v in times.items() if isinstance(v, float))
           + f"  (targets 1.5 s ideal / 2 s average)",
           f"     start {tr.get('start')} ({'checkHub()' if tr.get('startFromHubCheck') else 'default'}); hub holes: "
           + (f"({hub['cx']:.1f}, {hub['cy']:.1f}) r {hub['radius']:.1f} spread {hub['spread']:.1f} gap "
              f"{hub['gap']:.0f} deg, gamma {hub['gamma']:g}, area {hub['area']:.0f}" if hub.get("found")
              else f"NOT found ({hub.get('reason', '')})"),
           f"     gammas segmented: {', '.join(f'{g:g}' for g in (found.get('masks') or {}))}"]
    out += GpuMem.lines(r.get("gpu"))
    if r["old"] is not None:
        out.append(f"OLD  {name}  {r['model']}  {'OK' if r['old']['ok'] else 'NOT OK'}  bung gamma {r['old']['gamma']}  "
                   f"{r['old']['time']:.2f} s" + ("" if r["old"]["ok"] == r["new"]["ok"] else "   <-- VERDICTS DIFFER"))
    return out


def csvRow(r):
    tr = r["new"]["trace"]
    hub = (tr.get("found") or {}).get("hub") or {}
    times = tr.get("times", {})
    row = dict(picture=str(r["item"]["path"]), model=r["model"], press=PRESS["which"], label=r["item"]["label"] or "",
               new_verdict="OK" if r["new"]["ok"] else "NOT OK", new_bung_gamma=r["new"]["gamma"],
               new_time=round(r["new"]["time"], 3), hub_found=bool(hub.get("found")),
               hub_cx=round(hub["cx"], 1) if hub.get("found") else "", hub_cy=round(hub["cy"], 1) if hub.get("found") else "",
               hub_r=round(hub["radius"], 1) if hub.get("found") else "", hub_gamma=hub.get("gamma", ""),
               new_reason=tr.get("reason", ""))
    row.update({f"t_{k}": round(v, 3) for k, v in times.items() if isinstance(v, float)})
    row.update(GpuMem.csv(r.get("gpu")))
    if r["old"] is not None:
        row.update(old_verdict="OK" if r["old"]["ok"] else "NOT OK", old_bung_gamma=r["old"]["gamma"],
                   old_time=round(r["old"]["time"], 3))
    return row


def summary(results):
    out = ["SUMMARY"]
    for which in ("new", "old"):
        rs = [r for r in results if r[which] is not None]
        if not rs:
            continue
        times = [r[which]["time"] for r in rs]
        ok = sum(1 for r in rs if r[which]["ok"])
        labelled = [r for r in rs if r["item"]["label"]]
        right = sum(1 for r in labelled if ("OK" if r[which]["ok"] else "NOT OK") == r["item"]["label"])
        out.append(f"  {which}: {len(rs)} pictures, {ok} OK, {len(rs) - ok} NOT OK"
                   + (f"; as labelled {right} / {len(labelled)}" if labelled else "")
                   + f"; time mean {np.mean(times):.2f} s, median {np.median(times):.2f} s, max {max(times):.2f} s"
                   + f" (targets 1.5 s ideal / 2 s average)")
    both = [r for r in results if r["old"] is not None]
    if both:
        differ = [r["item"]["path"].name for r in both if r["old"]["ok"] != r["new"]["ok"]]
        out.append(f"  verdicts differ on {len(differ)} of {len(both)}" + (": " + ", ".join(differ) if differ else ""))
    return out + GpuMem.summary(results)


def maskPicture(r, gamma):
    """The SAM picture of that gamma with each mask in its own colour; the hub's holes found ringed blue, the bung's
    holes found ringed green. No text."""
    found = r["new"]["trace"].get("found") or {}
    pictures = found.get("pictures") or {}
    if gamma not in pictures:
        return None
    base = pictures[gamma].copy()
    masks = (found.get("masks") or {}).get(gamma, ([], {}))[0]
    over = base.copy()
    rng = np.random.default_rng(7)
    for m in sorted(masks, key=lambda m: -m["area"]):
        over[m["segmentation"]] = rng.integers(60, 255, 3)
    out = cv2.addWeighted(base, 0.45, over, 0.55, 0)
    x0, y0 = found.get("offset") or (0, 0)
    hub = found.get("hub") or {}
    if hub.get("found"):
        for (x, y) in hub.get("points", []):
            cv2.circle(out, (int(round(x - x0)), int(round(y - y0))), 16, (0, 0, 255), 2)
        cv2.circle(out, (int(round(hub["cx"] - x0)), int(round(hub["cy"] - y0))), int(round(hub["radius"])), (0, 0, 255), 1)
    bung = found.get("bung")
    if bung:
        import camera.BungSegmenter as BS
        ox = BS.OUTER_DISC_CENTER[0] - BS.INNER_DISC_RADIUS - x0
        oy = BS.OUTER_DISC_CENTER[1] - BS.INNER_DISC_RADIUS - y0
        for (cx, cy), _ in bung["components"]:
            cv2.circle(out, (int(round(cx + ox)), int(round(cy + oy))), 14, (0, 255, 0), 2)
    return out


# ----------------------------------------------------------------------------------------------------------- terminal

def auto(folder, modelChoice, compareOld, captured):
    items = pictures(folder)
    limit = int(arg("--limit", "0"))
    items = items[:limit] if limit else items
    outFolder = folder / "bung_results"
    outFolder.mkdir(exist_ok=True)
    csvPath = outFolder / f"bung_combined_{time.strftime('%Y%m%d_%H%M%S')}.csv"
    results, rows = [], []
    print(f"{len(items)} pictures in {folder}; csv {csvPath}", flush=True)
    for item in items:
        r = runOne(item, modelChoice, compareOld, captured)
        results.append(r)
        rows.append(csvRow(r))
        for line in lines(r):
            print(line, flush=True)
        writeCsv(csvPath, rows)
    for line in summary(results):
        print(line, flush=True)


def writeCsv(path, rows):
    keys = []
    for r in rows:
        keys += [k for k in r if k not in keys]
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


# ----------------------------------------------------------------------------------------------------------- window

def window(folder, modelChoice, compareOld, hubCentre, captured):
    import tkinter as tk
    from tkinter import filedialog, ttk
    from tkinter.scrolledtext import ScrolledText
    from PIL import Image, ImageTk

    root = tk.Tk()
    SIZE = 460
    root.title("Bung check - combined (CHANGES 461) vs old")
    state = dict(folder=folder, items=pictures(folder), index=0, results={}, busy=False, stop=False, csv=None, rows=[])
    posts = queue.Queue()
    bar = ttk.Frame(root)
    bar.pack(fill="x", padx=4, pady=2)
    modelVar = tk.StringVar(value=modelChoice)
    oldVar = tk.BooleanVar(value=compareOld)
    parVar = tk.BooleanVar(value="--sequential" not in sys.argv)
    cxVar = tk.StringVar(value="" if not hubCentre else str(hubCentre[0]))
    cyVar = tk.StringVar(value="" if not hubCentre else str(hubCentre[1]))
    gammaVar = tk.StringVar(value="hub holes")
    gapVar = tk.StringVar(value="1.0")
    soundVar = tk.BooleanVar(value=True)
    batchedVar = tk.BooleanVar(value="--unbatched" not in sys.argv)
    firstVar = tk.BooleanVar(value="--first-in-batch" not in sys.argv)
    pressVar = tk.StringVar(value=PRESS["which"])
    status = tk.StringVar(value="")

    def items():
        return state["items"]

    def chooseFolder():
        f = filedialog.askdirectory(initialdir=str(state["folder"]))
        if f:
            state.update(folder=pathlib.Path(f), items=pictures(pathlib.Path(f)), index=0, results={}, csv=None, rows=[])
            show()

    def go(step):
        if items():
            state["index"] = max(0, min(len(items()) - 1, state["index"] + step))
            show()

    def settings():
        setParallel(parVar.get())
        setBatched(batchedVar.get())
        setFirstAlone(firstVar.get())
        setPress(pressVar.get())
        try:
            cx, cy = float(cxVar.get()), float(cyVar.get())
            setHubCentre((cx, cy))
        except ValueError:
            setHubCentre(None)

    def work(indices):
        settings()
        for i in indices:
            if state["stop"]:
                break
            posts.put(("status", f"running {items()[i]['path'].name} ..."))
            try:
                r = runOne(items()[i], modelVar.get(), oldVar.get(), captured)
                posts.put(("result", i, r))
            except Exception as e:
                import traceback
                traceback.print_exc()
                posts.put(("status", f"error on {items()[i]['path'].name}: {e}"))
            if len(indices) > 1 and i != indices[-1]:
                end = time.time() + float(gapVar.get())         # the gap between pictures (Run all)
                while time.time() < end and not state["stop"]:
                    time.sleep(0.05)
        posts.put(("done",))

    def start(indices):
        if state["busy"] or not items():
            return
        state.update(busy=True, stop=False)
        if state["csv"] is None:
            out = state["folder"] / "bung_results"
            out.mkdir(exist_ok=True)
            state["csv"] = out / f"bung_combined_{time.strftime('%Y%m%d_%H%M%S')}.csv"
        threading.Thread(target=work, args=(list(indices),), daemon=True).start()

    for text, cmd in (("Folder...", chooseFolder), ("← Prev", lambda: go(-1)), ("Next →", lambda: go(1)),
                      ("Run", lambda: start([state["index"]])), ("Run all", lambda: start(range(len(items())))),
                      ("Stop", lambda: state.update(stop=True))):
        ttk.Button(bar, text=text, command=cmd).pack(side="left", padx=2)
    ttk.Label(bar, text="  Model").pack(side="left")
    ttk.Combobox(bar, textvariable=modelVar, values=["auto", "DOST", "DOSTPLUS"], width=9, state="readonly").pack(side="left")
    ttk.Label(bar, text="  checkHub() centre x").pack(side="left")
    ttk.Entry(bar, textvariable=cxVar, width=6).pack(side="left")
    ttk.Label(bar, text="y").pack(side="left")
    ttk.Entry(bar, textvariable=cyVar, width=6).pack(side="left")
    ttk.Checkbutton(bar, text="Compare with old", variable=oldVar).pack(side="left", padx=6)
    ttk.Checkbutton(bar, text="Parallel", variable=parVar).pack(side="left")
    ttk.Label(bar, text="  Masks of gamma").pack(side="left")
    gammaBox = ttk.Combobox(bar, textvariable=gammaVar, width=11, state="readonly")
    gammaBox.pack(side="left")
    gammaBox.bind("<<ComboboxSelected>>", lambda e: show())
    bar2 = ttk.Frame(root)
    bar2.pack(fill="x", padx=4, pady=2)
    ttk.Label(bar2, text="Seconds between pictures").pack(side="left")
    ttk.Combobox(bar2, textvariable=gapVar, values=[f"{0.5 * k:.1f}" for k in range(1, 11)], width=5,
                 state="readonly").pack(side="left", padx=(2, 12))
    ttk.Checkbutton(bar2, text="Sound (OK / NOT OK)", variable=soundVar).pack(side="left")
    ttk.Label(bar2, text="Press").pack(side="left", padx=(12, 2))
    ttk.Combobox(bar2, textvariable=pressVar, values=["cap", "component"], width=10, state="readonly").pack(side="left")
    ttk.Checkbutton(bar2, text="Batched masks (v5)", variable=batchedVar).pack(side="left", padx=12)
    ttk.Checkbutton(bar2, text="Gamma 2 alone first", variable=firstVar).pack(side="left")
    ttk.Label(root, textvariable=status).pack(fill="x", padx=4)
    panes = ttk.Frame(root)
    panes.pack(fill="both", expand=True)
    canvases, titles = [], []
    for title in ("Old check", "Step 1 - hub's holes and bung's holes", "Step 2 - top face (seating) and breach"):
        f = ttk.Frame(panes)
        f.pack(side="left", fill="both", expand=True, padx=2)
        titleVar = tk.StringVar(value=title)
        titles.append((titleVar, title))
        ttk.Label(f, textvariable=titleVar, font=("TkDefaultFont", 10, "bold")).pack()
        canvas = tk.Canvas(f, width=SIZE, height=SIZE, bg="black", highlightthickness=0)
        canvas.pack()
        canvases.append(canvas)
    text = ScrolledText(root, height=16, font=("Courier", 9))
    text.pack(fill="both", expand=False)

    def put(canvas, picture, rgb=False):
        canvas.delete("all")
        canvas.image = None
        if picture is None:
            return
        img = picture if rgb else cv2.cvtColor(picture, cv2.COLOR_BGR2RGB)
        h, w = img.shape[:2]
        scale = SIZE / max(h, w)
        img = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
        photo = ImageTk.PhotoImage(Image.fromarray(img))
        canvas.create_image(SIZE // 2, SIZE // 2, image=photo)
        canvas.image = photo

    def show():
        if not items():
            status.set(f"no pictures in {state['folder']}")
            return
        item = items()[state["index"]]
        r = state["results"].get(state["index"])
        status.set(f"{state['index'] + 1} / {len(items())}  {item['path']}  model {item['model'] or '-'}  label "
                   f"{item['label'] or '-'}" + ("" if r else "  (not run)"))
        text.delete("1.0", "end")
        for var, title in titles:
            var.set(title)
        if r is None:
            put(canvases[0], cv2.imread(str(item["path"])))
            titles[0][0].set("The picture")
            put(canvases[1], None)
            put(canvases[2], None)
            return
        times = r["new"]["trace"].get("times", {})
        step1 = times.get("holes.total")
        step2 = times.get("seating+breach")
        titles[1][0].set("Step 1 - hub + bung holes: " + (f"{step1:.2f} s" if step1 is not None else "-")
                         + (f" (segmentation {times['holes.segmentation']:.2f})" if "holes.segmentation" in times else ""))
        titles[2][0].set("Step 2 - top face + breach: "
                         + (f"{step2:.2f} s (seating {times.get('seating', 0):.2f}, breach {times.get('breach', 0):.2f})"
                            if step2 is not None else "not run"))
        status.set(status.get() + f"   NEW: {'OK' if r['new']['ok'] else 'NOT OK'} in {r['new']['time']:.2f} s"
                   + (f"   OLD: {'OK' if r['old']['ok'] else 'NOT OK'} in {r['old']['time']:.2f} s" if r["old"] else ""))
        if r["old"]:
            put(canvases[0], r["old"]["picture"])
            titles[0][0].set(f"Old check: {'OK' if r['old']['ok'] else 'NOT OK'}, {r['old']['time']:.2f} s")
        else:
            put(canvases[0], cv2.imread(str(item["path"])))
            titles[0][0].set("The picture (old check not run)")
        put(canvases[2], r["new"]["picture"])
        found = r["new"]["trace"].get("found") or {}
        gammas = [f"{g:g}" for g in (found.get("masks") or {})]
        gammaBox.configure(values=["hub holes", "bung holes"] + gammas)
        choice = gammaVar.get()
        if choice == "hub holes":
            g = (found.get("hub") or {}).get("gamma")
        elif choice == "bung holes":
            g = (found.get("bung") or {}).get("gamma")
        else:
            g = float(choice)
        if g is None and found.get("masks"):
            g = next(iter(found["masks"]))
        put(canvases[1], maskPicture(r, g) if g is not None else None, rgb=True)
        for line in lines(r):
            text.insert("end", line + "\n")
        text.insert("end", "\n--- new check's log lines ---\n" + "\n".join(r["new"]["log"]) + "\n")
        if r["old"]:
            text.insert("end", "\n--- old check's log lines ---\n" + "\n".join(r["old"]["log"]) + "\n")
        if len(state["results"]) > 1:
            text.insert("end", "\n" + "\n".join(summary([state["results"][k] for k in sorted(state["results"])])) + "\n")

    def poll():
        try:
            while True:
                msg = posts.get_nowait()
                if msg[0] == "status":
                    status.set(msg[1])
                elif msg[0] == "result":
                    _, i, r = msg
                    state["results"][i] = r
                    state["rows"] = [csvRow(state["results"][k]) for k in sorted(state["results"])]
                    writeCsv(state["csv"], state["rows"])
                    for line in lines(r):
                        print(line, flush=True)
                    state["index"] = i
                    show()
                    if soundVar.get():
                        try:
                            from utils.VerdictSound import playVerdictSound
                            playVerdictSound(bool(r["new"]["ok"]))
                        except Exception as e:
                            print(f"sound not played: {e}", flush=True)
                elif msg[0] == "done":
                    state["busy"] = False
                    if len(state["results"]) > 1:
                        for line in summary([state["results"][k] for k in sorted(state["results"])]):
                            print(line, flush=True)
        except queue.Empty:
            pass
        root.after(150, poll)

    root.geometry("1420x940")
    show()
    poll()
    if "--run-all" in sys.argv:                          # start Run all as the window opens
        root.after(500, lambda: start(range(len(items()))))
    root.mainloop()


def main():
    folder = next((pathlib.Path(a) for a in sys.argv[1:] if not a.startswith("--") and
                   sys.argv[sys.argv.index(a) - 1] not in ("--model", "--hub-centre", "--limit", "--press")), None)
    folder = folder or (HERE / "bung_images_20261113" if (HERE / "bung_images_20261113").is_dir()
                        else HERE.parent / "machine2_dryrun" / "bung_images_20261113")
    modelChoice = arg("--model", "auto")
    hubCentre = tuple(float(v) for v in arg("--hub-centre").split(",")) if "--hub-centre" in sys.argv else None
    captured = setUp()
    if "--gpu-mem" in sys.argv:                          # CHANGES 472: where the GPU's memory goes, per picture and stage
        GpuMem.install()
    setParallel("--sequential" not in sys.argv)
    setBatched("--unbatched" not in sys.argv)
    setFirstAlone("--first-in-batch" not in sys.argv)
    setPress(arg("--press", "cap"))
    setHubCentre(hubCentre)
    if "--auto" in sys.argv:
        auto(folder.resolve(), modelChoice, "--no-old" not in sys.argv, captured)
        os._exit(0)
    window(folder.resolve(), modelChoice, "--no-old" not in sys.argv, hubCentre, captured)


if __name__ == "__main__":
    main()
