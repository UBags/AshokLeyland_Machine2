"""
DryRun_Cap_Seating_UI - the silver (DOST) cap's seating step as production runs it (CHANGES 381, Uddi 2026-12-06):
step 0's hub holes (CheckCap.findCapHoles) and CheckCap.silverSeatingByAnnulus -> CapAnnulus.measure / verdict with
this machine's properties:

    annulus  = MobileSAM(picture with gamma 2.0, + prompts every 5 deg just inside R clear of the holes,
                         - prompts at the centre, r 30, r 60)
    annulus  = close(annulus, circular kernel  vision.<vendor>.dost.cap.annulus.close.kernel)   (0 = off)
    ellipse  = the inner ellipse (most inner edge points within 2 px)
    widths   = R - distance to the inner ellipse along each ray   (vision.<vendor>.dost.cap.annulus.widths.from
                                                                    "ellipse"; "mask" = walk the mask as before)
    NOT OK if offset > 7, score > 16, w_opp_max > 15, width_p90 > 55, width_max > 65 or width_min / mean < 0.7

    then (CHANGES 382, 383, vision.<vendor>.dost.cap.face.check) after SEATED: camera/CapFaceCheck.py - the picture
    exactly as SAMSegmentation_v0.996 (crop r 250 round (632, 360), gamma 0.5, grey, channel blue, no bilateral); masks
    from the YOLO boxes + grid points when under 5 (the grid alone where no YOLO model is loaded - the sandbox); masks
    of 10000 - 75000 px with common area / the smaller area > 0.8 against the inside of the annulus; 0 / 1 mask -> OK;
    2+ -> ordered by the area inside their outline: smallest = face top, largest = cap (can be a ring); the cap's rim refined (walk in up to 10 px to the first
    of 3 pixels > 1.5 x the outline pixel); NOT OK if the face passes the rim east / south / west, or by more than
    7 px north.

Steps 1 - 3 of the cap check (which cap, brightening) are not run.

  - "Folder..." (every jpg / jpeg / png / bmp in it; the first is checked) or "Picture..." (that picture; Prev / Next
    then go through its folder). Prev / Next: one picture each; "Run all" from the picture on screen; Stop.
  - "Close kernel" (0 / 10 / 15 / 20 / 25) and "Widths from" (mask / ellipse) start at this machine's properties and
    set production's values for the window (a change checks the picture again). "Label" goes into every csv row.
  - Sound: OK = the short beep, NOT OK = the grating buzz (utils/VerdictSound.playVerdictSound; Windows only).
  - Picture: outlines only - hole circle blue, the (closed) annulus's edges green (OK) / red (NOT OK), the inner
    ellipse yellow, rays narrower than 0.7 x the mean width red (from the hole circle to the ellipse); with the face
    check: the face top magenta, the refined rim green (OK) / red (NOT OK). "Face check" box: on / off for the window
    (starts at the properties). The verdict,
    the values and the check time go to the text box, the terminal and <folder>/cap_seating_results/
    cap_seating_<time>.csv (one row per picture checked).

Run from the project root:   python test/machine2_dryrun/DryRun_Cap_Seating_UI.py [--sam <mobile_sam.pt>]
                                                                                 [--holes morphology] [--hub-image <hub picture>]
(--holes morphology: the dark-blob hole finder, where the YOLO weights are missing - the sandbox; "Hub picture..." /
--hub-image: the hub check on the hub picture of the same part gives the search centre, as in production; without it
the hub check runs on each picture itself.)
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
import camera.CapFaceCheck as CFC                                             # noqa: E402
import camera.CheckCap as CheckCapModule                                      # noqa: E402
from camera.CheckCap import CheckCap                                          # noqa: E402
from utils.VerdictSound import playVerdictSound                               # noqa: E402

QR_DOST = "7204838$400112VA1D$11770$09.03.2025$C5211701$MEK$40cR4-B$1$SPDL ASSY-KNULH$SNPL-MAT$"
EXTENSIONS = (".jpg", ".jpeg", ".png", ".bmp")
KERNELS = ("0", "10", "15", "20", "25")
WIDTHS = ("mask", "ellipse")
LABELS = ("none", "good", "tilted_OK", "tilted_NOT_OK", "NOT_OK")
NARROW_SHARE = 0.7
VIEW_W, VIEW_H = 1120, 630
CSV_COLUMNS = ["picture", "label", "verdict", "time_s", "close_kernel", "widths_from", "reason", "offset", "dx", "dy",
               "score", "w_opp_max", "width_min", "width_mean", "width_min_rel", "width_p90", "width_max", "width_sd",
               "inlier_share", "islands", "ann_area", "ell_cx", "ell_cy", "ell_a", "ell_b", "ell_angle", "hub_cx",
               "hub_cy", "hub_r", "hub_count", "hub_method",
               # face check (CHANGES 382)
               "face_check", "face_result", "face_prompts", "face_masks", "face_areas", "beyond_east", "beyond_south",
               "beyond_west", "beyond_north", "rim_moved", "rim_points", "face_reason", "face_extents"]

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


def checkSeating(image):
    """(ok, result of silverSeatingByAnnulus, holes) - production's step 0 and step 4 for a silver cap."""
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
        cv2.polylines(out, [ell["contour"]], True, (0, 255, 255), 2)
    if result.get("face") is not None:                        # CHANGES 382: face top magenta, refined rim green / red
        cv2.drawContours(out, [result["face"]["contour"]], -1, (255, 0, 255), 2)
    if result.get("cap") is not None:
        cv2.drawContours(out, [result["cap"]["contour"]], -1, (0, 200, 0) if ok else (0, 0, 255), 2)
    v = result.get("annulus_values") or {}
    widths, target = v.get("widths"), result.get("hub_target")
    if widths and target and hub:
        hx, hy = target
        R = float(np.mean(np.hypot(hub["contour"][:, 0, 0] - hx, hub["contour"][:, 0, 1] - hy)))
        mean, step = float(np.mean(widths)), 360.0 / len(widths)
        for i, wd in enumerate(widths):
            if wd < NARROW_SHARE * mean:
                a = math.radians(i * step)
                p = (int(round(hx + R * math.cos(a))), int(round(hy + R * math.sin(a))))
                q = (int(round(hx + (R - wd) * math.cos(a))), int(round(hy + (R - wd) * math.sin(a))))
                cv2.line(out, p, q, (0, 0, 255), 2)
    return out


