"""
DryRun_Cap_Annulus_Close_UI - the silver (DOST) cap's seating step (the annulus, CheckCap.silverSeatingByAnnulus) with
two changes tried before they go into production (Uddi, 2026-12-05):
  1. a bilateral filter (9, 75, 75) on the picture before the annulus mask (before production's gamma 2.0);
  2. a morphological close of the annulus mask with a circular kernel of X px (X = 10 / 15 / 20 / 25, dropdown),
     clipped to the hub-hole circle, before the ring widths, the inner edge and the ellipse are measured.
Everything else is production: the hub's holes (CheckCap.findCapHoles, step 0), MobileSAM's annulus prompts and gamma,
CapAnnulus.measure and CapAnnulus.verdict with this machine's limits. Steps 1 - 3 of the cap check (which cap,
brightening) are not run: these pictures already passed them.

  - "Folder..." (every jpg / jpeg / png / bmp in it, by name; the first picture is checked) or "Picture..." (that
    picture is checked; Prev / Next then go through the other pictures of its folder).
  - Prev / Next: check the previous / next picture. Changing X or the "Bilateral + close" box checks the picture on
    screen again ("Bilateral + close" off = production as it is now, for comparison).
  - "Run all": every picture from the one on screen to the last, one after another; Stop ends it.
  - Sound: OK = the short beep, NOT OK = the grating buzz (utils/VerdictSound.playVerdictSound; Windows only).
  - The picture: outlines only - hub-hole circle blue, the annulus mask's edges green (OK) / red (NOT OK), the inner
    ellipse yellow, the rays where the ring is narrower than 0.7 x its mean red. Verdict, every value and the check
    time go to the text box and the terminal; each picture's line also to <folder>/cap_annulus_close_results/
    cap_annulus_close_<time>.csv.

Face / rim study (CHANGES 377, Uddi 2026-12-05; study only - the verdict above is not changed by it): MobileSAM on the
picture as it is (no filter, no gamma), prompted at the cap's centre (Hough circle of the cap, r 90 - 120; else the hub
centre from the holes) and 40 px round it; of its 3 masks the one with an ellipse of major radius 55 - 95 px is the cap's
top face, 95 - 118 px the cap's rim. Values: both ellipses (radii, centre, angle, mask area), the face centre's offset
from the rim centre (dx, dy, length), the offset / face major radius ("face ratio") and the other ratios; candidate rule:
face ratio > FACE_RATIO_LIMIT (0.163, midway between 0.161 and 0.165) -> "tilted" (column face_rule; 5 Dec: the 5 tilted NOT OK caps 0.165 - 0.253, the
tilted OK caps up to 0.161). On the picture: face ellipse magenta, rim ellipse cyan (outlines only). "Label" (none /
good / tilted_OK / tilted_NOT_OK) is written to every csv row, for the study.

Rim rule (CHANGES 378, Uddi 2026-12-05 21:57; study - production not changed). "Rule" box, default "Rim (A)":
    hub = hub-hole circle centre (production step 0); rim = the rim ellipse above
    no hub or no rim                                   -> NOT OK
    |rim - hub - RIM_EXPECTED (0.33, -5.13)| > 4 px    -> NOT OK   (cap off its place)
    else                                               -> OK
"Rim + annulus (B)" adds: annulus NOT OK -> NOT OK; "Annulus" = the annulus verdict alone (as before). The verdict,
the sound and the csv column `verdict` follow the rule chosen; `annulus_verdict` and `rim_dev` are written too. On
4 laptop csvs of 5 Dec (24 cycles, a cycle NOT OK if any picture is): A 22 / 24 right (misses 3 Dec 16:59:47 / 16:59:51,
caps tipped in the bore), B 19 / 24. Picture: rim ellipse green (rule OK) / red (rule NOT OK), the expected rim place (hub + RIM_EXPECTED)
a thin cyan circle.

"Move cap first" (CHANGES 379; study, off by default): for pictures taken with the part elsewhere in the frame (the
3 Nov camera snapshots: the part ~65 px east, so the hub check round the fixed hub centre finds no holes). The whole
picture is shifted (cv2.warpAffine, border replicated) so that the cap's Hough centre lands on CAP_TARGET (644, 338),
where today's caps sit; then everything runs on the shifted picture as before. The shift is logged and written
(`shift_dx`, `shift_dy`); the picture shown is the shifted one.

Cap outline (CHANGES 380, Uddi 2026-12-06; study): Uddi's SAMSegmentation_v0.996 settings (Parameters.png) give one
clean mask of the whole cap - rim and any side wall a tipped cap shows. OUTLINE: crop r 250 round (632, 360), outside
black; bilateral (21, 30, 30) -> gamma 0.5 -> grey -> bilateral (15, 30, 40); MobileSAMv2 (production's
MobileSAMv2AutomaticMaskGenerator: YOLO boxes conf 0.3 / IoU 0.7, grid points when under 5 masks, area 500 - 75000). The
outline = the mask whose ellipse has major radius 95 - 125 px and centre nearest the expected cap place (hub +
RIM_EXPECTED, else CAP_TARGET), within 40 px. Rule A stays on the 5-point rim: the outline's centre sits ~2 px lower
against the hub than the 5-point rim's (5 Dec, sandbox: good caps (+1.0, -2.5) against (+0.33, -5.13)), so its own
offset is to be measured from the csv (out_hub_dx / out_hub_dy) before A moves to it; out_dev = the outline against
RIM_EXPECTED, for comparison. Rule C: outline major radius > 104.5 or roundness (minor / major) < 0.95 -> NOT OK (5 Dec,
sandbox, grid only: tilted NOT OK major 104.3 - 107.7 / roundness 0.926 - 0.967, OK 102.6 - 104.3 / 0.967 - 0.990).
Rules: "Rim + outline (A + C)" (default), "Rim (A)", "Outline (C)", "Rim + annulus (B)", "Annulus". Picture: outline
ellipse green / red by the rule. Columns out_*, out_dev, rule_c.

Run from the project root:   python test/machine1_dryrun/DryRun_Cap_Annulus_Close_UI.py [--sam <mobile_sam.pt>]
                                                                                       [--holes morphology] [--hub-image <hub picture>]
(--holes morphology: the dark-blob hole finder, where the YOLO weights are missing - the sandbox; "Hub picture..." /
--hub-image: the hub check on the hub picture of the same part gives the hub centre, as in production; without it the
hub check runs on each picture itself.)
"""
import csv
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
import camera.CheckCap as CheckCapModule                                      # noqa: E402
from camera.CheckCap import CheckCap                                          # noqa: E402
from utils.VerdictSound import playVerdictSound                               # noqa: E402

