"""
The vision test camera server (CHANGES 416, Uddi 2026-12-07).

Started by the vision test window (frontend/TestImagesFE.py, Machine Settings -> Test each Vision Check) in a process of
its own, and stopped when that window closes. It runs any one vision check on a fresh picture, independently of the
machine's cycle - the production camera server, its worker and its queues are not touched:

- its own RTSP stream to the same camera (camera/RTSPCam.py, a second ffmpeg session);
- its own vision check worker process (camera/VisionCheckWorker.py) - the same code and deadline as production;
- the pictures taken and prepared exactly as the camera server does (CameraProcessorServer.takeThreePictures and
  resizePicturesForState, moved out of TakePictures / ConverterScalerAndProcessor for this, unchanged);
- the check run through VisionCheckWorker.assess (assessPictures, the 2-of-3 vote, the single-picture checks, the
  bearing-ring guard of the nut / washer check) on its own vision state (ImageProcessor in this process: QR code, earlier
  pictures, knuckle frame, hub centre, bearing ring), which the window's QR code and its earlier tests fill;
- earlier tests a check cannot do without (utils/VisionTestChecks.MANDATORY) must have been run first - else the answer
  says which; where the check has a fallback, it runs with it and the answer says which was used;
- nothing written to the database, no state file, no trial pictures, no alarm, no OK sound, no frontend notice; the
  split pin check's Machine Settings switch is not applied (the check always runs).

Messages: utils/RedisUtils.py (visiontest.request.q from the window, visiontest.result.q to it). The server also stops
by itself when the frontend process that started it is gone (it never outlives the window that owns it).
"""
import os
import threading
import time
import traceback
from typing import Optional

from Configuration import CosThetaConfigurator

POLL_SECS = CosThetaConfigurator.getTuning("visiontest.poll.sec", 0.5, minimum=0.05)
WORKER_READY_WAIT_SECS = CosThetaConfigurator.getTuning("visiontest.worker.ready.wait.sec", 900.0, minimum=10.0)

_logSource = "camera.TestImagesCameraServer"


def _log(level: str, message: str) -> None:
    try:
        from logutils.SlaveLoggers import logBoth
        from logutils.Logger import MessageType
        logBoth(level, _logSource, f"[VisionTest] {message}", MessageType.GENERAL)
    except Exception:
        print(f"[VisionTest] {message}", flush=True)


def _testWorkerMain(conn) -> None:
    """The test server's vision check worker: production's worker (_workerMain), with no trial pictures saved (a test
    picture must not go into the production trial folders)."""
    import camera.CameraProcessorServer as cps
    cps.ImageProcessor.saveTrialPictures = False
    from camera.VisionCheckWorker import _workerMain
    _workerMain(conn)


def _parentAlive(parentPid: Optional[int]) -> bool:
    if not parentPid:
        return True
    try:
        import psutil
        return psutil.pid_exists(parentPid) and psutil.Process(parentPid).status() != psutil.STATUS_ZOMBIE
    except Exception:
        return True


