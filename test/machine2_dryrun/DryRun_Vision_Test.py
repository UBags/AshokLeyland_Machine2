"""
DryRun_Vision_Test - Machine Settings -> Test each Vision Check (CHANGES 416): the vision test window
(frontend/TestImagesFE.py) and its own camera server (camera/TestImagesCameraServer.py).

  T1  utils.RedisUtils: the request (check / reset / stop, state, QR code, job) and the answers (status; result with
      both pictures as PNG, reason, details, check time) read back as sent, each message deleted once read; both streams
      in applicationQueues (cleared at start)
  T2  the camera server's picture path is shared, not copied: takeThreePictures / resizePicturesForState are what
      TakePictures / ConverterScalerAndProcessor call; three frames after the request, each resized to the state's target
  T3  the test server's logic (VisionTestServer, stand-in camera and worker - no models): no QR code -> refused; the
      earlier tests a check cannot do without (top bearing <- hub; nut / washer <- hub + top bearing OK; cap <- hub, top
      bearing, nut / washer) -> "run first: ..." and no picture taken, no worker job; done -> the check runs with the
      six resized pictures and the QR code in the vision state; fallbacks named in the details (knuckle frame, hub
      centre, bearing ring); a new QR code or a reset drops the earlier results; knuckle retake keeps the rest; camera
      not connected / stalled stream -> NOT OK with the reason; the production QR code queue is never read; no state
      file, no trial pictures
  T4  the server loop through Redis: requests in, answers out, status ready / camera, stop ends it; it stops by itself
      when the process that started it is gone
  T5  the window (PySide6, offscreen) with an in-process server: the check list and its prerequisites line, the button
      only when ready, the result (OK / NOT OK, picture, details), "New component", closing sends stop
  T6  the real thing: the window starts the server in its own process (spawn), which reports ready (here with problems:
      no YOLO weights in the sandbox, no camera) and stops when the window closes
  T7  the frontend: the menu item "Test each Vision Check" in Machine Settings, the password key, the window opened
      only with the right password

Needs Redis on localhost:6379; T2 / T3 / T4 / T6 import the camera server (torch, mobile_sam, ultralytics); T5 / T6 / T7
PySide6. Run from the project root:   python test/machine2_dryrun/DryRun_Vision_Test.py   (T6 takes a minute or two)
"""
import os
import pathlib
import sys
import threading
import time
import traceback
import types

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
os.environ["COSTHETA_PLC_VENDOR"] = "siemens" if HERE.name.startswith("machine2") else "allenbradley"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform != "win32":
    sys.modules.setdefault("winsound", types.SimpleNamespace(PlaySound=lambda *a, **k: None, SND_FILENAME=0,
                                                             SND_ASYNC=0, SND_NODEFAULT=0, Beep=lambda *a: None))

import numpy as np

RESULTS = []


def check(name, condition, detail=None):
    RESULTS.append((name, bool(condition)))
    print(f"{'PASS' if condition else 'FAIL'}  {name}" + (f"   [{detail}]" if detail is not None else ""), flush=True)


def section(title):
    print(f"\n=== {title} ===", flush=True)


def waitFor(predicate, secs, step=0.05):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(step)
    return predicate()


from redis import Redis
from Configuration import CosThetaConfigurator
config = CosThetaConfigurator.getInstance()
r = Redis(config.getRedisHost(), config.getRedisPort())
import utils.RedisUtils as R
from statemachine.StateMachine import MachineState as MS

KNUCKLE = MS.READ_TAKE_PICTURE_FOR_CHECKING_KNUCKLE
HUB = MS.READ_TAKE_PICTURE_FOR_CHECKING_HUB_AND_BOTTOM_BEARING
TOP = MS.READ_TAKE_PICTURE_FOR_CHECKING_TOP_BEARING
NUT = MS.READ_TAKE_PICTURE_FOR_CHECKING_NUT_AND_PLATEWASHER
BUNG13 = MS.READ_TAKE_PICTURE_FOR_CHECKING_BUNG_FOR_COMPONENT_PRESS
SPLIT = MS.READ_TAKE_PICTURE_FOR_CHECKING_SPLITPIN_AND_WASHER
CAP = MS.READ_TAKE_PICTURE_FOR_CHECKING_CAP


