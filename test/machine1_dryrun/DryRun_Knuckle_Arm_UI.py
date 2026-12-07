"""
DryRun_Knuckle_Arm_UI - the knuckle check's lower-arm search (camera/KnuckleLocator.py, CHANGES 405) on a folder of
pictures or one picture, as production runs it, one picture at a time.

Production since CHANGES 405 (vision.<vendor>.knuckle.locator.arm.*):
    prompts  = 4 positive points down each possible lower arm (left: ARM_L, right: ARM_R) from the spindle
               + negative points on the knuckle's body (arm.negative.points, N / E / S / W 100 px from the spindle)
               when arm.negative.check is on
    arm mask = MobileSAM(prompts); an arm when grey < arm.grey.max, area within arm.area (8,000 - 35,000; 70,000
               before), rect fill < arm.rect.fill.max, its bottom more than arm.reach below the spindle and its top
               arm.top.dy below the spindle
    fallback = (arm.otsu.fallback) a mask over the area limit -> Otsu threshold over the mask's own grey values, the
               dark pixels of the mask, the connected component holding all 4 positive points = the arm (same rule)
    side     = the one side whose mask is an arm

The window: "Folder..." / "Picture...", Prev / Next, "Run all" (with seconds between pictures) / Stop. The boxes
"Negative prompts" and "Otsu fallback" and the area limit start at this machine's properties; changing one re-runs
the picture on screen (the properties are not changed). The expected side is taken from the file name when it holds
LHS / RHS (e.g. DOST_RHS_01.jpg); the summary counts the pictures whose side differs.

Picture (outlines only - the values are in the text box):
    white cross        - the spindle centre the arm search starts from
    filled dots        - positive prompts: blue = left arm, red = right arm
    black / white x    - negative prompts
    yellow band        - where an arm's mask must start (arm.top.dy below the spindle)
    white dashed line  - an arm's mask must reach below it (arm.reach below the spindle)
    green outline      - the mask is an arm;  red outline - it is not
    orange outline     - the mask before the Otsu fallback (when the fallback ran)
    cyan circles       - the two pins (bosses), when found

Settings: vision.<vendor>.knuckle.locator.* in ApplicationConfiguration.properties (vendor from the folder: machine1 =
allenbradley, machine2 = siemens). MobileSAM through camera/ModelManager.py (as production), or --sam <weights> for a
plain MobileSAM predictor.

Run from the project root:   python test/machine1_dryrun/DryRun_Knuckle_Arm_UI.py [--sam PATH] [folder or picture]
"""
import argparse
import os
import pathlib
import sys
import time
import tkinter as tk
from tkinter import filedialog, ttk

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
os.environ.setdefault("COSTHETA_PLC_VENDOR", "allenbradley" if "machine1" in HERE.name else "siemens")

import cv2
import numpy as np
from PIL import Image, ImageTk

EXTENSIONS = (".jpg", ".jpeg", ".png", ".bmp")
VIEW_SCALE = 0.75


def makeLocator(samPath):
    import camera.KnuckleLocator as K
    if samPath:
        import torch
        load = torch.load
        torch.load = lambda f, *a, **k: load(f, *a, **{**k, "weights_only": False})
        from mobile_sam import sam_model_registry, SamPredictor
        device = "cuda" if torch.cuda.is_available() else "cpu"
        model = sam_model_registry["vit_t"](checkpoint=samPath).to(device).eval()
        return K, K.KnuckleLocator(SamPredictor(model), device), f"MobileSAM {samPath} on {device}"
    return K, K.KnuckleLocator(), "MobileSAM from camera/ModelManager.py (as production)"


def expectedSide(name):
    up = name.upper()
    return "LHS" if "LHS" in up else ("RHS" if "RHS" in up else None)


