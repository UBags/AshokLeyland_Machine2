"""
DryRun_SplitPin_Switch - the split pin and washer check's ON / OFF switch (CHANGES 307): Machine Settings in the
frontend -> Redis key + message -> the camera server at every split pin check; the frontend's flag and the DB remarks.

  W1  utils.RedisUtils: the key - missing / "on" / "off" / anything else; the camera server's read is ON unless the key
      says "off", and ON when Redis cannot be reached; setSplitPinCheckSwitch writes the key and a message (who, when),
      the camera server's message read returns them oldest first and deletes them; the stream stays capped
  W2  camera server -> frontend: sendDataFromCameraServerToFEServer(skipped=True) -> readDataInFEServerFromCameraServer(
      withSkipped=True) gives True as the sixth value; a result without the field gives False; withSkipped=False keeps
      the five values
  W3  frontend -> DB server: the record's remarks (sendDataFromFEServerToDatabaseServer(remarks=...)) read back with
      returnRemarks=True; a record without the field reads ""; the DB server's remarks = DUPLICATE; <frontend's>
  W4  the camera server (ConverterScalerAndProcessor.processItem) at the split pin state: switch OFF -> OK, no check run
      (no job for the worker), no alarm, the first picture as original and processed, skipped in the answer to the
      frontend and the switch messages logged; switch ON -> the check runs (runAssessment called) and its verdict is
      the answer; other states never read the switch
  W5  Machine Settings: switchSplitPinCheckFromMachineSettings - cancelled / wrong password -> nothing changed; right
      password -> the setter called with the new value; setter fails -> error shown
  W6  the results tile: setSplitPinCheckOff(True) -> title "Split Pin & Washer (OFF)", its font never larger than the
      other titles'; (False) -> the title as before (PySide6, offscreen)

Needs Redis on localhost:6379 (W1 - W4); W4 imports the camera server (torch, mobile_sam, ultralytics importable);
W6 PySide6. A part whose modules cannot be imported here is reported SKIPPED (not passed).
Run from the project root:   python test/machine2_dryrun/DryRun_SplitPin_Switch.py
"""
import os
import pathlib
import sys
import traceback

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
os.environ["COSTHETA_PLC_VENDOR"] = "siemens" if HERE.name.startswith("machine2") else "allenbradley"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok)))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail and not ok else ""), flush=True)


def skipped(name, why):
    RESULTS.append((name, None))
    print(f"  SKIPPED  {name} - {why}", flush=True)


def w1(r, RU):
    print("W1 Redis key and messages")
    r.delete(RU.SPLITPIN_CHECK_KEY, RU.SPLITPIN_CHECK_STREAM)
    check("W1 missing key -> ON", RU.readSplitPinCheckSwitch(r) is True)
    check("W1 set OFF -> key off, read OFF", RU.setSplitPinCheckSwitch(r, False, user="sup1") and
          r.get(RU.SPLITPIN_CHECK_KEY) == b"off" and RU.readSplitPinCheckSwitch(r) is False)
    check("W1 set ON -> read ON", RU.setSplitPinCheckSwitch(r, True, user="adm1") and RU.readSplitPinCheckSwitch(r) is True)
    r.set(RU.SPLITPIN_CHECK_KEY, "maybe")
    check("W1 anything but 'off' -> ON", RU.readSplitPinCheckSwitch(r) is True)
    r.set(RU.SPLITPIN_CHECK_KEY, " OFF ")
    check("W1 ' OFF ' -> OFF", RU.readSplitPinCheckSwitch(r) is False)
    msgs = RU.readSplitPinCheckSwitchMessagesInCameraServerFromFEServer(r)
    check("W1 messages oldest first, with the user", [(v, u) for _, v, u in msgs] == [("off", "sup1"), ("on", "adm1")], str(msgs))
    check("W1 messages deleted once read", RU.readSplitPinCheckSwitchMessagesInCameraServerFromFEServer(r) == [])
    for i in range(RU.SPLITPIN_CHECK_STREAM_MAXLEN + 30):
        RU.setSplitPinCheckSwitch(r, i % 2 == 0, user=f"u{i}")
    check("W1 stream capped", r.xlen(RU.SPLITPIN_CHECK_STREAM) <= RU.SPLITPIN_CHECK_STREAM_MAXLEN, str(r.xlen(RU.SPLITPIN_CHECK_STREAM)))
    RU.readSplitPinCheckSwitchMessagesInCameraServerFromFEServer(r)
    from redis import Redis
    dead = Redis("127.0.0.1", 6399, socket_connect_timeout=0.2)
    check("W1 Redis unreachable: camera server reads ON", RU.readSplitPinCheckSwitch(dead) is True)
    check("W1 Redis unreachable: frontend's write fails", RU.setSplitPinCheckSwitch(dead, False) is False)
    check("W1 Redis unreachable: no messages, no exception", RU.readSplitPinCheckSwitchMessagesInCameraServerFromFEServer(dead) == [])
    r.delete(RU.SPLITPIN_CHECK_KEY)