QR_DOST = "7204838$400112VA1D$11770$09.03.2025$C5211701$MEK$40cR4-B$1$SPDL ASSY-KNULH$SNPL-MAT$"
EXTENSIONS = (".jpg", ".jpeg", ".png", ".bmp")
KERNELS = ("10", "15", "20", "25")
BILATERAL = (9, 75, 75)                       # d, sigmaColor, sigmaSpace
NARROW_SHARE = 0.7                            # rays drawn red where the ring is narrower than this x its mean
VIEW_W, VIEW_H = 1120, 630
FACE_RATIO_LIMIT = 0.163                      # study: face offset from the rim / face major radius above this = tilted
FACE_MAJOR = (55.0, 95.0)                     # study: major radius of the top face's ellipse, px
RIM_MAJOR = (95.0, 118.0)                     # study: major radius of the cap rim's ellipse, px
LABELS = ("none", "good", "tilted_OK", "tilted_NOT_OK")
RIM_EXPECTED = (0.33, -5.13)                  # rule A: rim centre - hub centre on the OK caps (median, laptop, 5 Dec)
RIM_DEV_MAX = 4.0                             # rule A: rim centre further than this from hub + RIM_EXPECTED -> NOT OK
RULES = ("Rim + outline (A + C)", "Rim (A)", "Outline (C)", "Rim + annulus (B)", "Annulus")
OUTLINE = dict(centre=(632, 360), radius=250, bilateral1=(21, 30, 30), gamma=0.5, bilateral2=(15, 30, 40),
               conf=0.3, iou=0.7, area=(500, 75000), grid=True, points_per_side=32,
               major=(95.0, 125.0), near=40.0)        # Uddi's SAMSegmentation_v0.996 settings (CHANGES 380)
OUTLINE_MAJOR_MAX = 104.5                     # rule C: outline major radius above this -> NOT OK
OUTLINE_ROUND_MIN = 0.95                      # rule C: outline minor / major below this -> NOT OK
CAP_TARGET = (644.0, 338.0)                   # "Move cap first": where today's caps sit (rim centre, laptop csvs of 5 Dec)
CSV_COLUMNS = ["picture", "label", "rule", "verdict", "annulus_verdict", "rim_dev", "bilateral_close", "kernel", "time_s", "width_min_rel", "w_opp_max",
               "width_min", "width_mean", "width_p90", "width_max", "offset", "score", "islands", "hub_cx", "hub_cy",
               "hub_r", "reason",
               # study (CHANGES 377)
               "face_rule", "face_ratio", "face_minor", "face_major", "face_cx", "face_cy", "face_angle", "face_area",
               "rim_minor", "rim_major", "rim_cx", "rim_cy", "rim_angle", "rim_area", "off_dx", "off_dy", "off",
               "off_rim_major", "face_round", "rim_round", "face_rim_major", "face_rim_minor", "face_rim_area",
               "gap_min", "face_hub_dx", "face_hub_dy", "rim_hub_dx", "rim_hub_dy", "prompt_x", "prompt_y",
               "prompt_from", "mask_major_radii", "study_time_s", "shift_dx", "shift_dy",
               # cap outline (CHANGES 380)
               "rule_c", "out_minor", "out_major", "out_round", "out_cx", "out_cy", "out_angle", "out_area",
               "out_hub_dx", "out_hub_dy", "out_dev", "rim5_dev", "out_masks", "out_yolo", "out_time_s"]

