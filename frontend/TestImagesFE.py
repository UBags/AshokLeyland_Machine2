"""
The vision test window (CHANGES 416, Uddi 2026-12-07): Machine Settings -> Test each Vision Check (password
frontend.vision.test.password) in the frontend opens it.

- When it opens, it starts its own camera server (camera/TestImagesCameraServer.py) in a process of its own; when it
  closes, it stops that server (a stop request, then the process ended if it has not stopped in
  frontend.visiontest.stop.wait.sec). The server also stops by itself if the frontend process is gone.
- Component: model and side (from the QR code patterns of the properties file) or a QR code typed in; "New component"
  drops the earlier test results (a new QR code does too).
- Check: one of the nine vision checks; the line below it says which earlier tests it needs (they must have been run
  first, for this component) and which it uses if they were (else a fallback).
- "Take Picture and Check Image": the test server takes the pictures from its own stream and runs the check with the
  camera server's code; the result (OK / NOT OK), the picture the check returns (outlines only, no text on it) and the
  details (reason, earlier tests or fallbacks used, check time) are shown here. Nothing goes to the database; the
  machine's cycle is not touched.

English only (an engineering tool; the main screen and its dialogs are the translated part, CHANGES 156).
"""
import multiprocessing
import os
import threading
import time
import uuid
from typing import Optional

import cv2
import numpy as np
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPixmap, QFont
from PySide6.QtWidgets import (QMainWindow, QWidget, QLabel, QComboBox, QPushButton, QLineEdit, QPlainTextEdit,
                               QVBoxLayout, QHBoxLayout, QGridLayout, QCheckBox, QSizePolicy)

from Configuration import CosThetaConfigurator
from utils.VisionTestChecks import VISION_TEST_CHECKS, CHECK_NAMES, prerequisitesText, componentChoices, testQRCode

STOP_WAIT_SECS = CosThetaConfigurator.getTuning("frontend.visiontest.stop.wait.sec", 15.0, minimum=1.0)
LOG_SOURCE = "frontend.TestImagesFE"


def logWindow(level: str, message: str) -> None:
    try:
        from logutils.SlaveLoggers import logBoth
        logBoth(level, LOG_SOURCE, message)
    except Exception:
        print(message, flush=True)


def serverChildren(pid: int) -> list:
    """The processes the test camera server started (recursive), taken while it runs (CHANGES 417)."""
    try:
        import psutil
        return psutil.Process(pid).children(recursive=True)
    except Exception:
        return []


def children_text(children: list) -> list:
    out = []
    for child in children:
        try:
            out.append(f"{child.pid}")
        except Exception:
            pass
    return out


def endLeftovers(children: list) -> list:
    """Kill any of those still running once the server is gone (on Windows terminating a process leaves its children
    running); returns 'pid name' of each one killed."""
    left = []
    try:
        import psutil
    except Exception:
        return left
    for child in children:
        try:
            if child.is_running() and child.status() != psutil.STATUS_ZOMBIE:
                name = child.name()
                child.kill()
                left.append(f"{child.pid} {name}")
        except Exception:
            pass
    return left
POLL_MSEC = 100
OK_STYLE = "background: #1E7B34; color: white; font: bold; padding: 6px;"
NOTOK_STYLE = "background: #B3261E; color: white; font: bold; padding: 6px;"
WAIT_STYLE = "background: #26265A; color: white; font: bold; padding: 6px;"


def _pixmap(image: Optional[np.ndarray]) -> Optional[QPixmap]:
    if image is None or not isinstance(image, np.ndarray) or image.size == 0:
        return None
    if image.ndim == 2:
        image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    rgb = np.ascontiguousarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
    h, w = rgb.shape[:2]
    return QPixmap.fromImage(QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy())


