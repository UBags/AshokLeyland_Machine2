"""
DryRun_Cap_Steps_UI - the silver cap's seating path step by step (CHANGES 385, Uddi 2026-12-06 08:08): "Next step"
shows, side by side, the state before a step (left) and after it (right), with the step's values in the text box.
Everything is production's own code with this machine's properties - CheckCap.findCapHoles, CapAnnulus.measure /
verdict and CapFaceCheck.check, each asked for its intermediate results (their `trace` argument); nothing is re-done in
the window. The face check is shown even when the annulus says NOT OK (production stops there; the step says so).

Steps (both panels show the 500 x 500 crop round (632, 360) that the face check uses):
   1  hub holes and their circle                     8  face top (smallest) and cap (largest)
   2  annulus mask (MobileSAM, gamma 2.0), prompts   9  cap perimeter minus the points common with the face's
   3  annulus closed (close.kernel)                 10  the walk picture: background normalised (10, 10) (CHANGES 390)
   4  inner ellipse, ring widths, annulus verdict   11  residual rim refined on rays every 2 deg (walk in 10 px, > 25 %)
   5  face check input (gamma 0.5, grey)            12  fresh rim points within 2 px of the face dropped
   6  every mask of the generator (YOLO / grid)     13  only the points the rim circle is fitted to
                                                    14  face circle fitted to the face top's contour
                                                    15  rim circle: the longest contiguous run on it (or the most points), then the smallest radius (CHANGES 395)
                                                    16  the verdict - the picture production shows
   7  masks kept (area, overlap with the annulus's inside)

  - "Folder..." / "Picture..." (its folder for Prev / Next), "< Prev picture" / "Next picture >" (checks the picture and
    goes to step 1), "Next step >" / "< Back" / "Reset" (to step 1). Pictures: outlines and dots only, no text.
  - "Run all" (CHANGES 396): after "Folder..." every picture of the folder, after "Picture..." that picture, through all
    the steps one after the other (each shown 0.25 s); the OK beep / NOT OK grating sound at each verdict (Windows);
    a summary with the check times at the end. Pressed again ("Stop") it stops after the current picture.
  - "Load next picture and run all" (CHANGES 397): the next picture of the folder, through all the steps, with its sound.
  - "Run all without showing steps" (CHANGES 398): as Run all (folder / picture), but each picture shows only its verdict
    picture (left: the picture, right: what production shows), with its sound and the summary at the end.
  - The values of every step also go to the terminal.
  - "Model" (CHANGES 500): DOST / DOSTPLUS / "file name" (DOSTPLUS when the picture's name starts with DOSTPLUS) - step 1
    searches the hub's holes of that model (DOST 4, DOSTPLUS 5; before 500 always DOST). The annulus and face-check limits
    are DOST's for both models, as in production today (CheckCap.checkCap, "SWITCHING DOSTPLUS TO A SILVER CAP").
    --model DOST | DOSTPLUS | file sets the start value (default DOST).

Run from the project root:   python test/machine1_dryrun/DryRun_Cap_Steps_UI.py [--sam <mobile_sam.pt>] [--holes morphology] [--model DOST|DOSTPLUS|file]
                                                                                [--hub-image <hub picture>]
"""
import math
import os
import pathlib
import sys
import time
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
os.chdir(ROOT)
os.environ["COSTHETA_PLC_VENDOR"] = "siemens" if HERE.name.startswith("machine2") else "allenbradley"

import cv2                                                                    # noqa: E402
import numpy as np                                                            # noqa: E402
from PIL import Image, ImageTk                                                # noqa: E402

import camera.CapAnnulus as CA                                                # noqa: E402
import camera.CapFaceCheck as CFC                                             # noqa: E402
import camera.CheckCap as CheckCapModule                                      # noqa: E402
from camera.CheckCap import CheckCap                                          # noqa: E402
from utils.VerdictSound import playVerdictSound                               # noqa: E402