def outline(img, mask, colour, thick):
    cs, _ = cv2.findContours(mask.astype(np.uint8) * 255, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    cv2.drawContours(img, cs, -1, colour, thick)


def armReasons(d, rule, sy):
    """Each limit the mask misses (empty = an arm)."""
    reasons = []
    if not d["grey"] < rule["grey_max"]:
        reasons.append(f"grey {d['grey']:.1f} >= {rule['grey_max']:g}")
    if not rule["area"][0] <= d["area"] <= rule["area"][1]:
        reasons.append(f"area {d['area']} outside {rule['area'][0]} - {rule['area'][1]}")
    if not d["rect_fill"] < rule["rect_fill_max"]:
        reasons.append(f"rect fill {d['rect_fill']:.3f} >= {rule['rect_fill_max']:g}")
    bottom = d["bbox"][1] + d["bbox"][3] - sy
    if not bottom > rule["reach"]:
        reasons.append(f"bottom {bottom:.0f} px below the spindle <= reach {rule['reach']}")
    top = d["bbox"][1] - sy
    if not rule["top_dy"][0] <= top <= rule["top_dy"][1]:
        reasons.append(f"top {top:+.0f} px from the spindle outside {rule['top_dy'][0]} - {rule['top_dy'][1]} below")
    return reasons


class ArmWindow:
    def __init__(self, root, K, locator, modelNote, start):
        self.root, self.K, self.locator = root, K, locator
        self.files, self.index, self.running, self.results = [], -1, False, {}
        root.title(f"Knuckle lower-arm search (CHANGES 405) - {os.environ['COSTHETA_PLC_VENDOR']}")
        bar = ttk.Frame(root)
        bar.pack(fill="x", padx=6, pady=4)
        ttk.Button(bar, text="Folder...", command=self.chooseFolder).pack(side="left")
        ttk.Button(bar, text="Picture...", command=self.choosePicture).pack(side="left", padx=4)
        ttk.Button(bar, text="< Prev", command=lambda: self.go(-1)).pack(side="left")
        ttk.Button(bar, text="Next >", command=lambda: self.go(1)).pack(side="left", padx=4)
        ttk.Button(bar, text="Run all", command=self.runAll).pack(side="left")
        ttk.Button(bar, text="Stop", command=self.stop).pack(side="left", padx=4)
        ttk.Label(bar, text="seconds").pack(side="left")
        self.seconds = tk.DoubleVar(value=1.0)
        ttk.Spinbox(bar, from_=0, to=10, increment=0.5, width=4, textvariable=self.seconds).pack(side="left", padx=2)
        self.negative = tk.BooleanVar(value=K.ARM_NEGATIVE)
        self.fallback = tk.BooleanVar(value=K.ARM_OTSU_FALLBACK)
        ttk.Checkbutton(bar, text="Negative prompts", variable=self.negative, command=self.rerun).pack(side="left", padx=8)
        ttk.Checkbutton(bar, text="Otsu fallback", variable=self.fallback, command=self.rerun).pack(side="left")
        ttk.Label(bar, text="area max").pack(side="left", padx=(8, 2))
        self.areaMax = tk.IntVar(value=int(K.LOWER_AREA[1]))
        sp = ttk.Spinbox(bar, from_=10000, to=150000, increment=5000, width=7, textvariable=self.areaMax,
                         command=self.rerun)
        sp.pack(side="left")
        sp.bind("<Return>", lambda e: self.rerun())
        self.status = tk.StringVar(value=modelNote)
        ttk.Label(root, textvariable=self.status).pack(fill="x", padx=6)
        self.view = ttk.Label(root)
        self.view.pack(padx=6)
        self.text = tk.Text(root, height=16, wrap="word", font=("Consolas", 9))
        self.text.pack(fill="both", expand=True, padx=6, pady=4)
        if start:
            self.load(start)

    # ------------------------------------------------------------------ pictures
    def load(self, path):
        p = pathlib.Path(path)
        if p.is_dir():
            self.files = sorted(f for f in p.iterdir() if f.suffix.lower() in EXTENSIONS)
        elif p.is_file():
            self.files = [p]
        self.results, self.index = {}, -1
        self.log(f"{len(self.files)} picture(s) in {p}\n")
        self.go(1)

    def chooseFolder(self):
        d = filedialog.askdirectory(initialdir=str(HERE / "knuckle_images"))
        if d:
            self.load(d)

    def choosePicture(self):
        f = filedialog.askopenfilename(filetypes=[("pictures", "*.jpg *.jpeg *.png *.bmp")])
        if f:
            self.load(f)

    def go(self, step):
        if not self.files:
            return
        self.index = max(0, min(len(self.files) - 1, self.index + step))
        self.check()

    def runAll(self):
        if not self.files:
            return
        self.running, self.index, self.results = True, -1, {}
        self.text.delete("1.0", "end")
        self.nextInRun()

    def nextInRun(self):
        if not self.running:
            return
        if self.index >= len(self.files) - 1:
            self.running = False
            self.summary()
            return
        self.go(1)
        self.root.after(int(max(0.05, self.seconds.get()) * 1000), self.nextInRun)

    def stop(self):
        self.running = False
        self.summary()

    def rerun(self):
        if 0 <= self.index < len(self.files):
            self.check()

    # ------------------------------------------------------------------ the check
    def applySwitches(self):
        K = self.K
        K.ARM_NEGATIVE = bool(self.negative.get())
        K.ARM_OTSU_FALLBACK = bool(self.fallback.get())
        try:
            K.LOWER_AREA = (K.LOWER_AREA[0], int(self.areaMax.get()))
        except (tk.TclError, ValueError):
            pass

    def check(self):
        self.applySwitches()
        f = self.files[self.index]
        img = cv2.imread(str(f))
        if img is None:
            self.log(f"{f.name}: cannot be read\n")
            return
        img = cv2.resize(img, (1280, 720))
        t0 = time.monotonic()
        r = self.locator.locate(img)
        secs = time.monotonic() - t0
        exp = expectedSide(f.name)
        self.results[f.name] = (exp, r.get("side"))
        self.show(img, r)
        self.status.set(f"{self.index + 1} / {len(self.files)}  {f.name}  -  side {r.get('side') or '-'}, "
                        f"type {r.get('type') or '-'}" + (f", expected {exp}" if exp else "") + f"  -  {secs:.2f} s")
        self.report(f.name, r, exp, secs)

    def show(self, img, r):
        K = self.K
        out = img.copy()
        rule = K.lowerArmRule()
        arms = r.get("arms") or {}
        anyArm = next(iter(arms.values()), None)
        sx = sy = None
        if anyArm:
            name = next(iter(arms))
            p0, a0 = anyArm["positives"][0], K.armPoints()[name][0]
            sx, sy = p0[0] - a0[0], p0[1] - a0[1]
        if sy is not None:
            band = out.copy()
            cv2.rectangle(band, (0, int(sy + rule["top_dy"][0])), (1279, int(sy + rule["top_dy"][1])), (0, 220, 255), -1)
            out = cv2.addWeighted(band, 0.18, out, 0.82, 0)
            yr = int(sy + rule["reach"])
            for x in range(0, 1280, 24):
                cv2.line(out, (x, yr), (x + 12, yr), (255, 255, 255), 2)
            cv2.drawMarker(out, (int(sx), int(sy)), (255, 255, 255), cv2.MARKER_CROSS, 24, 2)
        for name, d in arms.items():
            fb = d.get("fallback") or {}
            if fb.get("maskBefore") is not None:
                outline(out, fb["maskBefore"], (0, 140, 255), 2)
            outline(out, d["mask"], (0, 200, 0) if d["is_arm"] else (0, 0, 255), 3)
        colours = {"ARM_L": (255, 120, 0), "ARM_R": (0, 0, 255)}
        for name, d in arms.items():
            for x, y in d["positives"]:
                cv2.circle(out, (int(x), int(y)), 7, (0, 0, 0), -1)
                cv2.circle(out, (int(x), int(y)), 5, colours[name], -1)
        negatives = next(iter(arms.values()))["negatives"] if arms else []
        for x, y in negatives:
            cv2.drawMarker(out, (int(x), int(y)), (255, 255, 255), cv2.MARKER_TILTED_CROSS, 18, 5)
            cv2.drawMarker(out, (int(x), int(y)), (0, 0, 0), cv2.MARKER_TILTED_CROSS, 16, 2)
        for x, y in (r.get("pins") or ()):
            cv2.circle(out, (int(x), int(y)), 9, (255, 255, 0), 2)
        small = cv2.resize(out, (int(1280 * VIEW_SCALE), int(720 * VIEW_SCALE)))
        self.photo = ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(small, cv2.COLOR_BGR2RGB)))
        self.view.configure(image=self.photo)

    def report(self, name, r, exp, secs):
        K = self.K
        rule = K.lowerArmRule()
        arms = r.get("arms") or {}
        lines = [f"=== {name}: side {r.get('side') or '-'}" + (f" (expected {exp}"
                 + (", MATCH)" if r.get("side") == exp else ", DIFFERENT)") if exp else "")
                 + f", type {r.get('type') or '-'}, {secs:.2f} s; negative prompts {'on' if K.ARM_NEGATIVE else 'off'}, "
                 f"Otsu fallback {'on' if K.ARM_OTSU_FALLBACK else 'off'}, area {rule['area'][0]} - {rule['area'][1]}"]
        sy = None
        if arms:
            nm = next(iter(arms))
            sy = arms[nm]["positives"][0][1] - K.armPoints()[nm][0][1]
        for nm in ("ARM_L", "ARM_R"):
            d = arms.get(nm)
            if d is None:
                lines.append(f"  {nm}: no mask")
                continue
            fb = d.get("fallback") or {}
            top, bottom = d["bbox"][1] - sy, d["bbox"][1] + d["bbox"][3] - sy
            lines.append(f"  {nm}: {'ARM' if d['is_arm'] else 'not an arm'} - grey {d['grey']:.1f}, area {d['area']}, "
                         f"rect fill {d['rect_fill']:.3f}, top {top:+.0f} / bottom {bottom:+.0f} px from the spindle")
            if fb.get("areaBefore") is not None:
                lines.append(f"      Otsu fallback: mask {fb['areaBefore']} px > {rule['area'][1]} -> threshold "
                             f"{fb.get('threshold')}, components under the 4 points {fb.get('labels')} -> "
                             + ("arm taken from the component" if fb.get("used") else "no single component, mask kept"))
            if not d["is_arm"]:
                lines.append("      misses: " + "; ".join(armReasons(d, rule, sy)))
        if r.get("notes"):
            lines.append("  notes: " + "; ".join(r["notes"]))
        self.log("\n".join(lines) + "\n")

    def summary(self):
        if not self.results:
            return
        sides = {}
        for exp, got in self.results.values():
            sides[got or "-"] = sides.get(got or "-", 0) + 1
        diff = [n for n, (exp, got) in self.results.items() if exp and got != exp]
        self.log(f"\nSUMMARY {len(self.results)} picture(s): " + ", ".join(f"{k} {v}" for k, v in sorted(sides.items()))
                 + f"; side different from the file name: {len(diff)}" + (f" {diff}" if diff else "") + "\n")

    def log(self, s):
        self.text.insert("end", s)
        self.text.see("end")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sam", default=None, help="MobileSAM weights for a plain predictor (default: ModelManager)")
    ap.add_argument("start", nargs="?", default=None, help="folder or picture to load at start")
    args = ap.parse_args()
    K, locator, note = makeLocator(args.sam)
    root = tk.Tk()
    ArmWindow(root, K, locator, note, args.start)
    root.mainloop()


if __name__ == "__main__":
    main()
