"""
Study_SplitPin_Steps_NoColour_v3 (CHANGES 418, Uddi 2026-12-09 19:17) - a new study of the split pin and washer picture.
The window is laid out as v2's (top: picture, model, side and step buttons; bottom: the text on the left 25 %, four
pictures on the right 75 %); the image processing after the washer is new.

  a) the washer's outer profile (the fitted scallop outline) and inner profile (today's inner circle) - exactly as in v2:
     v2's geometry() (holes, washer, outline with its window check and polar fit, ring's inner edge) and v2's inner edge
     ("longest bright run", d 12 - 16, drop 0.10; none -> ring's edge), the same functions and values
  b) the washer's centre = the centroid of the mask inside the outer profile; a circle of radius CIRCLE_R (60) round it
     cut out of the original picture
  c) Otsu in that circle, the threshold from the circle's pixels only
  d) a white copy of the original
  e) the Otsu picture through the washer mask (between the outer and the inner profile), laid on the white copy = Image A
  f) the mask from the outer profile outward to the circle's edge, applied to the Otsu picture, its pixels inverted
  g) that inverted picture laid on Image A = Image B
Every step is shown in the top-left picture (Next Step / Back / Run all / Reset); Image A, the inverted ring and Image B
also in the other three pictures once reached. No text or values on the pictures: they go to the text box on the left.

Run from the project root (laptop: GPU and the YOLO weights):
    python test\\machine2_dryrun\\Study_SplitPin_Steps_NoColour_v3.py [<folder>] [--side LH|RH|auto] [--model DOST] [--holes morphology]
    ... --auto      no window: every picture of the folder through every step, the values printed
"""
import pathlib
import sys
import threading
import time
import traceback

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import Study_SplitPin_Steps_NoColour_v2 as V2   # v2's geometry, inner edge values, set-up (imports Study_Washer_SAM)  # noqa: E402
S = V2.S
import cv2                                                                                     # noqa: E402
import numpy as np                                                                             # noqa: E402
from Study_Legs_Profile_UI import picturesIn                                                   # noqa: E402

CIRCLE_R = 60                    # b) the circle round the washer's centre, px
VIEW_HALF = 80                   # the pictures show the crop +- this round the washer's centre (the circle fits)
OUTER_COLOUR, INNER_COLOUR, CIRCLE_COLOUR, CENTRE_COLOUR = (0, 200, 0), (0, 220, 255), (255, 0, 0), (0, 0, 255)

STEPS = (
    ("a", "a) the washer's outer profile (green) and inner profile (yellow), as in v2"),
    ("mask", "a) the washer mask - between the outer and the inner profile (white)"),
    ("b", "b) the washer's centre (red) and the circle of radius %d round it (blue)" % CIRCLE_R),
    ("circle", "b) the circle cut out of the original (outside it white)"),
    ("c", "c) Otsu in the circle (threshold from the circle's pixels only)"),
    ("d", "d) a white copy of the original"),
    ("e", "e) Image A: the Otsu picture through the washer mask, on the white copy"),
    ("fmask", "f) the mask from the outer profile out to the circle's edge (white)"),
    ("f", "f) that mask on the Otsu picture, inverted (outside the mask white)"),
    ("g", "g) Image B: the inverted picture laid on Image A"),
)


