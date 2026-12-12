"""
DryRun_Vision_Profile - where the time of each vision check goes (CHANGES 462, Uddi 2026-12-12: "speed up all the
checks" - measured first). One component through every check as the camera server runs them (DryRun_All_Checks_UI's
runChecks: knuckle, hub, top bearing, nut and washer, bung (component press), no bung, split pin, cap, bung (cap press)),
with these calls timed and counted per check (the GPU synchronised before each clock reading, so a call's time is its
own):
  encode    MobileSAM SamPredictor.set_image          - the picture's image encoding
  decode    SamPredictor.predict / predict_torch        - one prompt set decoded (a box, a point, or a batch of them)
  yolo      the YOLO model's predict                    - the boxes
  cache     torch.cuda.empty_cache                       - the GPU cache given back
Per check: the wall time, then calls x / seconds of each kind, the decodes per encode, and "other" = wall time minus
the four (the Python / OpenCV work round them). Calls in the threads of the model sets run at the same time, so their
seconds can add up to more than the wall time ("parallel" marks those checks).

  python test/machine2_dryrun/DryRun_Vision_Profile.py [--type DOST_LHS] [--runs 3] [--single]
  --type  DOST_LHS / DOST_RHS / DOSTPLUS_LHS / DOSTPLUS_RHS (default: DOST_LHS and DOSTPLUS_RHS)
  --runs  runs of the component (default 3; the first is shown apart - the models' first use)
  --single cap and split pin once on their picture instead of the camera server's 3-picture runs
  --cprofile  also Python's profiler round each check of the last run: its 25 most expensive functions (cumulative
              and own time) - where the time outside the four timed calls goes (top bearing, cap, the nut's encoding)
Needs the models (MobileSAM, YOLO) as in production; a CUDA GPU for times that mean anything.
"""
import argparse
import collections
import os
import pathlib
import sys
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import DryRun_All_Checks_UI as A            # sets the path, the vendor and the log collection  # noqa: E402

import torch                                 # noqa: E402

CUDA = torch.cuda.is_available()
_lock = threading.Lock()
_inside = threading.local()
stats = collections.defaultdict(lambda: collections.defaultdict(lambda: [0, 0.0]))   # station -> kind -> [n, s]


def _sync():
    if CUDA:
        torch.cuda.synchronize()


def timed(kind, fn):
    """fn wrapped: its calls counted and timed under the current check; a call made inside another timed call of the
    same kind is not counted twice (predict calls predict_torch)."""
    def wrapper(*args, **kwargs):
        depth = getattr(_inside, kind, 0)
        if depth:
            return fn(*args, **kwargs)
        setattr(_inside, kind, 1)
        try:
            _sync()
            t = time.perf_counter()
            out = fn(*args, **kwargs)
            _sync()
            dt = time.perf_counter() - t
        finally:
            setattr(_inside, kind, 0)
        with _lock:
            s = stats[A._CURRENT["station"] or "-"][kind]
            s[0] += 1
            s[1] += dt
        return out
    wrapper.__wrapped__ = fn
    return wrapper


def instrument():
    from mobile_sam import SamPredictor
    SamPredictor.set_image = timed("encode", SamPredictor.set_image)
    SamPredictor.predict = timed("decode", SamPredictor.predict)
    SamPredictor.predict_torch = timed("decode", SamPredictor.predict_torch)
    try:
        from ultralytics.engine.model import Model
        Model.predict = timed("yolo", Model.predict)
    except Exception as e:
        print(f"YOLO not timed: {e}")
    torch.cuda.empty_cache = timed("cache", torch.cuda.empty_cache)


def yoloStandIn():
    """Where the YOLO weights are missing (the sandbox): a YOLO with no boxes, so that the run goes through (grid
    points only - the times say nothing then)."""
    from camera.ModelManager import ModelManager
    mm = ModelManager.get_instance()
    if os.path.isfile(mm.yolo_path):
        return
    from mobile_sam import sam_model_registry, SamPredictor

    class _NoBoxes:
        def predict(self, *a, **k):
            return []
    print(f"No YOLO weights ({mm.yolo_path}): a stand-in with no boxes", flush=True)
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


def bungPicture(model):
    """A bung picture of the model (bung_images_20261113, its hole_centres.json labels)."""
    import json
    folder = HERE / "bung_images_20261113"
    labels = json.loads((folder / "hole_centres.json").read_text()) if (folder / "hole_centres.json").is_file() else {}
    for stem, v in sorted(labels.items()):
        if v.get("model") == model and (folder / f"{stem}.jpg").is_file():
            return str(folder / f"{stem}.jpg")
    return None