def w2(r, RU):
    print("W2 camera server -> frontend: skipped")
    from statemachine.StateMachine import MachineState as MS
    st = MS.READ_TAKE_PICTURE_FOR_CHECKING_SPLITPIN_AND_WASHER
    pic = np.full((72, 128, 3), 120, np.uint8)
    r.delete(RU.camera2feq, RU.ACTIVE_CAMERA_REQUEST_KEY)
    RU.sendDataFromCameraServerToFEServer(r, pic, pic, RU.ok, st, skipped=True)
    got = RU.readDataInFEServerFromCameraServer(r, block=200, withSkipped=True)
    check("W2 skipped=True -> six values, last True", len(got) == 6 and got[3] == RU.ok and got[5] is True, str(got[3:]))
    RU.sendDataFromCameraServerToFEServer(r, pic, pic, RU.notok, st)
    got = RU.readDataInFEServerFromCameraServer(r, block=200, withSkipped=True)
    check("W2 no field -> False", len(got) == 6 and got[5] is False and got[3] == RU.notok)
    RU.sendDataFromCameraServerToFEServer(r, pic, pic, RU.ok, st, skipped=True)
    got = RU.readDataInFEServerFromCameraServer(r, block=200)
    check("W2 withSkipped=False -> five values", len(got) == 5 and got[3] == RU.ok)
    got = RU.readDataInFEServerFromCameraServer(r, block=50, withSkipped=True)
    check("W2 empty queue -> six values, nothing read", len(got) == 6 and got[3] is None and got[5] is False)


def w3(r, RU):
    print("W3 frontend -> DB server: remarks")
    r.delete(RU.fe2dbq)
    kw = {}
    import inspect
    for name, prm in inspect.signature(RU.sendDataFromFEServerToDatabaseServer).parameters.items():
        if prm.default is inspect.Parameter.empty and name not in ("redisConnection", "qrCode"):
            kw[name] = None if "Picture" in name else (RU.ok if "Result" in name or name in ("componentPressDone", "pressDone", "overallResult")
                                                         else ("2026-12-01 10:00:00" if "Datetime" in name else 1.0))
    RU.sendDataFromFEServerToDatabaseServer(r, qrCode="QR-W3-1", remarks="Split pin and washer check OFF (not run)", **kw)
    got = RU.readDataInDatabaseServerFromFEServer(r, block=200, returnRotationDone=True, returnAbort=True,
                                                   returnBypassed=True, returnRemarks=True, returnMessageId=True)
    check("W3 remarks read back", got[0] and got[2] == "QR-W3-1" and got[-2] == "Split pin and washer check OFF (not run)", str(got[-2:]))
    RU.sendDataFromFEServerToDatabaseServer(r, qrCode="QR-W3-2", **kw)
    got = RU.readDataInDatabaseServerFromFEServer(r, block=200, returnRotationDone=True, returnAbort=True,
                                                   returnBypassed=True, returnRemarks=True)
    check("W3 no remarks -> ''", got[0] and got[-1] == "")
    RU.sendDataFromFEServerToDatabaseServer(r, qrCode="QR-W3-3", **kw)
    got = RU.readDataInDatabaseServerFromFEServer(r, block=200, returnRotationDone=True, returnAbort=True, returnBypassed=True)
    check("W3 without returnRemarks the tuple is as before", got[0] and isinstance(got[-1], bool))
    src = (ROOT / "persistence" / "DBServer.py").read_text()
    expr = src.split("remarks = ", 1)[1].split("\n")[0].rstrip(",")
    for dup, rec, want in ((True, "X", "DUPLICATE; X"), (False, "X", "X"), (True, "", "DUPLICATE"), (False, "", "")):
        got = eval(expr, {}, dict(qrCodeExists=dup, recordRemarks=rec))
        check(f"W3 DB server remarks (duplicate {dup}, frontend '{rec}') -> '{want}'", got == want, repr(got))