from _cap_model_option import QR, addModelControl, colourNote, modelFor     # noqa: E402  (CHANGES 500)
QR_DOST = QR["DOST"]
EXTENSIONS = (".jpg", ".jpeg", ".png", ".bmp")
PANEL = 560                                                                   # px per panel (the 500 px crop, scaled)
RUN_ALL_STEP_MS = 250                                                         # Run all: time each step is on the screen
BLUE, GREEN, RED, YELLOW, MAGENTA, CYAN, GREY = (255, 128, 0), (0, 200, 0), (0, 0, 255), (0, 255, 255), (255, 0, 255), (255, 255, 0), (150, 150, 150)

CheckCapModule.logBoth = lambda *a, **k: None

if "--sam" in sys.argv:
    _samPath = sys.argv[sys.argv.index("--sam") + 1]
    _samModel = {}

    def _loadSam():
        if "m" not in _samModel:
            from mobile_sam import sam_model_registry
            import torch
            model = sam_model_registry["vit_t"](checkpoint=_samPath)
            model.to("cuda" if torch.cuda.is_available() else "cpu").eval()
            _samModel["m"] = model
        return _samModel["m"]

    CheckCap.samModelProvider = staticmethod(_loadSam)


def box():
    """(x0, y0, x1, y1) of the face check's crop in the picture."""
    cx, cy, R = int(CFC.CROP_CENTRE[0]), int(CFC.CROP_CENTRE[1]), int(CFC.CROP_RADIUS)
    return max(0, cx - R), max(0, cy - R), cx + R, cy + R


def overlay(base, mask, colour, alpha=0.45):
    out = base.copy()
    if mask is not None and mask.any():
        out[mask] = (out[mask] * (1 - alpha) + np.array(colour) * alpha).astype(np.uint8)
    return out


def contour(img, mask, colour, thick=2):
    if mask is None:
        return img
    cs, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    cv2.drawContours(img, cs, -1, colour, thick)
    return img


def dots(img, pts, colour, r=2):
    for x, y in np.asarray(pts).reshape(-1, 2):
        cv2.circle(img, (int(round(x)), int(round(y))), r, colour, -1)
    return img


def circle(img, c, colour, thick=2):
    if c is not None:
        cv2.circle(img, (int(round(c[0])), int(round(c[1]))), int(round(c[2])), colour, thick)
    return img


def ellipse(img, e, colour, thick=2):
    """e = (cx, cy, a, b, angle) with semi-axes (CapAnnulus) or a cv2.fitEllipse box."""
    if e is None:
        return img
    if len(e) == 3:
        cv2.ellipse(img, e, colour, thick)
    else:
        cx, cy, a, b, ang = e
        cv2.ellipse(img, ((cx, cy), (2 * a, 2 * b), ang), colour, thick)
    return img


def verdictOf(steps) -> bool:
    """OK when the last step is the verdict and it says OK; anything else (no holes, no annulus, NOT OK) -> NOT OK."""
    return bool(steps) and "Verdict" in steps[-1][0] and steps[-1][2].startswith("OK")


def arr(v):
    """Points as an (n, 2) float array (None / empty -> no points)."""
    return np.zeros((0, 2)) if v is None else np.asarray(v, dtype=np.float64).reshape(-1, 2)