_messages = []
CheckCapModule.logBoth = lambda level, source, message, *args, **kwargs: _messages.append((level, message))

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

# ------------------------------------------------------------------------------------------------------------------
# The two changes, put round production's CapAnnulus.annulusMask (measure() calls it by its module name)
SETTINGS = {"on": True, "kernel": 25}
_productionAnnulusMask = CA.annulusMask
_PRODUCTION_CLOSE = int(CA.CLOSE_KERNEL)                      # CHANGES 381: production's own close kernel


def annulusMaskWithBilateralAndClose(img, hx, hy, R, holePoints, predictor, gamma=None):
    """Production's annulusMask on the bilateral-filtered picture, then the mask closed with a circular kernel of
    SETTINGS["kernel"] px and clipped to the hole circle; the region it encloses found again as production does.
    SETTINGS["on"] False = production as it is."""
    if not SETTINGS["on"]:
        return _productionAnnulusMask(img, hx, hy, R, holePoints, predictor, gamma)
    filtered = cv2.bilateralFilter(img, *BILATERAL)
    ann, cap, score, pos, neg = _productionAnnulusMask(filtered, hx, hy, R, holePoints, predictor, gamma)
    if ann is None:
        return ann, cap, score, pos, neg
    k = int(SETTINGS["kernel"])
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    h, w = ann.shape
    yy, xx = np.ogrid[:h, :w]
    circle = (xx - hx) ** 2 + (yy - hy) ** 2 <= R * R
    closed = (cv2.morphologyEx(ann.astype(np.uint8) * 255, cv2.MORPH_CLOSE, kernel) > 0) & circle
    n, lab = cv2.connectedComponents((~closed & circle).astype(np.uint8))
    ix, iy = int(round(hx)), int(round(hy))
    if n < 2 or not (0 <= iy < h and 0 <= ix < w) or lab[iy, ix] == 0:
        return None, None, "annulus mask covers the hub centre after the close", pos, neg
    return closed, lab == lab[iy, ix], score, pos, neg


CA.annulusMask = annulusMaskWithBilateralAndClose


def preloadModel() -> str:
    try:
        CheckCap._sam_predictor()
        return ""
    except Exception as e:
        return str(e)


def checkSeating(image):
    """(ok, result dict of silverSeatingByAnnulus, holes) - production's step 0 and the annulus seating step."""
    _messages.clear()
    holes = CheckCap.findCapHoles(image, QR_DOST, None)
    result = CheckCap.silverSeatingByAnnulus(image, None, holes)
    return bool(result.get("seated")), result, holes


def capCentre(image, fallback):
    """(x, y, how): the cap's centre by a Hough circle (r 90 - 120 px) on the picture, else fallback (the hub centre)."""
    grey = cv2.medianBlur(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), 5)
    c = cv2.HoughCircles(grey, cv2.HOUGH_GRADIENT, 1.5, 200, param1=120, param2=60, minRadius=90, maxRadius=120)
    if c is not None:
        return float(c[0][0][0]), float(c[0][0][1]), "Hough"
    if fallback is not None:
        return float(fallback[0]), float(fallback[1]), "hub centre"
    return float(CheckCap.CENTER[0]), float(CheckCap.CENTER[1]), "cap.center"


