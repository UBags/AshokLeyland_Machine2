"""
DryRun_SplitPin_Check_UI - the real split pin and washer check (CheckSplitPinAndWasher, state 20; CHANGES 307:
unpainted legs, the steps and values of Study_SplitPin_Steps_NoColour) on pictures, with this machine's settings, one
picture at a time with the check's own marked picture.

  1. Starts with the folder given on the command line, else this folder's splitpin_images/ (sub-folders OK/ and
     NOT_OK/: an expected verdict from the sub-folder, the folder's own pictures without one; those of
     19 Nov have blue-marked legs, labelled for the marker check of CHANGES 162; shown, not required).
     "Folder..." takes another folder, "Picture..." one picture. Then Start.
  2. "Seconds between pictures", "Only mismatches", Stop as before. "Zoom on the washer" (on at start) shows the region
     round the washer found, enlarged; off, the whole picture.
  3. The picture shown is exactly the one the check gives the frontend: washer outline dark green, head oval dark blue,
     legs red, line C - A and region X's edges; verdict, check time, reason and values in the list and the terminal.

  --auto            no window: every picture through the production check AND through the study's own functions
                    (Study_SplitPin_Steps_NoColour: geometry, the inner edge, headByOval, regions, runA (Step A),
                    runB, joinMasks, assessOK - its window's "Run all" with its defaults and the same side); the
                    washer outline, inner edge, head, legs' axis, regions A / B, masks A / B and the joined red must be
                    identical, and the verdict the study's with region X allowed SPLITPIN_X_RED_MAX px. Exit code 0
                    when every picture agrees; 1 otherwise.
  The check run here (window, and the second run of --auto) is the side-free one (CHANGES 311, to be tested before it
  goes into production): the rules head at the best of the 4 ends (both ends of the LH and the RH axis), the head oval
  at the best of the 4 ends, the legs opposite the head; production (until then) takes the side from the QR code.
  --auto first checks production with side "auto" against the study (must be identical), then runs the side-free check
  on each picture and lists the pictures where its verdict or head end differs. --side is no longer used.

Settings: vision.<vendor>.splitpinandwasher.* in ApplicationConfiguration.properties (vendor from the folder: machine1 =
allenbradley, machine2 = siemens). The hub's holes by YOLO + MobileSAM as in production; --holes morphology = the
dark-blob finder with its own offsets (no YOLO weights needed; MobileSAM still is - --sam <mobile_sam.pt> when
ModelManager cannot load its models). No Redis, PLC or camera needed.

Run from the project root:   python test/machine2_dryrun/DryRun_SplitPin_Check_UI.py   [<folder>] [--auto] [--model DOST|DOSTPLUS]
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
if "--side" in sys.argv:
    print("--side is not used any more (CHANGES 311): the head is looked for at all 4 ends, the legs opposite it",
          flush=True)


# ------------------------------------------------------------------ the side-free head (CHANGES 311, to be tested)
# Uddi, 2026-12-02: the check must not depend on LH / RH. The oval head search (_headByOval) already scores the 4 ends
# (both ends of the LH axis and of the RH axis) when it is given no side, and the legs are already opposite the head
# (axis = head end + 180). Only the rules head (_headByRules: its head gives the rough legs that refine the outline,
# and it is the fallback head) chose an axis from the pin pixels near each axis and took LH when that was not clear.
# headByRulesFourEnds applies the head rules to the two ends of each axis and takes the strongest rule of the two axes
# (the loop's eye, then only one end projects, then the smaller projection, then the larger bright blob; within a
# rule, the larger eye / projection / blob). No LH default, no side evidence step.
RULE_RANK = {"the loop's eye": 0, "only this end projects": 1, "the smaller projection": 2, "the larger bright blob": 3}


def headByRulesFourEnds(crop, cc, fr, side=None) -> dict:
    """_headByRules on all 4 ends: dict(found, end, side, oval=None, how). side is not used."""
    import numpy as np
    M, C = CheckModule, CheckSplitPinAndWasher
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV).astype(int)
    bl = cv2.GaussianBlur(crop, (5, 5), 0).astype(int)
    _, _, d, a = M._polar(crop.shape, cc)
    FR = fr[np.clip(a.astype(int), 0, M.NB - 1)]
    rg = bl[..., 2] - bl[..., 1]
    metal = (hsv[..., 2] >= M.RULE_HEAD_V_MIN) & (hsv[..., 1] <= M.RULE_HEAD_S_MAX) & (rg < M.RULE_PAINT_RG)
    cand = (d >= FR + M.RULE_HEAD_BAND[0]) & (d <= FR + M.RULE_HEAD_BAND[1]) & metal
    perAxis = []
    for name, ax in C._axes().items():
        e0, e1 = round(ax % 360, 1), round((ax + 180) % 360, 1)
        info = {}
        for e in (e0, e1):
            sec = M._rel(a, e) <= M.RULE_HEAD_TOL
            n, lab, st, _ = cv2.connectedComponentsWithStats((cand & sec).astype(np.uint8), 8)
            k = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA])) if n > 1 else 0
            info[e] = dict(head=int(st[k, cv2.CC_STAT_AREA]) if k else 0)
            info[e].update(C._loopFeatures(crop, cc, fr, e))
        eyeHi, eyeLo = (e0, e1) if info[e0]["eye"] >= info[e1]["eye"] else (e1, e0)
        outHi, outLo = (e0, e1) if info[e0]["out"] >= info[e1]["out"] else (e1, e0)
        if info[eyeHi]["eye"] >= M.LOOP_EYE_MIN and info[eyeLo]["eye"] < M.LOOP_EYE_OTHER:
            head, rule, strength = eyeHi, "the loop's eye", info[eyeHi]["eye"]
        elif info[outHi]["out"] >= M.LOOP_OUT_MIN and info[outLo]["out"] <= M.LOOP_OUT_NONE:
            head, rule, strength = outHi, "only this end projects", info[outHi]["out"]
        elif info[outLo]["out"] >= M.LOOP_OUT_MIN:
            head, rule, strength = outLo, "the smaller projection", info[outLo]["out"]
        else:
            head = e0 if info[e0]["head"] >= info[e1]["head"] else e1
            rule, strength = "the larger bright blob", info[head]["head"]
        perAxis.append(dict(axisName=name, end=head, rule=rule, strength=strength, blob=info[head]["head"]))
    best = min(perAxis, key=lambda x: (RULE_RANK[x["rule"]], -x["strength"], -x["blob"]))
    found = best["rule"] != "the larger bright blob" or best["blob"] >= M.RULE_HEAD_AREA_MIN
    both = ", ".join(f"{x['axisName']} axis: {x['rule']} at {x['end']:.0f} ({x['strength']})" for x in perAxis)
    return dict(found=found, end=best["end"], side=best["axisName"], oval=None,
                how=f"4 ends ({both}); {best['rule']}: head at {best['end']:.0f}")


def measureFourEnds(image, model):
    """The check with no side: headByRulesFourEnds for the rules head, _headByOval on its 4 ends (side "auto")."""
    original = CheckSplitPinAndWasher.__dict__["_headByRules"]
    CheckSplitPinAndWasher._headByRules = staticmethod(headByRulesFourEnds)
    try:
        return CheckSplitPinAndWasher.measure(image, model, "auto")
    finally:
        CheckSplitPinAndWasher._headByRules = original


def washerCentre(result):
    """The washer centre in the picture (None when no washer was found)."""
    geo = result.get("geo") or {}
    if geo.get("cc") is None:
        return None
    return geo["x0"] + geo["cc"][0], geo["y0"] + geo["cc"][1]


LAST = {}     # the last production result (for the zoom and the comparison)


def runCheck(path: pathlib.Path, fourEnds: bool = True):
    """(verdict, marked picture or None, seconds, reason, values) on one file: fourEnds True = the side-free check
    (measureFourEnds, CHANGES 311); False = production's measure with side "auto" (as the study)."""
    image = cv2.imread(str(path))
    if image is None:
        return "UNREADABLE", None, 0.0, "the file could not be read as a picture", ""
    image = cv2.resize(image, (1280, 720))
    if _recorder is not None:
        _recorder.clear()
    started = time.perf_counter()
    result = (measureFourEnds(image, currentModel()) if fourEnds
              else CheckSplitPinAndWasher.measure(image, currentModel(), "auto"))
    marked = CheckSplitPinAndWasher.markedPicture(result)
    elapsed = time.perf_counter() - started
    LAST.clear(); LAST.update(result=result, image=image)
    holes = _recorder.take() if _recorder is not None else []
    if holes and marked is not None:
        marked = _recorder.draw(marked, holes)
    values = "; ".join(f"{k} {v}" for k, v in result["values"].items())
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
    """Study_SplitPin_Steps_NoColour imported once, with the MobileSAM model the production check uses."""
    if not _STUDY:
        import Study_SplitPin_Steps_NoColour as N
        pred, src = N.S.samPredictor()
        CheckSplitPinAndWasher.samModelProvider = lambda: pred.model        # the same weights on both sides
        from camera.FindHubHoles import FindHubHoles
        _STUDY.update(N=N, models=(pred, FindHubHoles, CheckSplitPinAndWasher), src=src)
    return _STUDY


