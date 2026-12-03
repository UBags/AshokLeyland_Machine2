"""
DryRun_Camera_Preset - the camera preset at READ_QR_CODE (CHANGES 354), against a stand-in camera.

A local HTTP server plays the Hikvision camera: it asks for HTTP digest authentication (realm, nonce, qop=auth, MD5,
as the camera does), checks the response, answers PUT /ISAPI/PTZCtrl/channels/1/presets/<n>/goto with an ISAPI
ResponseStatus and GET /ISAPI/PTZCtrl/channels/1/presets with a preset list.

P1 the URL from the properties (port 80 left out, others kept); the 4 keys in the properties = the code defaults
   (camera.cycle.start.preset.on True, camera.cycle.start.preset 1, camera.ptz.channel 1, camera.preset.timeout.sec 5)
P2 right user / password: gotoPreset() -> accepted; the stand-in saw one unauthenticated PUT (401) and one
   authenticated PUT on .../presets/1/goto; gotoPreset(2) -> .../presets/2/goto
P3 wrong password -> refused (HTTP 401), no authenticated request
P4 the camera refuses: HTTP 403 notSupport (a camera without presets) / 200 with statusCode 4 -> refused
P5 nothing listening -> "no answer", within the timeout, never raises
P6 listPresets(): the ids and names of the camera's list
P7 PresetRequester: request() returns at once while the camera takes 1 s; requests arriving during a send -> exactly
   one more send; switched off -> nothing sent, False; a sender that raises -> logged, the next request still sent
P8 the IOServer (AST): imports CameraPreset; builds PresetRequester(enabled=CAMERA_PRESET_ON and not mockInstance);
   resetForNextCycle(..., cameraPreset=True) asks for the preset before anything else; the redo of an incomplete
   reset passes cameraPreset=False; the other callers (start, abort, cycle end, PLC restart) do not

No camera, PLC or database. Run from the project root:   python test/machine1_dryrun/DryRun_Camera_Preset.py
"""
import ast, hashlib, os, pathlib, re, socket, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
os.environ.setdefault("COSTHETA_PLC_VENDOR", "allenbradley" if "machine1" in str(pathlib.Path(__file__).parent) else "siemens")

from Configuration import CosThetaConfigurator as C
import camera.CameraPreset as CP

passed, failed = 0, 0


def check(name, condition, detail=""):
    global passed, failed
    if condition:
        passed += 1
        print(f"  PASS {name}")
    else:
        failed += 1
        print(f"  FAIL {name}  {detail}")


# ------------------------------------------------------------------------------------------------- the stand-in camera
USER, PASSWORD, REALM, NONCE = "admin", "Secret#123", "DS-2DE", "4e6f6e6365303030"
OK_BODY = ('<?xml version="1.0" encoding="UTF-8"?><ResponseStatus version="2.0" xmlns="http://www.isapi.org/ver20/XMLSchema">'
           '<requestURL>{path}</requestURL><statusCode>1</statusCode><statusString>OK</statusString>'
           '<subStatusCode>ok</subStatusCode></ResponseStatus>')
NOT_SUPPORTED = ('<?xml version="1.0" encoding="UTF-8"?><ResponseStatus version="2.0"><requestURL>{path}</requestURL>'
                 '<statusCode>4</statusCode><statusString>Invalid Operation</statusString>'
                 '<subStatusCode>notSupport</subStatusCode></ResponseStatus>')
PRESET_LIST = ('<?xml version="1.0" encoding="UTF-8"?><PTZPresetList version="2.0">'
               '<PTZPreset><enabled>true</enabled><id>1</id><presetName>Preset 1</presetName></PTZPreset>'
               '<PTZPreset><enabled>true</enabled><id>2</id><presetName>Inspect</presetName></PTZPreset>'
               '</PTZPresetList>')
seen = []                 # (method, path, authenticated)
behaviour = {"mode": "ok", "delay": 0.0}
GOTO = re.compile(r"^/ISAPI/PTZCtrl/channels/1/presets/(\d+)/goto$")


def md5(text):
    return hashlib.md5(text.encode()).hexdigest()


