"""
Camera preset from the PC (CHANGES 354): the Hikvision ISAPI call

    PUT http://<vision.camera.ip>:<vision.camera.port>/ISAPI/PTZCtrl/channels/<channel>/presets/<preset>/goto
                                                                                         (HTTP digest authentication)

with the camera's own user and password (vision.<vendor>.camera.uid / .pwd), as utils/CameraReboot.py. Python's
standard library only (urllib's digest handler) - the program Uddi ran on the plant PC on 2026-12-03, made a module.

Used by the IOServer (costhetaio/commonplc/PLCIOServer.resetForNextCycle): every time the machine goes to READ_QR_CODE
for a new component - the IOServer start, the end of a cycle, every abort - the camera is sent to preset
camera.cycle.start.preset (1), in a thread of its own so that the PLC is never held up (requestPreset). Off with
camera.cycle.start.preset.on=False.

From the command line (the laptop, from the project root; the camera from the properties):
    python camera/CameraPreset.py              # preset camera.cycle.start.preset
    python camera/CameraPreset.py --preset 2
    python camera/CameraPreset.py --list       # the camera's presets, nothing moved
"""
import argparse
import os
import re
import sys
import threading
import urllib.error
import urllib.request
from typing import List, Optional, Tuple

if __name__ == "__main__":                              # run as a script: the project root on the path
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from Configuration import CosThetaConfigurator

PRESET_ON = CosThetaConfigurator.getTuning("camera.cycle.start.preset.on", True)
CYCLE_START_PRESET = CosThetaConfigurator.getTuning("camera.cycle.start.preset", 1, minimum=1)
PTZ_CHANNEL = CosThetaConfigurator.getTuning("camera.ptz.channel", 1, minimum=1)
TIMEOUT_SEC = CosThetaConfigurator.getTuning("camera.preset.timeout.sec", 5.0, minimum=0.5)
LOG_SOURCE = "camera.CameraPreset"


def baseUrl(ip: Optional[str] = None, port: Optional[int] = None) -> str:
    c = CosThetaConfigurator
    ip = ip or c.getCameraIP()
    port = int(port or c.getCameraPort())
    return f"http://{ip}{'' if port == 80 else f':{port}'}"


def presetsUrl(ip: Optional[str] = None, port: Optional[int] = None, channel: Optional[int] = None) -> str:
    return f"{baseUrl(ip, port)}/ISAPI/PTZCtrl/channels/{int(channel or PTZ_CHANNEL)}/presets"


def gotoUrl(preset: int, ip: Optional[str] = None, port: Optional[int] = None, channel: Optional[int] = None) -> str:
    return f"{presetsUrl(ip, port, channel)}/{int(preset)}/goto"


def _opener(url: str, uid: str, pwd: str):
    passwords = urllib.request.HTTPPasswordMgrWithDefaultRealm()
    passwords.add_password(None, url, uid, pwd)
    return urllib.request.build_opener(urllib.request.HTTPDigestAuthHandler(passwords))


