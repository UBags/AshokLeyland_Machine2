"""
DryRun_SplitPin_Check_UI - the real split pin and washer check (CheckSplitPinAndWasher, state 20; CHANGES 307:
unpainted legs; since CHANGES 459 study v5's check, camera/SplitPinV5 - before, since CHANGES 337, the steps and values of
Study_SplitPin_Steps_NoColour_v2) on pictures, with this machine's settings, one picture at a time with the check's own
marked picture.

Since CHANGES 459 (method v5, vision.<vendor>.splitpinandwasher.method; --method v2 = the check of CHANGES 337 - 458):
  - the disc MobileSAM sees is centred on the hub-check centre; here --hub-centre x,y (default 644,342 = the study's disc
    centre, so that production and the study see the same disc);
  - --auto runs every picture through production (SplitPinV5.measure) AND through Study_SplitPin_Steps_NoColour_v5's
    own functions (its loadOne, on production's three model sets - the same weights, one copy in GPU memory); every
    stage's result (the masks of each gamma, the hub holes, the washer masks, the profiles, the ring, the unique masks, the
    head, the legs, region X) must be identical, timings apart. Exit code 0 when every picture agrees; 1 otherwise.

  1. Starts with the folder given on the command line, else this folder's splitpin_images/ (sub-folders OK/ and
     NOT_OK/: an expected verdict from the sub-folder, the folder's own pictures without one; those of
     19 Nov have blue-marked legs, labelled for the marker check of CHANGES 162; shown, not required).
     "Folder..." takes another folder, "Picture..." one picture. Then Run all (CHANGES 468; "Start" before).
  2. "Seconds between pictures", "Only mismatches", Stop as before. "Zoom on the washer" (on at start) shows the region
     round the washer found, enlarged; off, the whole picture.
  3. The picture shown is exactly the one the check gives the frontend: washer outline dark green, head oval dark blue,
     legs red, line C - A and region X's edges; verdict, check time, reason and values in the list and the terminal.

  --auto            no window: every picture through the production check (CheckSplitPinAndWasher.measure with the
                    --side given) AND through the study's own functions
                    (Study_SplitPin_Steps_NoColour_v2: geometry, the inner edge, headV3 - the head search of
                    CHANGES 319 - 336 with v1's head search as its fallback -, regions, runA (Step A), runB,
                    joinMasks, assessOK - its window's "Run all" with its defaults); the washer outline, inner edge,
                    head (end, found, oval), legs' axis, regions A / B, masks A / B, the joined red, the region X
                    counts and the verdict must be identical. Exit code 0 when every picture agrees; 1 otherwise.
  --side LH|RH|auto the component's side (CHANGES 352; default auto = both pin axes; "Side" in the window): production
                    takes it from the QR code; the head search's step 1 keeps candidates within 8 deg of that side's
                    pin axis. The same side goes to the study (its PIN_SIDE).

Settings: vision.<vendor>.splitpinandwasher.* in ApplicationConfiguration.properties (vendor from the folder: machine1 =
allenbradley, machine2 = siemens). The hub's holes by YOLO + MobileSAM as in production; --holes morphology = the
dark-blob finder with its own offsets (no YOLO weights needed; MobileSAM still is - --sam <mobile_sam.pt> when
ModelManager cannot load its models). No Redis, PLC or camera needed.

Run from the project root:   python test/machine2_dryrun/DryRun_SplitPin_Check_UI.py   [<folder>] [--auto] [--model DOST|DOSTPLUS]
                                                       [--side LH|RH|auto] [--method v5|v2] [--hub-centre x,y]
                                                       [--holes morphology] [--hub-image <hub picture>]
"""
import os
import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
os.environ["COSTHETA_PLC_VENDOR"] = "siemens" if HERE.name.startswith("machine2") else "allenbradley"

import cv2

import camera.CheckSplitPinAndWasher as CheckModule
from camera.CheckSplitPinAndWasher import CheckSplitPinAndWasher

EXTENSIONS = (".jpg", ".jpeg", ".png", ".bmp")
VIEW_W, VIEW_H = 1120, 630
ZOOM_HALF = 180                 # "Zoom on the washer": the washer centre +- this many px
QRS = {"DOST": "7204838$400112VA1D$11770$09.03.2025$C5211701$MEK$40cR4-B$1$SPDL ASSY-KNULH$SNPL-MAT$",
       "DOSTPLUS": "8201206$400112VA1C$22881$15.10.2026$C5211702$MEK$40cR4-B$1$SPDL ASSY-KNULH$SNPL-MAT$"}
# --model DOST|DOSTPLUS (CHANGES 177; "Model" in the window): production takes the model from the QR code; the hole
# count (4 / 5) and the offset depend on it, so a DOSTPLUS picture checked as DOST looks for 4 holes and fails
MODEL = {"value": (sys.argv[sys.argv.index("--model") + 1].upper()
                   if "--model" in sys.argv and sys.argv.index("--model") + 1 < len(sys.argv) else "DOST")}
if MODEL["value"] not in QRS:
    sys.exit(f"--model must be DOST or DOSTPLUS, not {MODEL['value']}")


def currentModel() -> str:
    return MODEL["value"]


def currentQR() -> str:
    return QRS[currentModel()]
# the pictures live in the Machine 2 folder; the Machine 1 copy uses them too
IMAGES = HERE / "splitpin_images" if (HERE / "splitpin_images").is_dir() else ROOT / "test" / "machine2_dryrun" / "splitpin_images"

_messages = []
CheckModule.logBoth = lambda level, source, message, *args, **kwargs: _messages.append((level, message))