class Camera(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _answer(self, code, body="", headers=()):
        self.send_response(code)
        for k, v in headers:
            self.send_header(k, v)
        self.send_header("Content-Type", "application/xml")
        self.send_header("Content-Length", str(len(body.encode())))
        self.end_headers()
        self.wfile.write(body.encode())

    def _authenticated(self):
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Digest "):
            return False
        f = dict(re.findall(r'(\w+)="?([^",]*)"?', auth[7:]))
        ha1 = md5(f"{f.get('username')}:{REALM}:{PASSWORD}")
        ha2 = md5(f"{self.command}:{f.get('uri')}")
        expected = md5(f"{ha1}:{NONCE}:{f.get('nc')}:{f.get('cnonce')}:{f.get('qop')}:{ha2}")
        return f.get("username") == USER and f.get("response") == expected and f.get("uri") == self.path

    def _handle(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n:
            self.rfile.read(n)
        ok = self._authenticated()
        seen.append((self.command, self.path, ok))
        if not ok:
            return self._answer(401, "", [("WWW-Authenticate", f'Digest qop="auth", realm="{REALM}", nonce="{NONCE}", stale="FALSE"')])
        if self.command == "GET" and self.path == "/ISAPI/PTZCtrl/channels/1/presets":
            return self._answer(200, PRESET_LIST)
        if self.command != "PUT" or not GOTO.match(self.path):
            return self._answer(404)
        if behaviour["delay"]:
            time.sleep(behaviour["delay"])
        if behaviour["mode"] == "notsupport":
            return self._answer(403, NOT_SUPPORTED.format(path=self.path))
        if behaviour["mode"] == "invalid":
            return self._answer(200, NOT_SUPPORTED.format(path=self.path))
        return self._answer(200, OK_BODY.format(path=self.path))

    do_PUT = _handle
    do_GET = _handle


server = ThreadingHTTPServer(("127.0.0.1", 0), Camera)
PORT = server.server_address[1]
threading.Thread(target=server.serve_forever, daemon=True).start()


def freePort():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


print("P1 the URL and the keys")
ip, port = C.getCameraIP(), int(C.getCameraPort())
check("URL from the properties", CP.gotoUrl(1) == f"http://{ip}{'' if port == 80 else f':{port}'}"
                                                   "/ISAPI/PTZCtrl/channels/1/presets/1/goto", CP.gotoUrl(1))
check("port 80 left out, another kept", CP.gotoUrl(2, "1.2.3.4", 80) == "http://1.2.3.4/ISAPI/PTZCtrl/channels/1/presets/2/goto"
      and CP.gotoUrl(2, "1.2.3.4", 8080) == "http://1.2.3.4:8080/ISAPI/PTZCtrl/channels/1/presets/2/goto")
props = (ROOT / "ApplicationConfiguration.properties").read_text(encoding="utf-8", errors="replace")
for key, value, code in (("camera.cycle.start.preset.on", "True", CP.PRESET_ON is True),
                         ("camera.cycle.start.preset", "1", CP.CYCLE_START_PRESET == 1),
                         ("camera.ptz.channel", "1", CP.PTZ_CHANNEL == 1),
                         ("camera.preset.timeout.sec", "5.0", CP.TIMEOUT_SEC == 5.0)):
    check(f"{key}={value} in the properties = code default",
          re.search(rf"^{re.escape(key)}={re.escape(value)}\s*$", props, re.M) is not None and code)

print("P2 right user / password")
seen.clear(); behaviour.update(mode="ok", delay=0.0)
ok, line = CP.gotoPreset(1, "127.0.0.1", PORT, USER, PASSWORD)
check("accepted", ok and "accepted" in line, line)
path1 = "/ISAPI/PTZCtrl/channels/1/presets/1/goto"
check("first try 401 (no auth), then one authenticated PUT .../presets/1/goto",
      seen == [("PUT", path1, False), ("PUT", path1, True)], seen)
seen.clear()
ok, line = CP.gotoPreset(2, "127.0.0.1", PORT, USER, PASSWORD)
check("preset 2 -> .../presets/2/goto", ok and seen[-1] == ("PUT", "/ISAPI/PTZCtrl/channels/1/presets/2/goto", True), seen)

print("P3 wrong password")
seen.clear()
ok, line = CP.gotoPreset(1, "127.0.0.1", PORT, USER, "wrong")
check("refused, HTTP 401", not ok and "401" in line, line)
check("no authenticated request", not any(a for _, _, a in seen), seen)

print("P4 the camera refuses")
behaviour["mode"] = "notsupport"
ok, line = CP.gotoPreset(1, "127.0.0.1", PORT, USER, PASSWORD)
check("HTTP 403 notSupport -> refused, reason in the line", not ok and "403" in line and "notSupport" in line, line)
behaviour["mode"] = "invalid"
ok, line = CP.gotoPreset(1, "127.0.0.1", PORT, USER, PASSWORD)
check("200 with statusCode 4 -> refused", not ok and "statusCode 4" in line, line)
behaviour["mode"] = "ok"

print("P5 nothing listening")
started = time.monotonic()
try:
    ok, line = CP.gotoPreset(1, "127.0.0.1", freePort(), USER, PASSWORD, timeout=2)
    raised = False
except Exception as e:
    ok, line, raised = False, repr(e), True
check("no answer, not raised, within the timeout",
      not ok and not raised and "no answer" in line and time.monotonic() - started < 5, line)

print("P6 the camera's presets")
ok, presets, line = CP.listPresets("127.0.0.1", PORT, USER, PASSWORD)
check("listed: 1 Preset 1, 2 Inspect", ok and presets == [(1, "Preset 1"), (2, "Inspect")], (presets, line))
ok, presets, line = CP.listPresets("127.0.0.1", PORT, USER, "wrong")
check("wrong password -> not ok, HTTP 401", not ok and presets == [] and "401" in line, line)

print("P7 PresetRequester")
sent = []


def sender(preset):
    sent.append(preset)
    return CP.gotoPreset(preset, "127.0.0.1", PORT, USER, PASSWORD)


behaviour["delay"] = 1.0
r = CP.PresetRequester(preset=1, enabled=True, sender=sender)
t0 = time.monotonic()
first = r.request("test start")
returned = time.monotonic() - t0
check("request() returns at once while the camera takes 1 s", first and returned < 0.1, f"{returned:.3f} s")
time.sleep(0.2)
more = [r.request("during"), r.request("during"), r.request("during")]
r.join(5)
time.sleep(0.1)
r.join(5)
check("3 requests during a send -> exactly one more send", all(more) and sent == [1, 1], sent)
check("last result accepted", r.lastResult is not None and r.lastResult[0], r.lastResult)
behaviour["delay"] = 0.0
off = CP.PresetRequester(preset=1, enabled=False, sender=sender)
sent.clear()
check("switched off -> False, nothing sent", off.request("off") is False and (time.sleep(0.2) or sent == []), sent)
calls = []


def raising(preset):
    calls.append(preset)
    if len(calls) == 1:
        raise RuntimeError("stand-in failure")
    return True, "ok"


rr = CP.PresetRequester(preset=1, enabled=True, sender=raising)
rr.request("raise"); rr.join(3)
check("a sender that raises -> result False, not raised", rr.lastResult is not None and rr.lastResult[0] is False, rr.lastResult)
rr.request("again"); rr.join(3)
check("the next request still sent", calls == [1, 1] and rr.lastResult == (True, "ok"), (calls, rr.lastResult))

print("P8 the IOServer (AST)")
src = (ROOT / "costhetaio/commonplc/PLCIOServer.py").read_text(encoding="utf-8")
tree = ast.parse(src)
check("imports PRESET_ON / PresetRequester from camera.CameraPreset",
      any(isinstance(n, ast.ImportFrom) and n.module == "camera.CameraPreset"
          and {a.name for a in n.names} >= {"PRESET_ON", "PresetRequester"} for n in ast.walk(tree)))
check("PresetRequester(enabled=CAMERA_PRESET_ON and not mockInstance) in __init__",
      "PresetRequester(enabled=CAMERA_PRESET_ON and not mockInstance)" in src)
reset = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "resetForNextCycle")
args = [a.arg for a in reset.args.args]
defaults = dict(zip(args[-len(reset.args.defaults):], [ast.literal_eval(d) for d in reset.args.defaults]))
check("resetForNextCycle has cameraPreset=True", defaults.get("cameraPreset") is True, defaults)
body = [s for s in reset.body if not (isinstance(s, ast.Expr) and isinstance(getattr(s, "value", None), ast.Constant))]
firstStmt = ast.unparse(body[0]) if body else ""
check("the preset is asked for before anything else", body and isinstance(body[0], ast.If)
      and "self._cameraPreset.request(reason)" in firstStmt and "cameraPreset" in firstStmt, firstStmt[:120])
callers = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
           and n.func.attr == "resetForNextCycle"]
falseCalls = [ast.unparse(c) for c in callers if any(k.arg == "cameraPreset" and isinstance(k.value, ast.Constant)
                                                       and k.value.value is False for k in c.keywords)]
check("only the redo of an incomplete reset passes cameraPreset=False",
      len(falseCalls) == 1 and "incomplete reset" in falseCalls[0] and len(callers) >= 5, (len(callers), falseCalls))

server.shutdown()
print(f"\nRESULT {passed}/{passed + failed} checks passed" + ("" if not failed else f" - {failed} FAILED"))
sys.exit(1 if failed else 0)