def productionPicture(image, hx, hy, R, v, r, seated):
    """CHANGES 399: the verdict picture exactly as production draws it (CheckCap.drawSilverAnnulusPicture), from the same
    values: the hub-hole circle, the closed annulus, and - only after the annulus said SEATED, as production runs the face
    check only then - the face top's circle and the rim. Cropped to the panel's box."""
    seating = dict(hub_holes=dict(contour=cv2.ellipse2Poly((int(round(hx)), int(round(hy))), (int(round(R)),) * 2,
                                                           0, 0, 360, 4).reshape(-1, 1, 2).astype(np.int32)))
    if v.get("annulus") is not None:
        cs, _ = cv2.findContours(v["annulus"].astype(np.uint8) * 255, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
        seating["annulus"] = dict(contours=cs)
    if seated and r is not None:
        if r.get("faceCircle") is not None:
            fx, fy, fr = r["faceCircle"]
            seating["face_circle"] = dict(contour=cv2.ellipse2Poly((int(round(fx)), int(round(fy))), (int(round(fr)),) * 2,
                                                                   0, 0, 360, 2).reshape(-1, 1, 2))
        if r.get("rim") is not None:
            seating["cap"] = dict(contour=r["rim"])
    x0, y0, x1, y1 = box()
    return np.ascontiguousarray(CheckCap.drawSilverAnnulusPicture(image, seating)[y0:y1, x0:x1])


def runSteps(image, model="DOST"):
    """[(title, right picture (crop), text)] - production's own intermediate results, step by step, for a part of this
    model (CHANGES 500: the hub's holes of that model; the annulus / face limits DOST's, as in production)."""
    x0, y0, x1, y1 = box()
    crop = lambda im: np.ascontiguousarray(im[y0:y1, x0:x1])
    shift = np.array([x0, y0], dtype=np.float64)
    steps = []
    base = crop(image)

    t0 = time.perf_counter()
    holes = CheckCap.findCapHoles(image, QR["DOSTPLUS" if model == "DOSTPLUS" else "DOST"], None)
    if not holes or not holes.get("found"):
        steps.append(("1  Hub holes", base.copy(), f"hub holes not found: {holes and holes.get('reason')} - NOT OK, nothing more"))
        return steps
    hx, hy, R = holes["cx"], holes["cy"], holes["radius"]
    pts = holes["points"]
    p1 = base.copy()
    circle(p1, (hx - x0, hy - y0, R), BLUE)
    dots(p1, arr(pts) - shift, BLUE, 5)
    steps.append(("1  Hub holes and their circle", p1,
                  f"{model}: {holes['count']} holes ({holes.get('method')}, search from {holes.get('seedFrom') or '-'}); circle "
                  f"({hx:.1f}, {hy:.1f}) r {R:.1f}; {time.perf_counter() - t0:.2f} s"))

    t0 = time.perf_counter()
    ta = {}
    v = CA.measure(image, hx, hy, R, pts, CheckCap._sam_predictor(), trace=ta)
    seated, why = CA.verdict(v)
    raw = ta.get("rawAnnulus")
    p2 = overlay(base, None if raw is None else crop(raw), GREEN)
    circle(p2, (hx - x0, hy - y0, R), BLUE, 1)
    dots(p2, arr(v.get("positive")) - shift, CYAN, 3)
    dots(p2, arr(v.get("negative")) - shift, RED, 3)
    steps.append(("2  Annulus mask (MobileSAM on gamma 2.0) and its prompts", p2,
                  "no annulus mask: " + str(v.get("reason")) if raw is None else
                  f"raw mask {int(raw.sum())} px; prompts + {len(arr(v.get('positive')))} (cyan), - {len(arr(v.get('negative')))} (red); "
                  f"SAM score {v.get('samScore', 0):.3f}"))
    if raw is None:
        return steps
    closed = v.get("annulus")
    p3 = overlay(base, None if closed is None else crop(closed), GREEN)
    circle(p3, (hx - x0, hy - y0, R), BLUE, 1)
    steps.append((f"3  Annulus closed (circular kernel {int(CA.CLOSE_KERNEL)} px)", p3,
                  (f"closed mask {int(closed.sum())} px (raw {int(raw.sum())}), kernel {int(CA.CLOSE_KERNEL)}"
                   if closed is not None else str(v.get("reason")))))
    if closed is None:
        return steps
    p4 = base.copy()
    contour(p4, crop(closed), GREEN, 1)
    circle(p4, (hx - x0, hy - y0, R), BLUE)
    dots(p4, arr(ta.get("innerEdge")) - shift, GREY, 1)
    e = v.get("ellipse")
    if e is not None:
        ellipse(p4, (e[0] - x0, e[1] - y0, e[2], e[3], e[4]), GREEN if seated else RED)
        widths = v.get("widths") or []
        mean = float(np.mean(widths)) if widths else 0
        for i, wd in enumerate(widths):
            if wd < 0.7 * mean:
                a = math.radians(i * 360.0 / len(widths))
                p = (int(round(hx - x0 + R * math.cos(a))), int(round(hy - y0 + R * math.sin(a))))
                q = (int(round(hx - x0 + (R - wd) * math.cos(a))), int(round(hy - y0 + (R - wd) * math.sin(a))))
                cv2.line(p4, p, q, RED, 2)
    steps.append(("4  Inner ellipse, ring widths, annulus verdict", p4,
                  f"annulus {'SEATED' if seated else 'NOT SEATED'}: {why} | {CA.describe(v)}; {time.perf_counter() - t0:.2f} s"
                  + ("" if seated else "  -- production stops here (NOT OK); the face check below is shown for study")))
    if e is None:
        return steps

    t0 = time.perf_counter()
    tf = {}
    try:
        yolo = CheckCap._yolo_model()
    except Exception:
        yolo = None
    r = CFC.check(image, (e[0], e[1]), CheckCap._sam_predictor(), yolo, v.get("cap"), trace=tf, hubRadius=R)
    prepared = tf.get("prepared")
    steps.append(("5  Face check input (crop, gamma 0.5, grey)", prepared.copy() if prepared is not None else base.copy(),
                  f"crop r {CFC.CROP_RADIUS} round {tuple(CFC.CROP_CENTRE)}, bilateral {tuple(CFC.BILATERAL)} (d 0 = off), "
                  f"gamma {CFC.GAMMA}, final bilateral {tuple(CFC.FINAL_BILATERAL)}, channel {CFC.CHANNEL}"))
    notes = tf.get("rawMasks", [])
    colours = [tuple(int(c) for c in cv2.cvtColor(np.uint8([[[int(180 * i / max(len(notes), 1)), 255, 255]]]),
                                                    cv2.COLOR_HSV2BGR)[0, 0]) for i in range(len(notes))]
    p6 = prepared.copy()
    for (m, area, ov, why_), col in zip(notes, colours):
        contour(p6, m, col, 2)
    steps.append((f"6  Every mask of the generator ({tf.get('prompts')})", p6,
                  f"{len(notes)} masks: " + "; ".join(f"#{i + 1} {a} px" for i, (m, a, ov, w) in enumerate(notes))))
    p7 = prepared.copy()
    if tf.get("innerCrop") is not None:
        contour(p7, tf["innerCrop"], CYAN, 1)
    for (m, area, ov, why_), col in zip(notes, colours):
        if why_ == "kept":
            contour(p7, m, col, 2)
    steps.append(("7  Masks kept (area, overlap with the annulus's inside - cyan)", p7,
                  " | ".join(f"#{i + 1} {a} px, overlap {'-' if ov is None else f'{ov:.2f}'}: {w}"
                             for i, (m, a, ov, w) in enumerate(notes)) or "no masks"))
    p8 = prepared.copy()
    if tf.get("faceMask") is not None:
        contour(p8, tf["faceMask"], YELLOW, 2)
        contour(p8, tf["capMask"], MAGENTA, 2)
        t8 = (f"face top (yellow) = the smallest by the area inside its outline ({CFC.extent(tf['faceMask'])} px), "
              f"cap (magenta) = the largest ({CFC.extent(tf['capMask'])} px)")
    else:
        for (m, area, ov, why_), col in zip(notes, colours):
            if why_ == "kept":
                contour(p8, m, col, 2)
        t8 = f"{r['reason']} - nothing more"
    steps.append(("8  Face top (smallest) and cap (largest)", p8, t8))
    if tf.get("faceMask") is None:
        ok = seated and r["ok"]
        p13 = productionPicture(image, hx, hy, R, v, r, seated)
        steps.append(("9  Verdict - the picture production shows", p13,
                      f"{'OK' if ok else 'NOT OK'} (annulus {'SEATED' if seated else 'NOT SEATED'}) | face check: {r['reason']}"))
        return steps
    fo = tf["faceOutline"].reshape(-1, 1, 2).astype(np.int32)
    residual, common = tf.get("residual"), tf.get("common")
    p9 = prepared.copy()
    cv2.drawContours(p9, [fo], -1, YELLOW, 1)
    if common is not None:
        dots(p9, common, GREY, 1)
        dots(p9, residual, MAGENTA, 1)
    steps.append((f"9  Cap perimeter: points common with the face top's perimeter (within {CFC.COINCIDENT_PX:g} px, grey) removed", p9,
                  f"cap perimeter {len(tf['capOutline'])} points: {0 if residual is None else len(residual)} residual (magenta), "
                  f"{0 if common is None else len(common)} common with the face (grey)"))
    rc, fc = tf.get("rimCircleCrop"), tf.get("faceCircleCrop")
    edges, moved = tf.get("edgePoints"), tf.get("movedFlags")
    allr = tf.get("rimPointsAll")
    rg = tf.get("rimGrey")
    walkPic = cv2.cvtColor(rg, cv2.COLOR_GRAY2BGR) if rg is not None else prepared.copy()
    steps.append((f"10 Walk picture: background normalised {tuple(CFC.RIM_BGNORM_SIZE)} ({CFC.RIM_IMAGE})", walkPic.copy(),
                  f"rim.image {CFC.RIM_IMAGE}: pixBackgroundNorm_masked sx, sy {tuple(CFC.RIM_BGNORM_SIZE)} inside the crop's disc "
                  f"('original' = the grey crop as taken)"))
    p10 = walkPic.copy()
    cv2.drawContours(p10, [fo], -1, YELLOW, 1)
    if residual is not None:
        dots(p10, residual, MAGENTA, 1)
    if edges is not None and allr is not None and len(edges):
        for (ex, ey), (rx, ry), mv in zip(edges, allr, moved):
            if mv:
                cv2.line(p10, (int(round(ex)), int(round(ey))), (int(round(rx)), int(round(ry))), GREY, 1)
        dots(p10, allr[moved], GREEN, 2)
        dots(p10, allr[~moved], RED, 2)
    wc = tf.get("walkCentre")
    if wc is not None:
        cv2.drawMarker(p10, (int(round(wc[0])), int(round(wc[1]))), CYAN, cv2.MARKER_CROSS, 12, 2)
    steps.append((f"11 Residual rim refined on rays every {CFC.RAY_STEP_DEG} deg (moved green, kept at the edge red; cyan cross: the walk's centre)", p10,
                  f"{0 if edges is None else len(edges)} rays met the residual perimeter (rays in the removed chunk skipped); "
                  f"walk up to {CFC.RIM_WALK} px on the walk picture towards the {CFC.RIM_WALK_CENTRE} centre for the nearest pixel >= "
                  f"{CFC.RIM_BRIGHTER} x the edge pixel with the next {int(CFC.RIM_RUN) - 1} also >=: {0 if moved is None else int(moved.sum())} moved"))
    near, kept_rim = tf.get("rimNearFace"), tf.get("rimKept")
    p11 = prepared.copy()
    cv2.drawContours(p11, [fo], -1, YELLOW, 1)
    if allr is not None and near is not None and len(allr):
        dots(p11, allr[near], GREY, 2)
        dots(p11, allr[~near], GREEN, 2)
    steps.append((f"12 Fresh rim points within {CFC.FACE_DROP_PX:g} px of the face contour dropped (grey)", p11,
                  f"{0 if kept_rim is None else len(kept_rim)} kept, {0 if near is None else int(near.sum())} dropped"))
    p11b = prepared.copy()
    if kept_rim is not None and len(kept_rim):
        dots(p11b, kept_rim, GREEN, 2)
    shape = "ellipse" if str(CFC.CIRCLE_METHOD).strip().lower() == "ellipse" else "circle"
    steps.append((f"13 Only the points the rim {shape} is fitted to", p11b,
                  f"{0 if kept_rim is None else len(kept_rim)} points"))
    p12 = prepared.copy()
    cv2.drawContours(p12, [fo], -1, YELLOW, 1)
    circle(p12, fc, YELLOW, 2)
    steps.append(("14 Face circle fitted to the face top's contour", p12,
                  "face circle " + ("-" if fc is None else f"({fc[0] + x0:.1f}, {fc[1] + y0:.1f}) r {fc[2]:.1f} from {fc[3]} points")))
    inl = tf.get("rimInliers")
    p13a = prepared.copy()
    if kept_rim is not None and len(kept_rim):
        if inl is not None:
            dots(p13a, kept_rim[~inl], RED, 2)
            dots(p13a, kept_rim[inl], GREEN, 2)
        else:
            dots(p13a, kept_rim, GREEN, 2)
    re = tf.get("rimEllipseCrop")
    if re is not None:
        ellipse(p13a, re[:5], GREEN)
    other = None
    if str(CFC.CIRCLE_METHOD).strip().lower() == "hough" and kept_rim is not None and len(kept_rim) >= 3:
        otherScore = "count" if str(CFC.HOUGH_SCORE).strip().lower() == "contiguous" else "contiguous"
        other, _ = CFC.fitCircleHoughBest(kept_rim, tf.get("walkCentre") or tf["centre"], otherScore)
        if other is not None:
            circle(p13a, other, CYAN, 1)                         # the other score's circle, thin cyan, for comparison
    circle(p13a, fc, YELLOW)
    tol = CFC.ELLIPSE_INLIER_PX if str(CFC.CIRCLE_METHOD).strip().lower() == "ellipse" else CFC.CIRCLE_INLIER_PX
    steps.append((f"15 Rim ({CFC.CIRCLE_METHOD}, {CFC.HOUGH_SCORE}): points on it green, off it red; face circle yellow; other score thin cyan", p13a,
                  ("rim " + ("-" if re is None else f"({re[0] + x0:.1f}, {re[1] + y0:.1f}) "
                             + (f"a {re[2]:.1f} b {re[3]:.1f} angle {re[4]:.0f}" if shape == "ellipse" else f"r {re[2]:.1f}")
                             + f": {re[5]} of {len(kept_rim)} points within {tol:g} px")
                   + "; face circle " + ("-" if fc is None else f"({fc[0] + x0:.1f}, {fc[1] + y0:.1f}) r {fc[2]:.1f}")
                   + (lambda hi: "" if not hi else f" | Hough ({hi.get('score')}): best {hi.get('best')}, {hi.get('points')} points on it, "
                      f"{hi.get('cellsSearched')} of {hi.get('cells')} cells searched exactly{' (CAPPED)' if hi.get('capped') else ''}")(tf.get("houghInfo"))
                   + ("" if other is None else f" | the other score's circle (thin cyan): ({other[0] + x0:.1f}, {other[1] + y0:.1f}) "
                      f"r {other[2]:.1f}, {other[3]} points on it"))))
    ok = seated and r["ok"]
    p13 = productionPicture(image, hx, hy, R, v, r, seated)
    steps.append(("16 Verdict - the picture production shows", p13,
                  f"{'OK' if ok else 'NOT OK'} (annulus {'SEATED' if seated else 'NOT SEATED'}; face check "
                  f"{'OK' if r['ok'] else 'NOT OK'}) | {r['reason']}; face check {time.perf_counter() - t0:.2f} s"))
    return steps


class Window:
    def __init__(self, root: tk.Tk):
        self.root, self.files, self.index, self.steps, self.step = root, [], -1, [], 0
        self.source, self.running, self.summary = None, False, []   # CHANGES 396: "folder" / "picture"; Run all state
        self.photos = [None, None]
        root.title(f"Cap seating step by step - {os.environ['COSTHETA_PLC_VENDOR']} settings")
        bar = ttk.Frame(root); bar.pack(fill="x", padx=6, pady=4)
        ttk.Button(bar, text="Folder...", command=self.chooseFolder).pack(side="left")
        ttk.Button(bar, text="Picture...", command=self.choosePicture).pack(side="left", padx=4)
        ttk.Button(bar, text="< Prev picture", command=lambda: self.goPicture(self.index - 1)).pack(side="left", padx=(12, 2))
        ttk.Button(bar, text="Next picture >", command=lambda: self.goPicture(self.index + 1)).pack(side="left", padx=2)
        ttk.Button(bar, text="< Back", command=lambda: self.show(self.step - 1)).pack(side="left", padx=(20, 2))
        ttk.Button(bar, text="Next step >", command=lambda: self.show(self.step + 1)).pack(side="left", padx=2)
        ttk.Button(bar, text="Reset", command=lambda: self.show(0)).pack(side="left", padx=2)
        self.runButton = ttk.Button(bar, text="Run all", command=self.runAll)
        self.runButton.pack(side="left", padx=(20, 2))
        ttk.Button(bar, text="Load next picture and run all", command=self.loadNextAndRunAll).pack(side="left", padx=2)
        self.fastButton = ttk.Button(bar, text="Run all without showing steps", command=lambda: self.runAll(fast=True))
        self.fastButton.pack(side="left", padx=2)
        from _hub_holes_option import addHubPictureControl
        addHubPictureControl(bar, root, report=lambda line: self.log(line))
        self.model = addModelControl(bar, root, lambda: self.goPicture(self.index) if not self.running else None)
        self.notedModels = set()                                           # CHANGES 500
        self.title = tk.StringVar(master=root, value="Choose a folder or a picture.")
        ttk.Label(root, textvariable=self.title, font=("Segoe UI", 11, "bold")).pack(fill="x", padx=6)
        panels = ttk.Frame(root); panels.pack(padx=6)
        self.leftTitle, self.rightTitle = tk.StringVar(master=root), tk.StringVar(master=root)
        for col, var in ((0, self.leftTitle), (1, self.rightTitle)):
            ttk.Label(panels, textvariable=var).grid(row=0, column=col)
        self.blank = ImageTk.PhotoImage(Image.new("RGB", (PANEL, PANEL)), master=root)   # the size in pixels from the start
        self.left = tk.Label(panels, background="black", image=self.blank)
        self.right = tk.Label(panels, background="black", image=self.blank)
        self.left.grid(row=1, column=0, padx=4); self.right.grid(row=1, column=1, padx=4)
        self.text = scrolledtext.ScrolledText(root, height=8, font=("Consolas", 9), wrap="word")
        self.text.pack(fill="both", expand=True, padx=6, pady=4)

    def log(self, line):
        self.text.insert("end", line + "\n"); self.text.see("end"); print(line, flush=True)

    def chooseFolder(self):
        folder = filedialog.askdirectory(title="Folder with silver cap pictures", parent=self.root)
        if folder:
            self.files = sorted(str(p) for p in pathlib.Path(folder).iterdir() if p.suffix.lower() in EXTENSIONS)
            if not self.files:
                messagebox.showinfo("Cap steps", "No pictures in that folder.", parent=self.root); return
            self.source = "folder"
            self.goPicture(0)

    def choosePicture(self):
        f = filedialog.askopenfilename(title="Silver cap picture", parent=self.root,
                                       filetypes=[("Pictures", " ".join("*" + e for e in EXTENSIONS)), ("All files", "*.*")])
        if f:
            p = pathlib.Path(f)
            self.files = sorted(str(q) for q in p.parent.iterdir() if q.suffix.lower() in EXTENSIONS)
            self.source = "picture"
            self.goPicture(self.files.index(str(p)) if str(p) in self.files else 0)

    def runAll(self, fast: bool = False):
        """CHANGES 396: a folder -> every picture of it through all the steps, one after the other; a picture -> that
        picture through all the steps. Each step is shown RUN_ALL_STEP_MS; at each picture's verdict the OK beep or the
        NOT OK grating sound. Pressed again while running: stops after the current picture."""
        if self.running:
            self.running = False
            self.runButton.configure(text="Run all"); self.fastButton.configure(text="Run all without showing steps")
            return
        if not self.files or self.source is None:
            messagebox.showinfo("Cap steps", "Choose a folder or a picture first.", parent=self.root); return
        order = list(range(len(self.files))) if self.source == "folder" else [max(self.index, 0)]
        self._startRun(order, fast)

    def loadNextAndRunAll(self):
        """CHANGES 397: the next picture of the folder (after the one shown) through all the steps, with its sound."""
        if self.running:
            return
        if not self.files:
            messagebox.showinfo("Cap steps", "Choose a folder or a picture first.", parent=self.root); return
        if self.index + 1 >= len(self.files):
            messagebox.showinfo("Cap steps", "This is the last picture of the folder.", parent=self.root); return
        self._startRun([self.index + 1])

    def _startRun(self, order, fast: bool = False):
        self.running, self.summary, self.fast = True, [], fast     # CHANGES 398: fast = only each picture's verdict
        (self.fastButton if fast else self.runButton).configure(text="Stop")
        self._runNext(order, 0)

    def _runNext(self, order, n):
        if not self.running or n >= len(order):
            self._runDone(); return
        t0 = time.perf_counter()
        self.goPicture(order[n])
        took = time.perf_counter() - t0
        if not self.steps:
            self.summary.append((os.path.basename(self.files[order[n]]), None, took))
            self.root.after(RUN_ALL_STEP_MS, lambda: self._runNext(order, n + 1)); return
        self._runStep(order, n, len(self.steps) if self.fast else 1, took)

    def _runStep(self, order, n, k, took):
        if not self.running:
            self._runDone(); return
        if k < len(self.steps):
            self.show(k)
            self.root.after(RUN_ALL_STEP_MS, lambda: self._runStep(order, n, k + 1, took)); return
        if self.fast:
            self.show(len(self.steps) - 1, leftPicture=True)      # the verdict picture only
        ok = verdictOf(self.steps)
        playVerdictSound(ok)
        name = os.path.basename(self.files[order[n]])
        self.summary.append((name, ok, took))
        print(f"[run all] {name}: {'OK' if ok else 'NOT OK'} ({took:.2f} s)", flush=True)
        self.root.after(max(RUN_ALL_STEP_MS, 900), lambda: self._runNext(order, n + 1))   # the sound's length before the next

    def _runDone(self):
        self.running = False
        self.runButton.configure(text="Run all"); self.fastButton.configure(text="Run all without showing steps")
        if not self.summary:
            return
        okN = sum(1 for _, ok, _ in self.summary if ok)
        badN = sum(1 for _, ok, _ in self.summary if ok is False)
        times = [t for _, _, t in self.summary]
        self.log(f"=== Run all: {len(self.summary)} picture(s) - {okN} OK, {badN} NOT OK"
                 + (f", {len(self.summary) - okN - badN} not checked" if len(self.summary) - okN - badN else "")
                 + f"; check time {min(times):.2f} - {max(times):.2f} s (mean {sum(times) / len(times):.2f})")
        for name, ok, t in self.summary:
            self.log(f"    {name}: {'not checked' if ok is None else 'OK' if ok else 'NOT OK'} ({t:.2f} s)")

    def goPicture(self, i):
        if not self.files or not (0 <= i < len(self.files)):
            return
        self.index = i
        name = os.path.basename(self.files[i])
        self.title.set(f"Picture {i + 1} of {len(self.files)}: {name} - checking...")
        self.root.update_idletasks()
        image = cv2.imread(self.files[i])
        if image is None:
            self.log(f"{name}: could not be read"); return
        image = cv2.resize(image, (1280, 720))
        model = modelFor(self.files[i], self.model.get())                  # CHANGES 500
        if model not in self.notedModels:
            self.notedModels.add(model)
            note = colourNote(model)
            if note:
                self.log(note)
        try:
            self.steps = runSteps(image, model)
        except Exception as e:
            import traceback
            self.log(f"{name}: error {e}\n{traceback.format_exc()}"); return
        x0, y0, x1, y1 = box()
        self.original = np.ascontiguousarray(image[y0:y1, x0:x1])
        self.text.delete("1.0", "end")
        self.log(f"=== {name}")
        self.show(0)

    def show(self, k, leftPicture: bool = False):
        if not self.steps:
            return
        k = max(0, min(k, len(self.steps) - 1))
        self.step = k
        title, right, text = self.steps[k]
        leftPicture = leftPicture or k == 0                       # CHANGES 398: the fast run shows the picture on the left
        left = self.original if leftPicture else self.steps[k - 1][1]
        self.leftTitle.set("before: " + ("the picture" if leftPicture else self.steps[k - 1][0]))
        self.rightTitle.set("after: " + title)
        self.title.set(f"Picture {self.index + 1} of {len(self.files)}: {os.path.basename(self.files[self.index])} - "
                       f"step {k + 1} of {len(self.steps)}: {title}")
        for j, (img, label) in enumerate(((left, self.left), (right, self.right))):
            rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            pic = Image.fromarray(rgb).resize((PANEL, PANEL), Image.LANCZOS)
            self.photos[j] = ImageTk.PhotoImage(pic, master=self.root)
            label.configure(image=self.photos[j])
        self.log(f"[step {k + 1}] {title}: {text}")


if __name__ == "__main__":
    from _hub_holes_option import applyHolesOption
    applyHolesOption()
    root = tk.Tk()
    Window(root)
    root.mainloop()