def picturesIn(folder: pathlib.Path):
    """[(path, expected 'OK' / 'NOT OK' / '')]: the pictures in OK/ and NOT_OK/ (expected verdict from the sub-folder)
    and those in the folder itself (no expected verdict) - all of them (before 2026-12-02 the folder's own pictures were
    left out when the sub-folders existed)."""
    found = []
    for sub, expected in (("OK", "OK"), ("NOT_OK", "NOT OK")):
        if (folder / sub).is_dir():
            found += [(p, expected) for p in sorted((folder / sub).iterdir()) if p.suffix.lower() in EXTENSIONS]
    found += [(p, "") for p in sorted(folder.iterdir()) if p.is_file() and p.suffix.lower() in EXTENSIONS]
    try:                                          # the hub picture (--hub-image) is not a split pin picture (CHANGES 179)
        from _hub_holes_option import HUB_PICTURE
        if HUB_PICTURE["path"]:
            hub = pathlib.Path(HUB_PICTURE["path"]).resolve()
            found = [(p, e) for p, e in found if p.resolve() != hub]
    except ImportError:
        pass
    return found


_recorder = None  # HubHolesRecorder, installed in __main__: the hub's holes ringed on the picture, HUBHOLES line
# --method v5|v2 (CHANGES 459): the production check's method; default this machine's vision.<vendor>.splitpinandwasher.method
METHOD = {"value": (sys.argv[sys.argv.index("--method") + 1].lower()
                    if "--method" in sys.argv and sys.argv.index("--method") + 1 < len(sys.argv) else str(CheckModule.METHOD).lower())}
if METHOD["value"] not in ("v5", "v2"):
    sys.exit(f"--method must be v5 or v2, not {METHOD['value']}")
# --hub-centre x,y (CHANGES 459): the hub-check centre the v5 method's disc is centred on (production: ImageProcessor.hubCentre)
_hc = (sys.argv[sys.argv.index("--hub-centre") + 1] if "--hub-centre" in sys.argv and sys.argv.index("--hub-centre") + 1 < len(sys.argv)
       else "644,342").split(",")
HUB_CENTRE = dict(cx=float(_hc[0]), cy=float(_hc[1]), kind="--hub-centre")
# --side LH|RH|auto (CHANGES 352; "Side" in the window): production takes the side from the QR code; here one side for
# every picture, the same for production and the study; auto = both pin axes (step 1 of the head search)
SIDE = {"value": (sys.argv[sys.argv.index("--side") + 1].upper()
                  if "--side" in sys.argv and sys.argv.index("--side") + 1 < len(sys.argv) else "AUTO")}
if SIDE["value"] not in ("LH", "RH", "AUTO"):
    sys.exit(f"--side must be LH, RH or auto, not {SIDE['value']}")


def currentSide() -> str:
    return "auto" if SIDE["value"] == "AUTO" else SIDE["value"]


def washerCentre(result):
    """The washer centre in the picture (None when no washer was found)."""
    geo = result.get("geo") or {}
    if geo.get("cc") is None:
        return None
    return geo["x0"] + geo["cc"][0], geo["y0"] + geo["cc"][1]


LAST = {}     # the last production result (for the zoom and the comparison)


def runCheck(path: pathlib.Path):
    """(verdict, marked picture or None, seconds, reason, values) on one file: production's measure with the side."""
    image = cv2.imread(str(path))
    if image is None:
        return "UNREADABLE", None, 0.0, "the file could not be read as a picture", ""
    image = cv2.resize(image, (1280, 720))
    if _recorder is not None:
        _recorder.clear()
    started = time.perf_counter()
    if METHOD["value"] == "v5":                                       # CHANGES 459
        import camera.SplitPinV5 as V5
        result = V5.measure(image, currentModel(), currentSide(), HUB_CENTRE)
        marked = V5.markedPicture(result)
    else:
        result = CheckSplitPinAndWasher.measure(image, currentModel(), currentSide())
        marked = CheckSplitPinAndWasher.markedPicture(result)
    elapsed = time.perf_counter() - started
    LAST.clear(); LAST.update(result=result, image=image)
    holes = _recorder.take() if _recorder is not None else []
    if holes and marked is not None:
        marked = _recorder.draw(marked, holes)
    values = "; ".join(f"{k} {v}" for k, v in result["values"].items())
    if METHOD["value"] == "v5":
        values += f"\n      TIME {V5.timeLine(result)}"
    if holes:
        values += f"\n      HUBHOLES {_recorder.text(holes)}"
    return ("OK" if result["ok"] else "NOT OK"), marked, elapsed, result["reason"], values


def line(path, expected, verdict, elapsed, reason):
    mark = "" if not expected else ("  " if expected == verdict else " X")
    return (f"{mark} {path.name:44s} {verdict:7s} expected {expected or '-':7s} {elapsed * 1000:6.1f} ms"
            + (f"   {reason}" if reason else ""))


# ------------------------------------------------------------------------------------------ the study, for --auto
_STUDY = {}


def study():
    """Study_SplitPin_Steps_NoColour_v2 imported once, with the MobileSAM model the production check uses."""
    if not _STUDY:
        import Study_SplitPin_Steps_NoColour_v2 as N
        pred, src = N.S.samPredictor()
        CheckSplitPinAndWasher.samModelProvider = lambda: pred.model        # the same weights on both sides
        from camera.FindHubHoles import FindHubHoles
        _STUDY.update(N=N, models=(pred, FindHubHoles, CheckSplitPinAndWasher), src=src)
    return _STUDY