def faceAndRim(image, fallback):
    """Study (CHANGES 377): the cap's top face and rim ellipses by MobileSAM on the picture as it is. dict(face, rim,
    prompt, values, seconds); face / rim = (minor r, major r, cx, cy, angle, area) or None."""
    t0 = time.perf_counter()
    px, py, how = capCentre(image, fallback)
    predictor = CheckCap._sam_predictor()
    predictor.set_image(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
    points = np.array([[px, py]] + [[px + 40 * math.cos(a), py + 40 * math.sin(a)]
                                    for a in np.radians(range(0, 360, 90))], dtype=np.float32)
    import torch
    with torch.inference_mode():
        masks, _, _ = predictor.predict(point_coords=points, point_labels=np.ones(len(points)), multimask_output=True)
    fits = []
    for m in masks:
        m = np.asarray(m).astype(np.uint8)
        contours, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        if not contours:
            continue
        k = max(contours, key=cv2.contourArea)
        if len(k) < 5:
            continue
        (ex, ey), (a, b), ang = cv2.fitEllipse(k)
        fits.append((min(a, b) / 2, max(a, b) / 2, ex, ey, ang, int(m.sum())))
    fits.sort(key=lambda f: f[1])
    face = next((f for f in fits if FACE_MAJOR[0] <= f[1] <= FACE_MAJOR[1]), None)
    rim = next((f for f in fits if RIM_MAJOR[0] < f[1] <= RIM_MAJOR[1]), None)
    v = {}
    if face is not None and rim is not None:
        dx, dy = face[2] - rim[2], face[3] - rim[3]
        off = math.hypot(dx, dy)
        v = dict(off_dx=dx, off_dy=dy, off=off, face_ratio=off / face[1], off_rim_major=off / rim[1],
                 face_round=face[0] / face[1], rim_round=rim[0] / rim[1], face_rim_major=face[1] / rim[1],
                 face_rim_minor=face[0] / rim[0], face_rim_area=face[5] / max(rim[5], 1),
                 gap_min=(rim[0] + rim[1]) / 2 - (face[0] + face[1]) / 2 - off,
                 rule="tilted" if off / face[1] > FACE_RATIO_LIMIT else "level")
    return dict(face=face, rim=rim, prompt=(px, py, how), values=v, seconds=time.perf_counter() - t0,
                radii=[round(f[1], 1) for f in fits])


def moveCapToTarget(image):
    """(shifted image, dx, dy) with the cap's Hough centre moved onto CAP_TARGET; (image, 0, 0) when no cap circle."""
    grey = cv2.medianBlur(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), 5)
    c = cv2.HoughCircles(grey, cv2.HOUGH_GRADIENT, 1.5, 200, param1=120, param2=60, minRadius=90, maxRadius=120)
    if c is None:
        return image, 0.0, 0.0
    dx, dy = CAP_TARGET[0] - float(c[0][0][0]), CAP_TARGET[1] - float(c[0][0][1])
    m = np.float32([[1, 0, dx], [0, 1, dy]])
    shifted = cv2.warpAffine(image, m, (image.shape[1], image.shape[0]), flags=cv2.INTER_LINEAR,
                             borderMode=cv2.BORDER_REPLICATE)
    return shifted, dx, dy


class _NoBoxes:
    """YOLO stand-in where the object-aware weights are missing (the sandbox): no boxes, so grid points only."""
    def predict(self, *args, **kwargs):
        return []


_outlineLut = np.array([((i / 255.0) ** (1.0 / OUTLINE["gamma"])) * 255 for i in range(256)], dtype=np.uint8)