def studyRun(path: pathlib.Path, model: str, side: str) -> dict:
    """The study window's Run all with its defaults (Window.compute and redraw at the result), headless."""
    st = study()
    N = st["N"]
    N.PIN_SIDE["side"] = side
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
        ho = N.headByOval(geo, pa, side)
        geo["head"], geo["axis"] = ho, (ho["end"] + 180) % 360
    except Exception as e:
        geo["head"] = dict(geo["headRule"], how=geo["headRule"].get("how", "") + f" (oval failed: {e})")
    regA, _ = N.regions(geo, pa["sector"], 0, 0)
    _, regB = N.regions(geo, pb["sector"], pb["from"], pb["to"], (pb["outN"], pb["outE"], pb["outW"], pb["outS"]))
    resA = N.runA(geo, regA, pa, None, samFn=None)
    resB = N.runB(geo["crop"], regB, pb, geo)
    red = N.joinMasks(resA["mask3"] | resB["mask3"], N.JOIN_KERNEL)
    return dict(geo=geo, washer=True, regA=regA, regB=regB, mA=resA["mask3"], mB=resB["mask3"], red=red,
                a=N.assessOK(geo, red))


def compare(path: pathlib.Path, result: dict) -> list:
    """Differences between the production result and the study's on the same picture (empty = identical)."""
    import numpy as np
    from camera import CheckSplitPinAndWasher as M
    s = studyRun(path, currentModel(), "auto")
    g, sg = result["geo"], s["geo"]
    if not s["washer"]:
        return [] if g.get("outline") is None else [f"study: no washer ({sg.get('note')}), production found one"]
    if g.get("outline") is None:
        return [f"production: no washer ({result['reason']}), study found one"]
    out = []
    same = lambda a, b: a is not None and b is not None and np.array_equal(np.asarray(a), np.asarray(b))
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
    print(f"Model: {currentModel()} (--model); side: none - production (side auto) against the study, then the "
          f"side-free check (4 ends, CHANGES 311)", flush=True)
    if not items:                             # nothing checked is not a pass
        print(f"No pictures in {folder} (nor in its OK\\ / NOT_OK\\ sub-folders)\nRESULT: FAIL (no pictures)", flush=True)
        return 1
    print(f"Folder: {folder.resolve()} - {len(items)} pictures ({sum(e == 'OK' for _, e in items)} in OK\\, "
          f"{sum(e == 'NOT OK' for _, e in items)} in NOT_OK\\, {sum(e == '' for _, e in items)} in the folder itself)",
          flush=True)
    study()
    print(f"Study_SplitPin_Steps_NoColour: MobileSAM from {_STUDY['src']} (the same model for the production check)", flush=True)
    counts, differ, labelled, matched, times = {}, [], 0, 0, []
    four, fourCounts, fourMatched, fourTimes = [], {}, 0, []
    for path, expected in items:
        verdict, _, elapsed, reason, values = runCheck(path, fourEnds=False)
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
        autoHead = LAST["result"]["geo"].get("head") if LAST["result"].get("geo") else None
        v4, _, t4, r4, values4 = runCheck(path, fourEnds=True)
        fourCounts[v4] = fourCounts.get(v4, 0) + 1
        fourTimes.append(t4)
        fourMatched += bool(expected) and expected == v4
        head4 = LAST["result"]["geo"].get("head") if LAST["result"].get("geo") else None
        rules4 = next((x for x in values4.split("; ") if x.startswith("head ")), "")
        print(f"      4 ENDS  {v4:7s} {t4 * 1000:6.1f} ms" + (f"   {r4}" if r4 else "") + f"\n      {values4}", flush=True)
        endAuto = autoHead["end"] if autoHead else None
        end4 = head4["end"] if head4 else None
        if v4 != verdict or endAuto != end4:
            four.append(f"{path.name}: auto {verdict} (head at {endAuto}), 4 ends {v4} (head at {end4})")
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
    print(f"\nSide-free check (4 ends, CHANGES 311): " + ", ".join(f"{k} {v}" for k, v in sorted(fourCounts.items()))
          + (f"; as labelled {fourMatched} of {labelled}" if labelled else ""))
    if fourTimes:
        import numpy as np
        print(f"  check time: mean {np.mean(fourTimes):.2f} s, median {np.median(fourTimes):.2f} s, max {max(fourTimes):.2f} s")
    print(f"  pictures where it differs from side auto (verdict or head end): {len(four)}")
    for x in four:
        print("    " + x)
    print("RESULT:", "PASS (every picture as the study)" if not differ else f"FAIL ({len(differ)} picture(s) differ from the study)")
    return 0 if not differ else 1