def studyRun(path: pathlib.Path, model: str) -> dict:
    """The study window's Run all with its defaults (Window.compute and redraw at the result), headless."""
    st = study()
    N = st["N"]
    N.PIN_SIDE["side"] = currentSide()                      # CHANGES 352: the same side as production's
    geo = N.geometry(path, "", model, st["models"])
    if geo.get("crop") is None:
        return dict(geo=geo, washer=False)
    pa = dict(N.NC["A"]); pa.update(method=N.A_METHODS[2], cont=N.CONT_STEPS[0], sam=False)
    pb = dict(N.NC["B"]); pb.update(outerMethod=N.OUTER_METHODS[0], outN=N.OUTER_N, outE=N.OUTER_E, outW=N.OUTER_W,
                                    outS=N.OUTER_S); pb["from"] = pb["frm"]
    geo["rInnerUsed"], geo["innerCentre"] = geo["rInner"], geo["centroid"]      # compute(): "longest bright run"
    rp = geo.get("runProfile") or {}
    if "runs" in rp:
        d0, d1 = min(N.INNER_RUN_FROM, N.INNER_RUN_TO), max(N.INNER_RUN_FROM, N.INNER_RUN_TO)
        ds, runs = rp["d"][d0:d1 + 1], rp["runs"][d0:d1 + 1]
        drops = runs[:-1] - runs[1:]
        if len(drops) and drops.max() >= N.INNER_RUN_MIN_DROP:
            k = int(drops.argmax())
            geo["rInnerUsed"], geo["innerCentre"] = float(rp["rMax"] - ds[k]), (rp["cx"], rp["cy"])
    geo.setdefault("headRule", geo["head"])
    try:
        ho = N.headV3(geo, pa)                                     # compute(): the head search of study v2
        geo["head"], geo["axis"] = ho, (ho["end"] + 180) % 360
    except Exception as e:
        geo["head"] = N.noHead(geo, geo["headRule"].get("how", "") + f" (head search failed: {e}) - no head (NOT OK)")
    regA, _ = N.regions(geo, pa["sector"], 0, 0)
    _, regB = N.regions(geo, pb["sector"], pb["from"], pb["to"], (pb["outN"], pb["outE"], pb["outW"], pb["outS"]))
    resA = N.runA(geo, regA, pa, None, samFn=None)
    resB = N.runB(geo["crop"], regB, pb, geo)
    red = N.joinMasks(resA["mask3"] | resB["mask3"], N.JOIN_KERNEL)
    return dict(geo=geo, washer=True, regA=regA, regB=regB, mA=resA["mask3"], mB=resB["mask3"], red=red,
                a=N.assessOK(geo, red))


_STUDY5 = {}
TIMING_KEYS = {"tm", "timing", "tSam", "tPrep", "tFit", "tV2", "tConfirm", "tHmt", "tPrompts", "tLegMasks", "tRansac", "t", "from",
               "to", "start", "end", "emptyCache", "oom", "embed", "yolo", "boxes", "grid", "total", "boxDecode", "boxToCpu",
               "boxAreas"}


def studyV5():
    """Study_SplitPin_Steps_NoColour_v5 imported once; its model sets = production's (ModelManager.getModelSets - built
    exactly as the study's loadSet: one copy of the models in GPU memory, and production's GPU cap)."""
    if not _STUDY5:
        import Study_SplitPin_Steps_NoColour_v5 as N
        from camera.ModelManager import ModelManager
        N._MODELS["sets"] = ModelManager.get_instance().getModelSets(len(N.GAMMAS4))
        _STUDY5.update(N=N)
    return _STUDY5


def differences(a, b, path="", out=None, depth=0) -> list:
    """Every difference between two results (dicts / lists / arrays / numbers), timings apart."""
    import numpy as np
    out = [] if out is None else out
    if len(out) > 12 or depth > 12:
        return out
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b), key=str):
            if k in TIMING_KEYS:
                continue
            if k not in a or k not in b:
                out.append(f"{path}.{k}: only in {'the study' if k in a else 'production'}")
                continue
            differences(a[k], b[k], f"{path}.{k}", out, depth + 1)
    elif isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        if len(a) != len(b):
            out.append(f"{path}: {len(a)} vs {len(b)} items")
        else:
            for i, (x, y) in enumerate(zip(a, b)):
                differences(x, y, f"{path}[{i}]", out, depth + 1)
    elif isinstance(a, np.ndarray) or isinstance(b, np.ndarray):
        if not (isinstance(a, np.ndarray) and isinstance(b, np.ndarray) and a.shape == b.shape
                and np.array_equal(a, b, equal_nan=a.dtype.kind == "f")):
            out.append(f"{path}: arrays differ")
    elif isinstance(a, float) and isinstance(b, float):
        if not (a == b or (np.isnan(a) and np.isnan(b))):
            out.append(f"{path}: {a!r} vs {b!r}")
    elif callable(a) and callable(b):
        pass
    else:
        try:
            eq = a == b
            eq = bool(eq.all()) if isinstance(eq, np.ndarray) else bool(eq)
        except Exception:
            eq = False
        if not eq:
            out.append(f"{path}: {str(a)[:60]!r} vs {str(b)[:60]!r}")
    return out


def compareV5(path: pathlib.Path, result: dict) -> list:
    """CHANGES 459: production's v5 result against Study_SplitPin_Steps_NoColour_v5's loadOne on the same picture with the
    same disc centre (--hub-centre; the study's own is (644, 342)) - every stage, the masks of each gamma included."""
    import numpy as np
    N = studyV5()["N"]
    N.V2.PIN_SIDE["side"] = currentSide()
    centre = (int(round(HUB_CENTRE["cx"])), int(round(HUB_CENTRE["cy"])))
    N.SAM_CENTRE = centre
    geoS, resS = N.loadOne(path, None, currentModel())
    geoP, resP = result.get("geo"), result.get("res")
    out = []
    spS, spP = (geoS or {}).get("sp") or {}, (geoP or {}).get("sp") or {}
    if spS and spP:
        for g in N.GAMMAS4:
            a, b = spS["perGamma"][g], spP["perGamma"][g]
            if len(a) != len(b) or any(not np.array_equal(x["segmentation"], y["segmentation"]) for x, y in zip(a, b)):
                out.append(f"masks of gamma {g:g}: {len(a)} vs production {len(b)}")
    if (geoS is None) != (geoP is None) or (resS is None) != (resP is None):
        out.append("the study and production stopped at different steps "
                   f"(study: {(geoS or {}).get('note') or 'through'}; production: {result.get('reason') or 'through'})")
    if geoS is not None and geoP is not None:
        skip = {"sp", "name", "label"}
        out += differences({k: v for k, v in geoS.items() if k not in skip}, {k: v for k, v in geoP.items() if k not in skip}, "geo")
    if resS is not None and resP is not None:
        out += differences(resS, resP, "res")
    okS = bool(resS is not None and resS["ok"])
    if okS != bool(result["ok"]):
        out.append(f"verdict {'OK' if result['ok'] else 'NOT OK'} vs the study's {'OK' if okS else 'NOT OK'}")
    return out


