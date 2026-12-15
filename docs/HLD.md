# Machine 2 (Hub and Disc Assembly): High-Level Design

| | |
|---|---|
| Document | High-level design (HLD) |
| Companion documents | `LLD.md` (low-level design), `PLC_Interface_Spec.md` (PLC tags and handshakes), `../CHANGES_MACHINE2.md` (change history) |
| Machines | Machine 2 (Siemens S7-1515). The same code base runs Machine 1 (Allen-Bradley); the only difference is `plc.vendor` |

## 1. Purpose

The PC system checks each hub-and-disc assembly at Ashok Leyland, step by step, while the PLC runs the machine:

- It reads the component's QR code.
- It writes the cycle settings to the PLC.
- It answers the PLC's vision-check requests from camera pictures.
- It records torques and press events.
- It shows everything to the operator and stores one database row per component.

The PLC decides machine motion and torque OK or NOT OK. The PC decides vision OK or NOT OK and keeps traceability.

## 2. Context

```
                 ┌────────────── Operator ──────────────┐
                 │ (screen, QR scanner, emergency button)│
                 └───────────────┬───────────────────────┘
                                 │
 ┌──────────┐   S7 / EtherNet/IP  ┌──────────────────────────────────┐   RTSP/ONVIF   ┌────────┐
 │   PLC    │◀───────────────────▶│ Inspection PC (Windows, D:\AshokLeyland, exe)  │◀──────────────▶│ Camera │
 └──────────┘                     │  Redis (WSL)  ·  PostgreSQL  ·  GPU     │                └────────┘
                                  └──────────────────────────────────┘
                                                 │ serial (COM3, 38400 baud)
                                            QR code scanner
```

- **Deployment.** One PC per machine, dedicated to that machine. The application is built with Nuitka (`runNuitka.bat`) into an exe under D:\AshokLeyland. It is started by `Start-Hub-And-Disc-application - Production.vbs`.
- **Supporting services.** Redis runs in WSL. PostgreSQL runs on the PC.
- **Development.** Development is on a Windows laptop. The sandbox dry runs use simulators for the PLC, camera and QR reader.

## 3. Process architecture

`MainProgram.py` checks the environment, clears the Redis queues, checks that Redis stores data (§6), starts the logging server and the picture clean-up (pictures older than 30 days in the trial folder and 60 days in the Test / Production folders deleted, in a background thread), backs up the production database, asks for the mode and the login, and then starts seven processes. The ProcessSupervisor restarts any that die, up to `supervisor.max.restarts.per.hour`.

| # | Process | Module | Responsibility |
|---|---|---|---|
| P1 | Logging server | `logutils` | Central file and console logging, fed through Redis queues `filelogging` and `consolelogging` |
| P2 | Camera server | `camera/CameraProcessorServer.py` | Takes the picture on request. Runs the vision check in a VisionCheckWorker child process (12 s deadline). Keeps the cycle's state for the checks (QR code, earlier pictures, top bearing ring, the knuckle frame). Answers the IOServer and sends images to the frontend |
| P3 | QR code server | `costhetaio/qrcodescanner/QRCodeScanningServer.py` | Reads the scanner when the IOServer asks. Validates the code (and checks for a duplicate in the database). Sends it to the IOServer, frontend and camera |
| P4 | IOServer | `costhetaio/commonplc/PLCIOServer.py` | Owns the machine state machine (28 states) and all PLC reads and writes. Writes the settings. Applies the server-down rules |
| P5 | DB server | `persistence/DBServer.py` | Writes one row per component. Creates the day folders for images |
| P6 | Frontend | `frontend/AshokLeylandFrontEnd.py` (PySide6) | Operator screen with 15 steps, settings, reports, abort. Passwords (abort, machine settings, bypass, vision test) from the properties file |
| P7 | Heartbeat and alarm server | `monitorAllConnections/HeartbeatAndAlarmServer.py` | Collects heartbeats. Sends the per-server status to the IOServer and frontend. Sounds the siren. Checks Redis every 5 s (CHANGES 499; every minute before); Redis not answering twice in a row -> starts WSL / `redis-server` (`wsl.exe`, Windows) |

