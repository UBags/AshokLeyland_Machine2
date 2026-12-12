"""Integrated dry-run: PLC sim -> IOServer -> camera/QR sim -> Frontend -> DBServer -> PostgreSQL, plus HeartbeatServer.
Everything except the PLC, camera and QR scanner is the real Machine-2 code. One full cycle, then checks.
"""
import sys, time, threading, collections, types
import pathlib
ROOT = pathlib.Path(__file__).resolve().parents[2]
HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
if sys.platform != 'win32': sys.modules['winsound'] = types.SimpleNamespace(PlaySound=lambda *a, **k: None, SND_FILENAME=0, SND_ASYNC=0, Beep=lambda *a: None)
import numpy as np, cv2, psycopg2
from redis import Redis

# ---------------- fake Allen-Bradley PLC ----------------
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _plc_sim import setup, setting_tags        # COSTHETA_PLC_VENDOR=siemens -> SiemensPLCDataIO on a simulated S7 data block
IOServer, TAGS, WRITES, LOCK, VENDOR = setup("Production")
print(f"=== PLC vendor: {VENDOR} ({IOServer.__module__}) ===", flush=True)
from statemachine.StateMachine import MachineState as MS
from utils.RedisUtils import *
import persistence.Persistence as P

r = Redis('localhost', 6379); clearQueues(r)
P.setDatabaseName("Production"); P.makeFoldersForImages(mode_data_subfolder=P.getDataSubFolder())
TAGS[IOServer.PLC_PC_WatchTag] = 1234

src = cv2.imread(str(HERE / "m1_frontend_sample.png"))
COLS = [0, 273, 546, 819, 1092, 1366, 1638]; ROWS = [255, 537]
def photo(rw, c): x0, y0 = COLS[c], ROWS[rw]; return src[y0 + 42: y0 + 238, x0 + 8: x0 + 266].copy()
IMG = {MS.READ_TAKE_PICTURE_FOR_CHECKING_KNUCKLE: photo(0, 0), MS.READ_TAKE_PICTURE_FOR_CHECKING_HUB_AND_BOTTOM_BEARING: photo(0, 1),
       MS.READ_TAKE_PICTURE_FOR_CHECKING_TOP_BEARING: photo(0, 2), MS.READ_TAKE_PICTURE_FOR_CHECKING_NUT_AND_PLATEWASHER: photo(0, 3),
       MS.READ_TAKE_PICTURE_FOR_CHECKING_BUNG_FOR_COMPONENT_PRESS: photo(0, 6)[:, :250], MS.READ_TAKE_PICTURE_FOR_CHECKING_NO_BUNG: photo(1, 1),
       MS.READ_TAKE_PICTURE_FOR_CHECKING_SPLITPIN_AND_WASHER: photo(1, 3), MS.READ_TAKE_PICTURE_FOR_CHECKING_CAP: photo(1, 4),
       MS.READ_TAKE_PICTURE_FOR_CHECKING_BUNG_FOR_CAP_PRESS: photo(1, 5)}
QR = "8201206$400102VA1C$22881$15.10.2026$C5211702$MEK$40cR4-B$1$SPDL ASSY-KNURH$SNPL-MAT$"   # DOSTPLUS RHS

# ---------------- simulated QR scanner + camera servers (incl. their heartbeats) ----------------
SCAN = threading.Event()
def qr_and_camera():
    rq = Redis('localhost', 6379); pending = False; lastHb = 0
    while True:
        if time.time() - lastHb > 0.5:
            sendHeartbeatFromCameraServerToHeartbeatServer(rq, ALIVE); sendHeartbeatFromQRCodeServerToHeartbeatServer(rq, ALIVE); lastHb = time.time()
        _, d = getData(rq, io2qrcodeq, block=50)
        if d: pending = True
        if pending and SCAN.is_set():
            SCAN.clear(); pending = False
            sendDataFromQRCodeServerToFEServer(rq, qrCode=QR, displayString="DOSTPLUS - RHS - 2.5T : 22881 : 15.10.2026", qrCodeStatus=ok)
            sendDataFromQRCodeServerToIOServer(rq, qrCode=QR, qrCodeStatus=ok)
        _, st, take = readDataInCameraServerFromIOServer(rq, block=50)
        if take:
            time.sleep(0.4)
            sendDataFromCameraServerToFEServer(rq, originalImage=IMG[st], processedImage=IMG[st], result=ok, currentMachineState=st)
            sendDataFromCameraServerToIOServer(rq, result=ok, currentMachineState=st)
threading.Thread(target=qr_and_camera, daemon=True).start()