def compare(path: pathlib.Path, result: dict) -> list:
    """Differences between the production result and the study's on the same picture (empty = identical)."""
    if METHOD["value"] == "v5":
        return compareV5(path, result)
    import numpy as np
    from camera import CheckSplitPinAndWasher as M
    s = studyRun(path, currentModel())
    g, sg = result["geo"], s["geo"]
    if not s["washer"]:
        return [] if g.get("outline") is None else [f"study: no washer ({sg.get('note')}), production found one"]
    if g.get("outline") is None:
        return [f"production: no washer ({result['reason']}), study found one"]
    out = []
    same = lambda a, b: (a is None and b is None) or \
        (a is not None and b is not None and np.array_equal(np.asarray(a), np.asarray(b)))   # both None: no head oval (341)
    for what, a, b in (("crop origin", (g["x0"], g["y0"]), (sg["x0"], sg["y0"])), ("centre", g["cc"], sg["cc"]),
                       ("outline", g["outline"]["pts"], sg["outline"]["pts"]),
                       ("inner edge", (g["rInnerUsed"], *g["innerCentre"]), (sg["rInnerUsed"], *sg["innerCentre"])),
                       ("head end", g["head"]["end"], sg["head"]["end"]), ("head found", g["head"]["found"], sg["head"]["found"]),
                       ("head oval", g["head"].get("oval"), sg["head"].get("oval")), ("legs axis", g["axis"], sg["axis"]),
                       ("region A", g["regionA"], s["regA"]), ("region B", g["regionB"], s["regB"]),
                       ("mask A", g["maskA"], s["mA"]), ("mask B", g["maskB"], s["mB"]), ("red", g["red"], s["red"])):
        if not same(a, b):
            out.append(f"{what} differs")
    a, sa = g["assessment"], s["a"]
    if (a["inX"], a["outX"]) != (sa["inX"], sa["outX"]):
        out.append(f"region X counts differ: {a['inX']} / {a['outX']} vs study {sa['inX']} / {sa['outX']}")
    studyOk = bool(sg["head"].get("found")) and sa.get("A") is not None and sa["inX"] <= M.SPLITPIN_X_RED_MAX \
        and sa["outX"] >= M.OK_MIN_RED
    if studyOk != bool(result["ok"]):
        out.append(f"verdict {'OK' if result['ok'] else 'NOT OK'} vs the study's (region X up to {M.SPLITPIN_X_RED_MAX} px) "
                   f"{'OK' if studyOk else 'NOT OK'}")
    return out