def capOutline(image, expected):
    """CHANGES 380: the whole cap's outline by Uddi's SAMSegmentation_v0.996 settings (OUTLINE). Returns dict(fit =
    (minor r, major r, cx, cy, angle, area) in picture coordinates or None, masks, yolo, seconds)."""
    t0 = time.perf_counter()
    from utils.ImageNormalisationWithMask import extract_annular_region
    import camera.HubAndBearingSegmenter as H
    import torch
    cx, cy, R = OUTLINE["centre"][0], OUTLINE["centre"][1], OUTLINE["radius"]
    rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    crop, _ = extract_annular_region(rgb, center=(cx, cy), outer_radius=R, inner_radius=0, fill_color=0)
    x = cv2.bilateralFilter(crop, *OUTLINE["bilateral1"])
    x = _outlineLut[x]
    g = cv2.bilateralFilter(cv2.cvtColor(x, cv2.COLOR_RGB2GRAY), *OUTLINE["bilateral2"])
    prepared = cv2.cvtColor(g, cv2.COLOR_GRAY2RGB)
    try:
        yolo, usedYolo = CheckCap._yolo_model(), True
        if yolo is None:
            raise RuntimeError("no YOLO")
    except Exception:
        yolo, usedYolo = _NoBoxes(), False
    gen = H.MobileSAMv2AutomaticMaskGenerator(
        sam_predictor=CheckCap._sam_predictor(), yolo_model=yolo, conf_threshold=OUTLINE["conf"],
        iou_threshold=OUTLINE["iou"], min_mask_region_area=OUTLINE["area"][0],
        max_mask_region_area=OUTLINE["area"][1], use_grid_points=OUTLINE["grid"],
        points_per_side=OUTLINE["points_per_side"])
    with torch.inference_mode():
        masks = gen.generate(prepared)
    ox, oy = max(0, cx - R), max(0, cy - R)    # crop origin (extract_annular_region crops the circle's box, clipped)
    ex, ey = expected
    best = None
    for m in masks:
        seg = np.asarray(m["segmentation"]).astype(np.uint8)
        contours, _ = cv2.findContours(seg, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        if not contours:
            continue
        k = max(contours, key=cv2.contourArea)
        if len(k) < 5:
            continue
        (fx, fy), (a, b), ang = cv2.fitEllipse(k)
        fit = (min(a, b) / 2, max(a, b) / 2, fx + ox, fy + oy, ang, int(seg.sum()))
        d = math.hypot(fit[2] - ex, fit[3] - ey)
        if OUTLINE["major"][0] <= fit[1] <= OUTLINE["major"][1] and d <= OUTLINE["near"] and (best is None or d < best[0]):
            best = (d, fit)
    return dict(fit=None if best is None else best[1], masks=len(masks), yolo=usedYolo,
                seconds=time.perf_counter() - t0)


def outlineRule(outline):
    """Rule C (CHANGES 380): (ok, reason)."""
    f = outline.get("fit")
    if f is None:
        return False, "no cap outline found"
    r = f[0] / f[1]
    if f[1] > OUTLINE_MAJOR_MAX:
        return False, f"outline major {f[1]:.2f} > {OUTLINE_MAJOR_MAX:g}"
    if r < OUTLINE_ROUND_MIN:
        return False, f"outline roundness {r:.3f} < {OUTLINE_ROUND_MIN:g}"
    return True, f"outline major {f[1]:.2f}, roundness {r:.3f}"


def rimRule(hub, study):
    """Rule A (CHANGES 378): (ok, rim_dev or None, reason)."""
    rim = study.get("rim")
    if hub is None or hub[0] is None:
        return False, None, "no hub centre (holes not found)"
    if rim is None:
        return False, None, "no rim found"
    dev = math.hypot(rim[2] - hub[0] - RIM_EXPECTED[0], rim[3] - hub[1] - RIM_EXPECTED[1])
    if dev > RIM_DEV_MAX:
        return False, dev, f"rim {dev:.2f} px from its place > {RIM_DEV_MAX:g}"
    return True, dev, f"rim {dev:.2f} px from its place <= {RIM_DEV_MAX:g}"


def drawStudy(out, study, hub=None, ruleOk=None):
    """Face ellipse magenta; rim ellipse green / red by the rim rule (cyan when no rule); the expected rim place
    (hub + RIM_EXPECTED, the rim's mean radius) thin cyan. Outlines only."""
    rim, face = study.get("rim"), study.get("face")
    if rim is not None and hub is not None and hub[0] is not None:
        cv2.circle(out, (int(round(hub[0] + RIM_EXPECTED[0])), int(round(hub[1] + RIM_EXPECTED[1]))),
                   int(round((rim[0] + rim[1]) / 2)), (255, 255, 0), 1)
    colour = (255, 255, 0) if ruleOk is None else ((0, 200, 0) if ruleOk else (0, 0, 255))
    if rim is not None:
        cv2.ellipse(out, ((rim[2], rim[3]), (2 * rim[0], 2 * rim[1]), rim[4]), colour, 2)
    if face is not None:
        cv2.ellipse(out, ((face[2], face[3]), (2 * face[0], 2 * face[1]), face[4]), (255, 0, 255), 2)
    return out


def drawPicture(image, ok, result):
    """Outlines only: hole circle blue, annulus edges green / red, inner ellipse yellow, narrow rays red."""
    out = image.copy()
    hub = result.get("hub_holes")
    if hub:
        cv2.polylines(out, [hub["contour"]], True, (255, 0, 0), 2)
    ann = result.get("annulus")
    if ann:
        cv2.drawContours(out, ann["contours"], -1, (0, 200, 0) if ok else (0, 0, 255), 2)
    ell = result.get("cap_ellipse")
    if ell:
        cv2.polylines(out, [ell["contour"]], True, (0, 255, 255), 1)
    values = result.get("annulus_values") or {}
    widths, target = values.get("widths"), result.get("hub_target")
    if widths and target and hub:
        hx, hy = target
        R = float(np.mean(np.hypot(hub["contour"][:, 0, 0] - hx, hub["contour"][:, 0, 1] - hy)))
        mean, step = float(np.mean(widths)), 360.0 / len(widths)
        for i, wd in enumerate(widths):
            if wd < NARROW_SHARE * mean:
                a = math.radians(i * step)
                p = (int(round(hx + R * math.cos(a))), int(round(hy + R * math.sin(a))))
                q = (int(round(hx + (R - 45) * math.cos(a))), int(round(hy + (R - 45) * math.sin(a))))
                cv2.line(out, p, q, (0, 0, 255), 2)
    return out


class Window:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.files, self.index, self.running, self.photo = [], -1, False, None
        self.csvPath, self.counts, self.modelError = None, {}, ""
        root.title(f"Cap seating study (rim rule, annulus with bilateral {BILATERAL} + close) - {os.environ['COSTHETA_PLC_VENDOR']} settings")

        bar = ttk.Frame(root); bar.pack(fill="x", padx=6, pady=4)
        ttk.Button(bar, text="Folder...", command=self.chooseFolder).pack(side="left")
        ttk.Button(bar, text="Picture...", command=self.choosePicture).pack(side="left", padx=4)
        ttk.Button(bar, text="< Prev", command=self.prev).pack(side="left", padx=(12, 2))
        ttk.Button(bar, text="Next >", command=self.next).pack(side="left", padx=2)
        self.runButton = ttk.Button(bar, text="Run all", command=self.runAll); self.runButton.pack(side="left", padx=(12, 2))
        self.stopButton = ttk.Button(bar, text="Stop", command=self.stop, state="disabled"); self.stopButton.pack(side="left", padx=2)
        ttk.Label(bar, text="Close kernel X (px)").pack(side="left", padx=(16, 2))
        self.kernel = tk.StringVar(master=root, value="25")
        box = ttk.Combobox(bar, textvariable=self.kernel, values=KERNELS, state="readonly", width=4)
        box.pack(side="left"); box.bind("<<ComboboxSelected>>", lambda e: self.recheck())
        self.on = tk.BooleanVar(master=root, value=True)
        ttk.Checkbutton(bar, text="Bilateral + close (off = production now)", variable=self.on,
                        command=self.recheck).pack(side="left", padx=10)
        ttk.Label(bar, text="Rule").pack(side="left", padx=(10, 2))
        self.rule = tk.StringVar(master=root, value=RULES[0])
        rbox = ttk.Combobox(bar, textvariable=self.rule, values=RULES, state="readonly", width=17)
        rbox.pack(side="left"); rbox.bind("<<ComboboxSelected>>", lambda e: self.recheck())
        self.move = tk.BooleanVar(master=root, value=False)
        ttk.Checkbutton(bar, text="Move cap first", variable=self.move, command=self.recheck).pack(side="left", padx=(8, 0))
        self.sound = tk.BooleanVar(master=root, value=True)
        ttk.Checkbutton(bar, text="Sound", variable=self.sound).pack(side="left")

        bar2 = ttk.Frame(root); bar2.pack(fill="x", padx=6)
        self.source = tk.StringVar(master=root, value="(nothing chosen)")
        ttk.Label(bar2, textvariable=self.source).pack(side="left")
        from _hub_holes_option import addHubPictureControl
        addHubPictureControl(bar2, root, report=lambda line: self.log(line))
        ttk.Label(bar2, text="Label (csv)").pack(side="left", padx=(12, 2))
        self.label = tk.StringVar(master=root, value="none")
        ttk.Combobox(bar2, textvariable=self.label, values=LABELS, state="readonly", width=14).pack(side="left")

        self.canvas = tk.Label(root, background="black", width=VIEW_W, height=VIEW_H)
        self.canvas.pack(padx=6)
        self.status = tk.StringVar(master=root, value="Loading MobileSAM...")
        ttk.Label(root, textvariable=self.status, font=("Segoe UI", 11, "bold")).pack(fill="x", padx=6)
        self.text = scrolledtext.ScrolledText(root, height=10, font=("Consolas", 9), wrap="none")
        self.text.pack(fill="both", expand=True, padx=6, pady=4)
        root.protocol("WM_DELETE_WINDOW", root.destroy)
        root.after(100, self._preload)

    def _preload(self):
        self.modelError = preloadModel()
        self.status.set(f"MobileSAM could not be loaded: {self.modelError}" if self.modelError
                        else "MobileSAM loaded. Choose a folder or a picture.")

    def log(self, line):
        self.text.insert("end", line + "\n"); self.text.see("end"); print(line, flush=True)

    # --- choosing --------------------------------------------------------------------------------------------------
    def _setFolder(self, folder: pathlib.Path):
        self.files = sorted(str(p) for p in folder.iterdir() if p.suffix.lower() in EXTENSIONS)
        out = folder / "cap_annulus_close_results"
        out.mkdir(exist_ok=True)
        self.csvPath = out / f"cap_annulus_close_{time.strftime('%Y%m%d_%H%M%S')}.csv"
        self.counts = {}
        with open(self.csvPath, "w", newline="") as f:
            csv.writer(f).writerow(CSV_COLUMNS)

    def chooseFolder(self):
        folder = filedialog.askdirectory(title="Folder with silver cap pictures", parent=self.root)
        if folder:
            self._setFolder(pathlib.Path(folder))
            if not self.files:
                messagebox.showinfo("Cap annulus", "No pictures in that folder.", parent=self.root); return
            self.go(0)

    def choosePicture(self):
        f = filedialog.askopenfilename(title="Silver cap picture", parent=self.root,
                                       filetypes=[("Pictures", " ".join("*" + e for e in EXTENSIONS)), ("All files", "*.*")])
        if f:
            self._setFolder(pathlib.Path(f).parent)
            self.go(self.files.index(str(pathlib.Path(f))) if str(pathlib.Path(f)) in self.files else 0)

    # --- navigating ------------------------------------------------------------------------------------------------
    def prev(self):
        if self.files and self.index > 0:
            self.go(self.index - 1)

    def next(self):
        if self.files and self.index < len(self.files) - 1:
            self.go(self.index + 1)

    def recheck(self):
        if self.files and self.index >= 0 and not self.running:
            self.go(self.index)

    def runAll(self):
        if not self.files:
            messagebox.showinfo("Cap annulus", "Choose a folder or a picture first.", parent=self.root); return
        self.running = True
        self.runButton.configure(state="disabled"); self.stopButton.configure(state="normal")
        self.go(max(self.index, 0))
        self.root.after(300, self._runStep)

    def _runStep(self):
        if not self.running:
            return
        if self.index >= len(self.files) - 1:
            self.stop(); return
        self.go(self.index + 1)
        self.root.after(300, self._runStep)

    def stop(self):
        self.running = False
        self.runButton.configure(state="normal"); self.stopButton.configure(state="disabled")
        tally = {}
        for verdict in self.counts.values():
            tally[verdict] = tally.get(verdict, 0) + 1
        self.log(f"COUNTS (last verdict of each picture checked, {len(self.counts)} of {len(self.files)}): "
                 + ", ".join(f"{k}: {v}" for k, v in sorted(tally.items())))

    # --- checking --------------------------------------------------------------------------------------------------
    def go(self, i):
        self.index = i
        path = self.files[i]; name = os.path.basename(path)
        SETTINGS["on"], SETTINGS["kernel"] = bool(self.on.get()), int(self.kernel.get())
        # CHANGES 381: production closes the mask itself (close.kernel); with this window's own close on, production's
        # is switched off so the mask is closed once, with X; off = production as it is (its own close and widths)
        CA.CLOSE_KERNEL = 0 if SETTINGS["on"] else _PRODUCTION_CLOSE
        how = f"bilateral {BILATERAL} + close {SETTINGS['kernel']}" if SETTINGS["on"] else "production (no bilateral, no close)"
        self.status.set(f"Picture {i + 1} of {len(self.files)}: {name} - checking ({how})...")
        self.root.update_idletasks()
        image = cv2.imread(path)
        if image is None:
            self.log(f"{name}: could not be read"); return
        image = cv2.resize(image, (1280, 720))
        shiftX = shiftY = 0.0
        if self.move.get():
            image, shiftX, shiftY = moveCapToTarget(image)
        t0 = time.perf_counter()
        try:
            ok, result, holes = checkSeating(image)
        except Exception as e:
            self.log(f"{name}: error {e}"); return
        elapsed = time.perf_counter() - t0
        annulusVerdict = "OK" if ok else "NOT OK"
        hx, hy = (result.get("hub_target") or (None, None))
        try:
            study = faceAndRim(image, None if hx is None else (hx, hy))
        except Exception as e:
            study = dict(face=None, rim=None, prompt=(None, None, "-"), values={}, seconds=0.0, radii=[], error=str(e))
        rule = self.rule.get()
        rimOk, rimDev, rimWhy = rimRule((hx, hy), study)                  # rule A on the 5-point rim (as before)
        expected = CAP_TARGET if hx is None else (hx + RIM_EXPECTED[0], hy + RIM_EXPECTED[1])
        try:
            outline = capOutline(image, expected)
        except Exception as e:
            outline = dict(fit=None, masks=0, yolo=False, seconds=0.0, error=str(e))
        of = outline["fit"]
        _, outDev, _ = rimRule((hx, hy), {"rim": of})                     # the outline against the same offset (csv only)
        cOk, cWhy = outlineRule(outline)
        final = {"Annulus": ok, "Rim (A)": rimOk, "Outline (C)": cOk, "Rim + annulus (B)": rimOk and ok}.get(rule, rimOk and cOk)
        verdict = "OK" if final else "NOT OK"
        self.counts[name] = verdict
        if self.sound.get():
            playVerdictSound(final)
        self.show(drawStudy(drawPicture(image, ok, result), dict(study, rim=of), (hx, hy), None if rule == "Annulus" else final))
        v, sv, face, rim = result.get("annulus_values") or {}, study["values"], study["face"], study["rim"]
        faceText = (f"face ratio {sv['face_ratio']:.3f} -> {sv['rule']} (limit {FACE_RATIO_LIMIT:g})" if sv
                    else "face / rim not found")
        self.status.set(f"Picture {i + 1} of {len(self.files)}: {name} - {verdict} by {rule}  (A: {rimWhy}; C: {cWhy}; "
                        f"annulus {annulusVerdict})")
        self.log(f"{name:40s} {verdict:7s} by {rule}  [A: {rimWhy}; C: {cWhy}; annulus {annulusVerdict}, {elapsed:.2f} s, "
                 f"{how}]  label {self.label.get()}")
        if of is not None:
            self.log(f"    OUTLINE {of[0]:.2f} / {of[1]:.2f} at ({of[2]:.1f}, {of[3]:.1f}), roundness {of[0] / of[1]:.3f}; "
                     f"{outline['masks']} masks ({'YOLO + grid' if outline['yolo'] else 'grid only'}), {outline['seconds']:.2f} s")
        else:
            self.log(f"    OUTLINE not found ({outline['masks']} masks{'; ' + outline['error'] if outline.get('error') else ''})")
        self.log(f"    {result.get('reason', '')}")
        if self.move.get():
            self.log(f"    MOVED by ({shiftX:+.1f}, {shiftY:+.1f}) px (cap's Hough centre -> {CAP_TARGET})")
        if sv:
            self.log(f"    FACE {face[0]:.1f} / {face[1]:.1f} at ({face[2]:.1f}, {face[3]:.1f}), RIM {rim[0]:.1f} / {rim[1]:.1f} at "
                     f"({rim[2]:.1f}, {rim[3]:.1f}); face - rim ({sv['off_dx']:+.1f}, {sv['off_dy']:+.1f}) = {sv['off']:.2f} px; "
                     f"face ratio {sv['face_ratio']:.3f} -> {sv['rule']}; face round {sv['face_round']:.3f}, face / rim major "
                     f"{sv['face_rim_major']:.3f}, gap min {sv['gap_min']:.1f}; {study['seconds']:.2f} s")
        else:
            self.log(f"    FACE / RIM not found (mask major radii {study['radii']}{'; ' + study['error'] if study.get('error') else ''})")
        f3 = lambda x: "" if x is None else f"{x:.3f}"
        f1 = lambda x: "" if x is None else f"{x:.1f}"
        el = lambda e, k: "" if e is None else (f"{e[k]:.2f}" if k < 5 else str(e[k]))
        px, py, pfrom = study["prompt"]
        with open(self.csvPath, "a", newline="") as fh:
            g = lambda k, fmt="{:.3f}": fmt.format(v[k]) if v.get(k) is not None else ""
            csv.writer(fh).writerow(
                [name, self.label.get(), rule, verdict, annulusVerdict, "" if rimDev is None else f"{rimDev:.3f}",
                 SETTINGS["on"], SETTINGS["kernel"] if SETTINGS["on"] else "", f"{elapsed:.2f}", g("widthMinRel"), g("oppositeMax", "{:.2f}"), g("widthMin", "{:.2f}"),
                 g("widthMean", "{:.2f}"), g("widthP90", "{:.2f}"), g("widthMax", "{:.2f}"),
                 g("offset", "{:.2f}"), g("score"), v.get("islands", ""),
                 f1(hx), f1(hy), f"{holes['radius']:.1f}" if holes and holes.get("found") else "",
                 result.get("reason", "").split(" | ")[0],
                 sv.get("rule", ""), f3(sv.get("face_ratio")),
                 el(face, 0), el(face, 1), el(face, 2), el(face, 3), el(face, 4), el(face, 5),
                 el(rim, 0), el(rim, 1), el(rim, 2), el(rim, 3), el(rim, 4), el(rim, 5),
                 f3(sv.get("off_dx")), f3(sv.get("off_dy")), f3(sv.get("off")), f3(sv.get("off_rim_major")),
                 f3(sv.get("face_round")), f3(sv.get("rim_round")), f3(sv.get("face_rim_major")),
                 f3(sv.get("face_rim_minor")), f3(sv.get("face_rim_area")), f3(sv.get("gap_min")),
                 "" if face is None or hx is None else f"{face[2] - hx:.2f}", "" if face is None or hy is None else f"{face[3] - hy:.2f}",
                 "" if rim is None or hx is None else f"{rim[2] - hx:.2f}", "" if rim is None or hy is None else f"{rim[3] - hy:.2f}",
                 f1(px), f1(py), pfrom, " ".join(str(r) for r in study["radii"]), f"{study['seconds']:.2f}",
                 f"{shiftX:.1f}", f"{shiftY:.1f}",
                 "OK" if cOk else "NOT OK"] +
                (["", "", "", "", "", "", ""] if of is None else
                 [f"{of[0]:.2f}", f"{of[1]:.2f}", f"{of[0] / of[1]:.4f}", f"{of[2]:.2f}", f"{of[3]:.2f}", f"{of[4]:.2f}", str(of[5])]) +
                ["" if of is None or hx is None else f"{of[2] - hx:.2f}", "" if of is None or hy is None else f"{of[3] - hy:.2f}",
                 "" if outDev is None else f"{outDev:.3f}", "" if rimDev is None else f"{rimDev:.3f}",
                 outline["masks"], outline["yolo"], f"{outline['seconds']:.2f}"])

    def show(self, marked):
        rgb = cv2.cvtColor(marked, cv2.COLOR_BGR2RGB); h, w = rgb.shape[:2]; s = min(VIEW_W / w, VIEW_H / h)
        picture = Image.fromarray(rgb).resize((int(w * s), int(h * s)), Image.LANCZOS)
        self.photo = ImageTk.PhotoImage(picture, master=self.root); self.canvas.configure(image=self.photo)


if __name__ == "__main__":
    from _hub_holes_option import applyHolesOption
    applyHolesOption()
    if not CheckCap.SEATING_CHECK or str(CheckCap.SEATING_SILVER_METHOD).strip().lower() != "annulus":
        print(f"Note: this machine's settings have seating {'on' if CheckCap.SEATING_CHECK else 'off'}, silver method "
              f"{CheckCap.SEATING_SILVER_METHOD} - the window runs the annulus step regardless", flush=True)
    root = tk.Tk()
    Window(root)
    root.mainloop()