# ---------------- PLC sequence ----------------
def wait_for(pred, timeout=15.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if pred(): return True
        time.sleep(0.05)
    return False
def check(trig, done):
    with LOCK: TAGS[trig] = True
    assert wait_for(lambda: TAGS[done] is True), f"timeout {done}"
    time.sleep(1.5)                      # leave time for the frontend to show the image
    with LOCK: TAGS[trig] = False; TAGS[done] = False
def value(setT, valT, v, rotationDone=None):
    with LOCK:
        TAGS[valT] = v
        if rotationDone is not None and IOServer.PLC_PC_Station2RotationDuringTighteningDone:   # Siemens only
            TAGS[IOServer.PLC_PC_Station2RotationDuringTighteningDone] = rotationDone
        TAGS[setT] = True
    time.sleep(2.5)
def pulse(t):
    with LOCK: TAGS[t] = True
    time.sleep(1.0)
    with LOCK: TAGS[t] = False

RESULT = {}
def plc():
    time.sleep(12)                       # IOServer + frontend start-up
    SCAN.set()
    with LOCK: TAGS[IOServer.PLC_PC_CheckQRCode] = True
    assert wait_for(lambda: TAGS[IOServer.PC_PLC_QRCodeCheckDone] is True), "QR"
    RESULT['settings'] = {t: v for t, v in WRITES if t in setting_tags(IOServer)}
    time.sleep(1.0)
    with LOCK: TAGS[IOServer.PLC_PC_CheckQRCode] = False; TAGS[IOServer.PC_PLC_QRCodeCheckDone] = False
    check(IOServer.PLC_PC_CheckKnuckle, IOServer.PC_PLC_KnuckleCheckDone)
    check(IOServer.PLC_PC_CheckHub, IOServer.PC_PLC_HubCheckDone)
    check(IOServer.PLC_PC_CheckHubAndSecondBearing, IOServer.PC_PLC_HubAndSecondBearingCheckDone)
    check(IOServer.PLC_PC_CheckNutAndPlateWasher, IOServer.PC_PLC_NutAndPlateWasherCheckDone)
    value(IOServer.PLC_PC_Station2TorqueValueSet, IOServer.PLC_PC_Station2TorqueValue, 19.08, rotationDone=True)
    check(IOServer.PLC_PC_CheckNoCapBung, IOServer.PC_PLC_NoCapBungCheckDone)
    pulse(IOServer.PLC_PC_ComponentPressDone)
    check(IOServer.PLC_PC_CheckNoBung, IOServer.PC_PLC_NoBungCheckDone)
    value(IOServer.PLC_PC_Station2TorqueValueSet, IOServer.PLC_PC_Station2TorqueValue, 19.03, rotationDone=False)
    check(IOServer.PLC_PC_CheckSplitPinAndWasher, IOServer.PC_PLC_SplitPinAndWasherCheckDone)
    check(IOServer.PLC_PC_CheckCap, IOServer.PC_PLC_CapCheckDone)
    check(IOServer.PLC_PC_CheckBung, IOServer.PC_PLC_BungCheckDone)
    pulse(IOServer.PLC_PC_CapPressDone)
    value(IOServer.PLC_PC_Station3TorqueValueSet, IOServer.PLC_PC_Station3TorqueValue, 2.41)
    RESULT['plc_done'] = True

# ---------------- real servers ----------------
from persistence.DBServer import startDBServer
from monitorAllConnections.HeartbeatAndAlarmServer import startHeartbeatAndAlarmServer
threading.Thread(target=startDBServer, kwargs=dict(mode="Production", username="admin"), daemon=True).start()
threading.Thread(target=startHeartbeatAndAlarmServer, daemon=True).start()
threading.Thread(target=lambda: IOServer(mode="Production"), daemon=True).start()

from frontend.AshokLeylandFrontEnd import AshokLeylandFrontEnd, app
from PySide6.QtCore import QTimer
orig_final = AshokLeylandFrontEnd.doFinalProcessing
def patched_final(self, *args, **kwargs):     # doFinalProcessing(delayMsec=...) since CHANGES 89
    if self.largeImageWindow.isVisible(): self.largeImageWindow.hide()
    self.grab().save(str(HERE / "integrated_end_of_cycle.png"))
    orig_final(self, *args, **kwargs)
    QTimer.singleShot(14000, app.quit)        # DB server polls every 5 s
AshokLeylandFrontEnd.doFinalProcessing = patched_final
# state sync (CHANGES 108): the frontend's STATE-SYNC lines (no logging server in this run), checked at the end
import frontend.AshokLeylandFrontEnd as _feModule
SYNC = []
_feModule.StateSyncWorker._log = staticmethod(lambda level, text: SYNC.append(text))
gfe = AshokLeylandFrontEnd(mode="Production", username="admin", role="Administrator")
threading.Thread(target=plc, daemon=True).start()
QTimer.singleShot(150000, app.quit)
app.exec()

c = psycopg2.connect(user="postgres", password="postgres", host="127.0.0.1", database="ashok_leyland_production"); cur = c.cursor()
cur.execute("""select model_name, lhs_rhs, model_tonnage, nut_tightening_torque_1, nut_tightening_torque_2, free_rotation_torque_1,
               check_knuckle_result, check_bung_for_component_press_result, component_press_done, check_no_bung_result,
               check_splitpin_and_washer_result, check_cap_result, check_bung_cap_press_result, cap_press_done,
               ok_notok_result, username, setting_rotation_rpm, setting_tightening_torque1_setpoint,
               setting_tightening_torque2_setpoint, setting_no_of_rotation1_ccw, setting_no_of_rotation1_cw, setting_rotation_order,
               setting_initial_tightening_speed, setting_final_tightening_speed, setting_initial_hub_rotation_speed,
               setting_final_hub_rotation_speed, setting_torque_for_speed_changeover,
               nut_tightening_torque_1_rotation_done, nut_tightening_torque_2_rotation_done from al_hub_and_disc_assembly_schema.hub_and_disc_assembly_data
               where qr_code = %s order by record_id desc limit 1""", (QR,))
print("RESULT plc sequence completed:", RESULT.get('plc_done'))
print("RESULT state-2 settings written:", RESULT.get('settings'))
print("RESULT DB row:", cur.fetchone())
print("RESULT state sync (real IOServer and frontend):", [t for t in SYNC if "MISMATCH" in t or "CYCLE" in t or "GAP" in t]
      or "no CYCLE line", "| START seen:", any(t.startswith("STATE-SYNC START") for t in SYNC))
import os; os._exit(0)