def window():
    import tkinter as tk
    from tkinter import filedialog, ttk
    from PIL import Image, ImageTk

    class SplitPinWindow:
        def __init__(self, root):
            self.root = root
            self.items, self.index, self.running, self.timer, self.photo = [], 0, False, None, None
            self.results, self.outFolder = [], None
            root.title(f"Split pin and washer check - {os.environ['COSTHETA_PLC_VENDOR']} settings")
            bar = ttk.Frame(root); bar.pack(fill="x", padx=6, pady=4)
            ttk.Button(bar, text="Folder...", command=self.chooseFolder).pack(side="left")
            ttk.Button(bar, text="Picture...", command=self.choosePicture).pack(side="left", padx=4)
            ttk.Label(bar, text="Model").pack(side="left", padx=(8, 2))
            self.model = tk.StringVar(master=root, value=currentModel())
            ttk.Combobox(bar, textvariable=self.model, values=tuple(QRS), state="readonly", width=10).pack(side="left")
            self.model.trace_add("write", lambda *_: MODEL.update(value=self.model.get()))
            from _hub_holes_option import addHubPictureControl
            addHubPictureControl(bar, root, report=lambda line: self.status.set(line))
            self.source = tk.StringVar(master=root, value="")
            ttk.Label(bar, textvariable=self.source, width=44).pack(side="left", padx=6)
            ttk.Label(bar, text="Seconds between pictures").pack(side="left", padx=(12, 2))
            self.seconds = tk.StringVar(master=root, value="1")
            ttk.Combobox(bar, textvariable=self.seconds, values=["0.5"] + [str(i) for i in range(1, 11)],
                         state="readonly", width=4).pack(side="left")
            self.onlyMismatches = tk.BooleanVar(master=root, value=False)
            ttk.Checkbutton(bar, text="Only mismatches", variable=self.onlyMismatches).pack(side="left", padx=8)
            self.zoom = tk.BooleanVar(master=root, value=True)
            ttk.Checkbutton(bar, text="Zoom on the washer", variable=self.zoom, command=self.redraw).pack(side="left", padx=4)
            self.save = tk.BooleanVar(master=root, value=False)
            ttk.Checkbutton(bar, text="Save marked pictures", variable=self.save).pack(side="left", padx=4)
            self.startButton = ttk.Button(bar, text="Start", command=self.start); self.startButton.pack(side="left")
            self.stopButton = ttk.Button(bar, text="Stop", command=self.stop, state="disabled")
            self.stopButton.pack(side="left", padx=4)
            C = CheckSplitPinAndWasher
            ttk.Label(root, text=(f"side-free check: head at the best of 4 ends, legs opposite it (CHANGES 311), hub offset DOST {tuple(C.HUB_OFFSET_DOST)} / DOSTPLUS "
                                  f"{tuple(C.HUB_OFFSET_DOSTPLUS)}; OK: washer and head found, at most {CheckModule.SPLITPIN_X_RED_MAX} red px "
                                  f"in region X and at least {CheckModule.OK_MIN_RED} outside it")).pack(fill="x", padx=6)
            self.canvas = tk.Label(root, background="black", width=VIEW_W, height=VIEW_H); self.canvas.pack(padx=6)
            self.status = tk.StringVar(master=root, value="Start checks the pictures listed above.")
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


FLAGS_WITH_VALUE = ("--model", "--side", "--holes", "--hub-image", "--sam")


def folderFromArgs(argv=None):
    """The folder: the first argument that is neither a flag nor a flag's value, in any position (as the study's
    window takes it; before 2026-12-02 only right after --auto, and a folder elsewhere was ignored - the default folder
    was checked instead). None: no folder given."""
    argv = sys.argv[1:] if argv is None else argv
    values = {argv[k + 1] for k, a in enumerate(argv[:-1]) if a in FLAGS_WITH_VALUE}
    found = next((a for a in argv if not a.startswith("--") and a not in values), None)
    return pathlib.Path(found) if found else None


if __name__ == "__main__":
    from _hub_holes_option import HubHolesRecorder, applyHolesOption
    applyHolesOption()
    _recorder = HubHolesRecorder()
    if "--auto" in sys.argv:
        sys.exit(auto(folderFromArgs() or IMAGES))
    window()