class Window:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.files, self.index, self.running, self.photo = [], -1, False, None
        self.csvPath, self.counts = None, {}
        root.title(f"Cap seating (production step 4) - {os.environ['COSTHETA_PLC_VENDOR']} settings")

        bar = ttk.Frame(root); bar.pack(fill="x", padx=6, pady=4)
        ttk.Button(bar, text="Folder...", command=self.chooseFolder).pack(side="left")
        ttk.Button(bar, text="Picture...", command=self.choosePicture).pack(side="left", padx=4)
        ttk.Button(bar, text="< Prev", command=self.prev).pack(side="left", padx=(12, 2))
        ttk.Button(bar, text="Next >", command=self.next).pack(side="left", padx=2)
        self.runButton = ttk.Button(bar, text="Run all", command=self.runAll); self.runButton.pack(side="left", padx=(12, 2))
        self.stopButton = ttk.Button(bar, text="Stop", command=self.stop, state="disabled"); self.stopButton.pack(side="left", padx=2)
        ttk.Label(bar, text="Close kernel (px)").pack(side="left", padx=(16, 2))
        self.kernel = tk.StringVar(master=root, value=str(int(CA.CLOSE_KERNEL)))
        kbox = ttk.Combobox(bar, textvariable=self.kernel, values=KERNELS, state="readonly", width=4)
        kbox.pack(side="left"); kbox.bind("<<ComboboxSelected>>", lambda e: self.recheck())
        ttk.Label(bar, text="Widths from").pack(side="left", padx=(10, 2))
        self.widths = tk.StringVar(master=root, value=CA.widthsFrom())
        wbox = ttk.Combobox(bar, textvariable=self.widths, values=WIDTHS, state="readonly", width=8)
        wbox.pack(side="left"); wbox.bind("<<ComboboxSelected>>", lambda e: self.recheck())
        self.face = tk.BooleanVar(master=root, value=bool(CFC.CHECK))
        ttk.Checkbutton(bar, text="Face check", variable=self.face, command=self.recheck).pack(side="left", padx=(10, 0))
        self.sound = tk.BooleanVar(master=root, value=True)
        ttk.Checkbutton(bar, text="Sound", variable=self.sound).pack(side="left", padx=10)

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
        root.after(100, self._preload)

    def _preload(self):
        try:
            CheckCap._sam_predictor()
            self.status.set(f"MobileSAM loaded. Close kernel {CA.CLOSE_KERNEL}, widths from the {CA.widthsFrom()} "
                            f"(this machine's properties). Choose a folder or a picture.")
        except Exception as e:
            self.status.set(f"MobileSAM could not be loaded: {e}")

    def log(self, line):
        self.text.insert("end", line + "\n"); self.text.see("end"); print(line, flush=True)

    def _setFolder(self, folder: pathlib.Path):
        self.files = sorted(str(p) for p in folder.iterdir() if p.suffix.lower() in EXTENSIONS)
        out = folder / "cap_seating_results"
        out.mkdir(exist_ok=True)
        self.csvPath = out / f"cap_seating_{time.strftime('%Y%m%d_%H%M%S')}.csv"
        self.counts = {}
        with open(self.csvPath, "w", newline="") as f:
            csv.writer(f).writerow(CSV_COLUMNS)
        self.source.set(str(folder))

    def chooseFolder(self):
        folder = filedialog.askdirectory(title="Folder with silver cap pictures", parent=self.root)
        if folder:
            self._setFolder(pathlib.Path(folder))
            if not self.files:
                messagebox.showinfo("Cap seating", "No pictures in that folder.", parent=self.root); return
            self.go(0)

    def choosePicture(self):
        f = filedialog.askopenfilename(title="Silver cap picture", parent=self.root,
                                       filetypes=[("Pictures", " ".join("*" + e for e in EXTENSIONS)), ("All files", "*.*")])
        if f:
            self._setFolder(pathlib.Path(f).parent)
            self.go(self.files.index(str(pathlib.Path(f))) if str(pathlib.Path(f)) in self.files else 0)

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
            messagebox.showinfo("Cap seating", "Choose a folder or a picture first.", parent=self.root); return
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

    def go(self, i):
        self.index = i
        path = self.files[i]; name = os.path.basename(path)
        CA.CLOSE_KERNEL, CA.WIDTHS_FROM = int(self.kernel.get()), self.widths.get()
        CFC.CHECK = bool(self.face.get())
        how = f"close {CA.CLOSE_KERNEL}, widths from the {CA.WIDTHS_FROM}, face check {'on' if CFC.CHECK else 'off'}"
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
        self.status.set(f"Picture {i + 1} of {len(self.files)}: {name} - {verdict}  ({elapsed:.2f} s; {how})")
        self.log(f"{name:40s} {verdict:7s} {elapsed:5.2f} s  [{how}]  label {self.label.get()}")
        self.log(f"    {result.get('reason', '')}")
        v = result.get("annulus_values") or {}
        fc = result.get("face_check")
        if fc is not None:
            self.log(f"    FACE {fc['reason']}")
        e = v.get("ellipse")
        g = lambda k, fmt="{:.3f}": fmt.format(v[k]) if v.get(k) is not None else ""
        hub = holes if holes and holes.get("found") else {}
        with open(self.csvPath, "a", newline="") as fh:
            csv.writer(fh).writerow(
                [name, self.label.get(), verdict, f"{elapsed:.2f}", CA.CLOSE_KERNEL, CA.WIDTHS_FROM,
                 result.get("reason", "").split(" | ")[0], g("offset", "{:.2f}"), g("dx", "{:.2f}"), g("dy", "{:.2f}"),
                 g("score"), g("oppositeMax", "{:.2f}"), g("widthMin", "{:.2f}"), g("widthMean", "{:.2f}"),
                 g("widthMinRel"), g("widthP90", "{:.2f}"), g("widthMax", "{:.2f}"), g("widthSd"), g("inlierShare"),
                 v.get("islands", ""), v.get("annArea", "")] +
                (["", "", "", "", ""] if e is None else [f"{x:.2f}" for x in e]) +
                ([f"{hub['cx']:.1f}", f"{hub['cy']:.1f}", f"{hub['radius']:.1f}", hub.get("count", ""),
                  hub.get("method", "")] if hub else ["", "", "", "", ""]) +
                [CFC.CHECK, "" if fc is None else ("OK" if fc["ok"] else "NOT OK"), "" if fc is None else fc.get("prompts", ""),
                 "" if fc is None else fc["masks"], "" if fc is None else " ".join(str(a) for a in fc.get("areas", []))] +
                ["" if fc is None or s_ not in fc.get("beyond", {}) else f"{fc['beyond'][s_]:.1f}"
                 for s_ in ("east", "south", "west", "north")] +
                ["" if fc is None else fc.get("moved", ""), "" if fc is None else fc.get("rimPoints", ""),
                 "" if fc is None else fc.get("reason", ""),
                 "" if fc is None else " ".join(str(a) for a in fc.get("extents", []))])

    def show(self, marked):
        rgb = cv2.cvtColor(marked, cv2.COLOR_BGR2RGB); h, w = rgb.shape[:2]; s = min(VIEW_W / w, VIEW_H / h)
        picture = Image.fromarray(rgb).resize((int(w * s), int(h * s)), Image.LANCZOS)
        self.photo = ImageTk.PhotoImage(picture, master=self.root); self.canvas.configure(image=self.photo)


if __name__ == "__main__":
    from _hub_holes_option import applyHolesOption
    applyHolesOption()
    root = tk.Tk()
    Window(root)
    root.mainloop()