All processes are Python `multiprocessing.Process` children of MainProgram. They share nothing in memory. **Redis is used only for communication between processes**; data used inside one process stays in memory variables.

## 4. Communication

### 4.1 Redis streams (queues)

Each queue has one producer and one consumer, except `alarm.q` (camera server and QR code server; every message there means "sound the siren", so keeping only the newest loses nothing).

| Queue | From → to | Carries |
|---|---|---|
| `io2qrcode.q`, `io2qrcodeabort.q` | IO → QR | Arm the QR read; abort it |
| `qrcode2io.q`, `qrcode2fe.q`, `qrcode2camera.q` | QR → IO / FE / camera | QR code and status |
| `io2camera.q` | IO → camera | Take picture for state N, with request id; END_OF_CYCLE (completed / aborted) when the machine returns to READ_QR_CODE |
| `camera2io.q`, `camera2fe.q` | Camera → IO / FE | Result (and images, to FE), with request id; to FE also `skipped` when the split pin check was switched off (CHANGES 307) |
| `io2frontend.q` | IO → FE | State, move-to state, torque values, results |
| `io2festate.q` | IO → FE | Every IOServer state change (state sync, `docs/state_sync.md`): the frontend compares it with its own state and logs differences (`STATE-SYNC ...`) |
| `io2fealarm.q` | IO → FE | PLC alarms (CHANGES 483): `raised` with the alarm points found True, `dismissed`; the frontend records and shows them |
| `fe2io.q` | FE → IO | Frontend abort request (password-protected Ctrl+Alt+Z): the IOServer aborts only if it can set `PC_PLC_CycleAborted`; `Abort` (test tools): abort at once |
| `fe2db.q` | FE → DB | Completed component record (with `remarks`: "Split pin and washer check OFF (not run)" when it was skipped, CHANGES 307) |
| `fe2camera.splitpin.q` | FE → camera | The split pin and washer check switched ON / OFF in Machine Settings, and by whom (CHANGES 307; capped at 100); the camera server logs them at its next split pin check |
| `*2hb.q` | Each server → heartbeat server | Heartbeats (ALIVE / DEAD) |
| `hb2fe.q`, `hb2io.q` | Heartbeat server → FE / IO | Per-server status, including redis |
| `emergency.q` | IO → FE | Emergency abort (also sent by a restarted IOServer) |
| `alarm.q` | Camera, QR → heartbeat server | Bad component (camera) or invalid QR code scanned (QR code server): the siren / bad-component sound. Only the newest message is kept (every message means the same) |
| `oksound.q` | Camera → heartbeat server | A vision check passed (not a skipped split pin check): the heartbeat server plays the OK sound, `wavs/ok_sound.wav` (`HeartbeatAndAlarmServer.playOkSoundFile`, `camera.ok.sound`; CHANGES 406, 409). Read and emptied at once: OKs that arrive together give one sound |
| `visiontest.request.q` | FE (vision test window) → test camera server | Machine Settings -> Test each Vision Check (CHANGES 416): check (state, test QR code, job id) / reset / stop. Not part of the cycle |
| `visiontest.result.q` | Test camera server → FE (vision test window) | Status (starting / ready + problems / camera / reset / stopped) and results (OK / NOT OK, picture checked and as taken as PNG, reason, details, check time) |
| `stopcommandQ`, `stoppedresponseQ` | MainProgram ↔ all | Orderly stop |
| `publishTags`, `receiveTags` | Test windows ↔ IO | Dump of every PLC tag's value (diagnostics) |

### 4.2 Redis keys (not queues)