def w4(r, RU):
    print("W4 camera server at the split pin state")
    try:
        import camera.CameraProcessorServer as cps
    except Exception as e:
        skipped("W4 camera server", f"camera.CameraProcessorServer not importable here ({type(e).__name__}: {e})")
        return
    from statemachine.StateMachine import MachineState as MS
    SP, KN = MS.READ_TAKE_PICTURE_FOR_CHECKING_SPLITPIN_AND_WASHER, MS.READ_TAKE_PICTURE_FOR_CHECKING_TOP_BEARING
    proc = object.__new__(cps.ConverterScalerAndProcessor)
    proc.redisConnection, proc.debugOtherExceptions = r, False
    calls, alarms = [], []
    proc.runAssessment = lambda state, images: (calls.append(state) or (False, images[0], images[0], None))
    realAlarm, realPersist = cps.sendAlarmSignalToHeartbeatServer, cps.ImageProcessor.persistState
    cps.sendAlarmSignalToHeartbeatServer = lambda **k: alarms.append(1)
    cps.ImageProcessor.persistState = staticmethod(lambda: None)
    try:
        def item(state):
            w, h = proc.getTargetWidthAndHeight(state)
            pic = np.full((h, w, 3), 90, np.uint8)
            pic[0, 0] = (1, 2, 3)
            return {cps.currentMachineStateKeyString: state, cps.FIRST_PICTURE: pic, cps.SECOND_PICTURE: pic,
                    cps.THIRD_PICTURE: pic, cps.requestIdKeyString: "req-w4"}, pic

        def answers():
            fe = RU.readDataInFEServerFromCameraServer(r, block=200, filterStale=False, withSkipped=True)
            io = r.xrange(RU.camera2ioq)
            r.delete(RU.camera2ioq)
            return fe, io
        r.delete(RU.camera2feq, RU.camera2ioq, RU.SPLITPIN_CHECK_STREAM)
        RU.setSplitPinCheckSwitch(r, False, user="sup1")
        it, pic = item(SP)
        proc.processItem(it)
        fe, io = answers()
        check("W4 OFF: no check run", calls == [], str(calls))
        check("W4 OFF: OK to the frontend, skipped, the picture as taken",
              fe[3] == RU.ok and fe[5] is True and fe[1] is not None and tuple(fe[1][0, 0]) == (1, 2, 3), str(fe[3:]))
        check("W4 OFF: OK to the IOServer", len(io) == 1 and io[0][1].get(b"result") == RU.ok.encode(), str(io))
        check("W4 OFF: no alarm", alarms == [])
        check("W4 OFF: the switch message read (and deleted)", r.xlen(RU.SPLITPIN_CHECK_STREAM) == 0)
        RU.setSplitPinCheckSwitch(r, True, user="sup1")
        proc.processItem(item(SP)[0])
        fe, io = answers()
        check("W4 ON: the check runs", calls == [SP], str(calls))
        check("W4 ON: its NOT OK to the frontend, not skipped, alarm",
              fe[3] == RU.notok and fe[5] is False and alarms == [1], str((fe[3:], alarms)))
        calls.clear(); alarms.clear()
        r.delete(RU.SPLITPIN_CHECK_KEY)
        proc.processItem(item(SP)[0])
        answers()
        check("W4 key missing: the check runs", calls == [SP])
        calls.clear()
        RU.setSplitPinCheckSwitch(r, False)
        proc.processItem(item(KN)[0])
        fe, _ = answers()
        check("W4 another state with the switch OFF: its check runs, not skipped", calls == [KN] and fe[5] is False)
        src = (ROOT / "camera" / "CameraProcessorServer.py").read_text()
        check("W4 assessPictures: the split pin state has its own one-picture branch, out of the vote",
              "if is_split_pin:" in src and "not is_split_pin" in src.split("Original voting mechanism")[0])
    finally:
        cps.sendAlarmSignalToHeartbeatServer, cps.ImageProcessor.persistState = realAlarm, realPersist
        r.delete(RU.SPLITPIN_CHECK_KEY, RU.SPLITPIN_CHECK_STREAM, RU.camera2feq, RU.camera2ioq)