def auto(folder: pathlib.Path) -> int:
    items = picturesIn(folder) if folder.is_dir() else []
    study_ = "Study_SplitPin_Steps_NoColour_v5" if METHOD["value"] == "v5" else "Study_SplitPin_Steps_NoColour_v2"
    print(f"Model: {currentModel()} (--model); side {currentSide()} (--side); method {METHOD['value']} (--method)"
          + (f", hub centre ({HUB_CENTRE['cx']:g}, {HUB_CENTRE['cy']:g}) (--hub-centre)" if METHOD["value"] == "v5" else "")
          + f" - production's check against {study_}", flush=True)
    if not items:                             # nothing checked is not a pass
        print(f"No pictures in {folder} (nor in its OK\\ / NOT_OK\\ sub-folders)\nRESULT: FAIL (no pictures)", flush=True)
        return 1
    print(f"Folder: {folder.resolve()} - {len(items)} pictures ({sum(e == 'OK' for _, e in items)} in OK\\, "
          f"{sum(e == 'NOT OK' for _, e in items)} in NOT_OK\\, {sum(e == '' for _, e in items)} in the folder itself)",
          flush=True)
    if METHOD["value"] == "v5":
        studyV5()
        print("Study_SplitPin_Steps_NoColour_v5: on production's three model sets (ModelManager.getModelSets)", flush=True)
    else:
        study()
        print(f"Study_SplitPin_Steps_NoColour_v2: MobileSAM from {_STUDY['src']} (the same model for the production check)", flush=True)
    counts, differ, labelled, matched, times = {}, [], 0, 0, []
    for path, expected in items:
        verdict, _, elapsed, reason, values = runCheck(path)
        counts[verdict] = counts.get(verdict, 0) + 1
        times.append(elapsed)
        print(line(path, expected, verdict, elapsed, reason) + f"\n      {values}", flush=True)
        if expected:
            labelled += 1
            matched += expected == verdict
        if verdict == "UNREADABLE":
            continue
        diffs = compare(path, LAST["result"])
        print("      STUDY " + ("identical" if not diffs else "DIFFERS: " + "; ".join(diffs)), flush=True)
        if diffs:
            differ.append((path.name, diffs))
    print(f"\n{len(items)} pictures: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    if labelled:
        print(f"  as labelled by the OK\\ / NOT_OK\\ sub-folders"
              + (" (the 19 Nov labels were made for blue-marked legs)" if folder.resolve() == IMAGES.resolve() else "")
              + f": {matched} of {labelled}")
    if times:
        import numpy as np
        print(f"  check time: mean {np.mean(times):.2f} s, median {np.median(times):.2f} s, max {max(times):.2f} s")
    for name, diffs in differ:
        print(f"  DIFFERS FROM THE STUDY: {name}: {'; '.join(diffs)}")
    print("RESULT:", "PASS (every picture as the study)" if not differ else f"FAIL ({len(differ)} picture(s) differ from the study)")
    return 0 if not differ else 1


def windowTk():
    """The Tk window (until CHANGES 471 the only one; --tk): the checks on Tk's main thread."""
    import tkinter as tk
    from tkinter import filedialog, ttk
    from PIL import Image, ImageTk

    class SplitPinWindow:
        def __init__(self, root):
            self.root = root
            self.items, self.index, self.running, self.timer, self.photo = [], 0, False, None, None
            self.results, self.outFolder = [], None
            root.title(f"Split pin and washer check - {os.environ['COSTHETA_PLC_VENDOR']} settings")
            # CHANGES 468: the controls on two lines with Run all / Stop on the first - on one line they needed 2,262 px and
            # Start / Stop fell off the laptop's screen
            bar = ttk.Frame(root); bar.pack(fill="x", padx=6, pady=(4, 0))
            bar2 = ttk.Frame(root); bar2.pack(fill="x", padx=6, pady=(2, 4))
            self.startButton = ttk.Button(bar, text="Run all", command=self.start); self.startButton.pack(side="left")
            self.stopButton = ttk.Button(bar, text="Stop", command=self.stop, state="disabled")
            self.stopButton.pack(side="left", padx=(4, 12))
            ttk.Button(bar, text="Folder...", command=self.chooseFolder).pack(side="left")
            ttk.Button(bar, text="Picture...", command=self.choosePicture).pack(side="left", padx=4)
            ttk.Label(bar, text="Model").pack(side="left", padx=(8, 2))
            self.model = tk.StringVar(master=root, value=currentModel())
            ttk.Combobox(bar, textvariable=self.model, values=tuple(QRS), state="readonly", width=10).pack(side="left")
            self.model.trace_add("write", lambda *_: MODEL.update(value=self.model.get()))
            ttk.Label(bar, text="Side").pack(side="left", padx=(8, 2))              # CHANGES 352
            self.side = tk.StringVar(master=root, value=currentSide())
            ttk.Combobox(bar, textvariable=self.side, values=("LH", "RH", "auto"), state="readonly", width=6).pack(side="left")
            self.side.trace_add("write", lambda *_: SIDE.update(value=self.side.get().upper()))
            from _hub_holes_option import addHubPictureControl
            addHubPictureControl(bar, root, report=lambda line: self.status.set(line))
            self.source = tk.StringVar(master=root, value="")
            ttk.Label(bar2, text="Seconds between pictures").pack(side="left", padx=(0, 2))
            # CHANGES 469: 2 s by default (as study v5's window), --seconds N to start with another gap
            gap = sys.argv[sys.argv.index("--seconds") + 1] if "--seconds" in sys.argv[:-1] else "2"
            self.seconds = tk.StringVar(master=root, value=gap)
            ttk.Combobox(bar2, textvariable=self.seconds, values=["0.5"] + [str(i) for i in range(1, 11)],
                         state="readonly", width=4).pack(side="left")
            self.onlyMismatches = tk.BooleanVar(master=root, value=False)
            ttk.Checkbutton(bar2, text="Only mismatches", variable=self.onlyMismatches).pack(side="left", padx=8)
            self.zoom = tk.BooleanVar(master=root, value=True)
            ttk.Checkbutton(bar2, text="Zoom on the washer", variable=self.zoom, command=self.redraw).pack(side="left", padx=4)
            self.save = tk.BooleanVar(master=root, value=False)
            ttk.Checkbutton(bar2, text="Save marked pictures", variable=self.save).pack(side="left", padx=4)
            ttk.Label(root, textvariable=self.source).pack(fill="x", padx=6)   # the folder, a line of its own: it may be long
            C = CheckSplitPinAndWasher
            ttk.Label(root, text=(f"production check (no side: head at the 4 ends, legs opposite it), hub offset DOST {tuple(C.HUB_OFFSET_DOST)} / DOSTPLUS "
                                  f"{tuple(C.HUB_OFFSET_DOSTPLUS)}; OK: washer and head found, at most {CheckModule.SPLITPIN_X_RED_MAX} red px "
                                  f"in region X and at least {CheckModule.OK_MIN_RED} outside it")).pack(fill="x", padx=6)
            # CHANGES 468: the picture area in pixels (a blank image of VIEW_W x VIEW_H, scaled down to fit the screen) -
            # a Label's width / height without an image count characters, which made the window ~10,000 px wide
            global VIEW_W, VIEW_H
            fit = min(1.0, (root.winfo_screenwidth() - 40) / VIEW_W, (root.winfo_screenheight() - 360) / VIEW_H)
            VIEW_W, VIEW_H = int(VIEW_W * fit), int(VIEW_H * fit)
            self.blank = tk.PhotoImage(master=root, width=VIEW_W, height=VIEW_H)
            self.canvas = tk.Label(root, background="black", image=self.blank); self.canvas.pack(padx=6)
            self.status = tk.StringVar(master=root, value="Run all checks the pictures of the folder.")
            ttk.Label(root, textvariable=self.status).pack(fill="x", padx=6)
            frame = ttk.Frame(root); frame.pack(fill="both", expand=True, padx=6, pady=4)
            self.listbox = tk.Listbox(frame, height=10, font=("Consolas", 10))
            scroll = ttk.Scrollbar(frame, command=self.listbox.yview)
            xscroll = ttk.Scrollbar(frame, orient="horizontal", command=self.listbox.xview)
            self.listbox.configure(yscrollcommand=scroll.set, xscrollcommand=xscroll.set)
            xscroll.pack(side="bottom", fill="x"); scroll.pack(side="right", fill="y")
            self.listbox.pack(side="left", fill="both", expand=True)
            root.protocol("WM_DELETE_WINDOW", self.close)
            start = folderFromArgs() or IMAGES
            if start.is_dir():
                self.useFolder(start)

        def useFolder(self, folder: pathlib.Path):
            self.items = picturesIn(folder); self.outFolder = folder / "splitpin_check_results"
            labelled = sum(1 for _, e in self.items if e)
            self.source.set(f"{folder}  ({len(self.items)} pictures, {labelled} with an expected verdict)")

        def chooseFolder(self):
            folder = filedialog.askdirectory(title="Folder with split pin pictures", parent=self.root)
            if folder:
                self.useFolder(pathlib.Path(folder))

        def choosePicture(self):
            f = filedialog.askopenfilename(title="Split pin picture", parent=self.root,
                                           filetypes=[("Pictures", " ".join("*" + e for e in EXTENSIONS))])
            if f:
                p = pathlib.Path(f)
                expected = {"OK": "OK", "NOT_OK": "NOT OK"}.get(p.parent.name, "")
                self.items = [(p, expected)]; self.outFolder = p.parent / "splitpin_check_results"; self.source.set(f)

        def start(self):
            if not self.items:
                self.status.set("Choose a folder or a picture first."); return
            self.index, self.results, self.running = 0, [], True
            self.listbox.delete(0, "end")
            self.startButton.configure(state="disabled"); self.stopButton.configure(state="normal")
            self.step()

        def stop(self):
            self.running = False
            if self.timer is not None:
                self.root.after_cancel(self.timer); self.timer = None
            self.finish(stopped=True)

        def close(self):
            self.running = False; self.root.destroy()

        def step(self):
            self.timer = None
            if not self.running:
                return
            while self.index < len(self.items):
                path, expected = self.items[self.index]; self.index += 1
                verdict, marked, elapsed, reason, values = runCheck(path)
                self.results.append((path.name, expected, verdict))
                text = line(path, expected, verdict, elapsed, reason)
                print(text + f"\n      {values}", flush=True)
                if self.onlyMismatches.get() and (not expected or expected == verdict):
                    continue
                self.listbox.insert("end", text); self.listbox.insert("end", f"      {values}"); self.listbox.see("end")
                if marked is not None:
                    self.show(marked)
                    if self.save.get():
                        self.outFolder.mkdir(exist_ok=True); cv2.imwrite(str(self.outFolder / path.name), marked)
                self.status.set(f"Picture {self.index} of {len(self.items)}: {path.name} - {verdict}"
                                + (f" (expected {expected})" if expected else "") + f"  {elapsed * 1000:.1f} ms")
                self.timer = self.root.after(int(float(self.seconds.get()) * 1000), self.step)
                return
            self.finish()

        def redraw(self):
            if getattr(self, "lastMarked", None) is not None:
                self.show(self.lastMarked)

        def show(self, marked):
            self.lastMarked = marked
            centre = washerCentre(LAST.get("result") or {})
            if self.zoom.get() and centre is not None:   # the washer, its centre +- ZOOM_HALF, enlarged
                cx, cy = (int(v) for v in centre)
                y0, x0 = max(0, cy - ZOOM_HALF), max(0, cx - ZOOM_HALF)
                marked = marked[y0:cy + ZOOM_HALF, x0:cx + ZOOM_HALF]
            rgb = cv2.cvtColor(marked, cv2.COLOR_BGR2RGB); h, w = rgb.shape[:2]; s = min(VIEW_W / w, VIEW_H / h)
            picture = Image.fromarray(rgb).resize((int(w * s), int(h * s)), Image.LANCZOS)
            self.photo = ImageTk.PhotoImage(picture, master=self.root); self.canvas.configure(image=self.photo)

        def finish(self, stopped=False):
            self.running = False
            self.startButton.configure(state="normal"); self.stopButton.configure(state="disabled")
            counts = {}
            for _, _, v in self.results:
                counts[v] = counts.get(v, 0) + 1
            labelled = [(n, e, v) for n, e, v in self.results if e]
            right = sum(1 for _, e, v in labelled if e == v)
            text = ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())) or "nothing checked"
            if labelled:
                text += f"; {right} of {len(labelled)} as expected"
            self.status.set(f"{'Stopped' if stopped else 'Done'} after {len(self.results)} of {len(self.items)} "
                            f"pictures - {text}")
            if labelled:
                self.listbox.insert("end", f"{right} of {len(labelled)} as expected"
                                    + "".join(f"; X {n}" for n, e, v in labelled if e != v))
                self.listbox.see("end")

    root = tk.Tk()
    SplitPinWindow(root)
    root.mainloop()