def _call(method: str, url: str, uid: str, pwd: str, timeout: float) -> Tuple[int, str]:
    """(HTTP status, body text); status 0 when there was no answer. Never raises."""
    request = urllib.request.Request(url, data=b"" if method == "PUT" else None, method=method)
    try:
        with _opener(url, uid, pwd).open(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", "replace")
        except Exception:
            body = ""
        return e.code, body
    except Exception as e:
        return 0, f"{type(e).__name__}: {e}"


def _tag(text: str, name: str) -> str:
    m = re.search(rf"<{name}>\s*([^<]*?)\s*</{name}>", text or "")
    return m.group(1) if m else ""


def gotoPreset(preset: Optional[int] = None, ip: Optional[str] = None, port: Optional[int] = None,
               uid: Optional[str] = None, pwd: Optional[str] = None, channel: Optional[int] = None,
               timeout: Optional[float] = None) -> Tuple[bool, str]:
    """Ask the camera to go to a preset (default camera.cycle.start.preset). (True, line) when it accepted (HTTP 200,
    statusCode 1 or none given), else (False, why). Never raises. Logged either way."""
    c = CosThetaConfigurator
    preset = int(preset if preset is not None else CYCLE_START_PRESET)
    url = gotoUrl(preset, ip, port, channel)
    uid = uid if uid is not None else c.getCameraUid()
    pwd = pwd if pwd is not None else c.getCameraPwd()
    status, text = _call("PUT", url, uid, pwd, float(timeout or TIMEOUT_SEC))
    code, words, sub = _tag(text, "statusCode"), _tag(text, "statusString"), _tag(text, "subStatusCode")
    if status == 200 and code in ("", "1"):
        ok, line = True, f"Camera preset {preset}: accepted by {url} ({words or 'HTTP 200'})"
    elif status == 0:
        ok, line = False, f"Camera preset {preset}: no answer from {url} ({text})"
    elif status == 401:
        ok, line = False, f"Camera preset {preset}: refused by {url} - user / password not accepted (HTTP 401)"
    else:
        ok, line = False, (f"Camera preset {preset}: refused by {url} (HTTP {status}"
                           + (f", statusCode {code} {words} {sub}".rstrip() if code else "") + ")")
    _log(ok, line)
    return ok, line


def listPresets(ip: Optional[str] = None, port: Optional[int] = None, uid: Optional[str] = None,
                pwd: Optional[str] = None, channel: Optional[int] = None,
                timeout: Optional[float] = None) -> Tuple[bool, List[Tuple[int, str]], str]:
    """(ok, [(id, name), ...], line) - the presets the camera has. Never raises, not logged."""
    c = CosThetaConfigurator
    url = presetsUrl(ip, port, channel)
    status, text = _call("GET", url, uid if uid is not None else c.getCameraUid(),
                         pwd if pwd is not None else c.getCameraPwd(), float(timeout or TIMEOUT_SEC))
    if status != 200:
        return False, [], f"Camera presets: HTTP {status} from {url} {text}".rstrip()
    presets = []
    for block in re.findall(r"<PTZPreset\b.*?</PTZPreset>", text, re.S):
        pid = _tag(block, "id")
        if pid.isdigit():
            presets.append((int(pid), _tag(block, "presetName")))
    return True, presets, f"Camera presets: {len(presets)} from {url}"


class PresetRequester:
    """Sends the camera to a preset in a thread of its own, one request at a time: a request arriving while one is
    under way is not lost - the running thread sends once more when it has finished (several such requests = once).
    request() returns at once; the caller (the IOServer) never waits for the camera."""

    def __init__(self, preset: Optional[int] = None, enabled: Optional[bool] = None, sender=None):
        self.preset = int(preset if preset is not None else CYCLE_START_PRESET)
        self.enabled = bool(PRESET_ON if enabled is None else enabled)
        self._sender = sender or gotoPreset
        self._lock = threading.Lock()
        self._busy = False
        self._again = False
        self.lastResult: Optional[Tuple[bool, str]] = None
        self._thread: Optional[threading.Thread] = None

    def request(self, reason: str = "") -> bool:
        """True when a request was started or added to the running one; False when switched off."""
        if not self.enabled:
            return False
        with self._lock:
            if self._busy:
                self._again = True
                return True
            self._busy = True
        self._thread = threading.Thread(target=self._run, args=(reason,), name="CameraPreset", daemon=True)
        self._thread.start()
        return True

    def _run(self, reason: str):
        while True:
            try:
                self.lastResult = self._sender(self.preset)
            except Exception as e:                       # gotoPreset never raises; a stand-in sender might
                self.lastResult = (False, f"Camera preset {self.preset}: {type(e).__name__}: {e}")
                _log(False, self.lastResult[1] + (f" ({reason})" if reason else ""))
            with self._lock:
                if not self._again:
                    self._busy = False
                    return
                self._again = False

    def join(self, timeout: Optional[float] = None):
        """Tests: wait for the running request."""
        t = self._thread
        if t is not None:
            t.join(timeout)


def _log(ok: bool, line: str):
    try:
        from logutils.SlaveLoggers import logBoth
        from logutils.Logger import Logger
        logBoth('logTakeNote' if ok else 'logTakeAction', LOG_SOURCE, line, Logger.SUCCESS if ok else Logger.PROBLEM)
    except Exception:
        print(line, flush=True)


def main() -> int:
    p = argparse.ArgumentParser(description="Move the Hikvision camera to a preset (ISAPI); camera from the properties.")
    p.add_argument("--preset", type=int, default=CYCLE_START_PRESET)
    p.add_argument("--ip")
    p.add_argument("--port", type=int)
    p.add_argument("--uid")
    p.add_argument("--pwd")
    p.add_argument("--channel", type=int)
    p.add_argument("--list", action="store_true", help="only list the camera's presets")
    a = p.parse_args()
    if a.list:
        ok, presets, line = listPresets(a.ip, a.port, a.uid, a.pwd, a.channel)
        print(line)
        for pid, name in presets:
            print(f"preset {pid}: {name}")
        return 0 if ok else 1
    ok, line = gotoPreset(a.preset, a.ip, a.port, a.uid, a.pwd, a.channel)
    print(line)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