def w5():
    print("W5 Machine Settings switch")
    try:
        import frontend.SimplePopups as P
    except Exception as e:
        skipped("W5 Machine Settings", f"frontend.SimplePopups not importable here ({type(e).__name__}: {e})")
        return
    saved = P.getJustPassword, P.showErrorMessage, P.machineSettingsPassword
    errors, setterCalls = [], []
    P.showErrorMessage = lambda msg, *a, **k: errors.append(msg)
    P.machineSettingsPassword = lambda: "set-pw"
    setter = lambda on: setterCalls.append(on) or True
    try:
        P.getJustPassword = lambda *a, **k: ""
        check("W5 cancelled -> nothing changed", P.switchSplitPinCheckFromMachineSettings(False, setter) is False
              and setterCalls == [] and errors == [])
        P.getJustPassword = lambda *a, **k: "wrong"
        check("W5 wrong password -> nothing changed, error", P.switchSplitPinCheckFromMachineSettings(False, setter) is False
              and setterCalls == [] and len(errors) == 1)
        P.getJustPassword = lambda *a, **k: "set-pw"
        check("W5 right password -> OFF", P.switchSplitPinCheckFromMachineSettings(False, setter, "sup1") is True
              and setterCalls == [False])
        check("W5 right password -> ON", P.switchSplitPinCheckFromMachineSettings(True, setter) is True and setterCalls == [False, True])
        errors.clear()
        check("W5 setter fails (Redis) -> False, error", P.switchSplitPinCheckFromMachineSettings(False, lambda on: False) is False
              and len(errors) == 1)
        import inspect
        check("W5 the dialog takes splitPinCheck", "splitPinCheck" in inspect.signature(P.updateMachineSettingsDialog).parameters)
    finally:
        P.getJustPassword, P.showErrorMessage, P.machineSettingsPassword = saved


def w6():
    print("W6 results tile title")
    try:
        from frontend.CosThetaMonitorDimensions import getAppInstance
        app = getAppInstance()
        from frontend.newwidgets.CosThetaResultsContainer import CosThetaResultsContainer
    except Exception as e:
        skipped("W6 results tile", f"PySide6 / the frontend widgets not importable here ({type(e).__name__}: {e})")
        return
    c = CosThetaResultsContainer()
    c.resize(1600, 900)
    c.show()
    app.processEvents()
    c.calculateAndSetIdealFontsForTitlesAndResults()
    t = c.splitpin_and_washer_check_container
    base = t.title_label.font().pointSize()
    others = {x.title_label.font().pointSize() for x in c.outcomeContainers() if x is not t}
    c.setSplitPinCheckOff(True)
    app.processEvents()
    check("W6 OFF -> '(OFF)' in the title", t.title_label.text().endswith("(OFF)"), t.title_label.text())
    check("W6 OFF -> its font not larger than before, the others unchanged",
          t.title_label.font().pointSize() <= base and {x.title_label.font().pointSize() for x in c.outcomeContainers() if x is not t} == others)
    c.calculateAndSetIdealFontsForTitlesAndResults()          # as after a change of language
    check("W6 refit while OFF: the other titles keep their size",
          {x.title_label.font().pointSize() for x in c.outcomeContainers() if x is not t} == others)
    c.setSplitPinCheckOff(False)
    app.processEvents()
    check("W6 ON -> the title as before, its size back", not t.title_label.text().endswith("(OFF)") and t.title_label.font().pointSize() == base,
          f"{t.title_label.text()} {t.title_label.font().pointSize()} vs {base}")


def main() -> int:
    import utils.RedisUtils as RU
    from redis import Redis
    r = Redis("127.0.0.1", 6379)
    try:
        r.ping()
    except Exception as e:
        print(f"Redis on localhost:6379 not reachable ({e})\nRESULT: FAIL (no Redis)")
        return 1
    for part in (lambda: w1(r, RU), lambda: w2(r, RU), lambda: w3(r, RU), lambda: w4(r, RU), w5, w6):
        try:
            part()
        except Exception:
            traceback.print_exc()
            RESULTS.append(("exception", False))
    passed = sum(1 for _, ok in RESULTS if ok)
    failed = [n for n, ok in RESULTS if ok is False]
    skips = [n for n, ok in RESULTS if ok is None]
    print(f"\n{passed} passed, {len(failed)} failed, {len(skips)} skipped")
    for n in failed:
        print(f"  FAILED: {n}")
    print("RESULT:", "PASS" if not failed and not skips else ("FAIL" if failed else "INCOMPLETE (parts skipped)"))
    return 0 if not failed and not skips else 1


if __name__ == "__main__":
    sys.exit(main())