class TestImagesFE(QMainWindow):
    """The window; one at a time (the frontend keeps it). closed is emitted once the server has been asked to stop."""

    closed = Signal()

    def __init__(self, redisConnection=None, startServer: bool = True, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Test each Vision Check")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        if redisConnection is None:
            from redis import Redis
            config = CosThetaConfigurator.getInstance()
            redisConnection = Redis(config.getRedisHost(), config.getRedisPort(), retry_on_timeout=True)
        self.redis = redisConnection
        self.process = None
        self.serverReady = False
        self.serverProblems = ""
        self.cameraConnected = False
        self.pendingJob: Optional[str] = None
        self.pendingState = None
        self.pendingSince = 0.0
        self.lastResult = None                 # the last answer shown (for the processed / as-taken switch)
        self.results = {}                      # state -> "OK" / "NOT OK" for the current component
        self.currentQR = ""
        self._closing = False
        self._buildUi()
        self._newComponent(announce=False)
        self.pollTimer = QTimer(self)
        self.pollTimer.timeout.connect(self._poll)
        self.pollTimer.start(POLL_MSEC)
        if startServer:
            self.startServer()
        self.resize(1200, 820)

    # ------------------------------------------------------------------------------------------------ UI
    def _buildUi(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        bold = QFont(); bold.setBold(True)

        self.statusLabel = QLabel("Test camera server: starting ...")
        self.statusLabel.setFont(bold)
        layout.addWidget(self.statusLabel)

        grid = QGridLayout()
        grid.addWidget(QLabel("Component (model - side):"), 0, 0)
        self.componentBox = QComboBox()
        self.choices = componentChoices()
        for label, prefix in self.choices:
            self.componentBox.addItem(label, prefix)
        self.componentBox.addItem("Other - type the QR code", "")
        self.componentBox.currentIndexChanged.connect(lambda _: self._newComponent())
        grid.addWidget(self.componentBox, 0, 1)
        self.newComponentButton = QPushButton("New component")
        self.newComponentButton.clicked.connect(lambda: self._newComponent())
        grid.addWidget(self.newComponentButton, 0, 2)
        grid.addWidget(QLabel("QR code:"), 1, 0)
        self.qrEdit = QLineEdit()
        self.qrEdit.editingFinished.connect(self._qrEdited)
        grid.addWidget(self.qrEdit, 1, 1, 1, 2)
        grid.addWidget(QLabel("Vision check:"), 2, 0)
        self.checkBox = QComboBox()
        for state, name in VISION_TEST_CHECKS:
            self.checkBox.addItem(name, int(state))
        self.checkBox.currentIndexChanged.connect(lambda _: self._showPrerequisites())
        grid.addWidget(self.checkBox, 2, 1)
        self.takeButton = QPushButton("Take Picture and Check Image")
        self.takeButton.setFont(bold)
        self.takeButton.clicked.connect(self.takePictureAndCheck)
        grid.addWidget(self.takeButton, 2, 2)
        self.prerequisitesLabel = QLabel("")
        self.prerequisitesLabel.setWordWrap(True)
        grid.addWidget(self.prerequisitesLabel, 3, 0, 1, 3)
        self.doneLabel = QLabel("")
        self.doneLabel.setWordWrap(True)
        grid.addWidget(self.doneLabel, 4, 0, 1, 3)
        layout.addLayout(grid)

        resultRow = QHBoxLayout()
        self.resultLabel = QLabel("No check run yet")
        self.resultLabel.setStyleSheet(WAIT_STYLE)
        self.resultLabel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        resultRow.addWidget(self.resultLabel, 1)
        self.asTakenBox = QCheckBox("Show the picture as taken")
        self.asTakenBox.toggled.connect(lambda _: self._showPicture())
        resultRow.addWidget(self.asTakenBox)
        layout.addLayout(resultRow)

        self.pictureLabel = QLabel("")
        self.pictureLabel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pictureLabel.setMinimumSize(640, 360)
        self.pictureLabel.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.pictureLabel.setStyleSheet("background: #202020;")
        layout.addWidget(self.pictureLabel, 5)

        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMaximumBlockCount(2000)
        layout.addWidget(self.details, 2)
        self._showPrerequisites()
        self._updateButton()

    def _log(self, text: str) -> None:
        self.details.appendPlainText(f"{time.strftime('%H:%M:%S')}  {text}")

    def _showPrerequisites(self) -> None:
        state = self.checkBox.currentData()
        self.prerequisitesLabel.setText(prerequisitesText(state))

    def _showDone(self) -> None:
        done = [f"{CHECK_NAMES.get(s, s)}: {r}" for s, r in self.results.items()]
        self.doneLabel.setText("Tested for this component: " + ("; ".join(done) if done else "nothing yet"))

    def _updateButton(self) -> None:
        self.takeButton.setEnabled(self.serverReady and self.pendingJob is None and bool(self.currentQR))

    # ------------------------------------------------------------------------------------------------ component
    def _newComponent(self, announce: bool = True) -> None:
        prefix = self.componentBox.currentData() if hasattr(self, "componentBox") else ""
        if prefix:
            self.qrEdit.setText(testQRCode(prefix))
            self.qrEdit.setReadOnly(True)
        else:
            self.qrEdit.setReadOnly(False)
            if announce:
                self.qrEdit.clear()
        self._setQR(self.qrEdit.text().strip(), announce)

    def _qrEdited(self) -> None:
        if not self.qrEdit.isReadOnly():
            self._setQR(self.qrEdit.text().strip(), True)

    def _setQR(self, qrCode: str, announce: bool) -> None:
        if qrCode == self.currentQR and announce:
            return
        self.currentQR = qrCode
        self.results.clear()
        self._showDone()
        if announce:
            from utils.RedisUtils import sendVisionTestRequestFromFEServerToTestCameraServer, VISION_TEST_RESET
            sendVisionTestRequestFromFEServerToTestCameraServer(self.redis, VISION_TEST_RESET)
            self._log(f"New component{f': {qrCode}' if qrCode else ' - type its QR code'}; earlier test results dropped")
        self._updateButton()

    # ------------------------------------------------------------------------------------------------ server
    def startServer(self) -> None:
        """The test camera server in a process of its own (spawn, as MainProgram starts its servers)."""
        from utils.RedisUtils import visiontestrequestq, visiontestresultq
        for queue in (visiontestrequestq, visiontestresultq):        # nothing left from an earlier window
            try:
                self.redis.delete(queue)
            except Exception:
                pass
        from camera.TestImagesCameraServer import startTestImagesCameraServer
        context = multiprocessing.get_context("spawn")
        self.process = context.Process(target=startTestImagesCameraServer, args=(os.getpid(),),
                                       name="VisionTestCameraServer")
        self.process.start()
        self._log(f"Test camera server started (pid {self.process.pid}); it loads the vision models - the first "
                  f"check is possible once it says ready")

    def stopServer(self) -> None:
        """Ask the server to stop; end the process if it has not stopped in STOP_WAIT_SECS (in a thread: the window
        closes at once)."""
        from utils.RedisUtils import sendVisionTestRequestFromFEServerToTestCameraServer, VISION_TEST_STOP
        try:
            sendVisionTestRequestFromFEServerToTestCameraServer(self.redis, VISION_TEST_STOP)
        except Exception:
            pass
        process = self.process
        self.process = None
        if process is None:
            return
        children = serverChildren(process.pid)          # its vision check worker (and its ffmpeg)
        started = time.monotonic()

        def waitAndEnd():
            process.join(STOP_WAIT_SECS)
            how = f"ended by itself in {time.monotonic() - started:.1f} s"
            if process.is_alive():
                process.terminate()
                process.join(5)
                how = f"did not stop in {STOP_WAIT_SECS:g} s - terminated"
                if process.is_alive():
                    process.kill()
                    process.join(5)
                    how = f"did not stop in {STOP_WAIT_SECS:g} s - killed"
            left = endLeftovers(children)
            logWindow('logInfo' if not left and not process.is_alive() else 'logWarning',
                      f"Vision test camera server pid {process.pid} {how} (exit code {process.exitcode})"
                      + (f"; its processes ended: {', '.join(children_text(children))}" if children else "")
                      + (f"; LEFT OVER and killed: {', '.join(left)}" if left else ""))
        threading.Thread(target=waitAndEnd, name="Vision test server stop", daemon=True).start()

    # ------------------------------------------------------------------------------------------------ checks
    def takePictureAndCheck(self) -> None:
        if not self.serverReady or self.pendingJob is not None:
            return
        if not self.currentQR:
            self._log("Choose the component (or type its QR code) first")
            return
        from utils.RedisUtils import sendVisionTestRequestFromFEServerToTestCameraServer, VISION_TEST_CHECK
        state = self.checkBox.currentData()
        self.pendingJob, self.pendingState, self.pendingSince = uuid.uuid4().hex[:12], state, time.monotonic()
        sendVisionTestRequestFromFEServerToTestCameraServer(self.redis, VISION_TEST_CHECK, state, self.currentQR,
                                                            self.pendingJob)
        self.resultLabel.setText(f"{CHECK_NAMES.get(state, state)}: taking the pictures and checking ...")
        self.resultLabel.setStyleSheet(WAIT_STYLE)
        self._log(f"{CHECK_NAMES.get(state, state)}: requested")
        self._updateButton()

    def _poll(self) -> None:
        from utils.RedisUtils import readVisionTestAnswerInFEServer, VISION_TEST_STATUS, VISION_TEST_RESULT
        for _ in range(10):
            answer = readVisionTestAnswerInFEServer(self.redis, block=None)
            if answer is None:
                break
            if answer["kind"] == VISION_TEST_STATUS:
                self._onStatus(answer)
            elif answer["kind"] == VISION_TEST_RESULT:
                self._onResult(answer)
        if self.pendingJob is not None:
            limit = CosThetaConfigurator.getInstance().getVisionCheckTimeout() + 60.0
            if time.monotonic() - self.pendingSince > limit:
                self._log(f"No answer in {limit:g} s - try again")
                self.resultLabel.setText("No answer from the test camera server")
                self.resultLabel.setStyleSheet(NOTOK_STYLE)
                self.pendingJob = None
                self._updateButton()
        if self.process is not None and not self.process.is_alive() and not self._closing:
            self.serverReady = False
            self.statusLabel.setText(f"Test camera server: stopped (exit code {self.process.exitcode}) - close and "
                                     f"open this window again")
            self.process = None
            self._updateButton()

    def _onStatus(self, answer: dict) -> None:
        status, text = answer.get("status"), answer.get("text", "")
        if status == "ready":
            self.serverReady = True
            self.serverProblems = text
            self.cameraConnected = answer.get("camera", False)
            self._log("Test camera server ready" + (f" - PROBLEMS: {text}" if text else ""))
        elif status == "camera":
            self.cameraConnected = answer.get("camera", False)
            self._log(f"Camera (the test's own stream): {text}")
        elif status == "starting":
            self._log(f"Test camera server: {text}")
        elif status == "stopped":
            self.serverReady = False
        state = "ready" if self.serverReady else ("stopped" if status == "stopped" else "starting (loading the models)")
        problems = f" - PROBLEMS: {self.serverProblems}" if self.serverReady and self.serverProblems else ""
        self.statusLabel.setText(f"Test camera server: {state}{problems}; camera "
                                 f"{'connected' if self.cameraConnected else 'not connected'}")
        self._updateButton()

    def _onResult(self, answer: dict) -> None:
        if answer.get("job") != self.pendingJob:
            return                                  # an answer to a request this window no longer waits for
        self.pendingJob = None
        name = CHECK_NAMES.get(answer.get("state"), answer.get("state"))
        ok = answer.get("result") == "OK"
        reason = answer.get("reason") or ""
        self.resultLabel.setText(f"{name}: {'OK' if ok else 'NOT OK'}")
        self.resultLabel.setStyleSheet(OK_STYLE if ok else NOTOK_STYLE)
        if not reason.startswith("run first:") and not reason.startswith("no QR code"):
            self.results[answer.get("state")] = "OK" if ok else "NOT OK"
        self._showDone()
        self.lastResult = answer
        self._showPicture()
        self._log(f"{name}: {'OK' if ok else 'NOT OK'}{f' - {reason}' if reason else ''}")
        for line in (answer.get("details") or "").splitlines():
            self._log(f"    {line}")
        self._updateButton()

    def _showPicture(self) -> None:
        if not self.lastResult:
            return
        image = self.lastResult.get("original" if self.asTakenBox.isChecked() else "processed")
        if image is None:
            image = next((self.lastResult.get(k) for k in ("processed", "original") if self.lastResult.get(k) is not None), None)
        pix = _pixmap(image)
        if pix is None:
            self.pictureLabel.clear()
            return
        self.pictureLabel.setPixmap(pix.scaled(self.pictureLabel.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                               Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._showPicture()

    def closeEvent(self, event):
        self._closing = True
        self.pollTimer.stop()
        self.stopServer()
        self.closed.emit()
        super().closeEvent(event)