def innerProfile(geo):
    """v2's inner edge with v2's default method ("longest bright run", d INNER_RUN_FROM - INNER_RUN_TO, drop
    INNER_RUN_MIN_DROP; else ring's edge) - the same code as v2's Window.compute, without the window."""
    geo["rInnerUsed"], geo["innerNote"] = geo["rInner"], "ring's inner edge"
    geo["innerCentre"] = geo["centroid"]
    rp = geo.get("runProfile") or {}
    if "runs" in rp:
        d0, d1 = sorted((int(V2.INNER_RUN_FROM), int(V2.INNER_RUN_TO)))
        ds, runs = rp["d"][d0:d1 + 1], rp["runs"][d0:d1 + 1]
        drops = runs[:-1] - runs[1:]
        prof = ", ".join(f"d {d} r {rp['rMax'] - d:.1f}: {v:.2f}" for d, v in zip(ds, runs))
        if len(drops) and drops.max() >= V2.INNER_RUN_MIN_DROP:
            k = int(np.argmax(drops))
            geo["rInnerUsed"] = float(rp["rMax"] - ds[k])
            geo["innerCentre"] = (rp["cx"], rp["cy"])
            geo["innerNote"] = (f"longest bright run: drop {drops[k]:.2f} from d {ds[k]} to d {ds[k + 1]} -> edge d {ds[k]} = "
                                f"r {geo['rInnerUsed']:.1f} round the scallops' centroid (outermost r {rp['rMax']:.1f}); {prof}")
        else:
            geo["innerNote"] = (f"longest bright run: no drop of {V2.INNER_RUN_MIN_DROP:.2f} between d {d0} and {d1} "
                                f"(largest {drops.max() if len(drops) else 0:.2f}); ring's edge r {geo['rInner']:.1f} kept; {prof}")
    return geo