| Key | Writer → reader | Use |
|---|---|---|
| `cycleSettings:<QR>` | FE/IO | Settings written for that component (2-day expiry) |
| `log:cycleContext` | IO → loggers | Cycle context in log lines (6 h expiry) |
| `camera:activeRequest` | IO → camera, FE | The one picture request that is current |
| `io:state` | IO → FE | The IOServer's latest state snapshot (state sync; read by a frontend that starts mid-cycle) |
| `io:plcAlarm` | IO → FE | The PLC alarm raised now (the last `raised` message; deleted when dismissed) for a frontend that starts while it is raised (CHANGES 483) |
| `feNotice:<name>` | IO, camera, QR → FE | Top-right notices such as "Continue till end of cycle"; "QR Code not valid" (QR code server, `feNotice:qrcode`); the PLC alarms raised now, "PLC alarm: <description>", or one line "PLC alarm <n>/<N>: <description>" each when several are raised (all at once since CHANGES 495; renewed every `frontend.plc.alarm.rotate.sec` (3) s; `feNotice:plcalarm`, shown second after an abort; set by the frontend's `PlcAlarmWorker` from `io2fealarm.q` - `showPlcAlarmsOnFrontend` / `clearPlcAlarmOnFrontend`; CHANGES 476, 483) |
| `ioserver:started` | IO | Lets a restarted IOServer know it is a restart |
| `camera:splitPinCheck` | FE → camera | `on` / `off`: the split pin and washer check (Machine Settings; the frontend writes `off` at every start since CHANGES 370 - `frontend.splitpin.check.on.at.start`). The camera server reads it at every split pin check; missing or unreadable = on (CHANGES 307) |
| `redis.healthcheck.q` | Heartbeat server, MainProgram | Write and read-back check. Not used by anything else |

### 4.3 PLC

The PLC is reached only by the IOServer, through `PLCDataIO` (Siemens pyS7 or Allen-Bradley pycomm3, chosen by `plc.vendor`). Tags, handshakes and timings are in `PLC_Interface_Spec.md`.

### 4.4 Camera (HTTP, outside the camera server)

The camera server reads the camera (RTSP, ISAPI keepalive). Two other calls go to it over Hikvision ISAPI with digest
authentication (`vision.<vendor>.camera.uid` / `.pwd`): the frontend's reboot from Machine Settings
(`utils/CameraReboot.py`, CHANGES 177), and the IOServer's **preset at READ_QR_CODE** (`camera/CameraPreset.py`,
CHANGES 354): whenever the machine goes to READ_QR_CODE for a new component (`resetForNextCycle`: IOServer start, end of
a cycle, every abort, a PLC restart; not the redo of an incomplete reset), the camera is sent to preset
`camera.cycle.start.preset` (1), `PUT /ISAPI/PTZCtrl/channels/<camera.ptz.channel>/presets/<n>/goto`, in a thread of its
own - the IOServer never waits for it; one request at a time (one arriving during a send is sent once more after it).
Since CHANGES 481 the frontend's **Position Camera** (Machine Settings -> Position Camera -> Move to Preset 1 / 2 / 3)
uses the same `gotoPreset`: only while the frontend waits for a QR code, after `machine.settings.password`, in a thread
(the answer shown and logged); a camera so left at preset 2 or 3 is sent back to `camera.cycle.start.preset` by the
frontend when the next QR code is read (the IOServer's own request comes only at a cycle's end / abort).
Answer awaited `camera.preset.timeout.sec` (5 s); the outcome logged ("Camera preset 1: accepted by ..." / "refused" /
"no answer"). Off with `camera.cycle.start.preset.on=False`; not sent with the mock PLC (dry runs).

## 5. The cycle

```
QR read ─▶ settings to PLC ─▶ knuckle ─▶ hub+bottom bearing ─▶ top bearing ─▶ nut+plate washer
   ─▶ torque 1 ─▶ bung for component press ─▶ component press ─▶ no bung ─▶ torque 2
   ─▶ split pin+washer ─▶ cap ─▶ bung for cap press ─▶ cap press ─▶ free-rotation torque ─▶ DB row ─▶ QR read
```

- The IOServer walks 28 states: a read state and a write state for each check, plus the value and event states.
- The frontend shows 15 operator steps.
- A vision NOT OK goes back to the same check, and the PLC asks for a retake. The cycle does not end on a NOT OK.
- The record written at the end carries every result, image file, torque, the settings used and the user.
- **Bypass (per model, Machine Settings):** with `PC_PLC_Skip_Second_Tightening` True written in state 2, the PLC goes
  from torque 1 straight to the split pin check; the PC skips states 13–19 and records those steps as `Bypassed`.
  The frontend marks the 4 tiles `Bypassed` (picture area dark grey, no text) as soon as the QR code is in, from the
  model's `machine_settings`; the IOServer's `cycleSettings:<QR>` and its Torque 1 answer correct it (CHANGES 411).