def clearStreams():
    for q in (R.visiontestrequestq, R.visiontestresultq):
        r.delete(q)


def picture(value, w=1920, h=1080):
    img = np.full((h, w, 3), value, np.uint8)
    img[10:60, 10:60] = (0, 0, 255)
    return img


def main():
    """Everything runs here: a process spawned by T6 re-imports this file (multiprocessing "spawn") and must not
    run the tests again."""
    # ------------------------------------------------------------------------------------------------------------- T1
    section("T1 Redis messages")
    try:
        clearStreams()
        R.sendVisionTestRequestFromFEServerToTestCameraServer(r, R.VISION_TEST_CHECK, int(HUB), "QR1", "job1")
        got = R.readVisionTestRequestInTestCameraServer(r, block=200)
        check("T1 request read back as sent", got == ("check", int(HUB), "QR1", "job1"), got)
        check("T1 ... and deleted once read", R.readVisionTestRequestInTestCameraServer(r, block=None) is None)
        R.sendVisionTestStatusFromTestCameraServerToFEServer(r, "ready", "no YOLO", True)
        st = R.readVisionTestAnswerInFEServer(r, block=200)
        check("T1 status read back", st == {"kind": "status", "status": "ready", "text": "no YOLO", "camera": True}, st)
        proc, orig = picture(50, 320, 200), picture(200, 320, 200)
        R.sendVisionTestResultFromTestCameraServerToFEServer(r, "job2", int(TOP), R.ok, proc, orig, "why", "a\nb", 1.25)
        res = R.readVisionTestAnswerInFEServer(r, block=200)
        check("T1 result read back: job, state, result, reason, details, secs",
              (res["job"], res["state"], res["result"], res["reason"], res["details"], res["secs"]) ==
              ("job2", int(TOP), R.ok, "why", "a\nb", 1.25), {k: v for k, v in res.items() if k not in ("processed", "original")})
        check("T1 ... both pictures pixel-identical (PNG)", np.array_equal(res["processed"], proc) and np.array_equal(res["original"], orig))
        R.sendVisionTestResultFromTestCameraServerToFEServer(r, "job3", int(TOP), R.notok)
        res = R.readVisionTestAnswerInFEServer(r, block=200)
        check("T1 result without pictures -> None for both", res["processed"] is None and res["original"] is None)
        check("T1 both streams in applicationQueues (cleared at start)",
              R.visiontestrequestq in R.applicationQueues() and R.visiontestresultq in R.applicationQueues())
    except Exception:
        check("T1 crashed", False, traceback.format_exc())


    # ------------------------------------------------------------------------------------------------------------- T2 / T3
    try:
        import camera.CameraProcessorServer as cps
        import camera.TestImagesCameraServer as TS
        CAMERA_SERVER = True
    except Exception as e:
        CAMERA_SERVER = False
        print(f"  SKIPPED  T2 - T4, T6: the camera server cannot be imported here ({type(e).__name__}: {e})", flush=True)


    class FakeCamera:
        def __init__(self, connected=True, stall=False):
            self.connected, self.stall, self.calls, self.stopped = connected, stall, 0, False
            self.n = 0

        def getFrameAfter(self, after, maxWait):
            self.calls += 1
            if self.stall:
                return False, None, 0.0
            self.n += 1
            return True, picture((20 * self.n) % 256), max(after, time.monotonic()) + 0.001

        def stop(self):
            self.stopped = True


    class FakeWorker:
        """Stands in for VisionCheckWorker: records the job, sets what the real checks set in the vision state."""
        def __init__(self, okFor=()):
            self.jobs, self.okFor, self._problems, self.lastCheckSecs, self.stopped = [], set(okFor), [], 0.42, False

        def waitUntilReady(self, timeout):
            return True

        def assess(self, state, images, timeout):
            IP = cps.ImageProcessor
            self.jobs.append({"state": state, "images": images, "qr": IP.currentComponentQRCodeValue,
                              "model": IP.currentModelName, "fetch": IP.fetchQRCodeInChecks})
            ok = state in self.okFor
            key = {KNUCKLE: R.knucklePictureKeyString, HUB: R.hubAndBottomBearingPictureKeyString,
                   TOP: R.topBearingPictureKeyString, NUT: R.nutAndPlateWasherPictureKeyString,
                   CAP: R.capPictureKeyString}.get(state)
            if key:
                IP.currentPictures[key] = images[0]
            if state == HUB:
                IP.hubCentre = {"center": (640, 360)} if ok else None
            if state == TOP:
                IP.saveBearingProfile({"center": (640, 360), "inner_radius": 50, "outer_radius": 80} if ok else None)
            if state == KNUCKLE:
                IP.setVisionFrame({"spindle": (600, 300)} if ok else None)
            return ok, images[0], images[0], None

        def stop(self):
            self.stopped = True


    class Captured:
        def __init__(self):
            self.answers = []

        def __call__(self, redisConnection, jobId, state, result, processedImage=None, originalImage=None, reason="",
                     details="", checkSecs=-1.0):
            self.answers.append({"job": jobId, "state": state, "result": result, "processed": processedImage,
                                 "reason": reason, "details": details, "secs": checkSecs})
            return True


    if CAMERA_SERVER:
        section("T2 the camera server's picture path, shared")
        try:
            import inspect
            check("T2 TakePictures.processItem calls takeThreePictures",
                  "takeThreePictures(self.camera" in inspect.getsource(cps.TakePictures.processItem))
            check("T2 ConverterScalerAndProcessor.processItem calls resizePicturesForState",
                  "resizePicturesForState(currentMachineState" in inspect.getsource(cps.ConverterScalerAndProcessor.processItem))
            cam = FakeCamera()
            f, s, t, stalled = cps.takeThreePictures(cam, 0.01, 1.0)
            check("T2 three frames after the request, none stalled", cam.calls == 3 and not stalled and
                  all(p is not None for p in (f, s, t)) and len({int(p[100, 100, 0]) for p in (f, s, t)}) == 3)
            f2, s2, t2, stalled2 = cps.takeThreePictures(FakeCamera(stall=True), 0.0, 0.05)
            check("T2 stalled stream -> all three named, no picture", stalled2 == ["first", "second", "third"]
                  and f2 is None and s2 is None and t2 is None, stalled2)
            six = cps.resizePicturesForState(TOP, f, s, t)
            w, h = config.getTargetWidthAndHeight(int(TOP))
            check(f"T2 six pictures (each twice), resized to the state's target {w} x {h}",
                  len(six) == 6 and six[0] is six[1] and all(p.shape[:2] == (h, w) for p in six), [p.shape for p in six])
        except Exception:
            check("T2 crashed", False, traceback.format_exc())

        section("T3 the test server's logic (stand-in camera and worker)")
        try:
            from utils.VisionTestChecks import componentChoices, testQRCode
            choices = dict(componentChoices())
            prefix = choices.get("DOST - LHS - 2.0T") or next(iter(choices.values()))
            QR, QR2 = testQRCode(prefix), testQRCode(prefix) + "B"
            r.delete(R.qrcode2cameraq)
            R.sendData(r, {"probe": "1"}, queueName=R.qrcode2cameraq, aProducer="dryrun")      # production's QR queue
            cam, worker = FakeCamera(), FakeWorker(okFor={HUB, TOP, NUT, KNUCKLE})
            server = TS.VisionTestServer(parentPid=None, camera=cam, worker=worker)
            captured = Captured()
            TS_answer = R.sendVisionTestResultFromTestCameraServerToFEServer
            R.sendVisionTestResultFromTestCameraServerToFEServer = captured
            IP = cps.ImageProcessor
            check("T3 the QR code queue is never read by the checks, no state file, no trial pictures",
                  IP.fetchQRCodeInChecks is False and IP.stateFile is None and IP.saveTrialPictures is False)

            def run(state, qr=QR):
                n = len(captured.answers)
                server.handleCheck(int(state), qr, f"j{n}")
                return captured.answers[-1]

            a = run(HUB, "")
            check("T3 no QR code -> NOT OK, nothing run", a["result"] == R.notok and "no QR code" in a["reason"]
                  and not worker.jobs, a["reason"])
            calls = cam.calls
            a = run(TOP)
            check("T3 top bearing before the hub test -> 'run first: Hub and bottom bearing', no picture, no job",
                  a["result"] == R.notok and a["reason"] == "run first: Hub and bottom bearing" and cam.calls == calls
                  and not worker.jobs, a["reason"])
            a = run(CAP)
            check("T3 cap before anything -> all three named", a["reason"] ==
                  "run first: Hub and bottom bearing; Top bearing; Nut and plate washer", a["reason"])
            a = run(SPLIT)
            check("T3 split pin before the hub test -> 'run first: Hub and bottom bearing with an OK result' (CHANGES 459: its "
                  "disc on the hub centre), no job", a["result"] == R.notok and not worker.jobs and a["reason"] ==
                  "run first: Hub and bottom bearing with an OK result (its hub centre is needed)", a["reason"])
            a = run(HUB)
            job = worker.jobs[-1]
            w, h = config.getTargetWidthAndHeight(int(HUB))
            check("T3 hub test runs: one job, six pictures at the target size, the QR code and model in the vision state",
                  a["result"] == R.ok and job["state"] == HUB and len(job["images"]) == 6
                  and all(p.shape[:2] == (h, w) for p in job["images"]) and job["qr"] == QR and job["model"] == "DOST",
                  (job["qr"], job["model"]))
            check("T3 ... details: QR code, knuckle frame fallback, the check time; secs = the worker's check time",
                  "knuckle frame: none" in a["details"] and "check 0.42 s in the worker" in a["details"] and a["secs"] == 0.42,
                  a["details"])
            worker.okFor.discard(TOP)
            a = run(TOP)
            check("T3 top bearing after the hub test runs (NOT OK here)", a["result"] == R.notok and worker.jobs[-1]["state"] == TOP)
            a = run(NUT)
            check("T3 nut / washer after a top bearing NOT OK -> needs the top bearing test OK (its ring)",
                  a["result"] == R.notok and "Top bearing with an OK result" in a["reason"] and worker.jobs[-1]["state"] == TOP,
                  a["reason"])
            worker.okFor.add(TOP)
            run(TOP)
            a = run(NUT)
            check("T3 nut / washer after the top bearing OK runs", a["result"] == R.ok and worker.jobs[-1]["state"] == NUT)
            a = run(CAP)
            check("T3 cap after hub, top bearing and nut / washer runs; hub centre from the hub test in the details",
                  worker.jobs[-1]["state"] == CAP and "hub centre: from the Hub and bottom bearing test" in a["details"],
                  a["details"])
            a = run(BUNG13)
            check("T3 bung (component press) needs nothing: runs, bearing ring from the top bearing test",
                  worker.jobs[-1]["state"] == BUNG13 and "bearing ring: from the Top bearing test" in a["details"])
            a = run(SPLIT)
            check("T3 split pin after the hub test OK: runs, hub centre from the hub test; the Machine Settings switch is not "
                  "applied (both said in the details)", worker.jobs[-1]["state"] == SPLIT and "switch of this check is not "
                  "applied" in a["details"] and "hub centre: from the Hub and bottom bearing test" in a["details"], a["details"])
            a = run(KNUCKLE)
            check("T3 knuckle (a retake): the hub picture kept, the knuckle frame built again",
                  IP.currentPictures[R.hubAndBottomBearingPictureKeyString] is not None and IP.visionFrame is not None)
            a = run(HUB)
            check("T3 after the knuckle test: knuckle frame from the Knuckle test", "knuckle frame: from the Knuckle test" in a["details"])
            a = run(TOP, QR2)
            check("T3 a new QR code drops the earlier results: top bearing refused again, said in the details",
                  a["reason"] == "run first: Hub and bottom bearing" and IP.currentComponentQRCodeValue == QR2, a["reason"])
            run(HUB, QR2)
            server.newComponent(None)
            a = run(TOP, QR2)
            check("T3 reset (new component) drops them too", a["reason"] == "run first: Hub and bottom bearing", a["reason"])
            cam.connected = False
            a = run(HUB, QR2)
            check("T3 camera not connected -> NOT OK with the reason, no job", a["reason"].startswith("camera not connected"), a["reason"])
            cam.connected, cam.stall = True, True
            jobs = len(worker.jobs)
            a = run(HUB, QR2)
            check("T3 stalled stream -> NOT OK 'camera stream stalled', no job", a["reason"].startswith("camera stream stalled")
                  and len(worker.jobs) == jobs, a["reason"])
            cam.stall = False
            check("T3 the production QR code queue still holds its message", r.xlen(R.qrcode2cameraq) == 1)
            R.sendVisionTestResultFromTestCameraServerToFEServer = TS_answer
            r.delete(R.qrcode2cameraq)
        except Exception:
            check("T3 crashed", False, traceback.format_exc())

        section("T4 the server loop through Redis")
        try:
            clearStreams()
            cam, worker = FakeCamera(), FakeWorker(okFor={HUB})
            server = TS.VisionTestServer(parentPid=None, camera=cam, worker=worker)
            server.start()
            loop = threading.Thread(target=server.serveForever, daemon=True)
            loop.start()
            answers = []

            def collect(kind=None, status=None, secs=5):
                end = time.monotonic() + secs
                while time.monotonic() < end:
                    a = R.readVisionTestAnswerInFEServer(r, block=100)
                    if a is None:
                        continue
                    answers.append(a)
                    if (kind is None or a["kind"] == kind) and (status is None or a.get("status") == status):
                        return a
                return None

            st = collect("status", "ready")
            check("T4 status ready (no problems, camera connected)", st is not None and st["text"] == "" and st["camera"], st)
            R.sendVisionTestRequestFromFEServerToTestCameraServer(r, R.VISION_TEST_CHECK, int(HUB), "7204838$400112VA1D$X", "jobA")
            res = collect("result")
            check("T4 check request -> its result (job, OK, pictures)", res is not None and res["job"] == "jobA"
                  and res["result"] == R.ok and res["processed"] is not None, res and {k: res[k] for k in ("job", "result", "reason")})
            R.sendVisionTestRequestFromFEServerToTestCameraServer(r, R.VISION_TEST_RESET)
            st = collect("status", "reset")
            check("T4 reset -> status reset, earlier results dropped",
                  st is not None and cps.ImageProcessor.currentPictures[R.hubAndBottomBearingPictureKeyString] is None)
            cam.connected = False
            st = collect("status", "camera")
            check("T4 camera lost -> status camera 'not connected'", st is not None and st["camera"] is False, st)
            R.sendVisionTestRequestFromFEServerToTestCameraServer(r, R.VISION_TEST_STOP)
            loop.join(5)
            st = collect("status", "stopped", 3)
            check("T4 stop -> loop ends, camera and worker stopped, status stopped",
                  not loop.is_alive() and cam.stopped and worker.stopped and st is not None)
            import subprocess
            dead = subprocess.Popen([sys.executable, "-c", "pass"]); dead.wait()
            server = TS.VisionTestServer(parentPid=dead.pid, camera=FakeCamera(), worker=FakeWorker())
            loop = threading.Thread(target=server.serveForever, daemon=True)
            loop.start()
            loop.join(5)
            check("T4 the process that started it is gone -> the server stops by itself", not loop.is_alive() and server.stopped)
        except Exception:
            check("T4 crashed", False, traceback.format_exc())


    # ------------------------------------------------------------------------------------------------------------- T5
    section("T5 the window (offscreen) with an in-process server")
    try:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication(sys.argv)
        from frontend.TestImagesFE import TestImagesFE
        from utils.VisionTestChecks import VISION_TEST_CHECKS, prerequisitesText
        clearStreams()
        win = TestImagesFE(redisConnection=r, startServer=False)
        win.show()
        app.processEvents()
        check("T5 nine checks in the machine's order", [win.checkBox.itemData(i) for i in range(win.checkBox.count())]
              == [int(s) for s, _ in VISION_TEST_CHECKS])
        check("T5 components from the QR code patterns + 'Other'", win.componentBox.count() >= 2
              and win.componentBox.itemText(win.componentBox.count() - 1).startswith("Other"))
        check("T5 the button is disabled until the server is ready", not win.takeButton.isEnabled())
        win.checkBox.setCurrentIndex([win.checkBox.itemData(i) for i in range(win.checkBox.count())].index(int(NUT)))
        check("T5 the prerequisites line of the chosen check", win.prerequisitesLabel.text() == prerequisitesText(int(NUT))
              and "Needs first: Hub and bottom bearing, Top bearing" in win.prerequisitesLabel.text(), win.prerequisitesLabel.text())
        if CAMERA_SERVER:
            cam, worker = FakeCamera(), FakeWorker(okFor={HUB})
            server = TS.VisionTestServer(parentPid=None, camera=cam, worker=worker)
            server.start()
            loop = threading.Thread(target=server.serveForever, daemon=True)
            loop.start()

            def pump(pred, secs):
                end = time.monotonic() + secs
                while time.monotonic() < end and not pred():
                    app.processEvents(); time.sleep(0.02)
                return pred()

            check("T5 server ready -> the button enabled", pump(lambda: win.takeButton.isEnabled(), 10), win.statusLabel.text())
            win.checkBox.setCurrentIndex([win.checkBox.itemData(i) for i in range(win.checkBox.count())].index(int(HUB)))
            win.takePictureAndCheck()
            check("T5 while a check runs the button is disabled", not win.takeButton.isEnabled())
            check("T5 the result shown: OK, the picture, the details", pump(lambda: win.pendingJob is None, 10)
                  and win.resultLabel.text().endswith(": OK") and win.pictureLabel.pixmap() is not None
                  and not win.pictureLabel.pixmap().isNull() and "knuckle frame" in win.details.toPlainText(),
                  win.resultLabel.text())
            check("T5 'Tested for this component' lists it", "Hub and bottom bearing: OK" in win.doneLabel.text(), win.doneLabel.text())
            win.checkBox.setCurrentIndex([win.checkBox.itemData(i) for i in range(win.checkBox.count())].index(int(CAP)))
            win.takePictureAndCheck()
            pump(lambda: win.pendingJob is None, 10)
            check("T5 a check that needs earlier tests -> NOT OK with 'run first' (not counted as tested)",
                  win.resultLabel.text().endswith("NOT OK") and "run first: Top bearing; Nut and plate washer" in win.details.toPlainText()
                  and "Cap" not in win.doneLabel.text(), win.details.toPlainText()[-200:])
            qrBefore = win.currentQR
            time.sleep(1.1)
            win.newComponentButton.click()
            pump(lambda: cps.ImageProcessor.currentPictures[R.hubAndBottomBearingPictureKeyString] is None, 5)
            check("T5 'New component' -> a new QR code, the list emptied, the server reset",
                  win.currentQR != qrBefore and "nothing yet" in win.doneLabel.text()
                  and cps.ImageProcessor.currentPictures[R.hubAndBottomBearingPictureKeyString] is None)
            win.close()
            app.processEvents()
            loop.join(5)
            check("T5 closing the window sends stop: the server loop ends", not loop.is_alive() and server.stopped)
        else:
            win.close()
    except Exception:
        check("T5 crashed", False, traceback.format_exc())


    # ------------------------------------------------------------------------------------------------------------- T6
    section("T6 the real server in its own process")
    try:
        if not CAMERA_SERVER:
            print("  SKIPPED  T6 (no camera server here)", flush=True)
        else:
            from PySide6.QtWidgets import QApplication
            app = QApplication.instance() or QApplication(sys.argv)
            from frontend.TestImagesFE import TestImagesFE
            clearStreams()
            win = TestImagesFE(redisConnection=r, startServer=True)
            win.show()
            process = win.process
            end = time.monotonic() + 600
            while time.monotonic() < end and not win.serverReady and process.is_alive():
                app.processEvents(); time.sleep(0.1)
            check("T6 the server process reports ready", win.serverReady, win.statusLabel.text())
            print(f"       status: {win.statusLabel.text()}", flush=True)
            win.checkBox.setCurrentIndex(1)
            win.takePictureAndCheck()
            end = time.monotonic() + 120
            while time.monotonic() < end and win.pendingJob is not None:
                app.processEvents(); time.sleep(0.1)
            check("T6 a check gets an answer (here NOT OK: no camera in the sandbox)", win.pendingJob is None
                  and "NOT OK" in win.resultLabel.text(), win.details.toPlainText().splitlines()[-3:])
            import psutil
            kids = psutil.Process(process.pid).children(recursive=True)
            print(f"       server pid {process.pid}, its processes: {[(k.pid, k.name()) for k in kids]}", flush=True)
            check("T6 the server runs its own vision check worker (a child process)", len(kids) >= 1)
            win.close()
            app.processEvents()
            waitFor(lambda: process.exitcode is not None, 30, 0.1)   # the window's stop thread joins it too
            check("T6 closing the window stops the server process", process.exitcode is not None, process.exitcode)
            check("T6 ... it stopped by itself (exit code 0, not terminated)", process.exitcode == 0, process.exitcode)
            time.sleep(1)
            left = [k.pid for k in kids if k.is_running() and k.status() != psutil.STATUS_ZOMBIE]
            check("T6 ... and every process it started (the worker) is gone", not left, left)

            # closed while it is still starting (the plant's first try, 8 Dec 02:01): stops, nothing left over
            clearStreams()
            win = TestImagesFE(redisConnection=r, startServer=True)
            win.show()
            process = win.process
            kids = []
            end = time.monotonic() + 60
            while time.monotonic() < end and not kids:
                app.processEvents(); time.sleep(0.2)
                try:
                    kids = psutil.Process(process.pid).children(recursive=True)
                except Exception:
                    break
            check("T6 closed while starting: the worker had been started", len(kids) >= 1, win.statusLabel.text())
            win.close()
            app.processEvents()
            waitFor(lambda: process.exitcode is not None, 30, 0.1)   # the window's stop thread joins it too
            time.sleep(1)
            left = [k.pid for k in kids if k.is_running() and k.status() != psutil.STATUS_ZOMBIE]
            check("T6 closed while starting: the server process ended, exit code 0, no process left over",
                  process.exitcode == 0 and not left, (process.exitcode, left))
    except Exception:
        check("T6 crashed", False, traceback.format_exc())


    # ------------------------------------------------------------------------------------------------------------- T7
    section("T7 the frontend's menu item and password")
    try:
        src = (ROOT / "frontend" / "AshokLeylandFrontEnd.py").read_text(encoding="utf-8")
        check("T7 'Test each Vision Check' in the Machine Settings menu, opens openVisionTest",
              "QAction('Test each Vision Check'" in src and "vision_test_act.triggered.connect(self.openVisionTest)" in src
              and "machine_settings_menu.addAction(vision_test_act)" in src)
        check("T7 the password key frontend.vision.test.password = costheta@123 in the three properties files",
              all("frontend.vision.test.password=costheta@123" in (ROOT / f).read_text(encoding="utf-8") for f in
                  ("ApplicationConfiguration.properties", "ApplicationConfiguration.Machine1.properties",
                   "ApplicationConfiguration.Machine2.properties")) and config.getVisionTestPassword() == "costheta@123")
        import frontend.AshokLeylandFrontEnd as FEM
        opened = []

        class StubFE:
            username = "admin"
            visionTestWindow = None
            def _runDialog(self, dialog, *a, **k):
                return dialog(*a, **k)
        stub = StubFE()
        origPw, origErr = FEM.getJustPassword, FEM.showErrorMessage
        errors = []
        FEM.showErrorMessage = lambda text, **k: errors.append(text)
        import frontend.TestImagesFE as TIF
        origCls = TIF.TestImagesFE

        class FakeWindow:
            def __init__(self, *a, **k):
                opened.append(1)
                self.closed = types.SimpleNamespace(connect=lambda f: None)
            def show(self):
                pass
        TIF.TestImagesFE = FakeWindow
        stub._visionTestClosed = lambda: None
        for entered in (None, "wrong", "costheta@123"):
            FEM.getJustPassword = lambda textToShow=None, _e=entered: _e
            FEM.AshokLeylandFrontEnd.openVisionTest(stub)
        check("T7 cancelled -> nothing; wrong password -> error, not opened; right -> opened once",
              len(opened) == 1 and len(errors) == 1 and "Wrong password" in errors[0], (opened, errors))
        FEM.getJustPassword, FEM.showErrorMessage, TIF.TestImagesFE = origPw, origErr, origCls
    except Exception:
        check("T7 crashed", False, traceback.format_exc())


    failed = [n for n, ok in RESULTS if not ok]
    print(f"\nRESULT {len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed" + (f"; FAILED: {failed}" if failed else ""), flush=True)
    os._exit(1 if failed else 0)


if __name__ == "__main__":
    main()