class VisionTestServer:
    """One request at a time, in the order they come."""

    def __init__(self, parentPid: Optional[int] = None, camera=None, worker=None):
        import camera.CameraProcessorServer as cps
        from redis import Redis
        self.cps = cps
        self.IP = cps.ImageProcessor
        self.IP.fetchQRCodeInChecks = False       # the QR code comes with each request; never read the production queue
        self.IP.stateFile = None                  # never write the production camera server's state file
        self.IP.saveTrialPictures = False
        self.parentPid = parentPid
        config = CosThetaConfigurator.getInstance()
        self.redis = Redis(config.getRedisHost(), config.getRedisPort(), retry_on_timeout=True)
        self.camera = camera
        self.worker = worker
        self.stopped = False
        self.cameraWasConnected = None

    # ------------------------------------------------------------------------------------------------ start / stop
    def start(self) -> None:
        from utils.RedisUtils import sendVisionTestStatusFromTestCameraServerToFEServer as status
        status(self.redis, "starting", "loading the vision models and connecting to the camera")
        if self.worker is None:
            from camera.VisionCheckWorker import VisionCheckWorker
            self.worker = VisionCheckWorker(target=_testWorkerMain)
            self.worker.start()
        if self.camera is None:
            config = CosThetaConfigurator.getInstance()
            from camera.RTSPCam import RTSPCam
            self.camera = RTSPCam(IP=config.getCameraIP(), port=config.getCameraPort(), uid=config.getCameraUid(),
                                  password=config.getCameraPwd(), name=f"{config.getCameraId()}-visiontest")
        threading.Thread(target=self._announceReady, name="Vision test ready", daemon=True).start()

    def _announceReady(self) -> None:
        from utils.RedisUtils import sendVisionTestStatusFromTestCameraServerToFEServer as status
        ready = self.worker.waitUntilReady(WORKER_READY_WAIT_SECS)
        problems = list(getattr(self.worker, "_problems", []) or [])
        if not ready:
            problems.append(f"the vision check worker did not get ready in {WORKER_READY_WAIT_SECS:g} s")
        status(self.redis, "ready", "; ".join(problems), self._cameraConnected())
        _log('logInfo', "ready" + (f" - problems: {'; '.join(problems)}" if problems else ""))

    def _cameraConnected(self) -> bool:
        try:
            return bool(self.camera is not None and self.camera.connected)
        except Exception:
            return False

    def stop(self) -> None:
        from utils.RedisUtils import sendVisionTestStatusFromTestCameraServerToFEServer as status
        self.stopped = True
        workerProcess = getattr(self.worker, "_process", None)
        for what, call in (("camera", lambda: self.camera.stop() if self.camera is not None else None),
                           ("worker", lambda: self.worker.stop() if self.worker is not None else None)):
            try:
                call()
            except Exception as e:
                _log('logWarning', f"could not stop the {what}: {e}")
        try:
            status(self.redis, "stopped")
        except Exception:
            pass
        if workerProcess is None:
            workerText = "no vision check worker running"
        elif workerProcess.is_alive():
            workerText = f"vision check worker pid {workerProcess.pid} STILL RUNNING"
        else:
            workerText = f"vision check worker pid {workerProcess.pid} ended (exit code {workerProcess.exitcode})"
        _log('logInfo', f"stopped (pid {os.getpid()}): camera stream closed, {workerText}")

    # ------------------------------------------------------------------------------------------------ loop
    def serveForever(self) -> None:
        from utils.RedisUtils import (readVisionTestRequestInTestCameraServer, VISION_TEST_CHECK, VISION_TEST_RESET,
                                      VISION_TEST_STOP, sendVisionTestStatusFromTestCameraServerToFEServer as status)
        while not self.stopped:
            if not _parentAlive(self.parentPid):
                _log('logWarning', f"the frontend process {self.parentPid} is gone - stopping")
                break
            connected = self._cameraConnected()
            if connected != self.cameraWasConnected:
                self.cameraWasConnected = connected
                status(self.redis, "camera", "connected" if connected else "not connected", connected)
            request = readVisionTestRequestInTestCameraServer(self.redis, block=int(POLL_SECS * 1000))
            if request is None:
                continue
            action, state, qrCode, jobId = request
            if action == VISION_TEST_STOP:
                break
            if action == VISION_TEST_RESET:
                self.newComponent(None)
                status(self.redis, "reset", "earlier test results dropped", connected)
                continue
            if action == VISION_TEST_CHECK:
                self.handleCheck(state, qrCode, jobId)
        self.stop()

    # ------------------------------------------------------------------------------------------------ checks
    def newComponent(self, qrCode: Optional[str]) -> None:
        """A new QR code (or a reset): nothing of the earlier tests is kept - as the camera server at a new cycle."""
        self.IP.endOfCycle()
        if qrCode:
            self.IP.setCurrentComponentName(qrCodeValue=qrCode)

    def missingPrerequisites(self, state) -> list:
        """The earlier tests this check cannot do without that have not been run (with the result it needs)."""
        from utils.VisionTestChecks import CHECK_NAMES
        from utils.RedisUtils import hubAndBottomBearingPictureKeyString, topBearingPictureKeyString, \
            nutAndPlateWasherPictureKeyString
        MS = self.cps.MachineState
        pictures = self.IP.currentPictures
        missing = []
        if state in (MS.READ_TAKE_PICTURE_FOR_CHECKING_TOP_BEARING, MS.READ_TAKE_PICTURE_FOR_CHECKING_NUT_AND_PLATEWASHER,
                     MS.READ_TAKE_PICTURE_FOR_CHECKING_CAP):
            if pictures.get(hubAndBottomBearingPictureKeyString) is None:
                missing.append(CHECK_NAMES[MS.READ_TAKE_PICTURE_FOR_CHECKING_HUB_AND_BOTTOM_BEARING])
        if state in (MS.READ_TAKE_PICTURE_FOR_CHECKING_NUT_AND_PLATEWASHER, MS.READ_TAKE_PICTURE_FOR_CHECKING_CAP):
            if pictures.get(topBearingPictureKeyString) is None:
                missing.append(CHECK_NAMES[MS.READ_TAKE_PICTURE_FOR_CHECKING_TOP_BEARING])
            elif state == MS.READ_TAKE_PICTURE_FOR_CHECKING_NUT_AND_PLATEWASHER and self.IP.getBearingProfile() is None:
                missing.append(CHECK_NAMES[MS.READ_TAKE_PICTURE_FOR_CHECKING_TOP_BEARING]
                               + " with an OK result (its bearing ring is needed)")
        if state == MS.READ_TAKE_PICTURE_FOR_CHECKING_CAP and pictures.get(nutAndPlateWasherPictureKeyString) is None:
            missing.append(CHECK_NAMES[MS.READ_TAKE_PICTURE_FOR_CHECKING_NUT_AND_PLATEWASHER])
        # CHANGES 459: the split pin check (study v5) centres its disc on the hub check's centre - the hub test OK first
        if state == MS.READ_TAKE_PICTURE_FOR_CHECKING_SPLITPIN_AND_WASHER and not self.IP.hubCentre:
            missing.append(CHECK_NAMES[MS.READ_TAKE_PICTURE_FOR_CHECKING_HUB_AND_BOTTOM_BEARING] + " with an OK result (its hub "
                           "centre is needed)")
        return missing

    def usedInputs(self, state) -> list:
        """What the check takes from earlier tests, or the fallback it uses instead (for the answer's text)."""
        MS = self.cps.MachineState
        lines = [f"QR code {self.IP.currentComponentQRCodeValue} (model {self.IP.currentModelName}, side {self.IP.currentSide})"]
        if state != MS.READ_TAKE_PICTURE_FOR_CHECKING_KNUCKLE:
            lines.append("knuckle frame: from the Knuckle test" if self.IP.visionFrame
                         else "knuckle frame: none - the centres in the properties file are used (fallback)")
        if state in (MS.READ_TAKE_PICTURE_FOR_CHECKING_BUNG_FOR_COMPONENT_PRESS, MS.READ_TAKE_PICTURE_FOR_CHECKING_CAP,
                     MS.READ_TAKE_PICTURE_FOR_CHECKING_BUNG_FOR_CAP_PRESS):
            lines.append("hub centre: from the Hub and bottom bearing test" if self.IP.hubCentre
                         else "hub centre: none - the check's own fallback is used (no Hub and bottom bearing test OK)")
        if state in (MS.READ_TAKE_PICTURE_FOR_CHECKING_BUNG_FOR_COMPONENT_PRESS,
                     MS.READ_TAKE_PICTURE_FOR_CHECKING_BUNG_FOR_CAP_PRESS):
            lines.append("bearing ring: from the Top bearing test" if self.IP.getBearingProfile() is not None
                         else "bearing ring: none - the whole picture is used (fallback)")
        if state == MS.READ_TAKE_PICTURE_FOR_CHECKING_SPLITPIN_AND_WASHER:
            lines.append("hub centre: from the Hub and bottom bearing test (the disc of MobileSAM on it)")
            lines.append("the Machine Settings switch of this check is not applied: the check is run")
        return lines

    def handleCheck(self, state, qrCode: str, jobId: str) -> None:
        from utils.RedisUtils import sendVisionTestResultFromTestCameraServerToFEServer as answer, ok, notok
        from utils.VisionTestChecks import CHECK_NAMES
        cps, IP = self.cps, self.IP
        MS = cps.MachineState
        started = time.monotonic()
        try:
            state = MS(state)
        except Exception:
            answer(self.redis, jobId, state, notok, reason=f"unknown check (state {state})")
            return
        name = CHECK_NAMES.get(state, state.name)
        if state not in CHECK_NAMES:
            answer(self.redis, jobId, state, notok, reason=f"{state.name} is not a vision check")
            return
        if not qrCode:
            answer(self.redis, jobId, state, notok, reason="no QR code: choose the component (model and side) first")
            return
        notes = []
        if qrCode != IP.currentComponentQRCodeValue:
            if IP.currentComponentQRCodeValue:
                notes.append("new QR code: the earlier test results were dropped")
            self.newComponent(qrCode)
        missing = self.missingPrerequisites(state)
        if missing:
            answer(self.redis, jobId, state, notok,
                   reason="run first: " + "; ".join(missing),
                   details=f"{name}: not run - it cannot work without the earlier test(s) named above")
            _log('logInfo', f"{name}: not run - missing earlier test(s): {'; '.join(missing)}")
            return
        if state == MS.READ_TAKE_PICTURE_FOR_CHECKING_KNUCKLE:
            # as the camera server at a knuckle retake: the earlier knuckle picture and frame dropped, the rest kept
            from utils.RedisUtils import knucklePictureKeyString
            IP.currentPictures[knucklePictureKeyString] = None
            IP.setVisionFrame(None)
        used = self.usedInputs(state)
        if not self._cameraConnected():
            answer(self.redis, jobId, state, notok, reason="camera not connected (the test's own stream)",
                   details="\n".join(notes + used))
            return
        config = CosThetaConfigurator.getInstance()
        try:
            first, second, third, stalled = cps.takeThreePictures(
                self.camera, config.getTimeBetweenPicturesInMs() / 1000.0, config.getCameraFrameMaxWait(), _logSource)
            pictures = cps.resizePicturesForState(state, first, second, third, True, _logSource)
        except Exception as e:
            answer(self.redis, jobId, state, notok, reason=f"could not take the pictures ({e})",
                   details="\n".join(notes + used))
            return
        if stalled or all(p is None for p in pictures):
            reason = (f"camera stream stalled: no new frame in {config.getCameraFrameMaxWait():g} s "
                      f"({', '.join(stalled)} picture)") if stalled else "no picture from the camera"
            answer(self.redis, jobId, state, notok, processedImage=next((p for p in pictures if p is not None), None),
                   reason=reason, details="\n".join(notes + used))
            return
        try:
            allok, processed, original, reason = self.worker.assess(state, pictures, config.getVisionCheckTimeout())
        except Exception as e:
            allok, processed, original, reason = False, pictures[0], pictures[0], f"check failed ({e})"
            _log('logError', f"{name}: {traceback.format_exc()}")
        totalSecs = time.monotonic() - started
        checkSecs = getattr(self.worker, "lastCheckSecs", None)
        timing = (f"check {checkSecs:.2f} s in the worker, {totalSecs:.2f} s with the pictures"
                  if isinstance(checkSecs, (int, float)) and reason is None else f"{totalSecs:.2f} s in all")
        details = "\n".join(notes + used + [timing])
        answer(self.redis, jobId, state, ok if allok else notok,
               processedImage=processed if processed is not None else pictures[0],
               originalImage=original if original is not None else pictures[0],
               reason=reason or "", details=details,
               checkSecs=checkSecs if isinstance(checkSecs, (int, float)) and reason is None else -1.0)
        _log('logInfo', f"{name}: {'OK' if allok else 'NOT OK'}{f' ({reason})' if reason else ''}; {timing}")


def startTestImagesCameraServer(parentPid: Optional[int] = None) -> None:
    """The process's entry point (multiprocessing "spawn", started by the vision test window)."""
    try:
        from logutils.LogSettings import setLogProcess
        setLogProcess("cameraserver")
    except Exception:
        pass
    server = None
    try:
        server = VisionTestServer(parentPid=parentPid)
        server.start()
        server.serveForever()
    except Exception:
        _log('logCritical', f"stopped by an error: {traceback.format_exc()}")
        if server is not None and not server.stopped:
            server.stop()
    try:                 # os._exit drops what the log threads still hold: hand it to the logger first (CHANGES 417)
        from logutils.SlaveLoggers import flushSlaveLoggers
        flushSlaveLoggers(2.0)
    except Exception:
        pass
    os._exit(0)          # no waiting on camera threads; the worker ends when its pipe closes