def process(geo) -> dict:
    """Steps a) - g) on geo (v2's geometry() output with the inner edge). Every picture the size of the crop."""
    crop = geo["crop"]
    h, w = crop.shape[:2]
    grey = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    yy, xx = np.mgrid[0:h, 0:w]
    # a) the profiles
    pts = np.round(np.asarray(geo["outline"]["pts"], float)).astype(np.int32)
    insideOuter = np.zeros((h, w), np.uint8)
    cv2.fillPoly(insideOuter, [pts], 1)
    insideOuter = insideOuter > 0
    ic, rIn = geo["innerCentre"], float(geo["rInnerUsed"])
    insideInner = np.hypot(xx - ic[0], yy - ic[1]) < rIn
    washer = insideOuter & ~insideInner
    # b) the centre and the circle
    mo = cv2.moments(insideOuter.astype(np.uint8), binaryImage=True)
    cx, cy = mo["m10"] / mo["m00"], mo["m01"] / mo["m00"]
    circle = np.hypot(xx - cx, yy - cy) <= CIRCLE_R
    circleCut = np.full_like(crop, 255)
    circleCut[circle] = crop[circle]
    # c) Otsu, the threshold from the circle's pixels only
    vals = grey[circle].reshape(-1, 1)
    t, _ = cv2.threshold(vals, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    otsu = np.full((h, w), 255, np.uint8)
    otsu[circle] = np.where(grey[circle] > t, 255, 0).astype(np.uint8)
    # d) the white copy
    white = np.full((h, w), 255, np.uint8)
    # e) Image A
    imageA = white.copy()
    imageA[washer] = otsu[washer]
    # f) the mask from the outer profile out to the circle's edge; the Otsu picture through it, inverted
    ring = circle & ~insideOuter
    ringInv = np.full((h, w), 255, np.uint8)
    ringInv[ring] = 255 - otsu[ring]
    # g) Image B
    imageB = imageA.copy()
    imageB[ring] = ringInv[ring]
    clipped = int((insideOuter & ~circle).sum())       # washer pixels outside the circle (outer profile beyond r 60)
    return dict(insideOuter=insideOuter, insideInner=insideInner, washer=washer, centre=(cx, cy), circle=circle,
                circleCut=circleCut, otsuT=float(t), otsu=otsu, white=white, imageA=imageA, ring=ring, ringInv=ringInv,
                imageB=imageB, clipped=clipped,
                rOuter=np.hypot(pts[:, 0] - cx, pts[:, 1] - cy))


def _bgr(g):
    return cv2.cvtColor(g, cv2.COLOR_GRAY2BGR) if g.ndim == 2 else g.copy()


def _mask(m):
    return np.where(m, 255, 0).astype(np.uint8)


def view(geo, res, img):
    """The crop +- VIEW_HALF round the washer's centre (edges padded white)."""
    cx, cy = (int(round(v)) for v in res["centre"])
    img = _bgr(img)
    pad = VIEW_HALF + 2
    big = cv2.copyMakeBorder(img, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=(255, 255, 255))
    return big[cy + pad - VIEW_HALF:cy + pad + VIEW_HALF + 1, cx + pad - VIEW_HALF:cx + pad + VIEW_HALF + 1].copy()


def drawProfiles(geo, img, centre=None, circle=False):
    out = _bgr(img)
    cv2.polylines(out, [np.round(np.asarray(geo["outline"]["pts"], float)).astype(np.int32)], True, OUTER_COLOUR, 1, cv2.LINE_AA)
    ic = geo["innerCentre"]
    cv2.circle(out, (int(round(ic[0])), int(round(ic[1]))), int(round(geo["rInnerUsed"])), INNER_COLOUR, 1, cv2.LINE_AA)
    if centre is not None:
        c = (int(round(centre[0])), int(round(centre[1])))
        cv2.drawMarker(out, c, CENTRE_COLOUR, cv2.MARKER_CROSS, 9, 1)
        if circle:
            cv2.circle(out, c, CIRCLE_R, CIRCLE_COLOUR, 1, cv2.LINE_AA)
    return out


def stepPicture(geo, res, key):
    crop = geo["crop"]
    pics = {"a": lambda: drawProfiles(geo, crop),
            "mask": lambda: _mask(res["washer"]),
            "b": lambda: drawProfiles(geo, crop, res["centre"], circle=True),
            "circle": lambda: res["circleCut"],
            "c": lambda: res["otsu"],
            "d": lambda: res["white"],
            "e": lambda: res["imageA"],
            "fmask": lambda: _mask(res["ring"]),
            "f": lambda: res["ringInv"],
            "g": lambda: res["imageB"]}
    return view(geo, res, pics[key]())


def stepLines(geo, res, upto):
    keys = [k for k, _ in STEPS[:upto + 1]]
    cx, cy = res["centre"]
    lines = [f"{geo['name']} ({geo['label'] or '-'}), model {geo.get('model', '-')}",
             f"v2's geometry {geo.get('tLoad', 0):.2f} s; steps b) - g) {res.get('tSteps', 0) * 1000:.1f} ms"]
    for i, (k, title) in enumerate(STEPS[:upto + 1]):
        lines.append(f"{i + 1}. {title}")
        if k == "a":
            ro = np.hypot(np.asarray(geo["outline"]["pts"])[:, 0] - geo["cc"][0], np.asarray(geo["outline"]["pts"])[:, 1] - geo["cc"][1])
            lines.append(f"   outer profile: {len(geo['outline']['pts'])} points, r {ro.min():.1f} - {ro.max():.1f} round C "
                         f"({geo['cc'][0]:.1f}, {geo['cc'][1]:.1f}); scallop amplitude "
                         f"{(geo.get('outlineFit') or {}).get('scallop', float('nan')):.2f} px")
            lines.append(f"   inner profile: ({geo['innerCentre'][0]:.1f}, {geo['innerCentre'][1]:.1f}) r {geo['rInnerUsed']:.1f} - {geo['innerNote']}")
        elif k == "mask":
            lines.append(f"   washer mask {int(res['washer'].sum())} px (inside the outer profile {int(res['insideOuter'].sum())} px)")
        elif k == "b":
            lines.append(f"   centre ({cx:.1f}, {cy:.1f}) in the crop = ({cx + geo['x0']:.1f}, {cy + geo['y0']:.1f}) in the picture; "
                         f"outer profile r {res['rOuter'].min():.1f} - {res['rOuter'].max():.1f} round it; circle r {CIRCLE_R}: "
                         f"{int(res['circle'].sum())} px")
            if res["clipped"]:
                lines.append(f"   WARNING: {res['clipped']} px of the washer lie outside the circle (outer profile beyond r {CIRCLE_R})")
        elif k == "c":
            lines.append(f"   Otsu threshold {res['otsuT']:.0f} (from the circle's {int(res['circle'].sum())} px); "
                         f"black {int(((res['otsu'] == 0) & res['circle']).sum())} px, white {int(((res['otsu'] == 255) & res['circle']).sum())} px")
        elif k == "e":
            lines.append(f"   Image A: black {int((res['imageA'] == 0).sum())} px, all in the washer mask "
                         f"({100 * (res['imageA'] == 0).sum() / max(res['washer'].sum(), 1):.1f} % of it)")
        elif k == "fmask":
            lines.append(f"   ring mask {int(res['ring'].sum())} px (outer profile to r {CIRCLE_R})")
        elif k == "f":
            lines.append(f"   inverted: black (was white in Otsu) {int(((res['ringInv'] == 0) & res['ring']).sum())} px, "
                         f"white (was black) {int(((res['ringInv'] == 255) & res['ring']).sum())} px")
        elif k == "g":
            lines.append(f"   Image B: black {int((res['imageB'] == 0).sum())} px (washer {int(((res['imageB'] == 0) & res['washer']).sum())}, "
                         f"ring {int(((res['imageB'] == 0) & res['ring']).sum())})")
    return lines


def loadOne(path, label, model, models):
    t0 = time.perf_counter()
    geo = V2.geometry(path, label, model, models, im=cv2.imread(str(path)))
    geo["tLoad"], geo["model"] = time.perf_counter() - t0, model
    if geo.get("crop") is None or geo.get("outline") is None or geo.get("rInner") is None:
        return geo, None
    innerProfile(geo)
    t1 = time.perf_counter()
    res = process(geo)
    res["tSteps"] = time.perf_counter() - t1
    return geo, res


def runAuto(folder, model):
    items = picturesIn(folder)
    models = S.setUp()[:3]
    print(f"{len(items)} pictures in {folder}", flush=True)
    done = 0
    for p, lab in items:
        try:
            geo, res = loadOne(p, lab, model, models)
        except Exception as e:
            traceback.print_exc()
            print(f"{p.name}: exception {e}", flush=True)
            continue
        if res is None:
            print(f"{p.name} ({lab or '-'}): not processed - {geo.get('note')}", flush=True)
            continue
        done += 1
        print("\n".join(stepLines(geo, res, len(STEPS) - 1)) + "\n", flush=True)
    print(f"RESULT {done} of {len(items)} pictures through every step", flush=True)


def main():
    from PySide6.QtCore import Qt, QObject, Signal
    from PySide6.QtGui import QImage, QPixmap
    from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
                                   QMainWindow, QPlainTextEdit, QPushButton, QSizePolicy, QVBoxLayout, QWidget)

    class Picture(QLabel):
        """A picture that keeps its aspect when the panel is resized (as v2's)."""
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
            rgb = cv2.cvtColor(_bgr(self.bgr), cv2.COLOR_BGR2RGB)
            img = QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.strides[0], QImage.Format_RGB888).copy()
            self.setPixmap(QPixmap.fromImage(img).scaled(max(self.width(), 10), max(self.height(), 10), Qt.KeepAspectRatio,
                                                         Qt.FastTransformation))

        def resizeEvent(self, e):
            self._draw()
            super().resizeEvent(e)

    class Bridge(QObject):
        loaded = Signal(object)
        status = Signal(str)

    class Window(QMainWindow):
        def __init__(self, folder):
            super().__init__()
            self.setWindowTitle("Study_SplitPin_Steps_NoColour_v3 - washer, circle r %d, Otsu, Image A / Image B" % CIRCLE_R)
            self.items, self.geo, self.res, self.models, self.step, self.busy = [], None, None, None, -1, False
            self.runAllAfterLoad = False
            self.bridge = Bridge()
            self.bridge.loaded.connect(self.onLoaded)
            self.bridge.status.connect(lambda s: self.status.setText(s))
            central = QWidget()
            lay = QVBoxLayout(central)
            row = QHBoxLayout()
            fb = QPushButton("Folder...")
            fb.clicked.connect(self.chooseFolder)
            self.pictureBox = QComboBox()
            self.pictureBox.setMinimumWidth(320)
            self.pictureBox.currentIndexChanged.connect(lambda i: self.load())
            prev, nxt = QPushButton("< Picture"), QPushButton("Picture >")
            prev.clicked.connect(lambda: self.pictureBox.setCurrentIndex(max(self.pictureBox.currentIndex() - 1, 0)))
            nxt.clicked.connect(lambda: self.pictureBox.setCurrentIndex(min(self.pictureBox.currentIndex() + 1, self.pictureBox.count() - 1)))
            self.model = QComboBox()
            self.model.addItems(["DOST", "DOSTPLUS"])
            self.model.setCurrentText(S.arg("--model", "DOST").upper())
            self.model.currentIndexChanged.connect(lambda i: self.load())
            self.side = QComboBox()
            self.side.addItems(["LH", "RH", "auto"])
            self.side.setCurrentText(V2.PIN_SIDE["side"])
            self.side.currentTextChanged.connect(lambda t: (V2.PIN_SIDE.update(side=t), self.load()))
            self.nextButton, back, runAll, reset = QPushButton("Next Step"), QPushButton("Back"), QPushButton("Run all"), QPushButton("Reset")
            self.nextButton.clicked.connect(lambda: self.goto(self.step + 1))
            back.clicked.connect(lambda: self.goto(self.step - 1))
            runAll.clicked.connect(lambda: self.goto(len(STEPS) - 1))
            reset.clicked.connect(lambda: self.goto(0))
            self.nextRunAll = QPushButton("Load next Picture and Run all")
            self.nextRunAll.clicked.connect(self.loadNextRunAll)
            self.stepLabel = QLabel("")
            for wdg in (fb, self.pictureBox, prev, nxt, self.nextRunAll, QLabel("Model"), self.model, QLabel("Side"), self.side,
                        self.nextButton, back, runAll, reset, self.stepLabel):
                row.addWidget(wdg)
            row.addStretch(1)
            lay.addLayout(row)
            mid = QFrame()
            grid = QGridLayout(mid)
            grid.setContentsMargins(0, 0, 0, 0)
            self.pics = [Picture(t) for t in ("Steps", "Image A", "f) the ring, inverted", "Image B")]
            self.captions = []
            for i, pic in enumerate(self.pics):
                box = QWidget()
                bl = QVBoxLayout(box)
                bl.setContentsMargins(0, 0, 0, 0)
                bl.setSpacing(2)
                cap = QLabel(pic.toolTip())
                cap.setStyleSheet("QLabel { font-weight: bold; }")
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
            left = QWidget()
            ll = QVBoxLayout(left)
            ll.setContentsMargins(0, 0, 0, 0)
            ll.addWidget(self.text, 1)
            ll.addWidget(self.status)
            lower = QWidget()
            lw = QHBoxLayout(lower)
            lw.setContentsMargins(0, 0, 0, 0)
            lw.addWidget(left, 25)
            lw.addWidget(mid, 75)
            lay.addWidget(lower, 1)
            self.setCentralWidget(central)
            if folder:
                self.setFolder(pathlib.Path(folder))

        def chooseFolder(self):
            chosen = QFileDialog.getExistingDirectory(self, "Folder of split pin pictures", str(HERE))
            if chosen:
                self.setFolder(pathlib.Path(chosen))

        def setFolder(self, folder):
            self.items = picturesIn(folder)
            self.pictureBox.blockSignals(True)
            self.pictureBox.clear()
            self.pictureBox.addItems([f"{lab or '-'}  {p.name}" for p, lab in self.items])
            self.pictureBox.blockSignals(False)
            self.status.setText(f"{len(self.items)} pictures in {folder}")
            if self.items:
                self.load()

        def load(self):
            i = self.pictureBox.currentIndex()
            if self.busy or not (0 <= i < len(self.items)):
                return
            self.busy = True
            self.nextButton.setEnabled(False)
            p, lab = self.items[i]
            self.status.setText(f"{p.name}: holes, washer, outline, inner edge ...")
            threading.Thread(target=self._load, args=(p, lab, self.model.currentText()), daemon=True).start()

        def _load(self, p, lab, model):
            try:
                if self.models is None:
                    self.bridge.status.emit("Loading the hole finder and MobileSAM ...")
                    self.models = S.setUp()[:3]
                self.bridge.loaded.emit(loadOne(p, lab, model, self.models))
            except Exception as e:
                traceback.print_exc()
                self.bridge.loaded.emit((dict(name=p.name, label=lab, im=None, note=f"exception: {e}"), None))

        def onLoaded(self, out):
            self.busy = False
            self.nextButton.setEnabled(True)
            self.geo, self.res = out
            self.status.setText(f"{self.geo['name']} ({self.geo['label'] or '-'}) {self.geo.get('note', '')}")
            if self.res is None:
                for pic in self.pics:
                    pic.show_(None)
                im = self.geo.get("im")
                self.pics[0].show_(None if im is None else np.ascontiguousarray(im))
                self.text.setPlainText(f"{self.geo['name']}: not processed - {self.geo.get('note')}")
                self.stepLabel.setText("")
                return
            if self.runAllAfterLoad:
                self.runAllAfterLoad = False
                self.goto(len(STEPS) - 1)
            else:
                self.goto(0)

        def loadNextRunAll(self):
            i = self.pictureBox.currentIndex()
            if self.busy or i + 1 >= self.pictureBox.count():
                self.status.setText("last picture" if i + 1 >= self.pictureBox.count() else "still loading")
                return
            self.runAllAfterLoad = True
            self.pictureBox.setCurrentIndex(i + 1)

        def goto(self, step):
            if self.res is None:
                return
            self.step = max(0, min(step, len(STEPS) - 1))
            key, title = STEPS[self.step]
            self.pics[0].show_(stepPicture(self.geo, self.res, key))
            self.captions[0].setText(f"Step {self.step + 1} of {len(STEPS)}: {title}")
            reached = {k for k, _ in STEPS[:self.step + 1]}
            for pic, k in ((self.pics[1], "e"), (self.pics[2], "f"), (self.pics[3], "g")):
                pic.show_(stepPicture(self.geo, self.res, k) if k in reached else None)
            self.stepLabel.setText(f"step {self.step + 1} / {len(STEPS)}")
            self.text.setPlainText("\n".join(stepLines(self.geo, self.res, self.step)))

    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    try:
        from frontend.QtMessages import installQtMessageHandler
        installQtMessageHandler()
    except Exception:
        pass
    flagsWithValue = {S.arg(f) for f in ("--model", "--holes", "--sam", "--marker", "--side")}
    folder = next((a for a in sys.argv[1:] if not a.startswith("--") and a not in flagsWithValue), None)
    w = Window(folder or str(HERE / "splitpin_images"))
    w.resize(1600, 1000)
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    side = (S.arg("--side") or "auto").upper()
    V2.PIN_SIDE["side"] = "auto" if side not in ("LH", "RH") else side
    if "--auto" in sys.argv:
        flagsWithValue = {S.arg(f) for f in ("--model", "--holes", "--sam", "--marker", "--side")}
        folder = next((a for a in sys.argv[1:] if not a.startswith("--") and a not in flagsWithValue), None)
        runAuto(pathlib.Path(folder) if folder else HERE / "splitpin_images", S.arg("--model", "DOST").upper())
    else:
        main()
