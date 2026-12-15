# Machine 2 (Hub and Disc Assembly): Low-Level Design

| | |
|---|---|
| Document | Low-level design (LLD) |
| Read with | `HLD.md` (overview), `PLC_Interface_Spec.md` (PLC tags and timings) |
| Code at | Branch `main` (until 2026-11-22: `machine2-io-fe-db-cam`) |

---

## 1. MainProgram (`MainProgram.py`)

At import, MainProgram connects to Redis (3 attempts, 10 s apart, then exit). It does not flush Redis there: on Windows
every server process re-imports MainProgram (spawn). `main()` then runs these steps in order:

1. `setLogProcess("mainprogram")`; **the model files** (`checkModelFilesPresent`, `utils/ModelsCheck.py`, CHANGES §175): every file in `models.required.files` (the two weights files `camera/ModelManager.py` loads, relative to the folder of MainProgram.exe) must exist, not be empty and have its size in `models.required.sizes` (40,728,226 / 140,395,126 bytes, CHANGES §176; empty = not checked) - otherwise the missing files are printed, a message is shown on the screen for `models.missing.message.sec` (5 s, the full time even if OK is pressed sooner) and MainProgram exits (code 1) before clearing Redis or starting any process. Then `clearQueues` (flushes the Redis db, trims the queues), then `checkRedisHealth`. If the check fails, print the reason and `sys.exit(1)`.
2. Start P1 (the logging server), then the picture clean-up in a background thread (`utils/PictureRetention.py`,
   CHANGES §110): picture files older than `picture.retention.days.trial` (30) under `picture.saving.dir.for.mode.trial`
   and older than `picture.retention.days.main` (60) under `basefolder.for.images` `Test/` and `Production/` are
   deleted, with every sub-folder; other files (FailedRecords JSON) are left; an empty folder is removed only if it
   was already older than the limit (today's folder, made at the same time, stays). One "Picture clean-up:" line per
   folder (count, MB, time). 0 turns a clean-up off.
3. Start-up screen; `setDatabaseName` for both databases (creates the database, schema, tables, indexes, default machine settings and users; since CHANGES §174 before the mode dialog); then the start-up `doBackup()` (pg_dump of the production database) **in a thread** (`startDatabaseBackupThread`, non-daemon; "Database backup at start-up done in N s"), so the mode and login dialogs no longer wait for it; ping the camera and PLC addresses (a warning only). The schema step must come first: its `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` waits for pg_dump's table locks, while the login's reads do not.
   After the login: "Running application in <mode> mode", then, when `save.all.pictures.because.its.in.trial.mode=True`, "Images will ALSO be saved in <picture.saving.dir.for.mode.trial>" for 2 s (`showTrialPictureSavingNotice`).
4. `chooseMode()` (Test / Production); `setDatabaseName(mode, createDB=False)` selects the chosen database (and its picture folders). Login: `login.straight.through=True` (CHANGES §401) logs in as `login.straight.through.username` (admin, an active Administrator) without the dialog (`loginStraightThrough`); otherwise, or if that user is not usable, the login dialog (`login()`). Every exit before the servers start (no mode, login cancelled, 5 failed logins) first waits for the backup (`waitForDatabaseBackup`).
5. Login: up to 5 tries.
6. Start P2 camera, P3 QR, P4 IO, P6 FE, P7 HB and P5 DB, in that order; before P5, `waitForDatabaseBackup` (the DB server's own `setDatabaseName` would wait for the backup's locks and hold up the queries queued behind it; "Waited N s for the database backup before starting the DB server" when it did wait). Every process first calls `setLogProcess(<name>)`, which sets the per-process log levels, crash capture and live configuration.
7. Start `ProcessSupervisor` (`utils/ProcessSupervisor.py`), which restarts a dead process through `startProcess(target, args)`; the camera server is started with `stateFile=None` and restarted with the state file (`supervisor.add(..., restartArgs=...)`).
MainProgram's red / green / blue / yellow printers are `utils/CosThetaPrintUtils`'s (since CHANGES §110; red and
green were `CosThetaFileUtils`'s console-only printers before), so its lines also go to the log file once
`setLogProcess` has run.

8. `monitorStop` waits for `stopcommandQ` (read from its start and never trimmed, so every process sees the one stop; `getStopCommandFromQueue` ignores a stop sent before the reading process started - one left by an earlier run, CHANGES §111), then sends the stop and collects each `stoppedresponseQ`, ends the processes and backs up the database (`doBackup`; before CHANGES §84 this never ran, because `stopProcesses` ended the thread with `sys.exit`).

**ProcessSupervisor.** Every `supervisor.check.interval.sec` (2 s), `checkOnce()` restarts each registered process that has died. This is enabled by `supervisor.restart.dead.processes`. Restarts are limited to `supervisor.max.restarts.per.hour` (10) for each process; above that the process is left down and logged. Supervision stops once `isStopping()` is true.

## 2. IOServer (`costhetaio/commonplc/`)

### 2.1 Modules

| File | Content |
|---|---|
| `PLCDataIO.py` | Abstract tag I/O: `open`, `close`, `connected`, `read`, `write`, `readMany`; a failed read or write raises `PLCIOError`. Implementations `costhetaio/allenbradley/AllenBradleyPLCDataIO.py` (pycomm3) and `costhetaio/siemens/SiemensPLCDataIO.py` (pyS7 through `plc_backend.py`) |
| `PLCDataIOFactory.py` | Picks the Siemens or Allen-Bradley implementation from `plc.vendor` |
| `MockPLC.py`, `MockPLCDataIO.py` | In-memory PLC for `PLCIOServer(mockInstance=True)` (the Mock-PLC test window); TEST mode uses the real PLC |
| `PLCIOServer.py` | `PLCIOServer`, `UpdateTagsToDefaultProcessor` and `DelayedJobScheduler` |
| `../siemens/IOServerProperties.yaml` | Siemens connection and tag addresses |

### 2.2 Threads in `PLCIOServer`

| Thread | Method | Period | Job |
|---|---|---|---|
| Read loop | `launchReadLoopThread` | `plc.read.interval` 0.2 s | Reads the tags of the current read state (`getCurrentTagsToBeRead`) and calls `process_current_read_state` |
| Write loop | `launchWriteTagsLoopThread` | `plc.write.interval` 0.1 s | Write states: waits for the camera or QR answer (20 s timeout) and runs `perform_write_state_action` |
| Connection | `launchConnectionMonitoringThread` | 1 s | `_connectionCheckStep`; reconnects; checks WatchTag |
| PC heartbeat | `launchHeartbeatThread` | 0.5 s | Sends `io2hb.q`: DEAD while the PLC is not connected, or the read or write loop is not running or has not gone round for `heartbeat.work.loop.max.silence.sec` (60 s) |
| Connection status toggle | started by `launchThreadForUpdatingCombinedHeartbeat` | 2 s | Toggles `PC_PLC_ConnectionStatusTag` (own thread since CHANGES §84, so an abort on the status thread does not stop it) |
| Server statuses | `launchThreadForUpdatingCombinedHeartbeat` | on message | Reads `hb2io.q`, then `_applyServerStatuses` |
| Emergency | `launchEmergencyMonitoringThread` | 1 s | `PLC_PC_EmergencyAbort`, then `abortCycle` |
| FE abort | `launchFrontendAbortListenerThread` | blocking read | `fe2io.q`: `Abort` -> `abortCycle`; `FrontendAbortRequest` -> `handleFrontendAbortRequest` (writes `PC_PLC_CycleAborted` = True, 3 attempts; aborts only if written, else logs) |
| Stop | `launchMonitorStopCommandThread` | blocking read | Orderly stop |
| Tag dump | `launchTagRequestListenerThread` | blocking read | `publishTags` → every tag's value on `receiveTags` (test windows) |
| Tag defaults | `UpdateTagsToDefaultProcessor` | queue | Kept; no longer used (the torque and press resets are scheduler jobs) |
| Delayed jobs | `DelayedJobScheduler` ("PLC Handshake Reset Scheduler") | one thread, time-ordered jobs | Torque Set / Value reset `plc.handshake.torquevalues.reset.delay.sec` (2.0 s) after the read; press Done `plc.handshake.componentpress.reset.delay.sec` (1.5 s) after the read |

The state is held in `MachineState` (`statemachine/StateMachine.py`). A change of state goes through `_onStateChange`, which first publishes it for the frontend (`_publishState`: `io2festate.q` and `io:state`, sequence number per change, reason; `docs/state_sync.md`), then audits it (`STATE A -> B  (seq N, published)`), records cycle times and sets `log:cycleContext`. The state at start is published too (reason `IOServer start`).

### 2.3 State table

The trigger in each state is the tag read in that state; the write states write the OK/Done of that check.

| # | State | Tag read | On the event |
|---|---|---|---|
| 1 | READ_QR_CODE | CheckQRCode | Arm the QR server (`io2qrcode.q`) → 2 |
| 2 | WRITE_QR_CODE | (QR answer) | `writeCycleSettingsToPLC`, then the QR handshake. OK → 3; NOT OK → 1 |
| 3/4 | Knuckle | CheckKnuckle | Picture request → result handshake. OK → 5; NOT OK → 3 |
| 5/6 | Hub and bottom bearing | CheckHub | Same. OK → 7 |
| 7/8 | Top bearing | CheckBearing | Same. OK → 9 |
| 9/10 | Nut and plate washer | CheckNutAndPlateWasher | Same. OK → 11 |
| 11 | READ_TIGHTENING_TORQUE_1_DONE | Station2TorqueValueSet | → 12 |
| 12 | READ_TIGHTENING_TORQUE_1 | Station2TorqueValue (float), RotationDuringTighteningDone | Value to FE; Set, Value and RotationDuringTighteningDone reset 2.0 s later → 13. Bypassed (`PC_PLC_Skip_Second_Tightening` True written in state 2): to FE with moveTo = 20 → 20 (13–19 skipped) |
| 13/14 | Bung for component press | CheckBungForComponentPress | Handshake. OK → 15 |
| 15 | READ_COMPONENT_PRESS_DONE | ComponentPressDone | To FE; reset after 1.5 s → 16 |
| 16/17 | No bung | CheckNoBung | Handshake. OK → 18 |
| 18 | READ_TIGHTENING_TORQUE_2_DONE | Station2TorqueValueSet | → 19 |
| 19 | READ_TIGHTENING_TORQUE_2 | Station2TorqueValue, RotationDuringTighteningDone | To FE; reset after 2.0 s → 20 |
| 20/21 | Split pin and washer | CheckSplitPinAndWasher (CHANGES 307: unpainted legs; since CHANGES 459 study v5's check, `camera/SplitPinV5` - three gammas of MobileSAM + YOLO on the disc round the hub-check centre, hub holes, washer masks that agree, the head by v3's rules / v1's oval, legs, region X; the v2 method of CHANGES 337 - 458 kept; one picture). Switched off in Machine Settings (`camera:splitPinCheck=off`): pictures taken, check not run, OK, `skipped` to the frontend, record remarks | Handshake. OK → 22 |
| 22/23 | Cap | CheckCap | Handshake. OK → 24 |
| 24/25 | Bung for cap press | CheckBungForCapPress | Handshake. OK → 26 |
| 26 | READ_CAP_PRESS_DONE | Station4CapPressDone | To FE; reset after 1.5 s → 27 |
| 27 | READ_FREE_ROTATION_TORQUE_1_DONE | Station3TorqueValueSet | → 28 |
| 28 | READ_FREE_ROTATION_TORQUE_1 | Station3TorqueValue | To FE with moveTo = 1; Set and Value reset after 2.0 s; `resetForNextCycle("cycle completed", keepPendingResets=True)` → 1 |

### 2.4 Key methods

**`writeCycleSettingsToPLC(qr)`**

1. Reads the side and model from the QR code, and that model's latest `machine_settings` row.
2. Writes each value with `_writeVerified`, then `_settingReadBack`.
   The five Station 2 speed / changeover settings (CHANGES §474; `SPEED_SETTING_ATTRS`) are optional tags
   (`OPTIONAL_TAG_ATTRS`): written only where `_optionalTagWritable` (Siemens address, Allen-Bradley tag on the
   controller); otherwise skipped, logged once. A failed write: logged, shown, the cycle goes ahead.
3. `_writeSkipSecondTightening`: the model's `bypass_press_and_tightening2`, written to `PC_PLC_Skip_Second_Tightening`
   (read back, 3 attempts). No tag name / no address / not on the PLC: nothing written, full run. Tag present but
   not written: returns False (QR NOT OK). Sets `_skipSecondTighteningThisCycle` only if True was written.
4. Stores `cycleSettings:<QR>` for the FE and DB (`bypass_press_and_tightening2: true` added only when bypassed).
5. Returns False if the side, or an existing skip tag, could not be written.

**`perform_write_state_action(tags, result)`**

Writes the handshake of spec §5.1 (steps 1–8). Each write is retried by `_writeBoolUntilWritten`, and the sequence stops if the state changes because of an abort. Each attempt checks the state and writes while holding `_abortLock`, which `abortCycle` holds for the whole abort, so a write of the old cycle cannot land after the abort's reset (CHANGES §84). The lock is released between attempts. The caller changes state only after it returns True.

**Picture handling**

- `_requestPicture(state)` creates the request id `<pid>.<cycle>-<n>` (the IOServer's pid, so a restarted IOServer's ids never match the old one's), sets `camera:activeRequest` and sends `io2camera.q`.
- `_dropCameraRequest()` clears the request.
- `_pictureNotOkWithoutAnswer(state, reason)` gives NOT OK after the 20 s timeout, or when the camera is down. The timeout is at least `vision.<vendor>.check.timeout.sec` + 8 s (`getMinimumPlcCameraAnswerTimeout`); a smaller value is raised.

**Trigger after a NOT OK**

`triggerIgnoredUntilReset`, `_setAwaitingTriggerReset` and `_noteTriggerStillHeld` are kept but no longer called (CHANGES §80). After a NOT OK, the read state acts on the trigger as soon as it reads True.

**PLC restart after a reconnect**

While the link is down, PLC writes and the read loop are held until the PLC has been checked. The reference is the
last PLC_PC tag the PLC raised that is still known to be True (the IOServer keeps an ordered list): still True after
the reconnect means no restart, and the cycle carries on in the same state. If no PLC-raised tag is known to be True,
the PC compares `PC_PLC_LH_RH_Selection` with the side it wrote in state 2. The same value means no restart. Any other
value (0 after a restart) means the PLC restarted: `abortCycle(..., pcAbort=True)` during a cycle, only the reset at
READ_QR_CODE.

**Delayed resets**

- `scheduleTagReset` and `_scheduleStation2TorqueReset` reset tags after they are read: torque values after `plc.handshake.torquevalues.reset.delay.sec` (2.0 s), press Done after `plc.handshake.componentpress.reset.delay.sec` (1.5 s).
- `completePendingResultReset` runs a pending reset at once, before the next handshake of the same check.
- `cancelVisionResultReset` cancels one.

**`abortCycle(reason, notifyQRCodeServer, notifyFrontend, clearQueues, pcAbort)`**

Holds `_abortLock` throughout. In order:

1. ABORT to the QR code server (scan stopped), if asked; the camera / QR code queues cleared, if asked.
2. The emergency message to the frontend (abort screen and record), unless the abort came from the frontend.
3. `PLC_PC_EmergencyAbort` := False.
4. State := READ_QR_CODE (which sends END_OF_CYCLE "aborted" to the camera server, through `_onStateChange`); the camera request dropped.
5. `resetForNextCycle(...)`: pending delayed resets cancelled, every per-cycle tag to its default with read-back, CheckQRCode armed.
6. `pcAbort` (frontend abort request that could write the tag, frontend down, heartbeat server down, PLC restart): `PC_PLC_CycleAborted` := True where the PLC has it (it goes False when the next QR code is accepted), and a frontend notice. The emergency button is not a PC abort.

Callers: the emergency thread, `_applyServerStatuses` (frontend / heartbeat server down), the frontend abort
listener (`Abort` from the test tools; `FrontendAbortRequest` through `handleFrontendAbortRequest`, which aborts only
if `PC_PLC_CycleAborted` = True could be written and read back, 3 attempts) and the PLC restart check. A restarted
IOServer (Redis key `ioserver:started` already set) sends the emergency message to the frontend and END_OF_CYCLE to
the camera server at start.

**`resetForNextCycle(reason, keepPendingResets)`**

The one reset routine: IOServer start, every abort, and the end of a cycle. The end-of-cycle reset (in
`process_current_read_state`) holds `_abortLock`, as the abort's does, and is skipped when an abort happened while that
read was being processed (`abortCount` changed: the abort has reset and armed CheckQRCode already; CHANGES §110). First
(CHANGES §354, `cameraPreset=True`): `self._cameraPreset.request(reason)` - `camera/CameraPreset.PresetRequester`, built in
`__init__` with `enabled = camera.cycle.start.preset.on and not mockInstance` - starts a daemon thread "CameraPreset"
that calls `gotoPreset(camera.cycle.start.preset)` (ISAPI `PUT .../PTZCtrl/channels/1/presets/1/goto`, urllib digest,
`camera.preset.timeout.sec` 5 s; never raises; logged by `logTakeNote` / `logTakeAction`); a request during a send
sets a flag and the thread sends once more; audit line "Camera to preset 1 asked for (<reason>)". The redo after a
reconnect (`_verifyPlcAfterReconnect`) passes `cameraPreset=False`. Then it writes every per-cycle tag (`perCycleTags()`: bool False, float 0.0) and reads it back (`RESET_WRITE_ATTEMPTS` 5), then arms `PLC_PC_CheckQRCode`. The state-2 settings, the watch tag and the connection toggle are left alone. A reset that cannot be verified is redone after the next reconnect, only while the machine is at the QR code. After a completed cycle (`keepPendingResets=True`) the pending resets (for example the free-rotation Set) are left to run at their time.

**`_applyServerStatuses()`**

Applies the rules of spec §5.7 to the camera, qrcode, db, frontend, heartbeat and redis statuses:

- It keeps `_dbDown`, `_redisDown`, and so on.
- `newCycleHoldReason()` returns the first reason that holds the next cycle.
- On a change, it logs and audits, and sets `feNotice:*` through `_notice`.

**State changes and their listener** (`statemachine/StateMachine.py`, CHANGES §110): every state change is queued under
the state lock and the listener (`_onStateChange`: state publish for the frontend, audit line, END_OF_CYCLE to the
camera server) is called after the outermost state-changing call of the thread has released the lock, in the order of
the changes, by one thread at a time. A reason given with the change (`setCurrentState(state, reason=...)`, the
abort's `abort: <reason>`) travels with that change to the listener (CHANGES §112; it was a shared "next reason"
that another thread's change could take). Before, the listener ran under the lock, and its Redis calls (1 s timeouts) held
up every other thread that changed the state.

**Audit**

`_audit`, `_auditWrite`, `_auditRead` and `_auditStateChange` write one line for every PLC write, every PLC read that changes something, and every state change, for later analysis.

## 3. Camera server (`camera/`)

**Thread chain** (`GenericQueueProcessor` threads):

```
MonitorGetPicQueue ─▶ TakePictures ─▶ ConverterScalerAndProcessor ─▶ ImageProcessor
```

1. `MonitorGetPicQueue` reads `io2camera.q`. It ignores any request whose id is not `camera:activeRequest`. An END_OF_CYCLE message is passed down the same queues as an item (`endOfCycleCommand`); `ConverterScalerAndProcessor` calls `ImageProcessor.endOfCycle()` when it reaches it, so after any check queued or running (CHANGES §110; before, `MonitorGetPicQueue` dropped the state at once and a check still running wrote the old cycle's state back).
2. `TakePictures` takes three pictures with `RTSPCam.getFrameAfter`: each a frame that arrived after the request and after the previous picture, waiting at most `camera.frame.max.wait.sec` (1 s). None in time (stalled stream) or camera not connected: the answer carries `noPictureReason` (CHANGES §84).
   (`TakePictures` and `ConverterScalerAndProcessor` call the module functions `takeThreePictures` / `resizePicturesForState`, CHANGES 416, also used by the vision test server.)
3. `ConverterScalerAndProcessor` resizes each picture to the state's target size (`vision.<vendor>.machine.state.N.target.*`, 1280 × 720 for every state) and passes the six (each of the three twice) to the vision check in the worker process (`VisionCheckWorker`; the only mode since 2026-11-15, CHANGES §105), within `vision.<vendor>.check.timeout.sec`. Before the knuckle check, `ImageProcessor.prepareForKnuckleCheck()` decides between a new cycle (a new QR code on `qrcode2camera.q`: the cycle's state dropped) and a retake (the QR code kept, the knuckle picture and frame dropped). With a `noPictureReason`, or no picture, the check is not run: NOT OK with the reason. A NOT OK also sends `alarm.q`; an OK (not a skipped split pin check) sends `oksound.q` before the result goes to the frontend, and the heartbeat server plays the OK beep (`utils/VerdictSound.playOkSound`: winsound from a daemon thread, Windows only; `camera.ok.sound`; CHANGES §348, played by the heartbeat server since §406 - one sound for every OK).
4. The answer goes to `camera2io.q` with the request id and to `camera2fe.q` with both images and the reason.

**`assessPictures(state, pictures)`** (`CameraProcessorServer.py`): first `VisionFrame.applyToChecks(ImageProcessor.visionFrame)`, then one of:

| State | Pictures | Notes |
|---|---|---|
| Knuckle, `vision.knuckle.method=segmentation` | the first | `CheckKnuckle.checkKnuckleBySegmentation` → (picture, OK, frame); `ImageProcessor.setVisionFrame(frame if OK else None)` |
| Hub, top bearing, nut / washer, both bung checks, no bung | the first | Top bearing: OK saves the ring geometry (`saveBearingProfile`), NOT OK drops it; the nut / washer and bung checks get it with `getBearingProfile()` (current component only) |
| Cap (`_assessCap`, CHANGES §105) | the three different ones (`[0::2]`) | (CHANGES §358) `CheckCap.findCapHoles` once on the first picture (`vision.cap.centre.source=holes` on Machine 2; None with `fixed`), passed to every call as `hubHoles`; `CheckCap.checkCap(..., runSeating=False)` (which cap, right cap, brightening) on each; at least 2 of 3 must pass, else NOT OK with no MobileSAM run; then the whole check with the seating step once, on the first picture that passed, decides. One MobileSAM run per cap check (about 1.2-1.5 s on CPU) |
| Split pin and washer (CHANGES 307) | the first | `ImageProcessor.checkSplitPinAndWasher(picture, 0)` once (trial picture saved, the cycle's picture kept), with `hubCentre=ImageProcessor.hubCentre` (CHANGES 459); its verdict is the result. Method v5 (CHANGES 459): `SplitPinV5.measure` on three ModelManager model sets in parallel (see below); method v2: a per-thread `SamPredictor` on ModelManager's model (as FindHubHoles) |
| Knuckle (`regions`) | all six, in a `ThreadPoolExecutor` (6 workers) | 2 of the 3 pictures must pass; a picture not assessed within 5 s counts as NOT OK; the executor is shut down without waiting |

**Cycle state in `ImageProcessor`** (`_STATE_ATTRIBUTES` plus `currentPictures`): QR code, model, side, the top bearing
ring (`bearingCentreAndRadii`, `bearingProfileQRCode`), the knuckle frame (`visionFrame`) and the earlier pictures. In
worker mode the camera server sends a snapshot with each job (`snapshotState`); the worker restores it
(`restoreState`, which applies the frame) and returns what changed (`applyStateChanges`, which applies the frame in the
camera server too). `endOfCycle()` drops all of it.

**State file** (`camera/CameraStateFile.py`): `ImageProcessor.persistState()` writes that state to
`<project root>/Temp/camera_server_state.pkl` (pictures as PNG, each encoded once; temporary file then rename) after
every check and at every `endOfCycle()`. `CameraServer(mode, stateFile)`: with a path (the supervisor's restart) it
first calls `loadPersistedState(path)` (restores the state and applies the frame; a file older than
`camera.state.file.max.age.sec`, 3600 s, or unreadable is not used); with None (MainProgram's start) it starts empty
and writes an empty state. Either way it writes to the default file from then on.

**Knuckle frame** (`camera/KnuckleLocator.py`, `camera/VisionFrame.py`; Machine 2):

1. `KnuckleLocator.locate(picture)`: one MobileSAM embedding (the shared predictor of `ModelManager`); the spindle by one point prompt at (642, 360); each boss from a 4 × 4 grid of 24 two-point prompts placed relative to the spindle (3 masks each; a boss = round mask with a bright machined ring round a dark core; the pin = the core's centre; core within `boss.concentricity.max` of the mask's centre - **HACK, CHANGES §408:** 14 on Machine 2 (was 8; the mask's centre sits 7 - 11 px below / inward of the pin, the machined face running towards the body); robust fix to build: subtract each boss's usual offset (about +6,+6 left / -5,+4 right) and go back to 8); a missing boss looked for again at the usual place or from the other pin; the lower arm by 4 points down each side (since CHANGES §405 on Machine 2 with 4 negative points on the knuckle's body, N / E / S / W 100 px from the spindle, `knuckle.locator.arm.negative.*`; an arm mask over `arm.area` (8,000 - 35,000 on both machines; 70,000 before) -> Otsu over the mask's own grey values, the dark component holding all 4 positive points taken as the arm, `arm.otsu.fallback`). Type: mean boss area × 1000 / pin distance² ≥ 34.5 → DOSTPLUS, cross-checked by boss radius / pin distance (0.1095 ± 0.0025). Side: the one lower arm found.
2. `VisionFrame.buildFrame(type, side, pins, spindleMask)`: rotation and scale from the pin line against `nominalPins()[type, side]` (`vision.frame.nominal.pins.*`), translation from the pin midpoint; anchor = where the pins put that type / side's usual spindle (the spindle mask is a cross-check, logged when over 6 px away).
3. `CheckKnuckle.checkKnuckleBySegmentation`: OK when both pins, the lower arm and a clear type are found, type and side match the QR code, and `VisionFrame.withinLimits` (`vision.knuckle.frame.max.shift` 40 px, `.max.rotation` 3°, `.max.zoom.change` 0.05). The frame is returned only with OK.
4. `VisionFrame.applyToChecks(frame)`: for each entry of `centres()` (`vision.frame.centre.*`) (hub segmentation, hub centre check, top bearing, nut / washer, no bung, bung disc, bung seated positions, cap) writes `anchor + scale · R(rotation) · (reference[type] − TYPE_SPINDLE[type])` into the check module's constant (and the hub segmenter instance's `annular_center`); with no frame, the properties values (from VisionConfig's registry). Radii are not scaled, except the bung seating reference ovals (`vision.dost.bung.seating.reference.oval/dostplus`): with a frame both axes × scale and the angle + rotation (`placeOval`, CHANGES §126).

**Bearing-ring guard** (nut / washer, `vision.<vendor>.nutwasher.bearing.ring.guard`): in worker mode the camera
server runs `CheckTopBearing.findRing` on a copy of the nut picture in its own thread while the worker runs the check
(`VisionCheckWorker._startBearingRingGuard`), waits at most 5 s after the verdict (`GUARD_MAX_WAIT_SECS`) and makes
the verdict NOT OK when the ring is bearing-sized (`CheckNutAndPlateWasher.bearingRingVerdict`). If the guard has no
answer in time or the ring finder fails, the verdict is NOT OK too, with the reason (since 2026-11-15; before, the
guard was not applied). In the dry-run windows the check runs the guard itself (a failing ring finder: NOT OK).

**Cap colour per model (CHANGES §493):** `<MODEL>.CapColour` (silver | brass; `CosThetaConfigurator.getCapColour`, defaults
DOST silver / DOSTPLUS brass) is the right cap. `CheckCap.capValues(model, colour)` gives the model's values for each colour -
`vision.<vendor>.<model>.cap.<colour>.` radius, rb.threshold, delta.threshold.hub / .top / .nut, seating.radius.min / .max,
seating.hub.distance.offset.cap (`RADIUS_<MODEL>_<COLOUR>` ... on the class). Step 1 tests brass, then silver, with the
part's model's values; step 2: right cap = the colour found equals the model's; step 3 the found colour's deltas; step 4
`checkSeating(picture, colour, ..., model)`: silver -> `silverSeatingByAnnulus(..., model)` (annulus, face check - DOST's
keys) or `_seatingByColour`, brass -> cap and bore circles with the model's brass seating radius; the hub's holes are
required for a silver cap with the annulus (`_holesRequired`). `cap_found` is now "silver" / "brass" ("DOST" / "DOSTPLUS"
still taken by `checkSeating` / `_seatingByColour` as silver / brass).

**SWITCHING DOSTPLUS TO A SILVER CAP - NOT YET DONE; `DOSTPLUS.CapColour=silver` ALONE IS NOT ENOUGH (CHANGES 500,
Uddi 2026-12-15: deferred until the switchover happens in production).** Two things are still DOST's for a DOSTPLUS
silver cap:
1. **The silver seating limits.** Every silver cap, whatever the model, is judged by `CheckCap.silverSeatingByAnnulus`:
   `camera/CapAnnulus.py` (`vision.<vendor>.dost.cap.annulus.*` - notok.offset 8.5 / opposite 17 on Machine 2, width
   p90 / max / min, hole.zone ...) then `camera/CapFaceCheck.py` (`vision.<vendor>.dost.cap.face.*` - rim.r.max 102.6,
   side tolerance, north limit ...). Measured on DOST's 4-hole hub with DOST caps; DOSTPLUS's hub has 5 holes and its
   own hole circle, so the ring between a silver cap and its holes differs - **untested**. The holes searched are
   DOSTPLUS's (the model is passed to FindHubHoles); the limits are not. Changing these keys changes DOST's verdicts too.
2. **`vision.<vendor>.dostplus.cap.silver.*` are copies of DOST's silver values** (radius, rb.threshold,
   delta.threshold.*, seating.radius.*, and `seating.hub.distance.offset.cap` = DOST's seated-cap offset on DOST's hub,
   0.3,-4.7 on Machine 2). offset.cap places the step 1 / 3 circles round DOSTPLUS's hole circle; the annulus does not
   use it.

Before the switch: (a) seated and tilted silver-capped DOSTPLUS parts photographed on the machine and labelled;
(b) laptop: `DryRun_Cap_Seating_UI.py` / `DryRun_Cap_Steps_UI.py` with **Model = DOSTPLUS** (`--model DOSTPLUS`, or
pictures named `DOSTPLUS...` with "file name") - verdicts against the labels with DOST's limits; (c) offset.cap:
`DryRun_Hub_Holes_SAM.py` on seated DOSTPLUS silver caps with `DOSTPLUS.CapColour=silver` in the laptop's properties (it
suggests the key of the model's set colour); (d) if DOST's limits do not fit: per-model annulus / face keys
(`vision.<vendor>.<model>.cap.annulus.*` / `.face.*`) - a vision logic change: reference commit, both manifests, the
verifier ALL EQUIVALENT; (e) then `DOSTPLUS.CapColour=silver` and the `dostplus.cap.silver.*` values in all six
properties files (plant PC: upload the properties file), and the cap lines of a shift checked (plant step 42). The same
note stands in `CheckCap.checkCap`, in `CapAnnulus` / `CapFaceCheck` and in the properties files (marked `!!!`).

The two laptop windows take the model since CHANGES 500 (`test/machine*_dryrun/_cap_model_option.py`: "Model" box DOST /
DOSTPLUS / file name, `--model`): it decides the QR code given to `CheckCap.findCapHoles` (DOST 4 holes, DOSTPLUS 5) and
the model given to `silverSeatingByAnnulus`; the limits stay DOST's, as in production. A note in the text box when the
model's `CapColour` is not silver (production would judge its cap as brass).

**Cap check step 0 (CHANGES §358, `vision.cap.centre.source`: `holes` Machine 2, `fixed` = code default / Machine 1):**
`CheckCap.findCapHoles(picture, QR, hubCentre)` = `FindHubHoles.findHoles(picture, the part's model, hubCentre,
check="cap")` (never raises); `CheckCap.capCentres(holes, model)` -> silver centre = H + `vision.<model>.cap.silver.seating.hub.distance.offset.cap`,
brass centre = H + `...<model>.cap.brass...offset.cap` (CHANGES §493; H = the hole circle's centre; the same offsets the hub-distance rule uses),
both `cap.center` when the holes are not found (warning logged) or with `fixed`. Step 1's brass circle (r76) on the
brass centre, the silver R-B (r109) and brightness (r25) circles on the silver centre; step 3's circle, step 4's brass
unwrap (`brassCapAndBore(picture, centre)`), the cap mask's disc (`hubCentreDistance(..., holes, centre)`), the silver
annulus (`silverSeatingByAnnulus(..., holes)`, no second hole search) and the marked picture on the found cap's centre.
The summary line ends "circles at (x, y) from hub holes (...) + the cap's offset" / "from vision.cap.center".
Where the hole search starts (CHANGES §362, `vision.cap.holes.centre.source`: `hubcheck` Machine 2, `picture` = code
default / Machine 1): `findHoles(..., centreSource=)` - `hubcheck`: the wide annulus round this cycle's hub-check centre
(`ImageProcessor.hubCentre`, passed, else `hubCentreProvider`) at once, no pass 1; none -> pass 1 round
`hub.segment.center`, then the annulus round its centre, warning "no hub centre from this cycle's hub check"
(`FindHubHoles.NO_HUB_CHECK_CENTRE` in seedFrom / reason). `picture` = `vision.hubholes.centre.source`'s pass 1 first. A
DOST part (seating on, silver method annulus; `_holesRequired`) whose holes are not found: NOT OK at once (no steps 1 -
3, no MobileSAM).

**Silver cap seating by the annulus (CHANGES §212, default: `vision.dost.cap.seating.method=annulus`;
`colour` = the silver rules below, kept):** `CheckCap.silverSeatingByAnnulus` -> `camera/CapAnnulus.py`. In the cap
picture: the hub's 4 holes (`FindHubHoles.findHoles`, check cap; not found -> NOT seated) give the hub centre H and the
hole circle R; MobileSAM (picture at gamma `vision.dost.cap.annulus.mask.gamma` 2.0, one mask) with positive prompts every 5° on a
circle 5 px inside the hole circle (none within 28 px of a hole) and 17 negative prompts on the cap (H; r 30 / 60 every
45°); annulus = that mask inside the hole circle, cap = the region it encloses round H. Since CHANGES §381 (Uddi 2026-12-06) the mask is first closed (morphological close, circular kernel
`vision.dost.cap.annulus.close.kernel`, 25 on Machine 2, 0 = off = code default / Machine 1), clipped to the hole circle, the cap
region found again. Inner ellipse = the ellipse with
the most inner edge points within 2 px (1,500 RANSAC ellipses through 5 points, fixed seed, then a local search).
Values: centre offset (ellipse centre - H), score (12 diameters through H, longer / shorter length between ellipse and
hole circle, summed; 12 = centred), [Since CHANGES §382 / §383, after SEATED: `camera/CapFaceCheck.py` with `dost.cap.face.check` (Machine 2) - the picture
exactly as SAMSegmentation_v0.996 prepares it (crop r 250 round (632, 360), gamma 0.5, grey, channel blue, no bilateral); masks
of the YOLO boxes + grid points when under 5 (production's MobileSAMv2 generator; grid alone without YOLO), 10000 - 75000 px,
common area / smaller area > 0.8 against the inside of the annulus; 0 / 1 mask -> OK; else, by the area inside the outline,
smallest = face top, largest = cap (can be a ring); since §386: the cap mask's perimeter without the points within 2 px of
the face top's perimeter (the residual), a circle fitted to the face's perimeter, the residual refined on rays every 2° (its
outermost point within ±1° of the ray - rays in the removed chunk skipped - walked in up to 10 px to the first of 3 pixels
> 1.5 x the edge pixel; 8 px in §387, 10 again since §388; since §390 on the crop background normalised by
`pixBackgroundNorm_masked` (10, 10) and > 1.25 x; since §391 the nearest pixel >= 1.25 x the edge pixel with the next 2
inward also >=, rays and walk towards the cap mask's centre), since §387 the fresh points within 2 px (1 in §387) of the face contour dropped and the rim
since §398 the circle with the most points within 1 px (`hough.score` count; §395 - 397: the longest run of neighbouring
points, `contiguous`), the smallest radius among the best, found exactly by branch and bound (`fitCircleHoughBest`); §394 the circle with the most points within 1 px and, of those, the smallest radius; since §398 also NOT OK when the rim's radius
is over `rim.r.max` (102.6 px; optionally scaled by the hub-hole radius / 149.15, `rim.r.max.scale.hub`) (§393: the smallest holding >= 0.9 x the most) (`fitCircleHoughSmallest`: a Hough circle
transform with exact votes over centres +- 25 px / radii 70 - 140, then a fine grid); before, the circle through 3 points with the most points within 1 px (§387 / §392; §389 - 391: the ellipse with the most points within 1 px, `CapAnnulus.maxInliersEllipse`, 1500 tries + local search; §387's
circle through 3 points and the least-squares circle stay as `rim.circle.method` inliers / lsq), the face circle's reach
beyond it judged along rays from its centre; NOT OK if
the face circle passes the rim circle east / south / west or by > 7 px north. The silver cap picture (§399, `CheckCap.drawSilverAnnulusPicture`): ONLY
the hub-hole circle (thick dark blue), the closed annulus (green), the face top's circle (thick yellow) and the rim (thick black). Since §385 `CapAnnulus.measure` and
`CapFaceCheck.check` / `promptMasks` / `rimPoints` take an optional `trace` dict that receives the intermediate results
(raw / closed annulus, inner edge points; prepared crop, every generator mask with its keep / drop reason, face and cap masks,
edge and walked rim points, kept rim points, both circles) for `DryRun_Cap_Steps_UI.py`; unused = no change.] ring widths every 10° from the full hole circle (`widths.from` mask: gaps within 45 px of it passed
over; `ellipse`, Machine 2 since §381: R minus the distance from H to the inner ellipse) -> max, p90, sd, largest opposite-side difference; islands (mask pixels > 3 px inside the ellipse); inlier share.
Verdict (CHANGES §362 - the study window's rule; `cap.annulus.*`): NOT OK if offset > 7 or score > 16 or opposite > 15
(`notok.opposite`) or p90 > 55 or max > 65 or width_min / width_mean < 0.70 (`width.min.mode` rel; px: width_min <
`notok.width.min` 28; off) - islands only with `islands.check` (False), stage 2 only with `stage2.check` (False): stage 1
passed -> OK. Before §362 (Uddi, 2026-11-27): NOT OK if offset > 7 or score > 16 or islands > 450 or opposite > 17 or
p90 > 50 or max > 52; else OK if inlier share > 0.70 or sd < 3.5 or islands < 200 or opposite < 11 or p90 < 47 or max <
48.25; else NOT OK (0 errors on 116 pictures, 71 OK / 45 NOT OK) - the properties islands.check=True, 17 / 50 / 52,
width.min.mode=off, stage2.check=True give it back. Recorded alternative (not used):
OK only if offset < 6.5 and score < 15 and opposite < 13.8 and p90 < 47.7 and max < 49.6 (also 0 errors). Known miss:
a tilted cap whose rim stays round and centred in the bore (old test picture `DOST_skewed_03`) passes both rules.
Marked picture: hole circle and annulus edges blue (thin), inner ellipse green / red, hub-centre cross.
**HACK (CHANGES 404, Uddi 2026-12-07):** on Machine 2 (`vision.siemens.dost.cap.annulus.notok.offset` / `.opposite`) the limits were 7 / 15; they are now 8.5 / 17 as a quick fix so that seated silver caps pass (plant 7 Dec: offsets 7.03 / 7.31 / 8.37, w_opp_max 16.74). The offset is measured from the raw hub-hole centre, which jumps ~2 px between the two SAM hole-circle modes (r ~147.4 / ~149.2), while a seated cap already sits ~5 px north of it. A stronger, more robust method must replace it (offset from the hub centre + the cap offset, or a stable hole circle, limits re-set on labelled caps).

**Seating steps (Machine 2):** cap (`vision.cap.seating.check`): brass (CHANGES §128, no MobileSAM): the picture unwrapped
round the cap centre, per angle the strongest fall of R-B in `vision.dostplus.cap.seating.edge.band` (55-112 px: the cap edge) and of
grey in `vision.dostplus.cap.seating.bore.edge.band` (106-140 px: the bore edge), a RANSAC circle fitted to each (fit share and radius
checked); cap centre to bore centre ≤ `vision.dostplus.cap.seating.offset.max` (10.5 px); silver (CHANGES §129): the cap outline by
MobileSAM (point prompt at the cap centre, radius 95-112), then two rules - (1) the hub centre must not be left
uncovered: the hub circle is found in this cycle's hub + bottom bearing picture (MobileSAM, 12 points on a ring of
`vision.dost.cap.seating.hub.ring.radius` 95 px plus a box of ±`vision.dost.cap.seating.hub.box.half` 125 px, roundest mask of radius 100-125); the hub
centre is that circle less `vision.dost.cap.seating.hub.centre.inset` (12 px); in the cap picture its pixels darker than
`vision.dost.cap.seating.hub.dark.level` (HSV value 60), outside the cap mask, after an opening of `vision.dost.cap.seating.hub.dark.open` (9 px, removes
the shadow line round a seated cap), must be ≤ `vision.dost.cap.seating.hub.visible.max` (400 px); no hub picture or no hub circle: rule
1 not applied, said in the reason; (2) the top face edge on one circle: round the outline centre, per angle the
strongest fall of brightness outward between `vision.dost.cap.seating.face.band.min` (60) and the outline radius less
`vision.dost.cap.seating.face.edge.margin` (6), a RANSAC circle fitted; the share of the 360 angles on it ≥
`vision.dost.cap.seating.face.fit.min` (0.64) - a tilted cap shows its side wall on one side and its face edge stops being one
circle; and the outline centre ≤ 20 px from the cap centre. The face-centre offset is logged only (a seated cap's face
already sits ~8 px from the outline centre: camera angle). Marked picture: hub circle blue, cap green / red, face circle
yellow. Then, brass and silver (CHANGES §143, `vision.cap.seating.hub.distance.check`): the hub check's centre - the
least-squares circle through the winning group's 4 / 5 mask centres (`CheckHubAndBottomBearing.hubCentreFromGroup`,
cropped-picture centres moved by the segmenter's crop corner; circle radius ≥ `vision.hub.centre.bolt.min.distance` 165 px
= bolts, else holes), kept as `ImageProcessor.hubCentre` (state attribute: sent to the worker, in the state file, dropped
at the end of a cycle and at a hub check that fails) - plus `vision.<model>.cap.seating.hub.distance.offset.<holes|bolts>` (per hub kind and model, CHANGES 147; (0, 0)) must lie
within `seating.hub.distance.max` (5 px) of the cap's centre: the stage-2 ellipse centre of the cap mask found by
`camera/CapMaskFinder.py` (the method frozen in CHANGES §139-142: gamma 2.0, disc r 160 round `cap.center`, YOLO boxes
conf 0.15 as box prompts, stability ≥ 0.70, predicted IoU ≥ 0.50, box merge 0.50, area 15000-50000 px after the disc's
own edge, largest mask, ellipse fit 2.5 px / 300 RANSAC tries, round a whole-pixel origin near the outline's middle
(CHANGES §144); keys `vision.cap.mask.*`). No cap mask -> NOT seated; no
hub centre -> rule not applied (said in the reason). Marked picture: the cap ellipse green / red, the hub centre a blue
cross. **Hub source (CHANGES §152, `seating.hub.source`, Machine 2 `cap`):** the hub centre is taken from the cap picture
itself - since CHANGES §164 by `FindHubHoles.findHoles` (YOLO + MobileSAM, see "Hub holes" below; the dark-blob finder
described next is `FindHubHoles.findHolesWithMorphology`, `vision.hubholes.method=morphology`): dark blobs (the darkest `seating.hub.holes.dark.percentiles` 6 / 9 / 12 % of the band
`seating.hub.holes.band` 128-168 px round `cap.center`, opened 5 px, area 150-2500 px, the 8 largest), the model's count
(`holes.count.dost` 4 / `.dostplus` 5) most evenly spaced on a circle, accepted only with the circle radius in
`holes.radius` 140-160 (holes 147-154; the bolts' circle is 182-196, bright, and outside the band - never taken),
spread ≤ 3 px and every angle gap within 15° of 360 / count; then once more with the band round that circle (a part off
`cap.center` would cut holes at the band's edge). With `seating.hub.holes.gate.each.combination` True (CHANGES §157,
both machines) the radius / spread / gap checks are applied to every combination and the most evenly spaced one that
passes is taken - a better-spaced set of wrong blobs cannot hide the holes (about 1 ms more; same result on the 100
cap, hub and bung pictures of the dry-run folders); False = the most evenly spaced combination first, then checked
(§152). Not found: the reason of the most informative percentile tried (a circle failing the fewest checks, then a
circle, then the most blobs), not the last one's (§157). Holes not found -> NOT seated. Target = hole circle centre +
`vision.<model>.cap.seating.hub.distance.offset.cap` (Machine 2 since §165, for the SAM centres: 0.4,-4.8 / -0.7,-4.4; with the dark blobs 0.2,-0.1 / -0.6,-5.3: 27 seated silver, 99 seated brass
caps); the hub check's centre is not used (`hubcheck` = the CHANGES §143 behaviour with the holes / bolts offsets). The
hole circle is drawn thin blue. Hub and cap in one picture: where the part sat (DOST parts 12 px apart) and any camera
move cancel. Bung (`vision.<model>.bung.seating.check`, after the hole pattern passed): hole-pattern centre ≤ 20 px from
the model's seated position (CHANGES §153, `seating.position.source=hubholes`: `BungSegmenter.seated_position` = the
hub's hole circle round the bung in the bung picture itself, `FindHubHoles.findHoles` (CHANGES §164) with the model's 4 / 5 holes, plus
`vision.<model>.bung.seating.hub.offset` (Machine 2 since §165: 5.2,-17.9 / 4.5,-15.8; with the dark blobs 4.9,-13.7 / 4.2,-16.0); holes not found -> NOT seated; `fixed` = the
seated centres below, as before), the top-face mask's roundness ≥ 0.925 (DOST and DOSTPLUS; code defaults 0.952 / 0.96), the face mask a clean
oval (area with holes filled / fitted ellipse area 0.98-1.02) and at most 6% of it outside the model's reference oval (code default 2%)
(`vision.<model>.bung.seating.reference.oval`, centred on the seated position). On the bung picture: the face outline (green /
red), the reference oval (thick yellow) and the hole-pattern centre (thick blue cross; CHANGES 119); when the seating
step did not run (pattern failed or none), the hub's holes are not looked for and no oval is drawn (CHANGES §173; from
§157 to §172 `drawSeatingMarks` looked for them on the camera picture only to draw the oval - up to 3 - 4 s with YOLO +
MobileSAM). A value of `seating.position.source` /
`cap.seating.hub.source` outside its choices is logged (`VisionConfig.expectOneOf`). Each uses its own
`SamPredictor` per thread on the shared model.

**Hub holes for the cap, bung and split pin checks (`camera/FindHubHoles.py`, CHANGES 164, 168).** `FindHubHoles.findHoles(picture,
model, hubCentre=None)` runs `vision.hubholes.method`: `sam` (both machines, since CHANGES 169) = `findHolesWithSAM`;
`sam_slow` = `findHolesWithSAM_Slow` (the thin-annulus finder of CHANGES 164 - 166, kept, not used); `morphology` = the
dark-blob finder of §152 / §157 (`findHolesWithMorphology`, moved from `CheckCap.hubHoles` unchanged, keys
`vision.cap.seating.hub.holes.*`; its offsets are the dark-blob ones of §152, 153, 163, not those in the properties since
§165). `findHolesWithSAM`: (1) the centre - since CHANGES §182 (`vision.hubholes.centre.source=picture`, both machines) from the picture being checked itself: pass 1 = `_centreFromPicture`, checkHub()'s steps (`_candidateSets` on the per-thread object) in the wide annulus round `hub.segment.center` (moved by the knuckle frame), per gamma until sets come: of the model's count the best set of each group; one passing the holes' rule (circle r 135 - 165, area <= `vision.<model>.hubholes.holes.area.max`, the smallest area) gives the centre, else the bolts' set (circle r in `bolts.circle.radius` 165 - 210) + `vision.<model>.hubholes.sam.seed.bolts.offset` (a part off `hub.segment.center` by more than a few px splits the holes' distances over checkHub()'s 15 % groups, the bolts' less); kept per picture; the steps below then run round that centre; no set in pass 1 -> the hub-check centre as follows (`hubcheck` = straight to it): this cycle's hub-check centre as it is (`ImageProcessor.hubCentre`, checkHub()'s Since CHANGES §183 the checks named in `vision.hubholes.refine.checks` (`none` since §184: the laptop showed no gain and +0.25 s; was `splitpin`; the caller passes `check=`, `refineFor`) get the holes set refined (`_refinedSet`): each hole re-segmented on the picture by a MobileSAM box prompt (`_refine`, `sam.refine.half` / `area` / `iterations` of §166), the circle fitted again and gated (radius in `holes.circle.radius`, `sam.spread.max`, `sam.gap.max`); no outline mask or a move over `sam.refine.move.max` rejects the set (next holes set, else next gamma); the result carries `refined`, `refineMoved`, `unrefined`, and `describe()` names them. The cache key holds the refine flag.
circle through 4 / 5 holes or bolts; passed by the cap check, otherwise `FindHubHoles.hubCentreProvider`, set by the camera
server and fed by the worker's restored state; dry runs: `hubCentreFromPicture` = the real checkHub() on that picture);
none -> not found. (2) The annulus `hubholes.annulus.inner` 116 - `.outer` 253 px round it (holes at r ~148 and bolts at
r 178 - 196 both inside), per gamma in checkHub()'s smart order: checkHub()'s steps - `preprocess_image`, YOLO boxes and
grid prompts to MobileSAM, shape classification, area-ratio and shape filters, distance and size groups, small groups and
groups off the centre dropped, each group's 4- and 5-polygon candidates through the equidistant (strict, else relaxed)
and equal-angle filters (`_candidateSets`, HubAndBearingSegmenter's functions on a per-thread object; checkHub() itself
untouched). (3) Of the candidates with the model's count, the best (least distance variance) of each group, the
`hubholes.candidates.max` (3) best of them; of those whose circle radius is in `hubholes.holes.circle.radius` 135 - 165
and whose total mask area is <= `vision.<model>.hubholes.holes.area.max` (Machine 2 4900 / 6000 since §170: laptop holes 1633 - 3005 / 2871 - 3896, bolts 6786 - 8029 / 8064 - 10260), the one with the smallest total mask
area is the holes; none -> the next gamma; no gamma -> not found (the holes most likely covered) -> the check NOT OK.
Result: found, cx, cy, radius, spread, gap, count, points, gamma, area, candidates (per gamma each set's total area,
radius, centre), seed, seedFrom, method, reason. The last `sam.cache.size` (12) results are kept (the split pin check's
six pictures are three pictures twice). Offsets for this finder's centres (§170, laptop run of 2026-11-20): cap 0.3,-4.7 /
-0.7,-4.5, bung 4.6,-16.8 / 4.7,-16.3 (good-labelled pictures only), split pin 1.3,-3.6 (DOSTPLUS 1.9,2.1 not measured).

**Bung values per model (CHANGES §215, Uddi 2026-11-27):** every bung value is `vision.<vendor>.dost.bung.*` or
`vision.<vendor>.dostplus.bung.*` (only the 5 `bung.debug.print.*` switches are shared). In `BungSegmenter` each is
`X_DOST` / `X_DOSTPLUS`; the checks read the plain name `X`, which `useModel(model)` (called by `CheckBung` /
`CheckNoCapBung` once the QR code gives the model) points at that model's values, with the mask generator's hole grid.
The knuckle frame places `OUTER_DISC_CENTER_DOST` / `_DOSTPLUS` (targets `dost.bung.outer.disc.center` /
`dostplus.bung.outer.disc.center`, like the seated centres). Both models start with the values they had before, so the
checks are unchanged. **DOSTPLUS on the hub centre** (CHANGES §220, Uddi's study of 2026-11-27, §215 - §219, frozen):
`vision.<vendor>.dostplus.bung.method` = `fixed` (code default, Machine 1: as above) or `hubcentre` (Machine 2). With
`hubcentre`, `CheckBung` / `CheckNoCapBung` call `BungSegmenter.placeOnHubCentre` after `useModel`: the hub's 5 holes in
the bung picture (`FindHubHoles.findHoles(..., check="bung")`; not found -> NOT OK, bung not checked), and the
segmented disc = the hub-hole circle (`OUTER_DISC_CENTER` / `OUTER_DISC_RADIUS` and the grid, until the next
`useModel`); holes searched within `inner.disc.radius` (135) of the hub centre H. Seating (`seating.check`) by
`check_bung_seating_on_hub_centre` - the hub offset is not used: the hole-pattern centre (dx, dy from H, picture y down)
must lie in an egg-shaped region round H, `e = (dx / east-west)^2 + (dy / north or south)^2`
(`hubcentre.region` = 27, 33, 11 px - the good bungs are seen north of H: the camera's optical centre lies south of the
hub); the top face (MobileSAM at the hole-pattern centre, face radius `seating.face.radius.min - max`): roundness and
its share outside `seating.reference.oval` centred on H. Verdict: NOT OK if e > `hubcentre.region.notok.above` (1.0),
roundness < `hubcentre.roundness.notok.below` (0.945) or outside > `hubcentre.outside.notok.above` (0.11); else OK if
e < `hubcentre.region.ok.below` (0.7), roundness > `hubcentre.roundness.ok.above` (0.955) or outside <
`hubcentre.outside.ok.below` (0.07); else NOT OK. All `vision.<vendor>.dostplus.bung.*` keys; the code defaults are
the Machine 2 values except the method. Picture: hub-hole circle, the oval and the region (orange) round H, top face
green / red; no text. The study (`_bung_hubcentre_study.py`) is kept in the dry-run window, off by default.
Since CHANGES 368 the verdict rule is `vision.<vendor>.dostplus.bung.hubcentre.rule`: `twostage` (code default, Machine 1)
= the stages above; `outside` (Machine 2) = seated when the face's share outside the oval on H <=
`hubcentre.outside.max` (0.14); region e, roundness and the stages are not used (the 2 holes' midpoint lies 2.5 - 25 px
from the bung's centre, by its rotation); no face mask -> NOT OK. The result dict carries `rule` and `twostage_seated`
(what the stages would say, in the log line).

**Bung annulus (`camera/BungAnnulus.py`, CHANGES 368).** The last step of `CheckBung.checkCapPressBung` and
`CheckNoCapBung.checkComponentPressBung` for a bung OK till then, when `vision.<vendor>.<dost|dostplus>.bung.annulus.check`
(Machine 2 True, code default / Machine 1 False). `BungAnnulus.check(picture, model, holes)`: the hub's holes (the
hub-centre step's or the seating's result, else `FindHubHoles.findHoles(..., check="bung")`; not found -> NOT OK);
one MobileSAM mask (`_seating_predictor`) on the picture brightened by `annulus.gamma` (1.0), positive prompts every
`annulus.prompt.step.deg` (5) on a circle `annulus.prompt.inset` (5) px inside the hole circle, none within
`annulus.hole.clearance` (28) px of a hole, negative prompts at H and `annulus.negative.radii` (0, 30, 60, 90) x 45 deg;
the annulus = the mask's parts inside the hole circle holding a positive prompt; < `annulus.area.min` (5000) px -> not
present, NOT OK; on rays from H every `annulus.breach.step.deg` (1), the longest unbroken stretch of ring between R -
`annulus.breach.band` (45) and R; under `annulus.breach.run.min` (4) px on a ray judged -> broken, NOT OK; rays within
asin((`annulus.hole.radius` 11 DOST / 14 DOSTPLUS + `annulus.breach.hole.margin` 4) / R) of a hole are not judged.
Log line `[CheckBung] Annulus: OK / NOT OK - ...` and the summary. Result picture (`CheckBung.drawBungPicture`, both
checks): the bung's holes green with red centres, the reference oval yellow (when the seating ran), the annulus green
(complete) / red with red marks where breached (when it ran), the hub-hole circle blue (2 px); the top-face outline,
the hole-pattern cross and the DOSTPLUS region are no longer drawn (`drawSeatingMarks` kept).

**DOST bung since CHANGES 372 (`camera/BungAnnulus_v2.py`, Uddi 2026-12-05).** With
`vision.<vendor>.dost.bung.disc.centre.source=hubcheck` (Machine 2) `BungSegmenter.placeOnHubCheckCentre` centres the
segmented disc on checkHub()'s hub centre of this cycle (`FindHubHoles.hubCentreProvider`), else on the hub-hole circle
of the bung picture; neither -> NOT OK. Hole step and seating unchanged. The annulus is off for DOST
(`dost.bung.annulus.check=False`); with `dost.bung.breach.check=True` the last step (only after holes and seating
passed) is `BungAnnulus_v2.check`: a crop of radius 240 round the hub centre (outside black, no preprocessing); YOLO
boxes (conf 0.3, IoU 0.7) -> one MobileSAM mask each, grid points (32 per side, every 4th) when under 5 masks, masks
5000 - 90000 px (`generateMasks`, as `test/SAMSegmentation_v0.996.py`'s generator); the bung = the mask whose part over
the hub centre, filled, holds every bung hole, the lowest mean blue among them; mean blue / the rest of the crop's
<= 0.8; NOT OK if any filled-bung pixel lies beyond the hub-hole circle (radius + margin 0) on the east, south or west
face (north within ±45° allowed). Picture: the bung's outline green / red, its pixels beyond the circle red.
Since CHANGES 373: the circle judged lies inside the hub-hole circle - since CHANGES 375 by `breach.circle.inset` px (3;
5 in §373 as `breach.margin=-5`, both models); DOSTPLUS too
(`dostplus.bung.breach.*`, crop round its hub-hole centre H, the 2 bung holes; since CHANGES 374 the north face is not
checked for either model - `north.half.deg=45` - only east, west and south);
the annulus call in both checks is commented out (`camera/BungAnnulus.py` kept; `annulus.check=False` on Machine 2).

**Bung holes (`BungSegmenter`, both bung checks; since CHANGES 115).** Per gamma (2.0, 7.75, 4.0, 6.5, 1.0, until a
definite answer), on the r250 disc round `bung.outer.disc.center`:
1. masks: one per YOLO box, plus one per point of a grid every `hole.grid.step` (15) px in the band
   `hole.grid.radius.min`-`max` (20-90 px, about 110 points; CHANGES 116), always - decoded in batches of 32 at the
   model's low resolution; only masks whose low-resolution area can pass `min/max.mask.area` (325-1300 px, 30 % slack)
   are brought to full size and checked exactly;
2. size filter before any merging: each mask cut to the inner disc, kept if 325-1300 px remain;
3. one mask per blob (masks overlapping > 15% of the smaller): the one found most often (IoU > 0.5 with others), never
   a union - so a hole is not joined to a highlight next to it;
4. shape filter (box 15-45 px, fill ≥ 40%);
5. pattern: 3 in a line -> middle dropped; ≥ 4 -> best square (definitive: DOST OK, or wrong bung when 2 are expected
   - decided only on a real square); 2 expected -> of the pairs 95-125 px apart, the one whose midpoint is nearest the
   disc centre, leaving out a pair that a third candidate makes into 3 corners of a square (a DOST bung's diagonal is
   as long as the DOSTPLUS pair); otherwise the next gamma.
One INFO line per gamma, `[Bung] <model> gamma <g>: masks ... candidates n: (x,y) d<px from the disc centre> a<area>
...; <decision>`, so a NOT OK can be traced from the log alone.

**VisionCheckWorker** (`VisionCheckWorker.py`):

- A child process that loads the models once (`ModelManager`, MobileSAM, segmenters) and runs one check per request.
- Targets for a check's time (Uddi, 2026-11-27): ideally 1.5 s or less, 2 s at most on average. The 12 s below is
  only the cut-off for a hung check, not a target.
- If a check does not finish in 12 s, the parent kills the child and starts a new one. The check counts as NOT OK. From the 3rd timeout in a row the reason says the checks are too slow on this PC (check the GPU); a check in time resets the count.
- A worker that dies before it reports ready is started again after a pause of 1, 2, 4 ... at most 60 s
  (`RESTART_BACKOFF_*`, on a timer thread; `failedStarts`, reset when a worker gets ready); checks meanwhile are NOT
  OK at once ("vision check worker starting"). A restart after a worker that had been ready stays immediate
  (CHANGES §110; before, a worker failing at start was respawned in a tight loop - 178 starts in 8 s measured).
- The worker warms up at start. Since CHANGES 459 also the split pin check's three model sets (`SplitPinV5.warmUp`: the
  three gammas' MobileSAM + YOLO once on a blank picture, in parallel; their first YOLO call alone took ~2.2 s each on
  the laptop), when the split pin method is v5.

**Split pin check v5** (`camera/SplitPinV5.py`, CHANGES 459, Uddi 2026-12-11: study v5's principles faithfully in
production). `Study_SplitPin_Steps_NoColour_v5` and the functions it calls are copied function by function into
`SplitPinV5` (v5's own: samPictures, generate, samStage, holesStage, washerStage / agreeingWasherMasks / washerGeometry,
ringSteps, uniqueStage, headStage / fallbackHead, legsStage, regionXStage), `SplitPinV3` (process, innerProfile, prompts,
confirmHead / headMetrics / pickHead), `SplitPinV2` (geometry, findHeadBlue, loopFeatures, checkOutline / fitOutline,
headByOval / headWireMap / headFromOvalOrRules, runGuiPipeline), `SplitPinWasherSAM` (radii, crop, polarOutermost,
robustFit, circleFit), `SplitPinLegsLength` (ring) and `SplitPinLegsProfile` (refineOutline, roughLegs, the polar helpers).
The study's stand-ins became arguments: v2's `geometry` takes the washer outline (v5 stood in for
`Study_Washer_SAM.processPicture`), v3's hit-miss is v5's no-op (spots cleared by connected components in `ringSteps`).
Every value is a `vision.<vendor>.splitpinandwasher.v5.*` key (v3's / v2's / the ring's / the outline's under `.v3.` /
`.v2.` / `.ring.` / `.outline.`; the crop and the washer / nut radii are the v2 method's keys), reference commits 0a0d274
(five of the six modules), d1298ec (SplitPinV5.py) and c68fa57 (CheckSplitPinAndWasher.py). Differences from the study, by decision: the disc of r 250 is
centred on `ImageProcessor.hubCentre` (rounded to the pixel; none -> NOT OK "no hub centre from this cycle's hub check");
the hub holes not found in the gamma-2.0 masks -> that centre + the washer's hub offset; the side from the QR code; the GPU
cap is ModelManager's (0.9); no nvidia-smi readings; matrix products without TF32 during the check, as the study runs
(`ModelManager.load_models` switches TF32 on for the other checks on Ampere and later GPUs; switched back afterwards). `measure()` gives PyTorch's GPU cache back before (what earlier
checks left reserved) and after the picture. Picture (`markedPicture`, outlines only): the scallop outline dark green, the
head green - its mask painted, or v1's oval outline for a fallback head (CHANGES 467; dark blue outline before) -, the legs
outside the washer green on an OK picture / red on a NOT OK one (CHANGES 467; always red before), direction 1 (head -> washer centre -> E) yellow, region X's
arc and edges green OK / red NOT OK; no washer -> a red frame. Log: the verdict line with the values (disc centre, masks
per gamma, hub holes, washer agreement, head, cross-verification, region X) and a time line (each gamma's embed / YOLO /
boxes / grid, each stage, the GPU cache freed).

**ModelManager model sets** (CHANGES 459). `getModelSets(n)`: n sets, each built as study v5's `loadSet` - its own
MobileSAM (vit_t) and `SamPredictor`, its own YOLO (detection mode forced; none without the weights - grid points only),
its own CUDA stream; built once under `_sets_lock` (not `_load_lock`, which is not re-entrant), kept, separate from the
shared predictor / YOLO the other checks use. `runParallel(fn, items, parallel=True)`: fn(set i, item i) in one thread
each, all finished before it returns; a thread that ran out of GPU memory -> after all are done, the cache given back and
its item run again on set 0 (the note says so); any other exception raised; parallel False / no CUDA -> set 0, one item
after another. One call at a time; a call from inside fn raises. `capGpuMemory()`: `models.gpu.memory.fraction` (0.9; 0
= none) of the GPU for the whole process, before the first model is loaded (`load_models` / `getModelSets`); since CHANGES
471 `gpuMemoryFraction(total)` = max(0.1, min(fraction, 1 - `models.gpu.memory.free.min.gb` (0.8) / total)).
`freeGpuCache()`, `isOutOfMemory()`.

**SWITCHING DOSTPLUS TO THE 4-HOLE BUNG (CHANGES 501, Uddi 2026-12-15) - not yet done.** Ashok Leyland are
standardising the cap and the bung across both models: the new DOSTPLUS bung is DOST's 4-hole bung, exactly the same
(size, hole spacing); a hard switch (no time with both bungs); the QR codes stay per model. **The switch is
`DOSTPLUS.NoOfHolesInBung=4`** in all six properties files (plant PC: upload the properties file) - no code change:
- both bung checks (cap press, component press; combined and old methods) take the count from it; with 4 the pattern
  step looks for a square on DOSTPLUS too (`vision.<vendor>.dostplus.bung.square.*` = DOST's values; the pair keys
  `dostplus.bung.hole.pair.distance.*` no longer used); hole sizes / grid / gammas are the same for both models already;
- DOSTPLUS's seating (method hubcentre, rule outside) takes the bung's centre as the mean of the holes found - any count;
  the breach step (`dostplus.bung.breach.*`) does not depend on the count;
- after it a 2-hole bung on a DOSTPLUS part is NOT OK ("no definitive pattern", after all six gammas - a slow NOT OK,
  ~4 - 7 s); and there is no wrong-bung check between the models any more - intended, one bung for both (the square check
  has no size, and the bungs are the same).

DOSTPLUS's three seating values that depend on the bung have a 2-hole and a 4-hole value since CHANGES 502 (Uddi
2026-12-15): `vision.<vendor>.dostplus.bung.<2|4>.seating.face.prompt`, `.<2|4>.seating.reference.oval`,
`.<2|4>.hubcentre.outside.max`; the plain names in `BungSegmenter` (`SEATING_FACE_PROMPT_DOSTPLUS`,
`SEATING_REFERENCE_OVAL_DOSTPLUS`, `DOSTPLUS_HUBCENTRE_OUTSIDE_MAX`) are pointed at those of `DOSTPLUS.NoOfHolesInBung`
(4 -> `.4.`, else `.2.`) by `useDostplusBungHoles()` - at import, in every `useModel` (every bung check) and after the
knuckle frame has placed both ovals (`VisionFrame.applyToChecks`). The `.2.` values are those before 502 (Machine 2:
centre / 227,225,0 / 0.14); the `.4.` values are starting values, **not measured on DOSTPLUS's hub**: Machine 2 points
(as DOST's 4-hole bung, CHANGES 371; the points keys `.prompt.radius / .step.deg / .hole.clearance` already DOST's
values) / DOST's oval 241,249,122 (the same bung, but on DOST's hub) / 0.14 (the 2-hole value). Before the switch, check
the `.4.` values: seated and tilted 4-hole bungs on DOSTPLUS parts photographed at both presses and labelled; laptop
`DryRun_Bung_Check_Combined_UI.py --model DOSTPLUS --press cap|component` with `DOSTPLUS.NoOfHolesInBung=4` in the
laptop's properties (the `.4.` values are then in force) - verdicts against the labels, face prompt centre vs points, the
outside shares; correct the `.4.` values if needed, then the count (plant step 43). Dry run `DryRun_Bung_Holes_Values.py`. The cap switch to silver (step 42, CHANGES 500)
comes with the same standardisation.

**Bung check combined** (CHANGES 461, cap press): `CheckBung.checkCapPressBung` -> `checkCapPressBung_Combined` (or `checkCapPressBung_Old`
by `vision.<vendor>.bung.check.method`). `FindHubHoles.findHolesForBungCheck(image, model, startingCenter, croppingRadius,
startingCenterFromHubCheck, bungHoles)`: `bungCheckPreprocessed` (disc r 250, `pixBackgroundNorm_masked` 40 / 40, bilateral
21/30/30, gamma, grey -> RGB), `_bungCheckGenerator` (checkHub()'s generator class, conf 0.02, IoU 0.95, 150 - 10000 px,
grid < 5 masks), gammas `hubholes.bungcheck.gammas` in batches of 3 (`generateMasks`); per gamma in order
`_bungCheckHubHoles` (`_candidateSets` on the masks 116 - 253 px from the start centre, `_holesInWideAnnulus`' pick)
until the hub's holes are found, the bung disc set as placeOnHubCentre / placeOnHubCheckCentre / fixed would
(OUTER_DISC_CENTER / _RADIUS, `_applyGrid`), `_bungFrameMasks` + `segment_holes_single(generated=)` until definitive;
a second batch only while either is open. -> hub, disc, bung, times, masks, pictures. Then `runParallel(["breach",
"seating"])`: breach `BungAnnulus_v2.check(..., predictor=set 0, yolo=set 0)`, seating `withSeatingPredictor(set 1,
check_bung_seating_on_hub_centre | check_bung_seating_from_holes)`; the breach counts only for a seated bung.
`CheckBung.lastTrace` = the last run's steps and times.
CHANGES 462: both steps' masks by `ModelManager.batchedMasks` (study v5's `generate` with the generator's rules as
parameters: boxes `box.batch` (16) per `predict_torch` call, the last padded; areas on the GPU, only the masks in range
copied; grid points `point.batch` (32) per call; own CUDA stream) - `FindHubHoles._bungCheckBatchedMasks`,
`BungAnnulus_v2.generateMasksBatched` / `checkBatched`; keys `hubholes.bungcheck.batched`, `bung.check.breach.batched`.
CHANGES 463: both keys False (batched slower on the laptop's GPU: the decoder's work per mask, not the number of calls,
is the cost; three model sets on one GPU take turns). `hubholes.bungcheck.gammas.first.alone` (True): the batches are
[first gamma], then the rest `gammas.batch` at a time - judged in the same order, first decision wins, so the same result
with one segmentation when the first gamma decides. The breach step (unbatched) gets its predictor / YOLO wrapped by
`CheckBung._TimedPredictor` / `_TimedYolo` (calls passed through unchanged, timed: set_image, box prompts, point prompts,
YOLO) -> `trace["times"]["breach.setimage|yolo|boxes|grid|rest"]` and the `[CheckBung] Breach times:` line.
CHANGES 464: both batched keys True again (with the first gamma alone, batched is the faster on the laptop).
CHANGES 465: `CheckNoCapBung.checkComponentPressBung` (state 13) -> `checkComponentPressBung_Combined` (or `checkComponentPressBung_Old` by the same
key) = `CheckBung.checkCapPressBung_Combined(anImage, componentQRCode, bearing_geometry, owner=CheckNoCapBung, saveRhsPicture=True)`:
`owner` gives the log lines' name (`[CheckNoCapBung]`), the log source, the `lastTrace` it fills and the 300 x 300 crop;
`saveRhsPicture` saves an RHS part's picture as "NoCapBung" after the QR code is read (as `checkComponentPressBung_Old`). The old
methods differed only in that save and the names, so the component press gets the cap press's combined check as it is.
CHANGES 466: the method names say the press - `checkCapPressBung` / `checkComponentPressBung` (+ `_Old`, `_Combined`); the
old names `checkBung` / `checkNoCapBung` (+ `_Old`, `_Combined`) stay as one-line wrappers at the end of each class.

**Gamma batches** (CHANGES 460, Uddi 2026-12-12: no change in the order of checks; where SAM runs on several gammas one
after another, three at a time on the model sets). `ModelManager.generateMasks(generator, images)`: picture i on set i
(`runParallel`), each with `copy.copy(generator)` on that set's predictor and YOLO (the check's settings of the moment:
thresholds, areas, grid), under inference mode and on the set's CUDA stream -> [(masks, last_counts)] + note; after each
set's call its predictor lets the picture go (`reset_image`, `_onSet`, also on the sequential and the re-run paths), and
the GPU cache is given back after the batch. The generators hold no state between calls, so a picture's masks are those
`generate()` gives it alone (`DryRun_Gamma_Batches.py --masks`). Users:
- `FindHubHoles._gammaCandidates(seg, rgb, n)`: `determine_smart_gamma_order` in batches of `GAMMAS_BATCH`
  (`vision.<vendor>.hubholes.gammas.batch` 3, `.parallel` True); a batch is made only when the search reaches its first
  gamma; `_candidateSets(seg, pre, n, masks)` judges gamma by gamma in that order. Both wide-annulus searches use it
  (`_centreInWideAnnulus` = pass 1, `_holesInWideAnnulus` = the holes): the first gamma with a set wins, as before.
- `BungSegmenter.GammaBatches(segmenter, gammas, preprocess)`: `CheckBung` / `CheckNoCapBung` keep their loop (gammas
  2.0, 7.75, 4.0, 6.5, 1.0 / the model's order, prefetch, stop at the first definitive gamma) and pass
  `generated=batches.masksFor(idx, preprocessed)` to `segment_holes_single`; the batch holding idx is made on first need
  (its other gammas preprocessed by the check's own `preprocess_single_gamma`). `vision.<vendor>.bung.gammas.batch` 3,
  `.parallel` True.
False / batch 1 = one gamma after another, as before 460. The hub-hole searches of one picture are kept in FindHubHoles'
cache (picture, model, centre, refine): the disc, the seating and the breach step of a bung check search once;
`FindHubHoles.stats` counts asked / from the cache / computed per kind. The hub-hole and the bung-hole segmentations stay
two (different discs, preprocessing and grids - one set of masks for both would change them).

**RTSPCam** timings (watchdog, process check, reconnect loop) use `time.monotonic()` (CHANGES §110).

**Heartbeat** (`TakePictures.launchThreadForHeartbeat`): DEAD while the camera is not connected, or one of the three work threads (`cameraWorkers`, `utils/WorkerHealth.py`) is not running or has not gone round its loop for `heartbeat.work.loop.max.silence.sec`.

**Checks.** There is one module per check: `CheckKnuckle`, `CheckHubAndBottomBearing`, `CheckTopBearing`, `CheckNutAndPlateWasher`, `CheckNoCapBung` (bung for component press), `CheckNoBung`, `CheckSplitPinAndWasher`, `CheckCap` and `CheckBung` (bung for cap press); with the engines `HubAndBearingSegmenter`, `HexagonNutDetector`, `BungSegmenter`, `KnuckleLocator` and `ModelManager` (MobileSAM, YOLO). Their parameters are `vision.<vendor>.*` keys read through `VisionConfig.py` (`vInt`, `vFloat`, `vTuple`, ... with the Machine 1 value as default); `KnuckleLocator` and `VisionFrame` too (`vision.knuckle.locator.*`, `vision.frame.*`, since CHANGES §105). The pictures sent to the frontend carry outlines only, no values or words; a picture NOT OK without a check's verdict (timeout, stalled camera, worker starting) gets a red border (`_withReason`), and the reason goes to the log, the answer's `reason` and the "check" notice.

## 4. QR code server (`costhetaio/qrcodescanner/QRCodeScanningServer.py`)

**Thread chain:**

```
MonitorGetQRCodeQueue (io2qrcode.q) ─▶ GetAndValidateQRCode ─▶ QRCodeDispatcher
```

- `evaluateQRCode` checks the format and the side.
- The serial port is read with a 0.1 s timeout; `readline()` returns what has arrived when it expires, so the bytes
  are collected across reads (`QRCodeLineAssembler`) and a line is checked only when complete: at a CR or LF, or
  after 0.3 s with no new byte for a scanner without a line end (CHANGES §112; before, a code split across two reads
  was refused twice and lost).
- An invalid scan (CHANGES §110): `feNotice:qrcode` = "QR Code not valid" (10 s) for the frontend and the alarm signal
  on `alarm.q` (as a vision NOT OK: the heartbeat server sounds the siren); the read goes on, and the next valid scan
  clears the notice.
- `QRCodeDispatcher` sends to `qrcode2io.q`, `qrcode2fe.q` and `qrcode2camera.q`.
- The `lookForAbort` thread listens on `io2qrcodeabort.q` and calls `abortQRCodeRead`.
- The scanner keeps only the newest message. This is intended.
- The database connection uses `setDatabaseName(createDB=False)`.

## 5. Frontend (`frontend/AshokLeylandFrontEnd.py`)

`AshokLeylandFrontEnd(QMainWindow)` runs one `QObject` worker in a `QThread` for each input:

| Worker | Reads | Updates |
|---|---|---|
| `GetQRCodeWorker` | `qrcode2fe.q` | QR panel; starts the cycle record |
| `GetPictureAndResultWorker` | `camera2fe.q` | Image and result of the step. Ignores answers whose request id is not current |
| `GetTorqueReadingPlusCapPressAndResultWorker` | `io2frontend.q` | Torques, press events, move-to step |
| `EmergencyStatusMonitoringWorker` | `emergency.q` | Abort display; abort record (`aborted`, `abort_reason`) if a cycle was in process; at the QR code: display only |
| `ConnectionStatusUpdateWorker` | timer; the slot reads `hb2fe.q` without blocking | Connection lamps; Redis notice (`lastReportedRedisStatus`) |
| `FrontendNoticeWorker` | `feNotice:*` plus local notices | Notices at the top right, flashing red / white (since CHANGES 476 also `feNotice:plcalarm`, the latest PLC alarm) |
| `StateSyncWorker` | `io:state` at start, then `io2festate.q` (every 250 ms) | Nothing: compares the frontend's state with the IOServer's (`utils/StateSync.StateSyncMonitor`) and logs `STATE-SYNC MISMATCH / RESOLVED / GAP / IOSERVER-RESTART / CYCLE` lines (state sync phase A, `docs/state_sync.md`) |
| `HeartbeatSenderWorker` | — | `fe2hb.q`: DEAD while the GUI thread has not run its 1 s tick for 60 s, unless a menu dialog (FreeSimpleGUI, `_runDialog`) is open |
| `TimeDurationUpdateWorker` | PostgreSQL, one kept-open connection (`PersistentDBConnection`), in its own thread | Cycle timer and the production counts (today / week / month OK, one query, `getProductionCounts`), sent with the signal; a database error keeps the counts shown (CHANGES §110; before, three queries ran in the GUI thread, each on a new connection). Ticks every `timeduration.sleepinterval.sec` (1 s; live); the counts are read only every `frontend.production.counts.interval.sec` (30 s since §401), the ticks between send None (CHANGES §400) |

At the end of the cycle (state 28; also at an abort), `doFinalProcessing` -> `finishCycle()` at once: the result box ("Component Successfully Done" / "Not Successfully Done" / "Aborted"), the record (with `cycleSettings:<QR>`) on `fe2db.q`, the data points reset, back to READ_QR_CODE with the QR code read requested. The tiles and the QR code line keep the finished cycle's values and pictures for `frontend.free.rotation.torque.display.sec` (5 s) after a completed cycle, 0.75 s after an abort (`ABORT_TILES_CLEAR_MSEC`, CHANGES §127), and are then cleared by `clearFinishedCycleTiles` (numbered, so a stale timer does nothing); a new QR code during that time clears them at once (CHANGES §123). An emergency or manual abort during those seconds takes the waiting-for-the-QR-code path (abort screen, no record). The frontend abort (Ctrl+Alt+Z, password `frontend.abort.password`) stays in the frontend (no message to the QR code or camera server, no queues cleared) and sends `fe2io.q` `{action: FrontendAbortRequest, data: reason}`; at the QR code it sends nothing. Machine settings are edited by the Administrator or Supervisor, with the limits of §8. Passwords, read from the properties file at each use: `frontend.abort.password` (Ctrl+Alt+Z); `machine.settings.password` to open Machine Settings and again at Save, where the prompt lists the changes and says that entering the password confirms them (no Yes / No since CHANGES §124); in addition at Save when the bypass switch changes, `machine.settings.bypass.password`, worded the same way (all `admin123` at delivery). **Camera reboot (CHANGES §177):** the Reboot Camera button of Machine Settings (enabled when the frontend passes `cycleIdle`, i.e. its state is READ_QR_CODE; checked again after the password) asks `machine.settings.password` once more, worded as the final confirmation, then `utils/CameraReboot.rebootCamera()` sends the Hikvision ISAPI `PUT http://<vision.camera.ip>/ISAPI/System/reboot` with digest authentication (`vision.camera.uid` / `.pwd`; answer awaited `camera.reboot.timeout.sec`, 10 s); accepted = HTTP 200 with statusCode 1. The outcome is shown and logged ("Camera reboot asked by <user> from Machine Settings: ..."). The camera server is not told: its reconnect thread (RTSPCam) picks the stream up when the camera is back (about 1 - 2 min); besides Position Camera (CHANGES §481, below), this is the only place the frontend talks to the camera. **Position Camera (CHANGES §481):** Machine Settings -> Position Camera -> Move to Preset 1 / 2 / 3 (`AshokLeylandFrontEnd.positionCamera`): refused unless the state is READ_QR_CODE (checked before and after the password), `machine.settings.password`, then `camera/CameraPreset.gotoPreset(n)` in a thread (one at a time, `_cameraPresetLock`), the answer handed to the GUI thread by the `cameraPresetDone` signal, shown and logged. Accepted at a preset other than `camera.cycle.start.preset` -> `cameraOffCyclePreset`; `updateQRCodeDisplay` then sends the camera to `camera.cycle.start.preset` (`_cameraBackToCyclePresetIfMoved`; a failure shown for 6 s and logged). Not kept across a frontend restart. **Split pin and washer check switch (CHANGES 307):** the "Split Pin and Washer Check" checkbox of Machine Settings applies at once to every model after `machine.settings.password` is entered again (`switchSplitPinCheckFromMachineSettings`); not stored - `AshokLeylandFrontEnd.setSplitPinCheck(True)` at every start. `setSplitPinCheck` writes the Redis key `camera:splitPinCheck` (`on` / `off`) and a message on `fe2camera.splitpin.q` (who; `utils.RedisUtils.setSplitPinCheckSwitch`), and puts "(OFF)" after the split pin tile's title (its own font size if it needs a smaller one). The camera server reads the key at every split pin check (missing or unreadable = on) and logs the messages; OFF = OK, the first picture shown, no job for the worker, `skipped` to the frontend, which puts "Split pin and washer check OFF (not run)" into the record's remarks.

**Bypass tiles** (CHANGES 411): `updateQRCodeDisplay` -> `_showBypassedStepsFromDatabase` reads the QR code's model's
`bypass_press_and_tightening2` from `machine_settings` (`getMachineSettings`, as the IOServer in state 2; only with
`cycle.settings.source=database` and a QR code with a model and side) in a thread (`gotBypassFromDatabase` ->
`_applyBypassFromDatabase`, ignored if the QR code has changed or the IOServer has decided). The IOServer's word corrects
it (`_setBypassTiles`, logged "Bypass tiles shown / cleared ..."): `cycleSettings:<QR>` at the knuckle OK
(`_showBypassedStepsIfSet`; key absent = left as it is) and Torque 1's `moveToState`. A bypassed tile
(`CosThetaOutcomeContainer.setBypassed`): title as it is, picture area `bypassedImageStylesheet` (dark grey) with no text,
"Bypassed" below; `setDefault()` brings it back (`ResultsContainer.setPressAndTightening2Default`).

**Test each Vision Check** (CHANGES 416; Machine Settings menu, password `frontend.vision.test.password`, costheta@123):
`openVisionTest` opens one `frontend/TestImagesFE.TestImagesFE` window (English only), which spawns
`camera/TestImagesCameraServer.startTestImagesCameraServer(parentPid)` as its own process (`VisionTestCameraServer`, not
supervised, not in the heartbeat) and stops it when the window closes (`stop` request, then terminate / kill after
`frontend.visiontest.stop.wait.sec`; the outcome logged by `frontend.TestImagesFE`: "Vision test camera server pid N ended by itself / terminated / killed (exit code), its processes ended", any process it started still running killed and named - CHANGES 417); `closeVisionTest` at the frontend's shutdown. The server's last line, "[VisionTest] stopped (pid N): camera stream closed, vision check worker pid M ended", is flushed to the logger before `os._exit` (`SlaveLoggers.flushSlaveLoggers`). It runs beside the cycle, at any state:
no PLC, no IOServer, no production queue, no DB row.
- **Window:** component (a test QR code `<prefix>$VISIONTEST$<time>` per QR code pattern of `QRCodeHelper`, or any QR code
  typed), "New component" (reset), the 9 checks in the machine's order with the line of what each needs
  (`utils/VisionTestChecks.py`), "Take Picture and Check Image", the result, the picture checked (or as taken), the log.
- **Test camera server:** `VisionTestServer` - its own `RTSPCam` (`<camera>-visiontest`, a second stream to the same
  camera), its own `VisionCheckWorker` (pictures not saved), the camera server's own picture path
  (`takeThreePictures`, `resizePicturesForState`) and the worker's `assess` - the exact checks of the cycle. Vision state
  in its own `ImageProcessor` (process-local): the QR code from the request (`fetchQRCodeInChecks=False`, the production
  QR code queue never read), no state file, no trial pictures, no alarm / OK sound / notice. A new QR code or "New
  component" -> `endOfCycle` (earlier results dropped). Mandatory earlier tests (refused with "run first: ..." before a
  picture is taken): top bearing <- hub (its picture); nut / washer <- hub + top bearing OK (its ring); cap <- hub, top bearing,
  nut / washer (their pictures); split pin <- hub OK (its hub centre; CHANGES 459). Otherwise the checks' own fallbacks (knuckle frame -> centres from the properties, hub
  centre -> the picture's own, bearing ring), named in the details. The split pin switch of Machine Settings is not
  applied. Camera not connected / stalled stream -> NOT OK with the reason. Stops by itself when the frontend process is
  gone (`_parentAlive`).

### 5.1 Languages (CHANGES 156)

- **Qt's own messages** (CHANGES §176): `frontend/QtMessages.installQtMessageHandler()`, called by `getAppInstance()` before the QApplication exists, takes every Qt message: each distinct (type, category, text) logged once through `logBoth`, repeats counted (`messageCounts()`); critical / fatal also written to Python's `sys.stderr`, a fatal one with the Python stack. Without it Qt wrote its messages to the C stderr itself; in Indic text it prints `qt.text.font.db: OpenType support missing for "Courier", script 11 / 16 / 18` (Devanagari / Tamil / Kannada) - in English nothing - and in the Nuitka exe that write ended the frontend (0xC0000409 in ucrtbase.dll).
- `frontend/FrontendI18n.py`: `tr(text)`, `trf(message, /, **values)` (if even the English text cannot be filled - a code error - it is shown unfilled and printed, never raised; CHANGES §157), `N_(text)` (marks a text for extraction), `bind(widget, text, setter="setText", fmt="{}")` (weak registry; set again on each change), `addListener` / `removeListener`, `setLanguage(code, save=True)`, `useSavedLanguage()` (at start), `readSavedLanguage` / `saveLanguage` (`Internal/frontend_language.txt`, written through a temporary file + `os.replace`), `reload`, `installIndicFonts(families)` (`QFont.insertSubstitutions` with `frontend.indic.fonts`). Catalogue: Babel `read_po` of the .po (non-fuzzy, translated entries), else `gettext.GNUTranslations` of the .mo; a missing text is shown in English; a translation whose placeholders do not match falls back to the English format.
- `frontend/FrontendNotices.translateNotice(text)`: an exact match, else the patterns with a variable part (reasons translated recursively, tag names kept); unknown text stays English.
- Main screen: `languageSelector` (QComboBox, item data = code) -> `languageChosen` -> `setLanguage`; listener `onLanguageChanged` rebuilds the run-time texts (mode, creator, QR code, date line, connection tiles, results, notices) and refits every font. Font fits (CHANGES §157): `CosThetaLabelUtils.fittingPointSize(widget, texts, ...)` - the largest size at which **every** text of a family fits (each measured with `QFontMetrics.size`: drawn width and lines, not the number of characters; binary search) - then `FrontendI18n.adjustedPointSize` adds `language.<english|kannada|tamil|hindi>.fontsize.adjustment` (0 / -2 / 0 / -2 since CHANGES §158; code defaults `DEFAULT_FONT_SIZE_ADJUSTMENTS`). Families: tile titles, results (Result Awaited / OK / Not OK / Bypassed), tile hints (at most the designed 18 pt), instruction (all 28 instructions), connection status (8 messages), mode (0.95), date / time (0.8), creator (`frontend.creator.fill.share` 0.95 of its label less 5 px border + padding each side; §158, was 0.8 with padding spaces), the torque tiles' second line. A `SimpleMessageContainer` (date / time, creator) is measured on its inner label with the label's font (§158: the container's default font was measured and then set on the label). QR code line (§158, §159): fitted once, in English, to `"QR CODE : "` + 40 sample characters (`QR_CODE_SAMPLE`; 30 in §158) in 95 % of the label's width without the notice, no language adjustment - the same size in every language, never refitted (not on a change of language); computed in `fitFontsOnceShown` (a `QTimer.singleShot(0)` after the window got its fixed size, which also refits every other family). The fitted fonts of the QR code, mode, creator and date lines are set both with setFont and inside the label's style sheet (`CosThetaLabelUtils.applyFont` / `styleSheetWithFont`, the base sheet kept in the property `_baseStyleSheet`; `setQRCodeContainerDisplay` adds the QR font to each new sheet): their sheets carry `font: bold`, and Qt gives a sheet's font precedence over setFont. `logFittedFonts` prints "Frontend fonts (start | language changed, <lang>, window W x H): QR n pt / w px, mode ..., creator ..., date ..., instruction ..., connection ..." (with "(drawn n)" when Qt draws another size). `onLanguageChanged` is registered right after `initializeUI`.
- Tiles (`CosThetaOutcomeContainer`): the title is bound; hint, result and the torque tiles' second line are shown through `tr`; `getResult()` returns the English status (`currentStatus`), so the record is unchanged; `retranslate()` redraws what is shown.
- Dialogs (`SimplePopups`): `sg.Button(tr("X"), key="X")` - the event stays English; machine-settings labels `N_` and parsed back through `tr(label)`.
- Languages (CHANGES 485): the one list is `FrontendI18n.LANGUAGES` (code, own-script name), with `TRANSLATED_CODES`;
  the dropdown, its tooltip, the catalogue tool and the dry runs take it from there. A new language: add it to
  `LANGUAGES`, `PROPERTIES_NAMES`, `DEFAULT_FONT_SIZE_ADJUSTMENTS`, `language.<name>.fontsize.adjustment` in the six
  properties files and the `runNuitka.bat` dist check, run the catalogue tool, translate the new .po. Telugu (te): 298
  texts, `frontend.indic.fonts` + Noto Sans Telugu, Gautami.
- Title / result fit settled (CHANGES 485): `CosThetaResultsContainer._fitTitlesAndResultsSettled` repeats the fit
  (each tile's layout invalidated and activated, then the grid - no events processed) until the sizes stop changing,
  at most 4 passes, else the smallest: a title label asks for its text's width, so one pass could set a size that is
  not the fit of the layout it leads to.
- Catalogue upkeep: `python test/i18n/update_frontend_catalogues.py` (extract with Babel from `frontend/**.py` and the properties' `window.title` / `state.<N>.instruction`, update, compile); `--compile` after editing a .po.

## 6. Heartbeat and alarm server (`monitorAllConnections/HeartbeatAndAlarmServer.py`)

**`launchConnectionAlarmMonitoringThread`**

1. Reads all `*2hb.q` queues (`readAllHeartbeatsInHeartbeatServer`).
2. Debounces each server (`_update` with a counter).
3. Sends the per-server status to `hb2fe.q` (lamps) and `hb2io.q`, including the `redis` field.
4. Sounds the siren on a change to down.

**`launchThreadForBadComponentAlarm`** reads `alarm.q` (a NOT OK vision check, an invalid QR code) and plays `wavs/BadComponent.wav`.

**`launchThreadForOkSound`** (CHANGES 406, 409) reads `oksound.q` (a vision check passed; read and emptied at once) and
plays `wavs/ok_sound.wav` (`playOkSoundFile`: winsound, `SND_FILENAME | SND_NODEFAULT`, returns when played; `camera.ok.sound`
False = no sound; file missing -> logged once at start, no sound).

**`readySoundStep`** (CHANGES 410), called by the connection monitoring thread after each status round: green = the
combined status's `allok` (every server's lamp up, Redis healthy) and every server (QR code, camera, IOServer, DB,
frontend) heard ALIVE at least once since this server started (the lamps count a server as up until it has missed
`min.continuous.disconnections.to.send.alarm` heartbeats, so a server never heard would otherwise look up). Not green ->
"System is ready" due again (logged); green for `heartbeat.ready.sound.after.sec` (5; 0 = never) -> `System is ready.wav`
once, from its own thread. Measured on the status rounds (`combinedheartbeat.connectionstatus.sleepinterval.sec`, 2 s),
so it sounds 5 - 7 s after the last server's lamp turns green.

**`playSoundFile(path, wait)`** (CHANGES 410): winsound, `SND_FILENAME | SND_NODEFAULT`, `SND_ASYNC` when `wait=False`;
a missing file is logged. **`playChooseModeSound()`** (module function): `Choose Test or Production.wav`, not waiting -
called by MainProgram just before `chooseMode()`, when this server's process is not running yet (it starts after the
login): the one sound played in another process; its file and player are here.

Every sound of the running system is played by this server's code (CHANGES 409 checked, 410): `Siren.wav` (a server
down, `processItem`), `BadComponent.wav`, `ok_sound.wav`, `System is ready.wav`, and `Choose Test or Production.wav`
(in MainProgram's process, see above). Only the dry-run windows play sounds of their own
(`utils/VerdictSound.playVerdictSound`, the studies' `verdictSound`).

**`launchRedisHealthCheckThread`**

- Runs `checkRedisHealth` every `redis.health.check.interval.sec` (5 s since CHANGES 499; 60 s before), or every 10 s
  (or the interval, if shorter) while it is failing, on a connection of its own with 2 s socket / connect timeouts.
- CHANGES 499: after each check `RedisWslStarter.onCheck(reachable)` (`utils/RedisWslRestart.py`; reachable = PING
  answers). After `redis.wsl.restart.after.failures` (2) checks in a row without an answer it runs `wsl.exe -d
  <redis.wsl.distro> -u root --exec sh -c "systemctl reset-failed <redis.wsl.service>; systemctl start <service>"`
  (60 s timeout, no window): starts the distro if it is down (systemd then starts Redis) and the service if systemd gave
  up; never stops a running Redis. At most once every `redis.wsl.restart.min.gap.sec` (60); Windows only; off with
  `redis.wsl.restart.on=False`; logged critical with the exit code and wsl.exe's output.
- The check, in `utils/RedisUtils.py`:
  1. XADD a token to `redis.healthcheck.q` (maxlen 10).
  2. XRANGE that entry back.
  3. Compare the token.
  4. XDEL the entry.
- On failure it logs, prints, sounds the siren, reconnects and reports redis = down.

## 7. DB server (`persistence/DBServer.py`)

**`DataPersistence.doWork`**

1. Reads `fe2db.q` (without deleting).
2. Saves the images in the day folder (`save*Image`), once per record (`savedPictureFiles`): a retry reuses the files.
3. Inserts one row; on success the message is deleted.
4. On failure (insert, or the pictures could not be saved), `handleFailedInsert` keeps the message and waits
   `INSERT_RETRY_GAP_SECS` (5 s) before the next attempt; after `MAX_INSERT_ATTEMPTS` (3) the record goes to
   `<basefolder><Test|Production>/FailedRecords/<time>_<QR>.json` with `_pictureFiles` (column -> picture file) and is
   removed from the queue. If that file cannot be written either, the record stays and is tried again after the gap.
   (CHANGES §110: before, the attempts ran back to back, the pictures were saved again at each, and the JSON had no
   picture paths.)
5. After the stop command (CHANGES §157) `doWork` drains `fe2db.q` and then sends its stopped response
   (`sendStoppedResponseFromDatabaseServer`, producer `DBServer`, on `stoppedResponse.q`). During the drain a failed
   insert goes to `FailedRecords/` at once (no retry; the retry gap ends at the stop), and once one has failed the
   records still queued go there without an attempt ("not tried: an insert already failed after the stop command").
   MainProgram's `stopProcesses` waits for that response (`utils/ShutdownWait.waitForDatabaseServer`,
   `RedisUtils.databaseServerStoppedSince`): at least `mainprogram.stop.min.wait.sec` (2 s), at most
   `mainprogram.db.drain.wait.max.sec` (20 s: one record with PostgreSQL hanging - duplicate check and insert, each up
   to the 5 s connect timeout, the 5 s statement timeout, the pictures), earlier if the DB server process is no longer
   running; it prints which (drained / not running / timed out). Before: a fixed 6 s (§155), so a record whose insert
   failed at Exit was killed between its retries and lost when the next start flushed Redis.

**Other threads**

- `watchForNewDay` (every 1 min): when the date has changed, creates the new day's image folders; images saved from then on go there.
- `sendHeartbeat` sends `db2hb.q`: DEAD while PostgreSQL is not reachable or `doWork` is not running or stuck (60 s).
  PostgreSQL is checked with `SELECT 1` on one kept-open connection (`PersistentDBConnection`: reconnects once when
  the connection broke; each statement limited to 5 s; CHANGES §110 - before, a new connection every 0.5 s).

Every PostgreSQL connection gives up after 5 s if the server does not answer (`PGCONNECT_TIMEOUT`, set in `Persistence.py`).

## 8. Data model (PostgreSQL, schema `al_hub_and_disc_assembly_schema`)

### `hub_and_disc_assembly_data`

One row per component. Primary key `record_id`, a sequence.

| Group | Columns |
|---|---|
| Identity | `qr_code`, `model_name`, `lhs_rhs`, `model_tonnage`, `component_assembly_start_datetime` |
| Each vision check | `check_<name>_imagefile`, `check_<name>_result` (default 'Not Checked'), `check_<name>_datetime`, for knuckle, hub_and_bottom_bearing, top_bearing, nut_and_platewasher, bung_for_component_press, no_bung, splitpin_and_washer, cap and bung_cap_press |
| Torques | `nut_tightening_torque_1/2`, `free_rotation_torque_1` (float, default −1), each with `_result` and `_datetime`; `nut_tightening_torque_1/2_rotation_done` (bool) |
| Abort | `aborted` (bool, default false), `abort_reason` (varchar 255): emergency button on the machine or manual abort (Ctrl+Alt+Z); no record for an abort while waiting for the QR code |
| Bypass | `bypassed_press_and_tightening2` (bool, default false). When true: the 4 skipped steps have result `Bypassed`, NULL datetimes, no picture file, `nut_tightening_torque_2` = -1.0, rotation done NULL; they do not count against the overall result |
| Presses | `component_press_done`, `cap_press_done`, each with `_datetime` |
| Settings used | `setting_rotation_rpm`, `setting_tightening_torque1_setpoint`, `setting_tightening_torque2_setpoint`, `setting_no_of_rotation1_ccw`, `setting_no_of_rotation1_cw` (the counts written to the CCW / CW tags), `setting_rotation_order` (the side's order they came from, CW.CCW / CCW.CW; CHANGES §234); `setting_initial_tightening_speed`, `setting_final_tightening_speed`, `setting_initial_hub_rotation_speed`, `setting_final_hub_rotation_speed`, `setting_torque_for_speed_changeover` (CHANGES §474; the values written, else the ones last written; NULL if never written - the PLC without the tags) |
| Overall | `ok_notok_result`, `username` (FK to `users`), `remarks` ("DUPLICATE" for a QR code already stored, then the frontend's remarks: "Split pin and washer check OFF (not run)", CHANGES 307; joined by "; "), `created_on` |

An aborted cycle's record has, for every step not reached, result NOT OK, time 1970-01-01 00:00:00 and torque 0.0; the MI dashboard leaves such torques out of its torque charts (as it leaves out -1.0, not measured; CHANGES §127).

Indexes: `idx_qr_code`, `idx_model_name`, `idx_created_on`, plus the primary key (older duplicate indexes are dropped at start-up). Databases made before 2026-11-17 had `bunk` in the 9 bung column names; `createAllTables` (every start) renames each old column that exists to its `bung` name, keeping the data (CHANGES §125). The earlier REINDEX after every insert has been removed.

### `machine_settings`

Append-only, per model (index `idx_machine_settings_model`): the latest `setting_id` of a model (`model_name`; the models of `qrcode.partmapping.N`) is
in force for it. Rows without a model (before 2026-11-08) are copied to every model that has none when the database
is set up; a model with no row falls back to the latest such row.

Defaults of a model with no row at all (`insertDefaultMachineSettings`, also shown by the Machine Settings dialog for
such a model): RPM 30, torque setpoints 15 / 19, rounds 1 / 1, the speeds from the properties file, orders LHS `CW.CCW`
/ RHS `CCW.CW` and the bypass switch **on** (CHANGES 486, Uddi 2026-12-14; before: RHS `CW.CCW`, bypass off). A model
that already has a row keeps it. The two round counts are labelled "Free Rotation Torque : No. of Rotations in 1st / 2nd
Round (1 - 4)" in the dialog (CHANGES 486; the dialog's label column is as wide as its longest label, at least 50).

State 2 gives the PLC the rotation counts by the component's side (`rotationCountsForSide`): order `CW.CCW` ->
`PC_PLC_NoOfRotation1CW` = round 1, `PC_PLC_NoOfRotation1CCW` = round 2; `CCW.CW` -> CCW = round 1, CW = round 2.
Rows from before CHANGES §234 were migrated at set-up with round 1 = the CW count, round 2 = the CCW count and both
orders `CW.CCW`, so the PLC is given the same values as before.

| Column | Check |
|---|---|
| `rotation_rpm` | 20–40 |
| `tightening_torque1_setpoint`, `tightening_torque2_setpoint` | > 0 and < 20 |
| `no_of_rotations_round1`, `no_of_rotations_round2` | 1 to 4: rotations of the 1st and 2nd round |
| `rotation_order_lhs`, `rotation_order_rhs` | `CW.CCW` or `CCW.CW`: the order of the rounds for an LHS / RHS component (CHANGES §234) |
| `no_of_rotation1_ccw`, `no_of_rotation1_cw` | 1 to 4 or NULL: rows from before CHANGES §234 only (kept, no longer written) |
| `bypass_press_and_tightening2` | boolean, default false: skip the bung check, component press, bung removal and second tightening |
| `initial_tightening_speed` | 15–30 rpm (default 30; CHANGES §474, ranges / defaults since §482 from `machine.settings.<setting>.min / .max / .default` in the properties file, 2 decimals) |
| `final_tightening_speed` | 0.1–1.5 rpm, below `initial_tightening_speed` (default 1.0) |
| `initial_hub_rotation_speed`, `final_hub_rotation_speed` | 30–120 rpm (default 60 / 60) |
| `torque_for_speed_changeover` | 0.1–2.0 Nm, below `tightening_torque1_setpoint` (default 1.5) |
| (CHANGES §482) | at every start: a model whose settings in force lie outside those ranges gets a new row with the offending speed settings at their defaults (`correctSpeedSettingsToRanges`, by "system (...)"); the five range CHECKs are dropped and added again from the properties, `round(col::numeric, 2) BETWEEN min AND max`, NOT VALID (history rows untouched; `setSpeedSettingRangeConstraints`) |
| `model_name` | the model (NULL: the one set for all models used before 2026-11-08) |
| `updated_by`, `updated_on_date` | — |

### PLC alarm tables (CHANGES 483)

PLC alarms (CHANGES 483, replacing CHANGES 475's tag tables): `plc_alarm_points_siemens` (point_id, address unique,
fault_family, description, updated_by, updated_on) / `plc_alarm_points_allenbradley` (the same with tag_name);
`plc_alarms` (alarm_id, plc_point, fault_family, description, timestamp_alarm_initiated NOT NULL,
timestamp_alarm_dismissed NULL; indexes on the start time and the open rows). Seeds `ALARM_POINTS_SEED_SIEMENS` (48:
25 alarms, 23 in reserve - an empty description) and `ALARM_POINTS_SEED_ALLENBRADLEY` (25, `PLC_PC_Alarm_<family with
underscores>_<n>`), added at every set-up if missing (`seedAlarmPoints`, ON CONFLICT DO NOTHING - edits kept).
Functions: `getAlarmPoints` (Siemens in DB, byte, bit order), `updateAlarmPoint` (family / description only),
`alarmPointsCsvText`, `alarmPointsInfo`, `normaliseAlarmAddress`, `alarmVendor`; `AlarmRecorder` (the frontend's own
connection, reopened once when lost: `raised(points, at)` - one row per point not already open, an empty list = one
row for the bare alarm; `dismissed(at)` - every open row; `openPoints`; `close`); `getAlarms` (newest first, families,
dates, `ALARMS_LIST_LIMIT` 2000, minutes to dismiss), `countAlarms`, `getAlarmStatistics` (per description / family:
count, dismissed, mean and median minutes - `PERCENTILE_CONT(0.5)` - over the dismissed ones), `alarmFamilies`,
`deleteAlarms`, `countAlarmsOlderThanOneYear`, `deleteAlarmsOlderThanOneYear`.
IOServer: `launchAlarmMonitoringThread` - its own PLCDataIO ("alarms"), the tag `PLC_PC_Alarm_Raised` (attribute `PLC_PC_AlarmRaised`) every `plc.alarm.poll.sec`
(1.0 since §496; 0.5 before); rise (or True at the thread's start) -> `getAlarmPoints` for the vendor, `PLCDataIO.readPoints` (Siemens: the
bytes holding the bits, one request, masked - `plc_backend.read_addresses`; Allen-Bradley / mock: tag reads) ->
`sendPlcAlarmFromIOServerToFEServer(raised, time, points True)` (stream `io2fealarm.q`, key `io:plcAlarm`); while still
True (CHANGES §494) the points read again at every poll and `raised` sent again with all the points True now when that
set changes (a failed read changes nothing; log "PLC alarm points changed (alarm still raised): now ...; new ...; no
longer True ..."); `AlarmRecorder.raised` records the new points and dismisses the open ones not in the set; fall ->
`dismissed`; idle while the tag has no address / is not on the controller; reconnect every `plc.alarm.reconnect.sec`;
in the IOServer's WorkerWatch. Since §497 the state read (bit, points True) is compared at every poll with what the
frontend was last told and Redis took (`reported`): a send Redis refused is sent again at the next poll (a lost
`dismissed` used to leave the alarm on the screen); at the thread's start with the bit False `dismissed` is sent (an
alarm the frontend shows from before an IOServer restart goes; before, only `io:plcAlarm` was deleted); a point that
cannot be read keeps what was last reported for it (every point unreadable while raised -> no change; before, one
unreadable point - on Allen-Bradley a tag the controller lacks - stopped every update); the point list is read from the
database once, again while it comes back empty. §499: Redis's `run_id` read at every poll (the thread's Redis connection
has 2 s timeouts); a new one - Redis restarted, and empty, as it keeps nothing on disk - sends the state reported again
(log "Redis restarted: PLC alarm state sent again (...)"). Frontend (§497): the start's take-up of `io:plcAlarm` only once Redis
answers (`ping`; an unreadable key had read as "no alarm" and dismissed a raised alarm's rows); `AlarmRecorder.raised`
starts a new row no earlier than the point's last dismissal (a frontend closed during an alarm and restarted while it is
still raised no longer writes overlapping rows); `dismissed` logged only when something was open or shown. §498: the
point list kept in `alarmPointList` by `loadAlarmPoints` (thread "PLC Alarm Points Loader Thread": the database now and
every `plc.alarm.points.reload.sec` 300 s, every `plc.alarm.reconnect.sec` while empty; an empty answer keeps the list in
hand) - the polling loop never touches the database; `readAlarmPoints(dio, points, missing)`: the points the PLC does not
have (`dio.missingTags`, once per connection and list - Allen-Bradley's tag list; Siemens / mock none) not read, taken as
False, logged once; `PLCDataIO.readPoints` reads each point twice at most. MainProgram `closePlcAlarmsLeftOpen` ->
`Persistence.closeOpenPlcAlarms` for both databases right after `setDatabaseName` (before the backup and every server;
Redis was flushed by `clearQueues` before): alarms left open by the previous run (PC off, frontend killed) dismissed at
this start, so the IOServer's first `raised` never continues a row of the previous run. Frontend: `PlcAlarmWorker` (own thread, `frontend.plc.alarm.poll.msec` 500): records
through `AlarmRecorder`, shows the alarms in the notice area (since §494 always 25 % of the top row - mode 30 %, QR code
35 %, language 10 %, `TOP_ROW_SHARES`) - since §495 all at once, one notice with a line each ("PLC alarm n/N:
description", `showPlcAlarmsOnFrontend`, renewed every `frontend.plc.alarm.rotate.sec` 3; `translateNotice` translates
each line's prefix), in a vertically scrollable area (`noticeArea`, QScrollArea round `noticeLabel`, never horizontal);
View Alarms: an open alarm's row in red (`OPEN_ALARM_COLOUR`, §495); the notice cleared when dismissed; at start takes up `io:plcAlarm`, or with none dismisses rows left
open; `closeDownPlcAlarms` (both close paths and after the event loop) dismisses the open ones. Windows:
`frontend/PlcAlarmsFE.py` - `AlarmDefinitionsWindow` and `AlarmsViewWindow` (quick ranges: the last 30 / 60 / 90 days,
6 months, 1 year, or between two dates; Statistics tab per alarm / per family), non-modal, English only.

### `users` and `roles`

Login and role (Administrator, Supervisor, Operator).

## 9. Message schemas (Redis streams)

Every message also carries `timestamp` and `producer`.

| Queue | Fields |
|---|---|
| `qrcode2fe.q` | `qrCode`, `qrCodeDisplay`, `qrCodeStatus` |
| `qrcode2io.q` | `qrCodeStatus`, `qrCode` |
| `qrcode2camera.q` | `componentQRCode` |
| `io2camera.q` | Take picture: `currentMachineState`, `action`, `requestId`. End of cycle: `currentMachineState` = READ_QR_CODE, `action` = "End Of Cycle", `data` = completed / aborted |
| `camera2io.q` | `result`, `currentMachineState`, `requestId` |
| `camera2fe.q` | `originalImage`, `processedImage`, `result`, `currentMachineState`, `requestId`, `reason` |
| `io2frontend.q` | `currentMachineState`, `moveToState`, `action`, `value`, `result`, `rotationDone` |
| `fe2io.q` | `action` = FrontendAbortRequest (frontend) or Abort (test tools), `data` = reason |
| `emergency.q` | `emergencystatus` |
| `io2festate.q` (and key `io:state`) | `snapshot`: JSON `{pid, seq, cycleId, qr, old, oldName, new, newName, reason, time}` |
| `fe2db.q` | The cycle record: every result, image, datetime and torque, the rotation-done bits, `aborted`, `abortReason`, `bypassedPressAndTightening2`, overall result |
| `hb2io.q` | Per-server status: `camera`, `qrcode`, `db`, `frontend`, `heartbeat`, `redis` |
| `hb2fe.q` | Per-server lamps, plus `redisstatus` |

The sending and reading functions for each queue are in `utils/RedisUtils.py` and are named `send<What>From<A>To<B>` and `read<What>In<B>From<A>`.

## 10. Configuration keys (selection)

**Vision key names (CHANGES §213):** `vision.<vendor>.<check>...` for a value both models use and
`vision.<vendor>.<dost|dostplus>.<check>...` for a value of one model (`vendor` = `siemens` for Machine 2,
`allenbradley` for Machine 1; the silver cap = DOST, the brass cap = DOSTPLUS). The code writes keys without the vendor
(`vision.dost.cap.radius`). `CosThetaConfigurator.visionPropertyKey` inserts it (`vision.siemens.dost.cap.radius`),
and VisionConfig reads only that name. The rule is `utils/VisionKeyNames.newCodeKey`. Old-style names
(`siemens.vision.cap.radius.dost`) are not read; a file still holding them is reported once
(`CosThetaConfigurator._oldVisionKeys` / `_reportOldVisionKeys`, sent after the load and singleton locks are released), and
`python utils/VisionKeyNames.py <file>` converts it in place (original kept as `<file>.before213`).

Keys spelled with `bunk` before 2026-11-17 are now `bung` (`images.bung.and.no.bung.folder`, `plc.pc.check.bung.tagname`, `vision.<vendor>.bung.*`, ...). A properties file with the old spelling still works: at every load `CosThetaConfigurator._addLegacyBungKeys` adds each old key under its new spelling (a warning is printed). The PLC tag names themselves (`PLC_PC_CheckBunkForCapPress`, `PC_PLC_NoBunkCheckOK`, ... - the values of the `*.tagname` keys and the keys of `IOServerProperties.yaml`) are the PLC program's names and keep their spelling (CHANGES §125).

| Key | Default | Section |
|---|---|---|
| `plc.vendor` | siemens (Machine 1: allenbradley) | 2 |
| `plc.ip` / `siemens.plc.ip` | 192.168.1.1 (Allen-Bradley) / 192.168.1.10 (Siemens) | 2 |
| `plc.read.interval` / `plc.write.interval` | 0.2 / 0.1 | 2.2 |
| `plc.sleeptime.between.ok.and.done` | 0.05 | Spec 5.1 |
| `plc.sleeptime.between.done.and.reset_done` / `…re_read` | 0.4 / 0.3 | Spec 5.1 |
| `plc.handshake.reset.delay.sec` | 0.4 | Fallback delay of `scheduleTagReset` (every current caller passes its own) |
| `plc.handshake.torquevalues.reset.delay.sec` | 2.0 | Spec 5.3: torque Set / Value |
| `plc.handshake.componentpress.reset.delay.sec` | 1.5 | Spec 5.3: press Done |
| `plc.camera.answer.timeout.sec` | 20 (at least the vision check timeout + 8) | 2.4 |
| `camera.frame.max.wait.sec` | 1.0 | 3 |
| `pc.plc.cycle.aborted.tagname` | `PC_PLC_CycleAborted` (optional tag; no Siemens address yet) | 2.4 |
| `pc.plc.skip.second.tightening.tagname` | `PC_PLC_Skip_Second_Tightening` (optional tag; Siemens `DB500,X48.0`, CHANGES §121) | 2.4 |
| `pc.plc.initial.tightening.speed.tagname`, `pc.plc.final.tightening.speed.tagname`, `pc.plc.initial.hub.rotation.speed.tagname`, `pc.plc.final.hub.rotation.speed.tagname`, `pc.plc.torque.value.for.speed.changeover.tagname` | `PC_PLC_Initial_Tightening_Speed`, ... (optional tags, no Siemens address yet; CHANGES §474) | 2.4 |
| `cycle.settings.source` | database | 2.4 |
| `supervisor.restart.dead.processes` / `.check.interval.sec` / `.max.restarts.per.hour` | True / 2 / 10 | 1 |
| `redis.health.check.interval.sec` | 5 (60 before CHANGES 499) | 6 |
| `redis.wsl.restart.on` / `.distro` / `.service` / `.restart.after.failures` / `.restart.min.gap.sec` | True / Ubuntu-22.04 / redis-server / 2 / 60 | 6 |
| `heartbeat.work.loop.max.silence.sec` | 60 | 3, 5, 7 |
| `frontend.free.rotation.torque.display.sec` | 5.0 (seconds the finished cycle's values stay in the tiles; the result box comes at once) | 5 |
| `frontend.state.sync.grace.sec` | 5.0 (a state difference lasting longer is logged; logging only) | 5 |
| `frontend.abort.password` / `machine.settings.password` / `machine.settings.bypass.password` | admin123 / admin123 / admin123 | 5 |
| `camera.state.file.max.age.sec` | 3600 | 3 |
| `save.all.pictures.because.its.in.trial.mode` / `picture.saving.dir.for.mode.trial` | True / C:/Temp/TrialImages/ | 1, 3 |
| `picture.retention.days.trial` / `picture.retention.days.main` | 30 / 60 (0 = no clean-up) | 1 |
| `vision.<vendor>.check.timeout.sec` | 12 (the check always runs in the worker process) | 3 |
| Tuning block (CHANGES 154, `getTuning`, read at import): `plc.settings.write.attempts` / `.frontend.abort.write.attempts` / `.vision.result.reset.attempts` / `.reset.write.attempts` / `.reference.read.attempts`, `plc.write.retry.interval.sec`, `plc.reset.float.tolerance`, `plc.trigger.held.warning.sec`; `qrcode.invalid.notice.sec`, `qrcode.line.quiet.sec`; `camera.worker.*` (ready / stop timeout, timeouts in a row, restart back-off base / max, transfer warning), `camera.bearing.ring.guard.max.wait.sec`; `db.idle.poll.sec`, `db.insert.max.attempts`, `db.insert.retry.gap.sec`, `db.day.check.interval.sec`, `db.statement.timeout.ms`; `frontend.status.stale.after.intervals`, `.abort.tiles.clear.msec`, `.state.sync.poll.interval.msec`, `.outcome.second.line.(min.)point.size`; `log.slave.queue.size` / `.pending.limit`, `log.master.file.batch` / `.stop.check.interval.sec`, `log.suppressed.repeat.every`; `redis.io.state.stream.maxlen`; `supervisor.grace.sec`; `endpoints.webservice.port`, `.mi.port`, `.showscreen.*`; `debug.print.checkbung.*` / `.checknocapbung.*` | 3 / 3 / 5 / 5 / 3, 0.2, 0.001, 3.0; 10.0, 0.3; 600 / 3 / 3 / 1 / 60 / 1.0, 5.0; 1.0, 3, 5.0, 60, 5000; 3, 750, 250, 13 / 8; 5000 / 20000, 200 / 0.5, 100; 500; 2.0; 8000, 8050, 8100 / 8099 / 1.0 / 0.6; False (success.evaluation True) | 1-7 |
| `mainprogram.stop.min.wait.sec` / `mainprogram.db.drain.wait.max.sec` (CHANGES 157; replace `mainprogram.stop.wait.sec`): the wait after the stop command, until the DB server reports `fe2db.q` drained | 2.0 / 20.0 | 1-7 |
| `language.<english\|kannada\|tamil\|hindi\|telugu>.fontsize.adjustment` (CHANGES 157, 158, 485): points added to every fitted main-screen font in that language (not the QR code line) | 0 / -2 / 0 / -2 / -2 | 5 |
| `frontend.creator.fill.share` (CHANGES 158): share of its label the creator line is fitted to | 0.95 | 5 |
| Reading the properties (CHANGES 157): a missing key, a value not of the expected type (True / False, a whole number, a number), a tuning value below its minimum, a vision value invalid for its type and a method choice outside its set are logged once per process (`CosThetaConfigurator.reportConfigurationProblem`: printed and in the log file; `getTuning`, `VisionConfig`, `expectOneOf`) and the default is used; a valid value logs nothing | - | all |
| `vision.<vendor>.frame.*` (reference spindle, type spindles, nominal pins per type and side, 18 centres per type), `vision.<vendor>.knuckle.locator.*` (spindle, bosses, lower arm, type rule) | Machine 2 values, measured 13 Nov 2026 (allenbradley: the same, not measured for Machine 1) | 3 |
| `vision.<vendor>.knuckle.method` | segmentation (Machine 1: regions) | 3 |
| `vision.<vendor>.knuckle.frame.max.shift` / `.max.rotation` / `.max.zoom.change` | 40 / 3.0 / 0.05 | 3 |
| `vision.<vendor>.nutwasher.bearing.ring.guard` | True (both machines) | 3 |
| `vision.<vendor>.cap.seating.check` / `vision.<vendor>.<dost\|dostplus>.bung.seating.check` | True / True (Machine 1: False / False) | 3 |
| `vision.<vendor>.<dost\|dostplus>.bung.seating.position.source` / `vision.<vendor>.<dost\|dostplus>.bung.seating.hub.offset` | hubholes / Machine 2 4.6,-16.8 and 4.7,-16.3 (SAM centres, §170; Machine 1: 0,0) | 3 |
| `vision.<vendor>.dost.bung.disc.centre.source` (CHANGES §372) | fixed (Machine 2: hubcheck) | 3 |
| `vision.<vendor>.dostplus.bung.breach.*` (CHANGES §373; the same 14 keys as DOST's) | as DOST (north.half.deg 45 since §374: east, west, south only) | 3 |
| `vision.<vendor>.dost.bung.breach.check` / `.crop.radius` / `.yolo.conf` / `.yolo.iou` / `.grid.below` / `.grid.points.per.side` / `.grid.step` / `.grid.overlap.iou` / `.mask.area.min` / `.mask.area.max` / `.darkness.ratio.max` / `.north.half.deg` / `.circle.inset` / `.pixels.max` (CHANGES §372; `.circle.inset` §375, was `.margin`) | False (Machine 2: True) / 240 / 0.3 / 0.7 / 5 / 32 / 4 / 0.5 / 5000 / 90000 / 0.8 / 45 / 3 / 0 | 3 |
| `vision.<vendor>.<dost\|dostplus>.bung.seating.face.prompt` / `.prompt.radius` / `.prompt.step.deg` / `.prompt.hole.clearance` (CHANGES §371) | centre (Machine 2 DOST: points) / 70 / 45 / 28 | 3 |
| `vision.<vendor>.dostplus.bung.hubcentre.rule` / `.hubcentre.outside.max` (CHANGES §368) | twostage (Machine 2: outside) / 0.14 | 3 |
| `vision.<vendor>.<dost\|dostplus>.bung.annulus.check` / `.gamma` / `.prompt.inset` / `.prompt.step.deg` / `.hole.clearance` / `.negative.radii` / `.area.min` / `.breach.step.deg` / `.breach.band` / `.breach.run.min` / `.hole.radius` / `.breach.hole.margin` (CHANGES §368) | False (Machine 2: True) / 1.0 / 5 / 5 / 28 / 0,30,60,90 / 5000 / 1 / 45 / 4 / 11 (DOSTPLUS 14) / 4 | 3 |
| `vision.<vendor>.dostplus.bung.method` / `.hubcentre.region` / `.hubcentre.region.notok.above` / `.region.ok.below` / `.roundness.notok.below` / `.roundness.ok.above` / `.outside.notok.above` / `.outside.ok.below` (CHANGES §220) | fixed (Machine 2: hubcentre) / 27,33,11 / 1.0 / 0.7 / 0.945 / 0.955 / 0.11 / 0.07 | 3 |
| `vision.<vendor>.cap.seating.hub.source` / `.hub.holes.*` / `.hub.distance.offset.cap.<dost\|dostplus>` | cap / band 128,168, percentiles 6,9,12, radius 140,160, spread 3, gap 15, count 4 / 5 / Machine 2: 0.3,-4.7 and -0.7,-4.5 (SAM centres, §170; Machine 1: 0,0) | 3 |
| `vision.<vendor>.cap.seating.hub.distance.check` / `.max` / `.offset.<holes\|bolts>.<dost\|dostplus>` (hub source hubcheck) | True / 5.0 / Machine 2: holes 0.3,0.5 (DOST) and 0.1,-1.4 (DOSTPLUS), bolts -0.4,4.9 (DOST) and -0.6,2.2 (DOSTPLUS) (Machine 1: False, all 0,0) | 3 |
| `*.tagname` | see the spec | Spec 3 |

## 11. Tests (`test/machine2_dryrun`, mirrored in `test/machine1_dryrun`)

| Dry run | Covers |
|---|---|
| `DryRun_IOServer_Fault_Scenarios.py` | Handshakes, retakes, aborts, PLC loss, server-down rules (J1–J8, including redis), abort during a handshake write and the toggle during an abort (K1–K2), IOServer heartbeat DEAD while a loop is stuck (L), both vendors |
| `DryRun_Work_Thread_Health.py` | Heartbeats follow the work threads: `WorkerWatch`, the GenericQueueProcessor tick, camera / QR / DB heartbeats (frontend: FE dry run F11) |
| `DryRun_QRCode_Validation.py` | Every QR code in the tests (real format) accepted, side and model read; wrong codes refused; an invalid scan gives the "QR Code not valid" notice and the alarm, the next valid scan clears it (V4) |
| `DryRun_Picture_Retention.py` | The picture clean-up at start: old pictures deleted in every sub-folder, young ones and other files kept, empty old folders removed, today's kept; the folders and limits from the properties (P1-P6) |
| `DryRun_Camera_End_Of_Cycle_Order.py` | END_OF_CYCLE passed down the camera server's queues and handled after the check in progress (E1-E4) |
| `DryRun_Vision_Worker_Backoff.py` | A worker failing at start restarted with a growing pause, checks NOT OK at once meanwhile, the pause reset by a worker that gets ready (B1-B3) |
| `DryRun_State_Change_Delivery.py` | The state machine's listener outside the lock: another thread not held up by a slow listener, changes delivered once and in order, a reason only with its own change, nested calls (D1-D4) |
| `DryRun_Stale_Stop_Command.py` | A stop command from an earlier run ignored; a stop during the run honoured, its notice printed once (S1-S2) |
| `DryRun_Camera_Stale_Frames.py` | Only new frames are inspected; stalled stream / camera not connected → NOT OK with the reason; timeouts in a row; camera answer timeout raised |
| Integrated cycle | All processes with simulators, down to the DB row |
| Frontend / DB / index and day-folder | FE workers (F7b: production counts read off the GUI thread, a 3 s database read does not stall it, the last counts kept when the database is down); inserts; record loss (b: 3 attempts 5 s apart, pictures saved once, the picture files in the FailedRecords JSON; d: one failure then success; e: the heartbeat's one kept-open connection, replaced when broken); indexes; day folder |
| `DryRun_Startup_Backup.py` | The start-up backup in a thread (CHANGES 174): returns at once, the wait, an exception, the order of the steps in `main()`, PostgreSQL's locks (a read not held up by pg_dump's lock, a no-op `ADD COLUMN IF NOT EXISTS` held up), the real `doBackup` in the thread |
| `DryRun_Heartbeat_And_Startup.py` | Heartbeat rules; Redis health check R1–R6 (R6: the check survives a recovery); R7 / R8 the WSL start of Redis (CHANGES 499); database backup at shutdown (H10); the wait for the DB server's drain after the stop command (H10b, CHANGES 157) |
| Knuckle, vision timeout, supervisor, endpoints | Knuckle retake; 12 s kill and restart; process restart |
| `DryRun_Knuckle_Frame.py` | Knuckle by segmentation on every knuckle picture with each QR code; the frame on the pictures as taken and with simulated camera moves; the centres written into the checks, restored, dropped at cycle end and retake (MobileSAM weights) |
| `DryRun_CheckKnuckle_Images.py` | The `regions` knuckle method (Machine 1; Machine 2 before CHANGES 102) |
| `DryRun_Bearing_Ring_Guard.py` | The guard in the camera server beside the worker; NOT OK when it cannot decide (G7-G9) |
| `DryRun_Camera_State_File.py` | The camera server's cycle state across a restart (C1-C5) |
| `DryRun_State_Sync_Monitor.py`; fault scenarios O; frontend dry run F14 | State sync phase A: the comparison and its log lines (M1-M6); every IOServer state change published (O); the frontend's worker on real messages, behaviour unchanged (F14) |
| `DryRun_All_Checks_UI.py` | Window (or `--auto`): one picture per check; Process Images runs them in order as in one cycle, a configurable pause (3 s) between checks, each check's marked picture and log lines shown; the frame's centres listed |
| `DryRun_Cap_Check.py` | `CheckCap` on the cap pictures, seated / skewed / wrong cap / no cap (MobileSAM weights) |
| `DryRun_Cap_Production_Path.py` | The cap check as the camera server runs it (`assessPictures`, three pictures): seated OK with one seating run, skewed / wrong cap / no cap NOT OK, 2 of 3, time per check |
| `DryRun_Cap_Silver_Seating.py` | Silver cap seating, two rules (CHANGES §129): seated SEATED, skewed NOT SEATED, face fit alone separates them, hub centre uncovered on the cap pushed off the bore, no / blank hub picture -> rule 1 not checked |
| `DryRun_Cap_Hub_Distance.py` | Cap seating by the hub-centre distance (CHANGES §143; §152: H6 / H7 the holes in the cap picture, C3 / C4 hub source cap; Machine 1: H6 / H7 skipped): hub centre from 4 / 5 holes or bolts, kept with the cycle (worker, state file, end of cycle), production cap mask = the frozen window's, the rule within / not within, checkCap OK / NOT OK by the hub centre |
| `DryRun_Cap_Hub_Distance_UI.py` | Window / `--batch` (CHANGES §144; §152: Hub source "cap holes" - no hub picture needed): hub check on a chosen hub picture -> hub centre; cap check with it on every picture of a caps folder; every value and the suggested offset / max from the seated caps; `--hub-folder` / Hub folder (pair by time) (§150): each cap against the hub picture of its own cycle; `--hub-from-cap` / Hub from the cap picture (§151): the hub check on the cap picture itself |
| Windows: `DryRun_Knuckle_Check_UI`, `DryRun_Hub_Check`, `DryRun_TopBearing_Check`, `DryRun_NutWasher_Check`, `DryRun_Cap_Check_UI`, `DryRun_Bung_Check_UI`, `DryRun_SplitPin_Check_UI` (also `--auto`, CHANGES 162; since 307 `--auto` also runs the study's functions and requires identical masks) | The real check on a folder of pictures, shown one at a time |
| `DryRun_SplitPin_Switch` (CHANGES 307) | The split pin check's ON / OFF: Redis key and messages, the camera server's bypass, `skipped` to the frontend, the record's remarks, the Machine Settings switch, the "(OFF)" title |
| `DryRun_Bung_Hub_Holes.py` | Bung seated position from the hub's holes in the bung picture (CHANGES §153): the 60 bung pictures of 13 Nov with stored hole-pattern centres; good SEATED, bad NOT SEATED, holes hidden NOT SEATED, picture moved, source fixed |
| `DryRun_Bung_Rotation` | Seated bung pictures turned about the seated centre in 15° steps: OK as their own model and NOT OK as the other at every angle (`--no-yolo`: the point grid alone) |
| `Study_Knuckle_Segmentation.py`, `Study_Boss_Grid_Masks.py`, `Diag_Cap_Seating.py`, `PlantPC_Vision_Timing.py` | Study and diagnostic tools (not tests) |
| `DryRun_Tuning_Keys.py` | The tuning keys read through `getTuning` (CHANGES 154): in all three properties files, value = code default, typed like the default; a missing key gives the default; missing / wrong-type / below-minimum values logged once, valid ones not, the language font adjustments (CHANGES 157); each `*.example.properties` = its properties file apart from the `CHANGE_ME` passwords (CHANGES 484) |
| `DryRun_Frontend_Languages.py` | The frontend's languages (CHANGES 156): catalogues complete with the same placeholders, .mo = .po; `tr` / `trf` / `bind` / the language file; notices; the real frontend in each language (tiles, results English inside, instruction, notice, menus, titles fit at 1920 x 1050); `--screenshots DIR` |
| `Verify_Vision_Config_Equivalence` | AST equality of vision code before and after refactors (`KnuckleLocator.py` and `VisionFrame.py` in its manifest since CHANGES §105, reference f3aa0ed) |

`_plc_sim.py` simulates the PLC side of the handshake.