def profiledRun(pictures, modelType, side, vote):
    """runChecks with cProfile round each check (A.runChecks' onStart / onResult); the top functions printed per check."""
    import cProfile
    import io
    import pstats
    current = {}

    def onStart(key):
        current["p"] = cProfile.Profile()
        current["p"].enable()

    def onResult(result):
        prof = current.pop("p", None)
        if prof is None or not result["loaded"]:
            return
        prof.disable()
        for order in ("cumulative", "tottime"):
            out = io.StringIO()
            pstats.Stats(prof, stream=out).strip_dirs().sort_stats(order).print_stats(25)
            text = out.getvalue()
            start = text.find("   ncalls")
            print(f"\n--- cProfile {result['name']} ({result['secs']:.2f} s), by {order} ---\n" + text[start:].rstrip(),
                  flush=True)
    return A.runChecks(pictures, modelType, side, vote=vote, onResult=onResult, onStart=onStart)


def report(title, runs):
    """runs: list of (results, stats) of one or more runs; the mean per run."""
    print(f"\n=== {title} ({len(runs)} run(s), mean per run; GPU: {torch.cuda.get_device_name(0) if CUDA else 'none - CPU'}) ===")
    print(f"{'check':<24} {'verdict':<7} {'wall s':>7}  {'encode n/s':>12} {'decode n/s':>13} {'yolo n/s':>11} "
          f"{'cache n/s':>11} {'other s':>8}  dec/enc")
    keys = [k for k, *_ in A.STATIONS]
    total = 0.0
    for key in keys:
        rs = [next((r for r in res if r["key"] == key), None) for res, _ in runs]
        rs = [r for r in rs if r and r["loaded"]]
        if not rs:
            continue
        wall = sum(r["secs"] for r in rs) / len(rs)
        total += wall
        cells, spent = [], 0.0
        for kind in ("encode", "decode", "yolo", "cache"):
            n = sum(st[key][kind][0] for _, st in runs) / len(runs)
            s = sum(st[key][kind][1] for _, st in runs) / len(runs)
            spent += s
            cells.append(f"{n:5.0f}/{s:6.2f}")
        enc = sum(st[key]["encode"][0] for _, st in runs) / len(runs)
        dec = sum(st[key]["decode"][0] for _, st in runs) / len(runs)
        verdict = "OK" if all(r["ok"] for r in rs) else ("NOT OK" if not any(r["ok"] for r in rs) else "mixed")
        other = wall - spent
        name = next(n for k, n, *_ in A.STATIONS if k == key)
        print(f"{name:<24} {verdict:<7} {wall:7.2f}  {cells[0]:>12} {cells[1]:>13} {cells[2]:>11} {cells[3]:>11} "
              f"{other:8.2f}{' parallel' if other < -0.01 else ''}  {dec / enc if enc else 0:5.1f}")
    print(f"{'all checks':<24} {'':<7} {total:7.2f}   (targets per check 1.5 s ideal / 2 s average)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--type", action="append")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--single", action="store_true")
    ap.add_argument("--cprofile", action="store_true")
    args = ap.parse_args()
    instrument()
    yoloStandIn()
    types = args.type or ["DOST_LHS", "DOSTPLUS_RHS"]
    for t in types:
        modelType, side = t.split("_")
        pictures = A.defaultPictures(modelType, side)
        bung = bungPicture(modelType)
        if bung:
            pictures["bung1"] = pictures["bung2"] = bung
        print(f"\n{t}: " + ", ".join(f"{k} {pathlib.Path(v).name}" for k, v in pictures.items()), flush=True)
        runs = []
        for i in range(max(1, args.runs)):
            stats.clear()
            last = args.cprofile and i == max(1, args.runs) - 1
            results = (profiledRun(pictures, modelType, side, not args.single) if last
                       else A.runChecks(pictures, modelType, side, vote=not args.single))
            snapshot = {k: {kind: list(v) for kind, v in d.items()} for k, d in stats.items()}
            snapshot = collections.defaultdict(lambda: collections.defaultdict(lambda: [0, 0.0]),
                                               {k: collections.defaultdict(lambda: [0, 0.0], d) for k, d in snapshot.items()})
            runs.append((results, snapshot))
            print(f"run {i + 1}: " + ", ".join(f"{r['key']} {r['secs']:.2f}" for r in results if r["loaded"]), flush=True)
        report(f"{t} - first run (the models' first use)", runs[:1])
        if len(runs) > 1:
            report(f"{t} - runs 2 - {len(runs)}", runs[1:])
    os._exit(0)


if __name__ == "__main__":
    main()