## 5a. Vision checks

All pictures are resized to 1280 × 720 before a check. The camera server takes three pictures per request; each check
runs in the vision check worker process (`camera/VisionCheckWorker.py`) within `vision.<vendor>.check.timeout.sec`
(12 s). Check modules are in `camera/`; their parameters are the `vision.<vendor>.*` keys of the properties file.

| State | Check | Method (Machine 2) | Pictures used |
|---|---|---|---|
| 3 | Knuckle (`CheckKnuckle`) | `vision.knuckle.method=segmentation`: MobileSAM (`KnuckleLocator`) finds the spindle, the two machined bosses with the fixture pins in them and the lower arm on the back rest; type from the boss size against the pin distance, side from the lower arm; both must match the QR code. Builds the cycle's **frame** (below). Machine 1: `regions` (grey levels of fixed regions) | one picture (Machine 1: 2 of 3) |
| 5 | Hub and bottom bearing (`CheckHubAndBottomBearing`) | MobileSAMv2 (YOLO + SAM) shapes in a ring round the hub centre; 4 evenly spaced holes = DOST, 5 = DOSTPLUS, must match the QR code. The "no bearing in the bore" test is off in production | one |
| 7 | Top bearing (`CheckTopBearing`) | OpenCV ring finder (gamma branches, RANSAC circle fit, ring refinement); bearing size limits; ring brighter than in the hub picture. The ring is kept for the nut / washer check | one |
| 9 | Nut and plate washer (`CheckNutAndPlateWasher`) | Hexagon nut (MobileSAM masks, hexagon and size tests; ring fallback); washer by the colour change on the bearing race against the top bearing picture (Machine 2: red only). Bearing-ring guard: a bearing-sized ring on the nut picture = NOT OK (run in the camera server beside the worker) | one |
| 13, 24 | Bung for component press / cap press (`CheckNoCapBung`, `CheckBung`) | MobileSAM holes (YOLO boxes + a 20 px point grid over the r135 hole disc): DOST 4 in a square, DOSTPLUS 2 opposite each other at the configured spacing; then (Machine 2) seating: hole-pattern centre near the seated position - since CHANGES 153 the circle through the hub's 4 / 5 holes round the bung in the same picture plus an offset (the cap check's method) -, a round, clean top-face oval inside the reference oval centred there. DOSTPLUS on Machine 2 since CHANGES 220 (`dostplus.bung.method=hubcentre`): the hub's 5 holes first (not found -> NOT OK), the holes searched within r135 of the hub centre H, the hole-pattern centre inside an egg-shaped region round H (east-west 27 / north 33 / south 11 px), top-face roundness and its share outside the oval on H, two-stage verdict; since CHANGES 368 (`dostplus.bung.hubcentre.rule=outside`) only the face's share outside the oval on H (<= 14%). Then (Machine 2, both models, CHANGES 368) the last step for a bung OK till then: the annulus between the bung and the hub's holes (`BungAnnulus`, MobileSAM from prompts inside the hole circle) present (>= 5000 px) and unbroken (on every ray from the hub centre away from the holes, >= 4 px of ring within 45 px inside the hole circle). Since CHANGES 372 (Machine 2, DOST): the disc centred on checkHub()'s hub centre, and instead of the annulus `BungAnnulus_v2`: YOLO + MobileSAM on a crop of radius 240 round the hub centre, the bung's mask (over the hub centre, holding the bung holes, darkest in blue) must not cross the hub-hole circle on its east, south or west face. Since CHANGES 373 the circle judged is 5 px inside the hub-hole circle, and DOSTPLUS uses the same breach check (east, west, south only since CHANGES 374) instead of the annulus, whose call is commented out. Since CHANGES 461 (cap press) / 465 (component press) the combined check (`vision.<vendor>.bung.check.method=combined`; `old` = before): the hub's holes, the hub centre and the bung's holes from one MobileSAM segmentation per gamma (gamma 2 alone, then 6, 3, 4 and 1, 7 three at a time on the model sets, masks batched as study v5), then the seating and the breach step at the same time on two model sets | one |
| 16 | No bung (`CheckNoBung`) | Nut found by the hexagon nut detector | one |
| 20 | Split pin and washer (`CheckSplitPinAndWasher`, CHANGES 307 / 337: unpainted legs, the process and values of `Study_SplitPin_Steps_NoColour_v2`; **since CHANGES 459 study v5's** - `camera/SplitPinV5`, below) | **v5 (CHANGES 459, both machines):** MobileSAM + YOLO on three pictures (gamma 0.75 / 1.0 / 2.0) of the disc r 250 round this cycle's hub-check centre (none -> NOT OK), one model set and thread each; the hub's holes from the gamma-2.0 masks; the washer from the three gammas' washer masks (agreeing within 2 px), its scallop outline and inner profile; the unique masks round the washer; the pin head by v3's rules (else v1's head oval); the legs in the ring outside the washer; NOT OK when a leg pixel lies in region X (opposite the head) or the head is not found / not cross-verified. **v2 (CHANGES 337 - 458, `vision.<vendor>.splitpinandwasher.method=v2`):** Expected washer centre = the hub's 4 / 5 holes + offset (holes not found = NOT OK); the washer by MobileSAM, its scalloped outline (no 12-scallop pattern = no washer = NOT OK) and inner edge; the model (DOST / DOSTPLUS: hole count, hub offset, washer / nut radii only) and the side (LH / RH) from the QR code (CHANGES 352; neither model named -> DOST, no side -> both axes, each logged as a warning, CHANGES 353): the pin head's top over the plate washer, only candidates within 8 deg of that side's pin axis (step 1; both axes when the QR code names no side), re-entering the scallops, else rules 3a - 3e on the ellipse axis, axis ratio or contact span (17 - 35 deg) and outer-profile curvature; none kept -> NOT OK (no fallback), its outline over the split pin washer, the oval fitted; no candidate at all over the plate washer (or the head search failing) -> NOT OK, no default head (CHANGES 341) (the earlier oval loop search only with `head.top.fallback=True`); legs on the split pin washer from the seams beside them (region A), bright legs on the plate washer (region B); NOT OK when more than 5 red px lie in region X (beyond the washer opposite the head, on the line from the head through the fitted outline's centre: the outline + 5 px for +- 45 deg, then straight lines at +- 120 deg to the head-centre line, CHANGES 348 / 350) or fewer than 75 outside it. Switched off in Machine Settings: not run, OK, remarked in the record | The first (one picture) |
| 22 | Cap (`CheckCap`) | (Machine 2, CHANGES 358) first the hub's 4 / 5 holes in the cap picture, searched from the centre the cycle's hub check found (CHANGES 362; none -> from the picture, logged): every circle below is centred on their circle's centre plus the seated cap's offset (silver / brass), not on `cap.center` (fallback when not found, logged; found once for the 3 pictures; a DOST part without them NOT OK at once, CHANGES 362); silver seating by the annulus with the study window's rule (CHANGES 362); which cap (brass / silver / none) by colour and brightness; must be the model's; brightening against the hub, top bearing and nut pictures; then (Machine 2) seating: brass by circles fitted to the cap and bore edges, silver by the hub centre left uncovered (hub circle from the cycle's hub picture) and the top face edge on one circle; both: the cap's centre (ellipse of the cap mask) within 5 px of the hub's centre - the circle through the hub's 4 / 5 holes round the cap in the same picture (CHANGES 152; before: the cycle's hub check, CHANGES 143). The right cap's colour per model is `<MODEL>.CapColour` (CHANGES 493; DOST silver, DOSTPLUS brass). **A DOSTPLUS silver cap is not ready (CHANGES 500):** the silver seating limits (annulus, face check) are DOST's for every model and the `dostplus.cap.silver.*` values are copies of DOST's - see the checklist in CLAUDE.md / LLD before setting `DOSTPLUS.CapColour=silver` | steps before seating on 3, 2 must pass; seating once |

**Hub holes in the cap, bung and split pin pictures (CHANGES 164, `camera/FindHubHoles.py`).** The three checks above
that place their target from the hub's 4 / 5 holes in their own picture find those holes by YOLO + MobileSAM with
`checkHub()`'s steps (unchanged): since CHANGES 169 (`vision.hubholes.method=sam`) in a wide annulus (116 - 253 px)
holding holes and bolts, the holes = the candidate set with a hole-circle radius 135 - 165 and the smallest total mask
area; since CHANGES 182 the annulus is centred from the picture itself (`hubholes.centre.source=picture`), the cycle's
hub-check centre only when that finds no set. The thin-annulus finder of CHANGES 164 - 166 (130 - 166 / 172 px) stays as
`sam_slow`, the dark-blob finder of CHANGES 152 as `morphology`.

**Frame (Machine 2, `camera/VisionFrame.py`).** From the two pins the knuckle check works out the camera's shift,
rotation and zoom against the reference position (13 Nov 2026), and places every later check's centre (hub, top
bearing, nut, no-bung, bung disc and seated positions, cap) for this cycle, per type (DOST / DOSTPLUS); the bung
seating reference ovals are also scaled by the zoom and turned with the camera (CHANGES §126). Every other size stays
as set. A camera movement over
`vision.knuckle.frame.max.*` (40 px, 3°, 5 %) makes the knuckle check NOT OK ("set the camera again"). Without a frame
(Machine 1, or the regions knuckle method) the centres in the properties file are used. A camera server restarted
by the supervisor during a cycle takes the frame back from its state file (§6). The frame is
dropped at the end of every cycle (completed or aborted), at a new cycle's knuckle check and at a knuckle retake.
The reference values (pins, spindles and centres per type: `vision.<vendor>.frame.*`; the locator's rules:
`vision.<vendor>.knuckle.locator.*`) are in the properties file since CHANGES §105 (allenbradley carries the Machine 2
values until Machine 1 is measured). Positions and offsets: `vision_positions_machine2.md`.

No values or words are written on the pictures sent to the frontend (outlines only; a picture NOT OK without a check's verdict - timeout, stalled camera - gets a red border); the values and reasons go to the log.

## 6. Failure handling (summary)

| Failure | Detected by | Behaviour |
|---|---|---|
| PLC unreachable | IOServer connection check (1 s) | Reads and writes stop; reconnect; frontend shows disconnected |
| PLC restart | After a reconnect: the last PLC_PC tag the PLC raised is no longer True; when none is known to be True, the side tag no longer matches the value written in state 2 (the PLC sets it to 0) | Abort the cycle and reset |
| Emergency button | `PLC_PC_EmergencyAbort` | Abort the cycle, go to the QR read |
| Camera down or slow | Heartbeat; 20 s answer timeout; 12 s worker deadline | NOT OK; the worker is restarted; 3 timeouts in a row are reported as checks too slow on this PC |
| Camera stream stalled | No frame newer than the picture request within `camera.frame.max.wait.sec` (1 s) | NOT OK, "camera stream stalled"; the check is not run on the old frame |
| QR server down | Heartbeat | Nothing is done to the PLC |
| DB server down | Heartbeat | Finish the cycle; hold the next one, with a notice |
| Insert fails (PostgreSQL brief outage) | DB server | Retried 5 s apart, pictures saved once; after 3 attempts the record goes to `FailedRecords/` JSON with its picture files |
| Exit with records still on `fe2db.q` | DB server drains after the stop command; MainProgram waits for its stopped response (2 s minimum, 20 s maximum, CHANGES 157) | A failed insert after the stop goes to `FailedRecords/` at once (no retry); left on the queue at the end of the wait: lost (the next start flushes Redis) |
| Invalid QR code scanned | QR code server | "QR Code not valid" on the screen and the alarm sound; the scan goes on |
| Frontend or heartbeat server down | Heartbeat / combined heartbeat | Abort and hold |
| A process dies | ProcessSupervisor | Restart it (rate limited). A restarted IOServer aborts the frontend and camera |
| A work thread dies or is stuck (camera assessment, DB inserts, IOServer loops, frontend GUI, QR reader) | That server's heartbeat: DEAD after `heartbeat.work.loop.max.silence.sec` (60 s) | As for that server down |
| Redis not storing | Heartbeat server, every 5 s (CHANGES 499; 60 s before); MainProgram at start | Siren and console message; hold the next cycle; refuse to start. Not answering at all for 2 checks: `wsl.exe -d Ubuntu-22.04 -u root` starts the distro / `redis-server` (never stops a running Redis; at most once a minute). A restarted Redis is empty: the IOServer's alarm thread sees its new `run_id` and sends the alarm state again (CHANGES 499) |
| Settings write fails | Read-back | The earlier settings stay in force; the side (and the skip tag, where the PLC has it) is still required |
| Camera moved | Knuckle check: camera movement from the pins beyond `vision.knuckle.frame.max.*` | Knuckle NOT OK, "set the camera again" |
| Camera server restarted during a cycle | ProcessSupervisor | The new camera server takes the cycle's state (QR code, earlier pictures, top bearing ring, knuckle frame) from `<project root>/Temp/camera_server_state.pkl`, written after every check; a file older than `camera.state.file.max.age.sec` is not used |
| Vision check worker not ready / stopped | `VisionCheckWorker` | NOT OK ("vision check worker starting") until the new worker is ready; a worker that fails while starting is started again after a growing pause (1 s ... 60 s) |
| Bearing-ring guard cannot decide (ring finder fails, or no answer 5 s after the check) | Camera server | Nut / washer NOT OK with the reason |

**Limitation of the Redis check.** When Redis stops storing, the status messages that carry "redis down" cannot be delivered either. What the check really gives is:

- the refusal to start;
- the heartbeat server's siren and console log;
- the hold, if Redis comes back partly working.

## 7. Configuration

- **One live properties file**, `ApplicationConfiguration.properties`, read by `Configuration.py` (`CosThetaConfigurator`). Some keys apply live without a restart. In the repo it is a copy of the Machine 2 file.
- **`ApplicationConfiguration.Machine1.properties` and `.Machine2.properties`** are build-time copies used by `runNuitka.bat allenbradley|siemens`, which copies the machine's file into the build as `ApplicationConfiguration.properties`. They differ only in `plc.vendor`; per-machine values are kept under `allenbradley.` / `siemens.` prefixes.
- **`costhetaio/siemens/IOServerProperties.yaml`** holds the Siemens rack, slot and PDU size, and the tag addresses.
- **Vision parameters** are the `vision.<vendor>.*` keys, read through `camera/VisionConfig.py` into each check module's constants (the module's defaults are the Machine 1 values). In the exe a changed vision value takes effect after a restart (live reload of vision values needs the .py sources). The knuckle frame's and locator's reference values are `vision.<vendor>.frame.*` / `.vision.knuckle.locator.*` keys (§5a).
- **Tuning values** (retry counts and gaps, timeouts, poll intervals, ports, font sizes, debug switches) that were named constants in the code are plain keys read through `CosThetaConfigurator.getTuning(key, default)` when their module is imported (block "TUNING VALUES", CHANGES 154); a missing key gives the code's default, which equals the value in the file. A missing key or a value outside its expected type / set / range (tuning and vision keys) is logged once per process, and the default used (CHANGES 157). The vision checks' debug switches and pipeline switches (top bearing, nut, bung, cap polar size, knuckle grid, hub hole spacing ranges) are `vision.<vendor>.*` keys like the other vision values.

- **Frontend languages** (CHANGES 156): the main screen and its dialogs in English, Kannada, Tamil, Hindi or Telugu (CHANGES 485), chosen in a dropdown on the main screen and kept in `Internal/frontend_language.txt` (per PC, not in git). Texts: gettext catalogues `Internal/locale/<kn|ta|hi|te>/LC_MESSAGES/frontend.po` (+ compiled `.mo`), read with Babel; English is the message id. Everything else stays English: the log, the database, result values, the other servers, the screens before the main screen. `frontend.indic.fonts` lists the Indic font fallbacks (Nirmala UI first).

## 8. Data

- **PostgreSQL**, schema `al_hub_and_disc_assembly_schema`, with tables:
  - `hub_and_disc_assembly_data`: one row per component.
  - `machine_settings`: append-only, per model; a model's latest row is in force for it. It includes the switch
    "Bypass Component Press and Second Tightening" (skips states 13–19; needs `PC_PLC_Skip_Second_Tightening` on the
    PLC, else full run) - on, and the RHS rotation order `CCW.CW`, for a model without settings (CHANGES 486).
    Since CHANGES 474 also the Station 2 first tightening speeds (initial / final nut runner and hub rotation, rpm) and
    the changeover torque (Nm), written in state 2 to optional tags (Siemens DB101,LR192 / LR254 / R262 / R266 / R270 since CHANGES 482 / 487; a tag the
    PLC lacks is skipped, logged once) and stored with
    each component's record (`setting_*`, so in the CSV export and the web service).
  - PLC alarms (CHANGES 483; CHANGES 475's `plc_alarm_tags` dropped): the PLC raises one alarm bit
    (`PLC_PC_Alarm_Raised`, Siemens M300.2 - bit memory, CHANGES 492) and sets the alarm points that say which. `plc_alarm_points_siemens`
    (address, e.g. DB600,X1.0; 48 points, 25 defined) / `plc_alarm_points_allenbradley` (tag name
    `PLC_PC_Alarm_<family>_<n>`; 25): fault family and description, seeded at set-up, editable in Alarms -> Alarm
    Definitions (Administrator / Supervisor, machine settings password). `plc_alarms`: one row per point found True
    when the bit rose - point, family, description, `timestamp_alarm_initiated`, `timestamp_alarm_dismissed`; written by
    the frontend (its own database connection) from the IOServer's alarm thread's messages (`io2fealarm.q`), open ones
    dismissed when the frontend closes. Alarms -> View Alarms (any role): the list, and per alarm or per fault family
    the frequency (left axis) beside the mean / median minutes to dismiss (right axis); alarms older than a year
    deletable by Administrator / Supervisor.
  - `users` and `roles`.
- **Images** are stored in day folders under the images root. The DB server creates the folder each day.
- **Logs** go under `logs/` (rotated daily and by size), with each process's levels set by `log.file.level.<server>` / `log.console.level.<server>` in the properties file (applied by `logutils/LogSettings.py`). The PLC audit trail is written whatever the level.

## 9. Quality and testing

- Dry runs for each machine are in `test/machine1_dryrun` and `test/machine2_dryrun`. They use a PLC simulator (`_plc_sim.py`), a camera simulator and a QR simulator, with real Redis and PostgreSQL. They cover:
  - fault scenarios on both vendors;
  - the integrated cycle down to the DB row;
  - the frontend, DB, heartbeat and startup, knuckle, vision timeout and supervisor.
- Vision dry runs and windows run the real checks on the stored pictures (`knuckle_images/`, `hub_images/`, `top_bearing_images/`, `nut_washer_images/`, `cap_images/`, `bung_images_20261113/`): `DryRun_Knuckle_Frame.py` (knuckle by segmentation and the frame, with simulated camera moves), `DryRun_Cap_Check.py`, `DryRun_Bearing_Ring_Guard.py` and the tkinter windows per check. The model-based ones need the MobileSAM (and YOLO) weights, which are not in git.
- `Verify_Vision_Config_Equivalence` proves that vision refactors do not change behaviour (each vision file against its reference commit, every configurable value replaced by its default).

## 10. Planned architecture work

These items are under discussion. The PLC handshake is fixed by the PLC design (a request / acknowledge redesign was
considered and dropped on 2026-11-15).

1. **One source of truth for the cycle state** (`docs/state_sync.md`). Plan A is built (CHANGES 108): the IOServer
   publishes every state change, the frontend compares it with its own state and logs differences (`STATE-SYNC`).
   Plan B (the frontend follows the IOServer's state) is designed and will be decided from a few weeks of Plan A logs.
2. **Correlation ids.** Limited to IOServer, frontend and camera: a cycle id plus the existing picture request id
   (the state snapshots already carry the cycle id and the QR code).
3. **Split PLCIOServer** (3 000 lines) into mixin modules under `costhetaio/commonplc/ioserver/`. This is a pure move, checked by the fault scenarios and a comparison of the write traces.
