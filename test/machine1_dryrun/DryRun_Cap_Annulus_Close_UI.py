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
        root.title(f"Cap annulus: bilateral {BILATERAL} + close - {os.environ['COSTHETA_PLC_VENDOR']} settings")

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
        self.sound = tk.BooleanVar(master=root, value=True)
        ttk.Checkbutton(bar, text="Sound", variable=self.sound).pack(side="left")

        bar2 = ttk.Frame(root); bar2.pack(fill="x", padx=6)
        self.source = tk.StringVar(master=root, value="(nothing chosen)")
        ttk.Label(bar2, textvariable=self.source).pack(side="left")
        from _hub_holes_option import addHubPictureControl
        addHubPictureControl(bar2, root, report=lambda line: self.log(line))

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
            csv.writer(f).writerow(["picture", "bilateral_close", "kernel", "verdict", "time_s", "width_min_rel",
                                    "w_opp_max", "width_min", "width_mean", "width_p90", "width_max", "offset",
                                    "score", "islands", "hub_cx", "hub_cy", "hub_r", "reason"])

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
        how = f"bilateral {BILATERAL} + close {SETTINGS['kernel']}" if SETTINGS["on"] else "production (no bilateral, no close)"
        self.status.set(f"Picture {i + 1} of {len(self.files)}: {name} - checking ({how})...")
        self.root.update_idletasks()
        image = cv2.imread(path)
        if image is None:
            self.log(f"{name}: could not be read"); return
        image = cv2.resize(image, (1280, 720))
        t0 = time.perf_counter()
        try:
            ok, result, holes = checkSeating(image)
        except Exception as e:
            self.log(f"{name}: error {e}"); return
        elapsed = time.perf_counter() - t0
        verdict = "OK" if ok else "NOT OK"
        self.counts[name] = verdict
        if self.sound.get():
            playVerdictSound(ok)
        self.show(drawPicture(image, ok, result))
        v = result.get("annulus_values") or {}
        self.status.set(f"Picture {i + 1} of {len(self.files)}: {name} - {verdict}  ({elapsed:.2f} s, {how})")
        self.log(f"{name:40s} {verdict:7s} {elapsed:5.2f} s  [{how}]")
        self.log(f"    {result.get('reason', '')}")
        hx, hy = (result.get("hub_target") or (None, None))
        with open(self.csvPath, "a", newline="") as f:
            g = lambda k, fmt="{:.3f}": fmt.format(v[k]) if v.get(k) is not None else ""
            csv.writer(f).writerow([name, SETTINGS["on"], SETTINGS["kernel"] if SETTINGS["on"] else "", verdict,
                                    f"{elapsed:.2f}", g("widthMinRel"), g("oppositeMax", "{:.2f}"), g("widthMin", "{:.2f}"),
                                    g("widthMean", "{:.2f}"), g("widthP90", "{:.2f}"), g("widthMax", "{:.2f}"),
                                    g("offset", "{:.2f}"), g("score"), v.get("islands", ""),
                                    "" if hx is None else f"{hx:.1f}", "" if hy is None else f"{hy:.1f}",
                                    f"{holes['radius']:.1f}" if holes and holes.get("found") else "",
                                    result.get("reason", "").split(" | ")[0]])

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