def windowQt():
    """CHANGES 471 (Uddi 2026-12-12): the window in PySide6, the checks on a worker thread of the Qt window - as study
    v5's window runs them (threading.Thread + a Signal back to the window; the next picture the chosen gap after the
    last one's result, QTimer). The same controls, list and pictures as the Tk window (windowTk, --tk)."""
    import threading
    import numpy as np
    from PySide6.QtCore import Qt, QObject, Signal, QTimer
    from PySide6.QtGui import QImage, QPixmap, QFont
    from PySide6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, QComboBox,
                                   QCheckBox, QListWidget, QFileDialog)
    from _hub_holes_option import setHubPicture, HUB_PICTURE, pathlibName

    class Bridge(QObject):
        done = Signal(object)

    class SplitPinWindowQt(QWidget):
        def __init__(self):
            super().__init__()
            self.items, self.index, self.running, self.results, self.outFolder = [], 0, False, [], None
            self.lastMarked = None
            self.bridge = Bridge(); self.bridge.done.connect(self.onDone)
            self.setWindowTitle(f"Split pin and washer check - {os.environ['COSTHETA_PLC_VENDOR']} settings (Qt)")
            lay = QVBoxLayout(self)
            bar, bar2 = QHBoxLayout(), QHBoxLayout()
            lay.addLayout(bar); lay.addLayout(bar2)
            self.startButton = QPushButton("Run all"); self.startButton.clicked.connect(self.start); bar.addWidget(self.startButton)
            self.stopButton = QPushButton("Stop"); self.stopButton.clicked.connect(self.stop); self.stopButton.setEnabled(False)
            bar.addWidget(self.stopButton); bar.addSpacing(12)
            for text, fn in (("Folder...", self.chooseFolder), ("Picture...", self.choosePicture)):
                b = QPushButton(text); b.clicked.connect(fn); bar.addWidget(b)
            bar.addWidget(QLabel("Model"))
            self.model = QComboBox(); self.model.addItems(list(QRS)); self.model.setCurrentText(currentModel())
            self.model.currentTextChanged.connect(lambda t: MODEL.update(value=t)); bar.addWidget(self.model)
            bar.addWidget(QLabel("Side"))
            self.side = QComboBox(); self.side.addItems(["LH", "RH", "auto"]); self.side.setCurrentText(currentSide())
            self.side.currentTextChanged.connect(lambda t: SIDE.update(value=t.upper())); bar.addWidget(self.side)
            hubPick = QPushButton("Hub picture..."); hubPick.clicked.connect(self.chooseHub); bar.addWidget(hubPick)
            hubClear = QPushButton("No hub picture"); hubClear.clicked.connect(self.clearHub); bar.addWidget(hubClear)
            self.hubLabel = QLabel(("hub: " + pathlibName(HUB_PICTURE["path"])) if HUB_PICTURE["path"]
                                   else "hub: each picture itself")
            bar.addWidget(self.hubLabel); bar.addStretch(1)
            bar2.addWidget(QLabel("Seconds between pictures"))
            self.seconds = QComboBox(); self.seconds.addItems(["0.5"] + [str(i) for i in range(1, 11)])
            self.seconds.setCurrentText(sys.argv[sys.argv.index("--seconds") + 1] if "--seconds" in sys.argv[:-1] else "2")
            bar2.addWidget(self.seconds)
            self.onlyMismatches = QCheckBox("Only mismatches"); bar2.addWidget(self.onlyMismatches)
            self.zoom = QCheckBox("Zoom on the washer"); self.zoom.setChecked(True); self.zoom.toggled.connect(self.redraw)
            bar2.addWidget(self.zoom)
            self.save = QCheckBox("Save marked pictures"); bar2.addWidget(self.save); bar2.addStretch(1)
            self.source = QLabel(""); lay.addWidget(self.source)
            C = CheckSplitPinAndWasher
            lay.addWidget(QLabel(f"production check (method {METHOD['value']}), hub offset DOST {tuple(C.HUB_OFFSET_DOST)} / "
                                 f"DOSTPLUS {tuple(C.HUB_OFFSET_DOSTPLUS)}"))
            screen = QApplication.primaryScreen().availableGeometry()
            fit = min(1.0, (screen.width() - 40) / VIEW_W, (screen.height() - 380) / VIEW_H)
            self.viewW, self.viewH = int(VIEW_W * fit), int(VIEW_H * fit)
            self.picture = QLabel(); self.picture.setFixedSize(self.viewW, self.viewH)
            self.picture.setAlignment(Qt.AlignCenter); self.picture.setStyleSheet("background: black")
            lay.addWidget(self.picture, 0, Qt.AlignHCenter)
            self.status = QLabel("Run all checks the pictures of the folder."); lay.addWidget(self.status)
            self.listbox = QListWidget(); self.listbox.setFont(QFont("Consolas", 10)); self.listbox.setMinimumHeight(150)
            lay.addWidget(self.listbox, 1)
            start = folderFromArgs() or IMAGES
            if start.is_dir():
                self.useFolder(start)

        def chooseHub(self):
            f, _ = QFileDialog.getOpenFileName(self, "Hub picture of the same part (state 5)", "",
                                               "Pictures (*.png *.jpg *.jpeg *.bmp)")
            if f:
                self.status.setText(setHubPicture(f))
                self.hubLabel.setText("hub: " + pathlibName(HUB_PICTURE["path"]) if HUB_PICTURE["path"]
                                      else "hub: each picture itself")

        def clearHub(self):
            self.status.setText(setHubPicture(None)); self.hubLabel.setText("hub: each picture itself")

        def useFolder(self, folder: pathlib.Path):
            self.items = picturesIn(folder); self.outFolder = folder / "splitpin_check_results"
            labelled = sum(1 for _, e in self.items if e)
            self.source.setText(f"{folder}  ({len(self.items)} pictures, {labelled} with an expected verdict)")

        def chooseFolder(self):
            folder = QFileDialog.getExistingDirectory(self, "Folder with split pin pictures")
            if folder:
                self.useFolder(pathlib.Path(folder))

        def choosePicture(self):
            f, _ = QFileDialog.getOpenFileName(self, "Split pin picture", "",
                                               "Pictures (" + " ".join("*" + e for e in EXTENSIONS) + ")")
            if f:
                p = pathlib.Path(f)
                expected = {"OK": "OK", "NOT_OK": "NOT OK"}.get(p.parent.name, "")
                self.items = [(p, expected)]; self.outFolder = p.parent / "splitpin_check_results"; self.source.setText(f)

        def start(self):
            if not self.items:
                self.status.setText("Choose a folder or a picture first."); return
            self.index, self.results, self.running = 0, [], True
            self.listbox.clear()
            self.startButton.setEnabled(False); self.stopButton.setEnabled(True)
            self.next()

        def stop(self):
            self.running = False
            self.status.setText(self.status.text() + " - stopping after this picture")

        def next(self):
            if not self.running:
                self.finish(stopped=True); return
            if self.index >= len(self.items):
                self.finish(); return
            path, expected = self.items[self.index]; self.index += 1
            self.status.setText(f"Picture {self.index} of {len(self.items)}: {path.name} - checking ...")
            threading.Thread(target=self.work, args=(path, expected), daemon=True).start()   # the worker thread

        def work(self, path, expected):
            try:
                out = runCheck(path)
            except Exception as e:
                import traceback
                traceback.print_exc()
                out = ("ERROR", None, 0.0, f"exception: {e}", "")
            self.bridge.done.emit((path, expected) + tuple(out))

        def onDone(self, payload):
            path, expected, verdict, marked, elapsed, reason, values = payload
            self.results.append((path.name, expected, verdict))
            text = line(path, expected, verdict, elapsed, reason)
            print(text + f"\n      {values}", flush=True)
            if not (self.onlyMismatches.isChecked() and (not expected or expected == verdict)):
                self.listbox.addItem(text)
                for v in str(values).split("\n"):
                    self.listbox.addItem(f"      {v.strip()}")
                self.listbox.scrollToBottom()
                if marked is not None:
                    self.showPicture(marked)
                    if self.save.isChecked():
                        self.outFolder.mkdir(exist_ok=True); cv2.imwrite(str(self.outFolder / path.name), marked)
            self.status.setText(f"Picture {self.index} of {len(self.items)}: {path.name} - {verdict}"
                                + (f" (expected {expected})" if expected else "") + f"  {elapsed * 1000:.1f} ms")
            QTimer.singleShot(int(float(self.seconds.currentText()) * 1000), self.next)

        def redraw(self, *_):
            if self.lastMarked is not None:
                self.showPicture(self.lastMarked)

        def showPicture(self, marked):
            self.lastMarked = marked
            centre = washerCentre(LAST.get("result") or {})
            if self.zoom.isChecked() and centre is not None:
                cx, cy = (int(v) for v in centre)
                y0, x0 = max(0, cy - ZOOM_HALF), max(0, cx - ZOOM_HALF)
                marked = marked[y0:cy + ZOOM_HALF, x0:cx + ZOOM_HALF]
            rgb = np.ascontiguousarray(cv2.cvtColor(marked, cv2.COLOR_BGR2RGB))
            h, w = rgb.shape[:2]
            image = QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy()
            self.picture.setPixmap(QPixmap.fromImage(image).scaled(self.viewW, self.viewH, Qt.KeepAspectRatio,
                                                                     Qt.SmoothTransformation))

        def finish(self, stopped=False):
            self.running = False
            self.startButton.setEnabled(True); self.stopButton.setEnabled(False)
            counts = {}
            for _, _, v in self.results:
                counts[v] = counts.get(v, 0) + 1
            labelled = [(n, e, v) for n, e, v in self.results if e]
            right = sum(1 for _, e, v in labelled if e == v)
            text = ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())) or "nothing checked"
            if labelled:
                text += f"; {right} of {len(labelled)} as expected"
            self.status.setText(f"{'Stopped' if stopped else 'Done'} after {len(self.results)} of {len(self.items)} "
                                f"pictures - {text}")
            if labelled:
                self.listbox.addItem(f"{right} of {len(labelled)} as expected"
                                     + "".join(f"; X {n}" for n, e, v in labelled if e != v))
                self.listbox.scrollToBottom()

    app = QApplication.instance() or QApplication(sys.argv)
    w = SplitPinWindowQt(); w.show()
    app.exec()


def window():
    """CHANGES 471: the Qt window (checks on a worker thread, as study v5); --tk = the Tk window (checks on its main
    thread, as before)."""
    if "--tk" in sys.argv:
        windowTk()
    else:
        windowQt()


FLAGS_WITH_VALUE = ("--model", "--side", "--holes", "--hub-image", "--sam", "--method", "--hub-centre", "--seconds", "--mem-cap")


def folderFromArgs(argv=None):
    """The folder: the first argument that is neither a flag nor a flag's value, in any position (as the study's
    window takes it; before 2026-12-02 only right after --auto, and a folder elsewhere was ignored - the default folder
    was checked instead). None: no folder given."""
    argv = sys.argv[1:] if argv is None else argv
    values = {argv[k + 1] for k, a in enumerate(argv[:-1]) if a in FLAGS_WITH_VALUE}
    found = next((a for a in argv if not a.startswith("--") and a not in values), None)
    return pathlib.Path(found) if found else None


if __name__ == "__main__":
    if "--mem-cap" in sys.argv[:-1]:     # CHANGES 470: PyTorch's share of the GPU (models.gpu.memory.fraction, 0.9) for this run
        import camera.ModelManager as _MM          # - study v5 runs with 0.80 (its GPU_MEM_CAP); before the model sets load
        _MM.GPU_MEMORY_FRACTION = float(sys.argv[sys.argv.index("--mem-cap") + 1])
        print(f"PyTorch's GPU share for this run: {_MM.GPU_MEMORY_FRACTION:.0%} (--mem-cap)", flush=True)
    from _hub_holes_option import HubHolesRecorder, applyHolesOption
    applyHolesOption()
    _recorder = HubHolesRecorder()
    if "--auto" in sys.argv:
        sys.exit(auto(folderFromArgs() or IMAGES))
    window()
