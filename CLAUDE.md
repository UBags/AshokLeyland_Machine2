# CLAUDE.md — AshokLeyland Machine 2 (Hub and Disc Assembly)

Working notes for Claude (and anyone else) on this repository. Read this first; the design is in `docs/HLD.md` and
`docs/LLD.md`, the PLC interface in `docs/PLC_Interface_Spec.md`, the history in `CHANGES_MACHINE2.md`.

> **MUST READ before changing any code: [`docs/code_graph/CODE_GRAPH.md`](docs/code_graph/CODE_GRAPH.md).**
> Graphs of the live code: runtime topology, every Redis stream / key with its writer and reader, the camera server
> and the dependencies between vision checks, the IOServer threads and PLC layer, the 28-state cycle, and the import
> graph of the 106 live modules (of 490; the rest are dry runs, archive and old versions). Check which processes and
> checks a change touches there first. Keep it in step: when a process, queue, key, thread, check or state changes,
> update the matching `.mmd` in `docs/code_graph/`, run `python3 docs/code_graph/tools/build_doc.py` (and regenerate
> `6_modules.mmd` and the SVGs, see its §7).

## 1. What this is

PC software for CosTheta's hub-and-disc assembly SPM at Ashok Leyland. The PLC runs the machine; the PC reads the
component's QR code, writes the cycle settings to the PLC, answers the PLC's vision-check requests from camera
pictures, records torques and press events, shows everything to the operator and stores one database row per
component.

- **Machine 2:** Siemens S7-1515 (pyS7). **Machine 1:** Allen-Bradley (pycomm3). One code base; the only build-time
  difference is `plc.vendor`. Per-machine values live under `siemens.` / `allenbradley.` prefixes in the properties.
- Repo: `https://github.com/UBags/AshokLeyland_Machine2.git` (use exactly this URL), working branch
  `main` (until 2026-11-22: `machine2-io-fe-db-cam`).
- The code this repo started from differs slightly from what runs in production.

## 2. Where things run

| Place | What is there |
|---|---|
| Laptop (`C:\PythonProjects\AshokLeyland_Machine2`, Windows, PyCharm) | The git repo, the models, the dry runs; builds the exe (`runNuitka.bat siemens` / `allenbradley`) and `OtherServices.exe` (`runNuitkaForOtherServices.bat siemens`; web service, MI dashboard, show screen - started by the logon `.vbs` from `D:\AshokLeyland\OtherServices.dist`, CHANGES 401) |
| Machine 2 PC (`D:\AshokLeyland\MainProgram.dist\MainProgram.exe`) | The exe only - no repo, no git. Auto-started at logon by `Start-Hub-And-Disc-application - Production.vbs`; `Startup.bat` on the desktop for manual starts. Redis in WSL Ubuntu-22.04 (started with WSL; a scheduled task starts WSL after boot); PostgreSQL on the PC; NVIDIA GPU |
| Claude's sandbox (Linux) | A clone for development and synthetic dry runs (see §9) |

So: repo commands (pull, build) are for the laptop; the plant PC gets a copied exe. The Machine 2 PC runs nothing
else (killing every `cmd.exe` at shutdown is intended) and is not run 24x7.

## 3. Architecture in one screen

`MainProgram.py` checks Redis, backs up the database, asks for the mode and login, then starts seven processes,
supervised by `utils/ProcessSupervisor.py` (restart on death, rate-limited):

| Process | Module |
|---|---|
| Logging | `logutils` |
| Camera server (+ `VisionCheckWorker` child process for every vision check, 12 s deadline) | `camera/CameraProcessorServer.py` |
| QR code server | `costhetaio/qrcodescanner/QRCodeScanningServer.py` |
| IOServer (28-state machine, every PLC read / write) | `costhetaio/commonplc/PLCIOServer.py` |
| DB server | `persistence/DBServer.py` |
| Frontend (PySide6) | `frontend/AshokLeylandFrontEnd.py` |
| Heartbeat and alarm server | `monitorAllConnections/HeartbeatAndAlarmServer.py` |

- **Redis is only for communication between processes** (streams with one producer and one consumer - except
  `alarm.q`, written by the camera and QR code servers; a few keys).
  Data used inside one process stays in memory variables. Queue and key list: HLD §4.
- Send / read functions per queue are in `utils/RedisUtils.py` (`send<What>From<A>To<B>`, `read<What>In<B>From<A>`).
- The camera server keeps the cycle's vision state in `ImageProcessor` (QR code, earlier pictures, top bearing ring,
  knuckle frame), sends it to the worker with each job, and writes it to `<root>/Temp/camera_server_state.pkl` so a
  restarted camera server takes it back.

## 4. Configuration

- One live file, `ApplicationConfiguration.properties`, read by `Configuration.py` (`CosThetaConfigurator`); some
  keys apply live. `ApplicationConfiguration.Machine1.properties` / `.Machine2.properties` are the build copies
  (`runNuitka.bat <vendor>` copies one in). **Keep the three in step**: Machine1 and Machine2 differ only in
  `plc.vendor`; the live file equals Machine2. Since CHANGES 339 / 340 all three are in git (with the real passwords);
  the `*.example.properties` files are the same with `CHANGE_ME` for the four frontend and two camera passwords -
  change both sets together (`DryRun_Tuning_Keys` T8 checks it, CHANGES 484).
- **Vision key names (CHANGES 213, Uddi 2026-11-27 - zero ambiguity, one name per value):** machine first, then the model
  where the value belongs to one model: `vision.<vendor>.<check>...` (both models use it) or
  `vision.<vendor>.<dost|dostplus>.<check>...` (`vendor` = `siemens` / `allenbradley`). The silver cap is DOST's, the
  brass cap DOSTPLUS's (by default - since CHANGES 493 `<MODEL>.CapColour`), so their keys carry that model; so do keys read only by one model's method (brass bore, silver hub
  rule, annulus). In the code a key is written without the vendor (`vision.dost.cap.radius`), and VisionConfig inserts it.
  The rule is `utils/VisionKeyNames.py` (`newCodeKey`). Old names (`<vendor>.vision.<check>...<model>`) are **not
  read**: a file with them is reported once ("old-style vision keys"), and its values fall back to the code defaults
  (= Machine 1). Convert one with `python utils/VisionKeyNames.py <file>`. A new key follows the rule; the verifier
  rejects an old-style name.
- **Bung values per model (CHANGES 215, Uddi 2026-11-27):** every bung key is `vision.<vendor>.dost.bung.*` or
  `vision.<vendor>.dostplus.bung.*` (only `bung.debug.print.*` shared). `BungSegmenter` holds `X_DOST` / `X_DOSTPLUS`;
  `useModel(model)` (CheckBung / CheckNoCapBung, after the QR code) points the plain `X` at the model's values. DOST is
  checked exactly as before. DOSTPLUS on the hub centre (hub holes first; segmented disc = hub-hole circle; hole search
  r135 round the hub centre; reference oval on the hub centre) is **in production since CHANGES 220** (Uddi froze the
  study on 2026-11-27): `vision.<vendor>.dostplus.bung.method=hubcentre` on Machine 2 (`fixed` = before, the code default
  and Machine 1); `BungSegmenter.placeOnHubCentre` (hub holes first, not found -> NOT OK) and
  `check_bung_seating_on_hub_centre`: hub offset not used; the hole-pattern centre in an egg-shaped region round H
  (`vision.<vendor>.dostplus.bung.hubcentre.region` = east-west 27 / north 33 / south 11 px - the good bungs are seen north
  of H); verdict NOT OK if e > `region.notok.above` (1.0) / roundness < `roundness.notok.below` (0.945) / outside on H >
  `outside.notok.above` (0.11); else OK if e < `region.ok.below` (0.7) / roundness > `roundness.ok.above` (0.955) / outside
  < `outside.ok.below` (0.07); else NOT OK - every value a `hubcentre.*` key, none in the code (Uddi). The study
  (`_bung_hubcentre_study.py`, CHANGES 215 - 219) stays in `DryRun_Bung_Check_UI.py`, off by default, reading the same keys.
- Vision parameters: `vision.<vendor>.*`, declared in each check module through `camera/VisionConfig.py`
  (`vInt`, `vFloat`, `vTuple`, `vPoints`, ...) with the Machine 1 value as the code default. Since CHANGES 105 the
  knuckle frame and locator reference values are keys too (`vision.frame.*`, `vision.knuckle.locator.*`); the
  allenbradley copies hold the Machine 2 values until Machine 1 is measured.
- Named tuning values outside the vision checks (retry counts and gaps, timeouts, poll intervals, ports, font sizes,
  debug switches of the bung checks) are plain keys read through `CosThetaConfigurator.getTuning(key, default)` when
  their module is imported (CHANGES 154; block "TUNING VALUES" of the properties files); the code default equals the
  properties value - `DryRun_Tuning_Keys.py` checks it. Names, keys, states, queue names and labels stay in the code.
  A missing key, or a value outside its expected type / set / range (tuning and vision keys, and the method choices
  through `expectOneOf`), is logged once per process (`[Configuration] ...`, `reportConfigurationProblem`) and the
  default used; a valid value logs nothing (CHANGES 157).
- `costhetaio/siemens/IOServerProperties.yaml`: Siemens rack / slot / PDU and tag addresses.
- Frontend languages (CHANGES 156; Telugu CHANGES 485): English, Kannada, Tamil, Hindi, Telugu on the main screen and its
  dialogs only - the one list is `FrontendI18n.LANGUAGES` (dropdown, tooltip, catalogue tool, dry runs); catalogues
  `Internal/locale/<kn|ta|hi|te>/LC_MESSAGES/frontend.po` (Babel; English text = message id); the choice in
  `Internal/frontend_language.txt` (not in git). Mark new frontend texts with `tr` / `trf` / `N_` / `bind`, then run
  `test/i18n/update_frontend_catalogues.py` and translate the new entries; results, button keys, logs and the DB stay
  English. The Indic translations are drafts awaiting a native speaker's review. Main-screen fonts are fitted per
  family with every text measured (`fittingPointSize`, QFontMetrics), then `language.<english|kannada|tamil|hindi|telugu>.
  fontsize.adjustment` added (0 / -2 / 0 / -2, Telugu -2; CHANGES 157, 158, 485); the title / result fit is repeated until
  it settles (`_fitTitlesAndResultsSettled`, CHANGES 485). The QR code line: fitted once in English to
  "QR CODE : " + 40 sample characters when the window has its final size, no adjustment, same size in every language,
  never refitted; the creator line fills `frontend.creator.fill.share` (0.95) of its label (CHANGES 158, 159). Fitted
  fonts of the QR code, mode, creator and date lines are also written into the label's style sheet (`applyFont` /
  `styleSheetWithFont`: the sheets carry `font: bold`, which takes precedence over setFont); a "Frontend fonts (...)"
  line logs each family's size at start and at every change of language (CHANGES 159).
  Qt's own messages go through `frontend/QtMessages.py` (installed by `getAppInstance`, CHANGES 176): never let Qt
  write to the C stderr - in the Nuitka exe its Indic-font warnings there ended the frontend (0xC0000409 in
  ucrtbase.dll; English never warns, PyCharm never crashed). A new PySide6 process must install the handler too.
- `cycle.settings.source=database` on both machines: state-2 settings come from `machine_settings` (per model).
  Defaults for a model without settings (CHANGES 486, Uddi 2026-12-14): bypass **on**, rotation order LHS `CW.CCW` / RHS
  `CCW.CW` (`DEFAULT_MACHINE_SETTINGS_FLAGS` / `_CHOICES`); existing rows are kept. The round counts are labelled "Free
  Rotation Torque : No. of Rotations in 1st / 2nd Round (1 - 4)".
- Camera reboot (CHANGES 177): Machine Settings -> Reboot Camera (only at READ_QR_CODE; `machine.settings.password` again
  as the final confirmation) -> `utils/CameraReboot.py`, ISAPI `PUT /ISAPI/System/reboot`, digest auth with the camera
  uid / pwd. With Position Camera (below) the frontend's only camera calls; the camera server just reconnects.
- Camera preset (CHANGES 354): every time the machine goes to READ_QR_CODE for a new component (`resetForNextCycle`:
  IOServer start, cycle end, every abort, PLC restart; not the redo of an incomplete reset) the IOServer sends the camera
  to preset `camera.cycle.start.preset` (1) - `camera/CameraPreset.py`, ISAPI `PUT /ISAPI/PTZCtrl/channels/1/presets/1/goto`,
  digest auth, standard library, its own thread (never waited for; `camera.preset.timeout.sec` 5); off with
  `camera.cycle.start.preset.on=False`, not with the mock PLC. CLI on the laptop: `python camera/CameraPreset.py
  [--preset N | --list]`. Position Camera (CHANGES 481, Uddi 2026-12-13): Machine Settings -> Position Camera -> Move to
  Preset 1 / 2 / 3 - only at READ_QR_CODE, `machine.settings.password`, `gotoPreset` in a thread; a camera left at 2 / 3
  goes back to preset 1 when the next QR code is read (frontend, `_cameraBackToCyclePresetIfMoved`).
- **Cap colour per model (CHANGES 493, Uddi 2026-12-15):** `<MODEL>.CapColour` = silver | brass (DOST silver, DOSTPLUS
  brass; missing / other -> those, logged once; `CosThetaConfigurator.getCapColour`). The cap check takes that colour as
  the right cap and judges both colours with the model's own values `vision.<vendor>.<model>.cap.<silver|brass>.` radius,
  rb.threshold, delta.threshold.hub / .top / .nut, seating.radius.min / .max, seating.hub.distance.offset.cap
  (`CheckCap.capValues`); the seating follows the colour (silver: annulus / face check on the model's hub; brass: cap and
  bore circles). Values as before 493 (`dost.cap.brass.*` = the former DOSTPLUS values, `dostplus.cap.silver.*` = the
  former DOST values), so the check is unchanged. Still DOST's keys for every silver cap: the annulus, face check, rim,
  brightness and silver hub rules (`vision.<vendor>.dost.cap.annulus.* / .face.* / .brightness.* / .seating.*`); brass
  seating keys DOSTPLUS's. Reference commit f966061. Dry run `DryRun_Cap_Colour.py`.
- **SWITCHING DOSTPLUS TO A SILVER CAP - NOT YET DONE; `DOSTPLUS.CapColour=silver` ALONE IS NOT ENOUGH (CHANGES 500,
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
- **SWITCHING DOSTPLUS TO THE 4-HOLE BUNG (CHANGES 501, Uddi 2026-12-15) - not yet done.** Ashok Leyland are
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
- Cap check step 0 (CHANGES 358): `vision.cap.centre.source=holes` on Machine 2 (`fixed` = `cap.center`, code default /
  Machine 1) - the hub's holes are found first in the cap picture (once for the camera server's 3 pictures) and every
  circle of steps 1 - 4 is centred on the hole circle's centre plus the seated cap's offset
  (`dost` / `dostplus` `.cap.seating.hub.distance.offset.cap`); not found -> `cap.center`, warning logged. Known
  fragility: the brass bore circle can jump between two edges when the unwrap centre moves 2 - 4 px.
  Since CHANGES 362 (Uddi 2026-12-04) the hole search starts from this cycle's hub-check centre
  (`vision.cap.holes.centre.source=hubcheck` on Machine 2; `picture` = pass 1 round `hub.segment.center`, code default /
  Machine 1; no hub-check centre -> pass 1, warning) - `FindHubHoles.findHoles(..., centreSource=)`; a DOST part whose
  holes are not found is NOT OK at once. The study's rough hub centre (CHANGES 360) is study only - never production.
- Test each Vision Check (CHANGES 416, both machines): Machine Settings menu, password `frontend.vision.test.password`
  (costheta@123) -> `frontend/TestImagesFE.py`, which spawns `camera/TestImagesCameraServer.py` (own RTSP stream, own
  VisionCheckWorker, the camera server's `takeThreePictures` / `resizePicturesForState` and the worker's `assess` - the
  exact checks) and stops it on close. Queues `visiontest.request.q` / `visiontest.result.q`. Independent of the cycle
  (any state; no PLC, production queue, DB, alarm or sound). Mandatory earlier tests (`utils/VisionTestChecks.MANDATORY`:
  top bearing <- hub; nut <- hub + top bearing OK; cap <- hub, top bearing, nut) refused with "run first"; otherwise the
  checks' fallbacks. Window English only. Dry run `DryRun_Vision_Test.py`.
- Straight-through login (CHANGES 401): `login.straight.through=True` logs in as `login.straight.through.username` (admin,
  must be an active Administrator) without the login dialog; otherwise the dialog as before. The mode dialog stays.
- Plaintext credentials (camera, PostgreSQL, default users, passwords `admin123`) are accepted in this private repo.
  Do not flag them or propose moving them.

## 5. Rules for changing code

- **Root-cause fixes, not workarounds.** Diagnose first, say what was found, then fix.
- **Do not delete well-defined methods because they are unused**; keep them (they may be used later).
- **No text or values on vision pictures** sent to the frontend or shown in the test windows - outlines only (green
  OK / red NOT OK); values and reasons go to the log, the terminal or the window's scrollable text box. Test windows
  show each picture's check time.
- **Vision logic changes need a reference commit.** `test/machine*_dryrun/Verify_Vision_Config_Equivalence.py` proves
  that moving values into the properties changed nothing: each vision file is compared (AST) with its reference
  commit after every `vX(...)` call is replaced by its default, and the allenbradley value must equal the default.
  So when a vision file's *logic* changes:
  1. commit the new logic with the values hard-coded (the "reference commit");
  2. point that file's entry in `baseline_per_file` of **both** `vision_config_manifest.json` files at it;
  3. make the values configurable; the verifier must say ALL EQUIVALENT on both machines.
- **Dry-run copies live in both** `test/machine1_dryrun` and `test/machine2_dryrun` (identical apart from paths;
  most set `COSTHETA_PLC_VENDOR` from their folder name; `DryRun_Vision_Check_Timeout.py` and
  `DryRun_IOServer_Fault_Scenarios.py` on Machine 1 do not - run them with `COSTHETA_PLC_VENDOR=allenbradley`, else
  they run as Siemens).
- "Bung", not "bunk", everywhere (CHANGES 125). The only "Bunk" left on purpose: the PLC's own tag names (values of
  the 9 `*.tagname` keys, the keys of `IOServerProperties.yaml`, their defaults in `Configuration.py`), the legacy
  `IOServer_ModbusTCP.py`, `archive/`, and the history in `CHANGES_MACHINE2.md` before §125. Old `bunk` properties keys
  are still read (`_addLegacyBungKeys`); old `bunk` DB columns are renamed at start-up.
- PLC tag prefixes `PC_PLC_` / `PLC_PC_` show the main writer, not exclusive ownership. The handshake (`docs/PLC_Interface_Spec.md`) is fixed by
  the PLC design: the PC also resets some PLC_PC tags, with set timings. Do not propose changing it (a single-writer
  request / acknowledge "v2" was dropped on 2026-11-15).
- Torque OK / NOT OK is the PLC's decision; the PC only records the values.
- **Split pin + washer check v5 (CHANGES 459, Uddi 2026-12-11 - in production on both machines):**
  `CheckSplitPinAndWasher.checkSplitPinAndWasher` runs `camera/SplitPinV5.py` = `Study_SplitPin_Steps_NoColour_v5`
  reproduced function by function ("the principles implemented in v5 faithfully reproduced in production"; no shortcuts):
  v5's own functions in SplitPinV5, those it calls in SplitPinV3 / SplitPinV2 / SplitPinWasherSAM / SplitPinLegsLength /
  SplitPinLegsProfile (= study v3, v2, Study_Washer_SAM, _legs_length, _legs_profile). Every value a
  `vision.<vendor>.splitpinandwasher.v5.*` key (143; the crop and the washer / nut radii shared with the v2 method);
  reference commits 0a0d274 (five of the six modules), d1298ec (SplitPinV5.py) and c68fa57 (CheckSplitPinAndWasher.py); `vision.<vendor>.splitpinandwasher.method`
  = v5 (v2 = the check below, kept). Decisions (Uddi): the disc r 250 on this cycle's hub-check centre
  (`ImageProcessor.hubCentre`, passed as `hubCentre=`) - none -> NOT OK, never (644, 342); the hub holes from the gamma-2.0
  masks kept (step 2), not found -> the hub-check centre + offset; three model sets in parallel by default
  (`ModelManager.getModelSets` / `runParallel`: each its own MobileSAM, predictor, YOLO and CUDA stream, exactly as v5's
  loadSet - the three gammas together are what keeps a mask from being missed, not the speed); PyTorch capped at
  `models.gpu.memory.fraction` 0.9 of the GPU for the whole worker, both machines (v5: 0.8 on the 4 GB laptop) - since
  CHANGES 471 never leaving less than `models.gpu.memory.free.min.gb` (0.8) free: min(0.9, 1 - 0.8 / the card's GB) = 0.9
  on 16 GB, 0.8 on the 4 GB laptop (`ModelManager.gpuMemoryFraction`); GPU cache
  freed before and after the check; TF32 off for matrix products during the check (as the study; ModelManager switches it
  on for the other checks); the worker warms the sets up (`SplitPinV5.warmUp`). Production RTX 5060 Ti 16 GB,
  laptop RTX 3050 4 GB. `DryRun_SplitPin_Check_UI.py --auto` (method v5) compares production with study v5's own
  `loadOne` stage by stage on the same picture and disc centre (`--hub-centre`, default the study's 644,342) - every
  result must be identical; run it after changing either. The vision test needs the hub test OK before the split pin
  test. Picture: scallop outline dark green, the head always green (CHANGES 467: its mask painted; a head from v1's oval
  fallback - no mask of its own - that oval's outline; dark blue outline before), legs outside the washer green on an OK
  picture / red on a NOT OK one (always red before 467), direction 1 yellow, region X's boundary green / red. Reference
  commit 3eeab2c (SplitPinV5.py since 467). **The paragraph below is the v2 method (CHANGES 337 - 458).**
- **Split pin + washer check (CHANGES 307, Uddi 2026-12-01):** `camera/CheckSplitPinAndWasher.py` = the default path of
  `Study_SplitPin_Steps_NoColour_v2.py` since CHANGES 337 (Uddi 2026-12-03; was v1's as of 306), function by function,
  with the same values (`vision.<vendor>.splitpinandwasher.*`, 136 keys - `head.top.*` / `head.outline.*` for v2's head
  search; reference commit a7f202f for the verifier); unpainted legs; the side (LH / RH) from the QR code since CHANGES 352 (before: only logged), used only by the head search's step 1; the model only for the hole count, hub offset and washer / nut radii; defaults (QR code naming neither model -> DOST, no side -> `auto` = both axes) each logged as a warning (CHANGES 353). Agreed: region X may hold up to `region.x.red.max` (5) red px, `region.x.red.outside.min` (75), one picture
  (its own branch in `assessPictures`, not the 2-of-3 vote). Region X (CHANGES 348, Uddi 2026-12-03): beyond the scallop
  outline pushed out `region.x.past` (5) px for +- `region.x.arc` (45; 30 until CHANGES 350) deg round C -> A, then beyond the straight lines from
  that arc's ends at +- `region.x.edge` (120) deg to C -> A (its tangents). Picture: washer outline dark green 2 px, head
  oval dark blue 2 px, legs red only over the plate washer (outside the scallop outline), line C - A and region X's
  boundary. The OK sound (`camera.ok.sound`) sounds when a check's OK goes to the frontend
  (CHANGES 348; not for a skipped check) - since CHANGES 406 played by the heartbeat server, asked for by the camera server on `oksound.q`; since CHANGES 409 it is `wavs/ok_sound.wav` (`HeartbeatAndAlarmServer.playOkSoundFile`; before: `utils/VerdictSound`'s generated beep). Every sound of the running system is played by the heartbeat server (Siren, BadComponent, ok_sound, System is ready - CHANGES 410: once every connection has been green `heartbeat.ready.sound.after.sec` (5) after any time they were not, start included); the one exception, `Choose Test or Production.wav` as the mode dialog comes up, is played by MainProgram through the heartbeat module's `playChooseModeSound()` because the heartbeat server starts only after the login (CHANGES 410). `DryRun_SplitPin_Check_UI.py --auto` compares production with the
  study's own functions picture by picture (must be identical) - run it after changing either. On / off: Machine
  Settings checkbox (FE -> Redis key `camera:splitPinCheck` + `fe2camera.splitpin.q`; OFF at every start since CHANGES 370 (`frontend.splitpin.check.on.at.start=False`), not stored;
  camera server reads the key at every split pin check, missing = ON); OFF = OK, no check, "(OFF)" in the tile's title,
  remark "Split pin and washer check OFF (not run)" in the DB row. The old properties switch and the blue-marker check
  are gone. Known (accepted): the head finder was tuned on RH hubs only (region X's old +- 25 deg cover round the legs'
  axis was widened by CHANGES 348). **No default head (CHANGES 341, Uddi 2026-12-03):** no candidate at all over the plate washer (no curved
  white region in the band within the limits), the head's outline under 5 points, or the head search failing -> no head,
  NOT OK ("no split pin head"); only candidates that none of rules 1 - 3e keeps still go to the earlier head search
  (the oval / rules head at one of the 4 LH / RH axis ends). Production and study v2 alike.
  **Head search part 1 since CHANGES 352 (Uddi 2026-12-03):** step 1 keeps only candidates whose centre -> the washer's
  centre lies within `head.top.axis.window` (8) deg of the side's pin axis (LH 116.7 / RH 64.5, as a line; side from the
  QR code; `auto` = both axes); rule 3b also passes a candidate touching once whose contact spans `head.top.contact.span`
  (17 - 35) deg; candidates but none kept by rules 1 - 3e -> no head, NOT OK (`head.top.fallback` = False; True = the
  earlier head search as before). Rules 1, 2 and 3a - 3e otherwise unchanged. Study v2 needs `--side LH|RH|auto`
  (Side box in its window); `DryRun_SplitPin_Check_UI.py --side` (default auto, Side box) gives production and the study
  the same side; `DryRun_SplitPin_Contact_Span.py` lists each candidate's contact, axis offset and 3b result.
  **Study v2 (CHANGES 315, Uddi 2026-12-02):** `Study_SplitPin_Steps_NoColour_v2.py` = v1 with a new head search
  (`headV2`, CHANGES 318: his steps 1 - 17 of 2026-12-02 13:53, shown as H1 - H16 in the first picture; the head =
  the side with the larger eye; undecided -> v1's search between the two ends; the legs exactly v1's). Since CHANGES 322
  its head search is v1.5's (then named v3), refined by Uddi through CHANGES 336 (rules 1 - 3e); since CHANGES 337 production and
  `DryRun_SplitPin_Check_UI.py` follow v2.
  **Study v1.5 (CHANGES 319; named v3 until CHANGES 349):** `Study_SplitPin_Steps_NoColour_v1.5.py` = v2 with Uddi's head
  search of 16:14 (the head's top outside the washer first - the curved white region re-entering the scallops - then its
  part on the washer in a +- 20 deg sector, an oval on the joined profile). Since CHANGES 322 v2's head search is this
  one; v1.5 is an older snapshot, behind v2 - not updated since CHANGES 321 (v2 holds CHANGES 323 - 336, 341, 348).
  **v2 is the current study.** The head search keeps its names (`headSearchV3` / `headV3`, log "head (v3)") in v2 and in
  production.
- **Gamma batches (CHANGES 460, Uddi 2026-12-12):** the order of checks unchanged; where SAM runs on several gammas one
  after another - FindHubHoles' two wide-annulus searches (`_gammaCandidates`) and the bung checks' hole-pattern loop
  (`BungSegmenter.GammaBatches`, from CheckBung / CheckNoCapBung) - the masks are made 3 gammas at a time on ModelManager's
  model sets (`generateMasks`: a copy of the check's generator per set), judged in the old order; the first gamma that
  decides wins, so the result is the one-after-another result (`DryRun_Gamma_Batches.py`). Keys
  `vision.<vendor>.hubholes.gammas.parallel` / `.batch`, `vision.<vendor>.bung.gammas.parallel` / `.batch` (True / 3;
  False = before). Each set's picture let go after its call (`reset_image`), the GPU cache after each batch. One search
  per picture through FindHubHoles' cache (`FindHubHoles.stats`). Reference commits 27aaec0 (FindHubHoles.py), b980166
  (BungSegmenter.py).
- **Bung check combined (CHANGES 461, Uddi 2026-12-12; cap press only):** `CheckBung.checkCapPressBung` dispatches by
  `vision.<vendor>.bung.check.method` (combined = `checkCapPressBung_Combined`, old = `checkCapPressBung_Old`, the check until 460).
  Combined: `FindHubHoles.findHolesForBungCheck` - one segmentation per gamma (2, 6, 3, 4, 1, 7; 3 at a time on the
  model sets) of SAMSegmentation_v0.996's picture (BgNorm 40 / 40, bilateral then gamma, grey; YOLO conf 0.02, IoU 0.95,
  150 - 10000 px, grid) round checkHub()'s centre (else `hubholes.bungcheck.default.centre` 644,342) gives the hub's holes
  (today's rules on the masks 116 - 253 px out), the hub centre and the bung's holes (today's rules on the same masks);
  then seating and breach at the same time on two model sets, each exactly as today. New methods only; existing ones
  unchanged. Limits measured on the old masks are to be re-checked on labelled pictures (`DryRun_Bung_Check_Combined_UI.py`).
  CheckNoCapBung unchanged (to follow - Uddi 2026-12-12). Reference commit 150f235. CHANGES 462: its masks (both
  steps' YOLO boxes and grid points) made as study v5 makes them - `ModelManager.batchedMasks` (boxes 16, points 32 a
  decoder call, areas on the GPU; `hubholes.bungcheck.batched`, `bung.check.breach.batched`); one-at-a-time vs batched
  identical on the CPU (12 / 12). Reference commit cfb4ee3. CHANGES 463: batched slower on the laptop (segmentation 3.15 s
  vs 2.47 s one at a time - the cost is the decoder's work, not the calls) -> both keys False (code kept); the first gamma
  segmented alone, then the rest 3 at a time (`hubholes.bungcheck.gammas.first.alone` True; same order, same result -
  gamma 2 decided on every good laptop picture); the breach step's stages timed (`[CheckBung] Breach times:` - set_image,
  YOLO, boxes, grid, rest; SAM / YOLO wrapped in CheckBung, BungAnnulus_v2 untouched). Reference commit 3bb3e2d.
  CHANGES 464: batched True again - with gamma 2 alone it is the faster (laptop, good DOST 11: mean 1.45 s batched vs
  2.50 s per box; good DOSTPLUS 21: 1.43 s); 463's "slower" was three batched sets on one GPU. Reference commit 55a7315.
  Open: NOT OK pictures run all six gammas (DOST 15 bad: mean 3.97 s, max 6.67 s); 2 of 19 DOSTPLUS labelled NOT OK pass
  (borderline, not to be told apart from the top camera - accepted, Uddi 2026-12-12).
  **CHANGES 465 (Uddi 2026-12-12): the component press too.** `CheckNoCapBung.checkComponentPressBung` (state 13) dispatches by the
  same key: combined = `checkComponentPressBung_Combined` = `CheckBung.checkCapPressBung_Combined(..., owner=CheckNoCapBung,
  saveRhsPicture=True)` (its own log name / lastTrace, an RHS picture saved as "NoCapBung" as before), old =
  `checkComponentPressBung_Old` (the check until 464, unchanged). checkCapPressBung_Old and checkComponentPressBung_Old differed only in that
  picture save and the names. The camera server's calls are unchanged.
  **CHANGES 466 (Uddi 2026-12-12): the methods named by the press** - `CheckBung.checkCapPressBung` (state 24) and
  `CheckNoCapBung.checkComponentPressBung` (state 13), each with `_Old` / `_Combined`; every caller in the repo uses them.
  The old names (`checkBung`, `checkNoCapBung` and their `_Old` / `_Combined`) are one-line wrappers, to be replaced
  eventually. Class names, the `[CheckBung]` / `[CheckNoCapBung]` log names, the `debug.print.checknocapbung.*` keys and
  the "NoCapBung" picture tag unchanged.
- **Hub holes for the cap, bung and split pin checks** (CHANGES 164, 169; Uddi's design of 2026-11-20 - do not deviate):
  `camera/FindHubHoles.py`. `findHolesWithSAM` (default, `vision.hubholes.method=sam`): (a) the centre - since CHANGES 182 from the picture being
  checked itself (`vision.hubholes.centre.source=picture`, Uddi 2026-11-21: pass 1 = checkHub()'s steps round
  `hub.segment.center`, any equally spaced set of the model's count - holes by the rule in (b), else the bolts +
  `sam.seed.bolts.offset`; the cycle's hub-check centre `ImageProcessor.hubCentre` only when pass 1 finds no set;
  `hubcheck` = that centre first, as before); none -> NOT OK; (b) a wide annulus (116 - 253) round it holding
  holes and bolts, `checkHub()`'s steps up to the candidate sets passing its equidistant / equal-angle filters, the best
  set of each group, the top 3; the holes = the smallest total mask area among the sets with a hole-circle radius
  (135 - 165) and area <= `vision.<model>.hubholes.holes.area.max`; none at any gamma -> NOT OK (holes covered); (b2) for the checks in `vision.hubholes.refine.checks` (`none` since CHANGES 184 -
  no more repeatable than unrefined on the laptop and slower; CHANGES 183; callers pass `check=`): each hole of that set re-segmented by a box prompt (the `sam.refine.*` values of 166), the
  circle fitted again and gated - the two outline modes (r ~149 / ~148, centre ~1.8 px apart in y) gone; cap and bung
  unrefined (their offsets were measured so); (c) everything after the
  holes exactly as at `8a57f85` (CHANGES 163), in the same order. Bung: the hub's holes only when the bung's own pattern
  passed - not for the marks of a NOT OK picture (CHANGES 173). `findHolesWithSAM_Slow` (`sam_slow`) = the CHANGES
  164 - 166 thin-annulus finder, kept; `findHolesWithMorphology` = the old dark-blob finder (moved from
  `CheckCap.hubHoles`; its offsets are the dark-blob ones, not those in the properties since 165). **Do not change
  `checkHub()`** (`CheckHubAndBottomBearing.checkHubAndBottomBearing`, `HubAndBearingSegmenter`): it works (Uddi,
  2026-11-19); FindHubHoles uses its methods on its own per-thread object. Dry runs: `--holes morphology` runs the old
  finder with its own offsets where the YOLO weights are missing (the sandbox).
- **Station 2 first tightening speeds (CHANGES 474, Uddi 2026-12-12; ranges / addresses CHANGES 482, 2026-12-13):** five
  REAL settings per model in `machine_settings` - ranges and defaults in the properties file
  (`machine.settings.<setting>.min / .max / .default`, 2 decimals): `initial_tightening_speed` 15 - 30 rpm (30),
  `final_tightening_speed` 0.1 - 1.5 (1.0, below the initial), `torque_for_speed_changeover` 0.1 - 2.0 Nm (1.5, below
  Torque 1 setpoint), `initial_hub_rotation_speed` / `final_hub_rotation_speed` 30 - 120 (60 / 60); for the first
  tightening only; rotation RPM stays the Station 3 free rotation's. Siemens addresses DB101,LR192 / LR254 (LREAL in the PLC, CHANGES 487: a
  REAL written there showed 30.0 as 4 294 967 296 on the HMI) / R262 / R266 / R270. At every start a model whose settings in force lie outside the ranges gets a corrective row (defaults) and the
  range CHECKs are re-made from the properties (NOT VALID). Checked in persistence, the frontend dialog (labels show the
  ranges) and by CHECK constraints; written in state 2 to the optional
  tags `PC_PLC_Initial_Tightening_Speed`, `PC_PLC_Final_Tightening_Speed`, `PC_PLC_Initial_Hub_Rotation_Speed`,
  `PC_PLC_Final_Hub_Rotation_Speed`, `PC_PLC_Torque_Value_For_Speed_Changeover` (`pc.plc.*.tagname`; Siemens: the
  addresses above in `IOServerProperties.yaml`, written and read back with the other settings; Allen-Bradley: skipped,
  logged once, if the controller lacks them, else written in `write_float`'s try / except); a failed write is logged and the cycle goes ahead; stored in the record as `setting_*`
  (CSV, web service). Dry runs: fault scenarios P, DB section 9 / 9b.
- **PLC alarms (CHANGES 483, Uddi 2026-12-13; replaces CHANGES 475's design):** the PLC raises one alarm bit
  `PLC_PC_Alarm_Raised` (Siemens M300.2 since CHANGES 492, DB101,X274.0 before; `plc.pc.alarm.raised.tagname`, optional tag) and sets the alarm points.
  IOServer `launchAlarmMonitoringThread` (own PLC connection, `plc.alarm.poll.sec` 1.0 since CHANGES 496, 0.5 before): rise -> the vendor's points from
  the database, read in one request (Siemens: as bytes, masked), `io2fealarm.q` {raised, time, points True} + key
  `io:plcAlarm`; while still True (CHANGES 494) the points read again at every poll, {raised, time, all points True now}
  sent again when that set changes (the frontend records the new ones, dismisses those no longer True); fall ->
  {dismissed}. Tables `plc_alarm_points_siemens` (address; 48 seeded DB600,X0.0 - X5.7, 25 alarms / 23 reserve, X0.0 -
  X0.2 = RH locking cylinder; CHANGES 494's fuller descriptions - a 483 description never edited is brought up to date at
  start, `upgradeAlarmPointDescriptions`; Alarm Definitions grouped by family, then address) / `plc_alarm_points_allenbradley` (tag `PLC_PC_Alarm_<family>_<n>`, 25),
  family + description editable (Alarms -> Alarm Definitions, Administrator / Supervisor + machine settings password);
  `plc_alarms` (plc_point, fault_family, description, timestamp_alarm_initiated / _dismissed). Frontend `PlcAlarmWorker`
  records through `AlarmRecorder` (its own DB connection, not the DB server), shows every alarm raised now at once, a
  line each ("PLC alarm n/N: ..."; `showPlcAlarmsOnFrontend`, renewed every `frontend.plc.alarm.rotate.sec` 3; before
  CHANGES 495 one after the other) in the notice area - since CHANGES 494 always 25 % of the top row (mode 30 %, QR
  code 35 %, language 10 %; `TOP_ROW_SHARES`), since 495 vertically scrollable (`noticeArea`, a QScrollArea round
  `noticeLabel`); View Alarms shows open alarms in red (495), dismisses open alarms when the frontend closes.
  CHANGES 497 (review): the IOServer compares the state read with what the frontend was last told and Redis took - a
  refused send is sent again, `dismissed` at the thread's start when the bit is False, an unreadable point keeps its last
  reported value; the frontend's start take-up waits for Redis (`ping`); a new row never starts before the point's last
  dismissal. CHANGES 498 (Uddi): the point list kept by its own loader thread (`plc.alarm.points.reload.sec` 300; no
  database access in the polling loop); points the PLC lacks (Allen-Bradley tag list) never read, taken as not raised;
  each point read twice at most (`PLCDataIO.readPoints`); MainProgram dismisses the alarms left open by the previous run
  right after the database set-up, before the backup and any server (`closeOpenPlcAlarms`). CHANGES 499: a new Redis
  `run_id` (Redis restarted - empty) -> the alarm state sent again.
- **Redis kept up (CHANGES 499, Uddi 2026-12-15):** the heartbeat server checks Redis every 5 s
  (`redis.health.check.interval.sec`; 60 before) on its own connection with timeouts; 2 checks in a row with no answer ->
  `utils/RedisWslRestart.py` runs `wsl.exe -d Ubuntu-22.04 -u root --exec sh -c "systemctl reset-failed redis-server;
  systemctl start redis-server"` (starts WSL / the service; never stops a running Redis), at most once a minute, Windows
  only (`redis.wsl.*` keys). systemd's `Restart=always` still restarts a crashed redis-server inside WSL by itself. View Alarms: list + statistics per
  alarm / per family (frequency left axis, mean / median minutes right axis). Dry runs `DryRun_PLC_Alarms.py`, fault
  scenarios Q. The MI dashboard has no alarm part.
- **Bypass grid (CHANGES 476, Uddi 2026-12-13):** a component bypassing the component press and second tightening gets
  10 tiles in 2 rows of 5 (`CosThetaResultsContainer._placeTiles`): the 4 skipped tiles hidden (still set "Bypassed"
  inside, so the record is unchanged). Since CHANGES 480 (Uddi 2026-12-13) the 10-tile grid is the default screen (start,
  waiting for a QR code, after every cycle); a model not bypassed gets the 14 in 2 rows of 7 as soon as its QR code is in
  (machine_settings; at once if `cycle.settings.source` is not database), the IOServer's decision correcting it later;
  tile fonts always fitted in the 14-tile grid (`_inFullGrid`), so they fit both.
- **OK beep (CHANGES 489, Uddi 2026-12-14):** `wavs/ok_sound.wav` = 0.70 s: 0.15 s silence, 0.40 s of the 990 Hz tone of
  Uddi's `emircanalp-beep-125033.mp3` (its own attack, a 30 ms fade at the end), 0.15 s silence; 16-bit PCM, 44.1 kHz
  stereo, peak -4.2 dB. CHANGES 488's (1.00 s file, 0.50 s heard) kept as `ok_sound_1000ms.wav`; CHANGES 477's full MP3 beep (1.62 s file, ~0.94 s heard) kept as `ok_sound_1620ms_mp3.wav`; also kept
  for going back: `ok_sound_790ms_lengthened.wav` (CHANGES 476: the scanner beep lengthened, `test/sounds/extend_ok_sound.py`) and
  `ok_sound_636ms_original.wav` (CHANGES 409).
- **Voice files (CHANGES 478, Uddi 2026-12-13):** `System is ready.wav`, `Choose Test or Production.wav`, `System disconnected.wav`
  re-voiced with Uddi's longer wording - since CHANGES 479 in an Indian male voice (Microsoft en-IN-PrabhatNeural via edge-tts, 24 kHz mono); the old ones kept as `*_previous_wording.wav`.
  `System disconnected.wav` is not played by any code (the disconnection sound is `Siren.wav`).
- IOServer reset rule: at start, cycle end and every abort one routine resets every per-cycle tag (not the settings)
  with retries and read-back, then arms `PLC_PC_CheckQRCode`. After a lost PLC connection: the last PLC_PC tag the
  PLC raised still True means carry on; otherwise (fallback: the side tag no longer as written) the PLC restarted ->
  reset. Both PLCs reset all values on restart.
- The vision check always runs in the worker process (no thread fallback since CHANGES 105).
- **Console output is UTF-8 and line-buffered when redirected (CHANGES 413, 415):** `BaseUtils.useUtf8ConsoleOutput()` runs when BaseUtils is
  imported (Configuration imports it first): a stdout / stderr that is not a console (a log file, a pipe) is reconfigured
  to UTF-8 with `backslashreplace` and `line_buffering=True` (block-buffered output was lost at `os._exit`, which most dry
  runs end with: on the laptop `DryRun_FEServer_To_DBServer_Pipeline` left an empty log; the sandbox's
  `PYTHONUNBUFFERED=1` hid it). Without it Windows writes redirected output in cp1252 and the first "\u2713" or Indic
  print raises UnicodeEncodeError (the start-up backup failed, the camera server could not be imported) - under the
  background-service launcher (`>> MainProgram.log`), `Start-OtherServices.vbs` and tests run into a file.
- **Vision check time targets (Uddi, 2026-11-27):** ideally **1.5 s or less** per check, **2 s at most on average**.
  `vision.<vendor>.check.timeout.sec` (12 s) is only the deadline after which the worker is stopped and the check counted
  NOT OK - never a target. Report check times against 1.5 s / 2 s, never as "well inside the timeout".
  `PlantPC_Vision_Timing.py` judges against these targets. Known over the targets: the DOST cap check with the annulus
  seating, 2.06 - 2.34 s on the laptop GPU (CHANGES 212) - accepted by Uddi for now (2026-11-27).
- MainProgram start-up (CHANGES 174): both databases are set up (`setDatabaseName`, createDB) **before** the start-up
  backup starts; the backup runs in a thread beside the mode and login dialogs; the DB server starts only after it
  (`waitForDatabaseBackup`), and so does every early exit. Do not run `setDatabaseName(createDB=True)` while it runs:
  its `ALTER TABLE ... IF NOT EXISTS` waits for pg_dump's locks and holds up every query queued behind it.
- Model files (CHANGES 175): `main()`'s first step after `setLogProcess` is `checkModelFilesPresent` (`utils/ModelsCheck.py`):
  every file in `models.required.files` (tuning block; the two weights files `camera/ModelManager.py` loads, relative to
  the folder of MainProgram.exe) must exist, not be empty and have its size in `models.required.sizes` (CHANGES 176;
  40,728,226 / 140,395,126 bytes on the Machine 2 PC), else the files are printed, a message is on the screen for
  `models.missing.message.sec` (5) and MainProgram exits before anything is started. A new model file the code loads
  goes into that key too. `models/` is not in the exe (`runNuitka.bat`): an exe run from `MainProgram.dist` on the laptop
  needs `models` there (a junction to the repo's `models` folder).

## 6. Documentation and history

- Every change gets a numbered section at the end of `CHANGES_MACHINE2.md` (`## N. Title (date)`), saying what
  changed, why, what was measured and what was run.
- Keep `docs/HLD.md`, `docs/LLD.md`, `docs/PLC_Interface_Spec.md`, `docs/state_sync.md`, `docs/plant-pc-verification.md`,
  `docs/vision_positions_machine2.md` and the two `test/machine*_dryrun/README.md` in step with the code.
- The claude.ai Project "Ashok Leyland - Machine 2" holds copies (`claude/HLD.md`, `claude/LLD.md`,
  `claude/PLC_Interface_Spec.md`, `claude/state_sync.md`, `claude/plant-pc-verification.md`,
  `claude/vision_positions_machine2.md`,
  `claude/machine2-changes-log-81-onwards.md` = CHANGES from §81 with a two-line header). Refresh them after a push.
  `python docs/tools/make_project_copies.py` writes all seven into `ProjectCopies/` (not in git) for upload; the
  Project tool in a Claude session replaces a doc only after reading the whole file at once, which the LLD and the
  change log are too large for.
- Commits end with the attribution lines the session asks for; push to `main`.

## 7. Plant PC verification (`docs/plant-pc-verification.md`)

| Step | Status |
|---|---|
| 1 Vision check worker inside the exe | **Passed** - run on the Machine 2 PC, reported by Uddi on 2026-11-15: the worker starts and answers inside the Nuitka exe |
| 2a Check times (GPU) | **Passed** against the 12 s timeout (same run, response times fast; per-check times not recorded). Since 2026-11-27 the targets are 1.5 s ideal / 2 s average (§5): re-check with per-check times |
| 3 Process restart (each server killed), camera / frontend killed during a cycle | Not reported yet |
| 4 Frozen screen | Not to be provoked |
| 5 Real QR codes | Not reported yet |
| 6 Knuckle check by segmentation and the frame | Not reported yet |
| 7 State sync logs (after a few weeks of production) | Pending - Plan A went in on 2026-11-15 |
| 8 Picture clean-up lines, invalid QR notice + siren, MainProgram lines in the log, DB retry (CHANGES 110) | Not reported yet |
| 9 Bung check: rotation dry run on the laptop, failing bungs now OK, `[Bung]` lines, check time (CHANGES 115) | Not reported yet |
| 10 Cap seating: seated brass / silver OK, tilted / pushed-aside silver NOT OK, seating lines, check time; hub-centre distance lines (CHANGES 128, 129, 143) | Not reported yet |
| 11 Frontend languages: the five languages (Telugu since CHANGES 485), restart keeps the choice, DB / log English, native-speaker review of the translations (CHANGES 156) | Dialogs **passed** (Uddi, 2026-11-19: Kannada, Tamil, Hindi shown correctly); the rest not reported yet |
| 12 Exit: the DB server's drain line, a record in FailedRecords with PostgreSQL down, no `[Configuration]` lines (CHANGES 157) | Not reported yet |
| 13 Split pin and washer (CHANGES 307, unpainted legs): laptop `DryRun_SplitPin_Check_UI.py --auto` on the 30 Nov pictures (every picture as the study), the Machine Settings switch, log lines of a shift | Not reported yet |
| 14 Hub holes by YOLO + MobileSAM: laptop `DryRun_Hub_Holes_SAM.py --wrong-model` PASS, its offsets into the properties before the build, repeatability, (sam) in the log lines, check times (CHANGES 164) | Laptop runs of 2026-11-19 (Uddi): every good picture found, the other model never; offsets set (CHANGES 165); re-run after 165: all found, DOST still two modes; Uddi 2026-11-20: thin-annulus finder slow and wrong -> new finder (CHANGES 169); laptop run of 2026-11-20 (Uddi): 163 pictures, 0.5 - 0.7 s each, every good picture found, the other model never, area cutoffs and offsets set (CHANGES 170); plant not yet |
| 15 Start-up: the backup beside the mode / login dialogs, its time and any wait before the DB server; the launcher polling every 2 s (CHANGES 174) | Not reported yet |
| 16 Model files checked at start: missing -> message on the screen for 5 s, MainProgram exits, nothing started (CHANGES 175) | Not reported yet |
| 17 Camera reboot from Machine Settings: accepted, picture back, reconnect; refused when wrong password / during a cycle (CHANGES 177) | Not reported yet |
| 18 DOSTPLUS bung on the hub centre: the 8 `dostplus.bung.method` / `hubcentre.*` keys in the properties; laptop SUMMARY (production) as labelled, check times; plant summary lines of a shift (CHANGES 220) | Study on the laptop (Uddi, 26 / 27 Nov): good / bad as labelled with the frozen limits; production run not reported yet |
| 19 Camera to preset 1 at READ_QR_CODE: laptop `--list` / `--preset`, preset 1 at start and after every cycle / abort, accepted lines, camera off -> no hold-up (CHANGES 354) | Not reported yet |
| 20 Cap check: hub holes first, every circle on the cap's place; brass cap-to-bore values as before (CHANGES 358) | Not reported yet |
| 21 DOST cap as the study: holes searched from the hub check's centre, the window's annulus rule; laptop verdicts = the study's, seated repo caps (DOST_cap_01) OK, check times (CHANGES 362) | Not reported yet |
| 22 Bung checks: DOSTPLUS rule outside, annulus last step for both models, new result picture; window verdicts as CHANGES 367, check times (CHANGES 368) | Not reported yet |
| 23 DOST bung: disc on checkHub()'s centre, breach check instead of the annulus; laptop verdicts, check times (CHANGES 372) | Laptop: working (Uddi, 2026-12-05) |
| 24 Breach check on the circle inside the hub-hole circle (3 px since CHANGES 375), DOSTPLUS too (east / west / south only since CHANGES 374), annulus call commented out; laptop verdicts as labelled, check times (CHANGES 373, 374) | Not reported yet |
| 25 Silver cap seating with the closed annulus and widths to the inner ellipse: laptop `DryRun_Cap_Seating_UI.py` on good / tilted caps, check times; plant cap lines of a shift (CHANGES 381) | Not reported yet |
| 26 Silver cap face check after SEATED (YOLO masks, refined rim, E / S / W inside, N <= 7 px): laptop `DryRun_Cap_Seating_UI.py` (Face check on) on good / tilted caps - the FACE lines, mask counts (yolo), check times (CHANGES 382) | Not reported yet |
| 27 Cap steps window: laptop `DryRun_Cap_Steps_UI.py` on the face-check failures - which step goes wrong (masks kept, face / cap, rim walk, points near the face, the points the rim ellipse is fitted to, the max-inliers rim ellipse) (CHANGES 385, 387, 389) | Not reported yet |
| 28 Straight-through login (no login dialog, admin in the log), OtherServices.exe built by `runNuitkaForOtherServices.bat` and started at logon: web service :8000, MI :8050, show screen :8100 (CHANGES 401); `Start-OtherServices.vbs` for a start of its own, `OtherServicesLauncher.log` / `OtherServices.dist\OtherServices.log` (CHANGES 402) | Not reported yet |
| 29 Knuckle lower arm (CHANGES 405): negative prompts on the body, Otsu fallback, arm area 35 k; laptop `DryRun_Knuckle_Arm_UI.py` on `knuckle_images` and the 7 Dec plant pictures (sides as labelled), check times; plant knuckle lines of a shift | Not reported yet |
| 30 OK sound: `wavs/ok_sound.wav` in `MainProgram.dist\wavs`, played by the heartbeat server for every check passed (not a skipped one); no "OK sound file missing" line (CHANGES 409) | Not reported yet |
| 31 "System is ready" 5 - 7 s after every lamp is green, at start and after a server / Redis recovers (not after a single missed heartbeat); "Choose Test or Production" as the mode dialog comes up (CHANGES 410) | Not reported yet |
| 32 Bypassed model (Machine Settings): the 4 tiles dark grey, no text, "Bypassed" as soon as the QR code is shown (before the knuckle picture); a model not bypassed -> the 4 tiles waiting as before; "Bypass tiles shown" in the frontend log (CHANGES 411) | Not reported yet |
| 33 Test each Vision Check (Machine Settings, costheta@123): ready, each check in order with OK / NOT OK and the picture, "run first" refusals, a cycle meanwhile undisturbed, the server process gone when the window closes (CHANGES 416) | Plant 8 Dec 08:02 (CHANGES 417 exe): ready in 8 s; knuckle 1.11 s, hub OK 1.06 s, top bearing 0.75 s; on close the server ended by itself in 0.5 s (exit 0), worker gone, nothing left over. Not yet: the remaining checks, refusals, a cycle meanwhile |
| 34 Split pin check v5 (CHANGES 459): worker log "PyTorch capped at 90% of the GPU's ... (..., at least 0.8 GB left free)" (CHANGES 471), "3 model sets", "split pin model sets warmed up in ... s"; per check the `CheckSplitPinAndWasher (v5) time:` line - times against 1.5 s / 2 s, parallel vs sequential (`vision.siemens.splitpinandwasher.v5.parallel`); verdicts on good / bad split pins as v5's window on the laptop; no out-of-memory line; the vision test's split pin refused before the hub test | Not reported yet |
| 35 Gamma batches (CHANGES 460): laptop `DryRun_Gamma_Batches.py` all SAME (and `--masks`); plant cap / bung / split pin verdicts as before, check times against 1.5 s / 2 s and the shift before, no out-of-memory line; `hubholes.gammas.parallel` / `bung.gammas.parallel` False for part of a shift to compare | Not reported yet |
| 36 Bung check combined (CHANGES 461 - 465; component press since 465 - the window's Press box): laptop `DryRun_Bung_Check_Combined_UI.py` on the labelled DOST / DOSTPLUS folders - verdicts against the labels and the old check, times (gamma 2 alone first on / off; the `Breach times` lines); plant cap-press bung verdicts and times of a shift; `bung.check.method=old` goes back | Not reported yet |
| 37 Station 2 speeds / changeover torque (CHANGES 474): no "Optional tag ... not written" line for the five (addressed since CHANGES 482), the corrective-row line at the first start, Machine Settings fields with their ranges and refusals, the five values in the PLC before QRCodeCheckOK, the record's `setting_*` columns | Not reported yet |
| 38 PLC alarms (CHANGES 483): Alarm Definitions (48 Siemens points) refused for an Operator / wrong password, a description edited; an alarm raised on the machine flashes within ~1 s ("PLC alarm n/N" in turn), dismissed on the HMI -> gone; View Alarms list and statistics (counts, mean / median minutes); open alarms dismissed when the frontend closes | Not reported yet |
| 39 Bypass grid of 10 tiles / 14 back for the next model, the longer OK beep heard after a pause (CHANGES 476; the PLC alarm notice is step 38) | Not reported yet |
| 40 Position Camera (CHANGES 481): Move to Preset 1 / 2 / 3 at READ_QR_CODE with the password - the camera moves; refused during a cycle / wrong password; after preset 2 or 3 the next QR code sends it back to preset 1 before the knuckle picture ("Camera back to the cycle's preset" line) | Not reported yet |
| 41 Telugu (CHANGES 485): dist check line for `te`, the dropdown's తెలుగు, every main-screen text and a dialog in Telugu (Nirmala UI), nothing cut off, the `Frontend fonts` line and a photo for the -2 adjustment, restart keeps it, DB / log English, a native speaker's review of the draft | Not reported yet |
| 42 DOSTPLUS to a silver cap (CHANGES 493 / 500) - only at the switchover: labelled DOSTPLUS silver cap pictures through `DryRun_Cap_Seating_UI.py --model DOSTPLUS` (5 holes, verdicts with DOST's limits), offset.cap from `DryRun_Hub_Holes_SAM.py`, per-model limits if needed, then `DOSTPLUS.CapColour=silver` | Not started - deferred (Uddi, 2026-12-15) |
| 43 DOSTPLUS to the 4-hole bung (CHANGES 501, 502) - only at the switchover: labelled 4-hole bung pictures on DOSTPLUS parts through `DryRun_Bung_Check_Combined_UI.py --model DOSTPLUS` (count 4 in the laptop's properties), the `dostplus.bung.4.*` face prompt / reference oval / outside.max checked and corrected, then `DOSTPLUS.NoOfHolesInBung=4` | Not started - deferred (Uddi, 2026-12-15) |
| 11.7 Frontend in Kannada / Hindi in the exe stays up (Qt messages to the log, CHANGES 176) | Cause **confirmed** (Uddi, 2026-11-20): the old exe with `QT_LOGGING_RULES=*=false` on the plant PC - no crash, all four languages. New exe (with the handler) not reported yet |

No per-check times were recorded with the report; when they are, put them in the results table of the document.

## 8. Open items (as of 2026-12-13)

- **One source of truth for the cycle state** (`docs/state_sync.md`): **Plan A built** (CHANGES 108, 2026-11-15) -
  the IOServer publishes every state change (`io2festate.q`, `io:state`), the frontend compares it with its own state
  and only logs (`STATE-SYNC MISMATCH / RESOLVED / GAP / IOSERVER-RESTART / CYCLE`). Uddi runs it for a few weeks,
  then sends the STATE-SYNC lines; **Plan B** (the frontend follows the IOServer) is designed in the same document
  and is built only if he decides so.
- **`PLCIOServer.py` (3,227 lines)**: split into modules later (a pure move, checked by the fault scenarios).
- **Star imports:** 44 of the 76 production files that had them now import explicitly (CHANGES 109, done with
  `test/star_imports/startool.py`, which proves every name by object identity). The other 32 keep them on purpose:
  17 are still star-imported by other files (hubs such as `Configuration`, `logutils/SlaveLoggers`,
  `processors/GenericQueueProcessor`, the frontend image / label utilities), 4 have them inside `try` blocks (cap,
  no-bung, nut / washer, top bearing checks), 2 are vision files in the verifier's manifest (hub, knuckle), and 9
  cannot be imported in the sandbox (legacy or Windows-only modules). Do not hand-edit imports of the converted files back to
  `*`; to convert more later, re-run the tool on a copy (its docstring has the steps).
- **Machine 1 vision values for the segmentation knuckle method**: need Machine 1 pictures (knuckles of each type /
  side and an empty fixture; hub, bearing, nut, bung, cap of the same parts).
- **Knuckle lower arm** (CHANGES 405, Uddi 2026-12-07): on the plant (7 Dec 13:50 - 14:02) the right arm's MobileSAM mask spread over the knuckle's bright body (89 - 97 k px, starting above the spindle) -> "lower arm not found". `KnuckleLocator._arms`: negative prompts N / E / S / W 100 px from the spindle (`vision.<vendor>.knuckle.locator.arm.negative.check` True on both machines since CHANGES 407, `.points`), `arm.area` 8,000 - 35,000 on both machines (70,000 before), and `arm.otsu.fallback` (True on both machines since CHANGES 406): a mask over the area limit -> Otsu over its own grey values, the dark component holding all 4 positive points = the arm (`otsuArm`). Sandbox (MobileSAM CPU): 24 / 24 sides (19 knuckles of 13 Nov + empty fixture + 4 plant pictures; before 21 / 24). Reference commit ac18ccb (CHANGES 406: the fallback on for allenbradley too, each arm's grey / area / rect fill / top and the fallback in the `CheckKnuckle:` log line; f7f102d for 405). Window: `DryRun_Knuckle_Arm_UI.py`.
- **Knuckle boss concentricity HACK** (CHANGES 408, Uddi 2026-12-07): `vision.siemens.knuckle.locator.boss.concentricity.max` 14.0 on Machine 2 (was 8.0; allenbradley / code default 8.0) - the left boss mask's centre sits 7 - 11 px below / inward of the pin on every picture (machined face runs towards the body), so good parts failed "left boss not found"; gamma does not help. Robust fix to build: subtract each boss's usual centre-to-pin offset (about +6,+6 left / -5,+4 right, measured on labelled pictures) before the limit, limit back to 8.
- PLC programmer: an address for `PC_PLC_CycleAborted` (optional tag, not written until it exists).
  `PC_PLC_Skip_Second_Tightening` has `DB500,X48.0` (CHANGES 121).
- **Silver cap face check after the annulus** (CHANGES 382, Uddi 2026-12-06 01:57 / 02:08): `camera/CapFaceCheck.py`, called
  by `CheckCap.silverSeatingByAnnulus` only after SEATED (`vision.<vendor>.dost.cap.face.check` True on Machine 2,
  False = code default / Machine 1; 26 `dost.cap.face.*` keys). Since CHANGES 383 (Uddi 02:24) the picture exactly as
  SAMSegmentation_v0.996 (crop r 250 round (632, 360), gamma 0.5, grey, channel blue, no bilateral) and its generator
  (YOLO boxes conf 0.3 / IoU 0.7, area 1000 - 75000, grid points when under 5 masks; grid alone without YOLO); masks of
  10000 - 75000 px with common area / the smaller area > 0.8 against the inside of the annulus (drops the corners; the cap
  can be a ring, so `require.centre` off); 0 / 1 -> OK; 2+ -> ordered by the area inside the outline: smallest = face
  top, largest = cap. Since CHANGES 386 (Uddi 08:31): the cap mask's perimeter minus its points within 2 px of the face's perimeter, a circle
  fitted to the face's perimeter, the residual perimeter refined on rays every 2 deg (outermost point within +- 1 deg;
  rays in the removed chunk skipped; walked in up to 10 px to the first of 3 pixels > 1.5 x the edge pixel), a circle
  fitted to those (384: rays first, then the rim points near the face dropped). Since CHANGES 387 (Uddi 10:38): walk
  10 px (8 in 387; since CHANGES 390 on the crop background normalised by `pixBackgroundNorm_masked` (10, 10), `rim.image=bgnorm`,
  and > 25 % brighter, `rim.brighter` 1.25; before on the picture as taken, 1.5; since CHANGES 391 the nearest pixel >= 1.25 x the
  edge pixel with the next 2 inward also >=, rays and walk towards the cap mask's centre, `rim.walk.centre=mask`), then the fresh rim points within 2 px of the face contour dropped (1 in 387), the rim = since CHANGES 398
  (Uddi 15:23) the circle with the most rim points within 1 px, then the smallest radius (`rim.hough.score=count`; `contiguous`
  = 395's longest run of neighbouring points, a gap > 6 deg breaking it), found
  exactly by branch and bound (`fitCircleHoughBest`: coarse cells bounded with a widened band, searched best first at 0.25 px /
  0.1 px; 394's coarse grid + local refinement missed circles between grid points); before (393 / 394) a Hough circle transform
  (`rim.circle.method=hough`, centres +- 25 px round the walk's centre every 1 px, r 70 - 140 every 0.5 px, then a fine grid;
  `rim.hough.keep.share` 1.0, 0.9 in 393); `inliers` = 387 / 392's circle through 3 points (RANSAC, 3000 random triples);
  `ellipse` = 389 - 391's max-inliers ellipse, `CapAnnulus.maxInliersEllipse`; `lsq` = 384 - 386), judged along rays from its centre; the face circle
  least squares trimmed twice; NOT OK if the face circle passes the rim circle
  east / south / west (`side.tolerance` 0) or by more than 7 px north, or (CHANGES 398) the rim's radius > `rim.r.max` 102.6 px (a cap
  not pushed down sits higher and looks bigger; 5 Dec labelled runs: seated 99.0 - 102.7, tilted yet SEATED 103.7 - 120.7;
  `rim.r.max.scale.hub` True scales the limit by the hub-hole radius / 149.15). Left over on those runs: 3 of 24 tilted parts
  pass (14:36:36 no face mask; 14:36:40/41 and 14:37:01 rims of seated size), 1 of 31 good parts fails (17:33:26, annulus). The silver cap picture shows ONLY (CHANGES 399, `CheckCap.drawSilverAnnulusPicture`, also used by the windows) the
  hub-hole circle (thick dark blue), the closed annulus (green), the face top's circle (thick yellow) and the rim (thick black). Reference commit 1ea1cdc (399, CheckCap.py; 8436e4f for 398, fa69af4 for 395, d512680 for 394, 5cb4ec0 for 393, 056dd1a for 392, 4afa056 for 391, 68fd75c for 390, ad70dc4 for 389, f8589ab for 388, cff3245 for 387, 80d63e1 for 386, 8a08099 for 384, 901ad15
  for 383, f12368b for 382). Not judged in the sandbox (no YOLO): the grid alone gives the whole cap and the corner
  mask, never the face - the face comes from the YOLO boxes. Step-by-step window (CHANGES 385): `DryRun_Cap_Steps_UI.py` (production's `trace` records, reference commit 8a85bfb; "Run all" with OK / NOT OK sounds since CHANGES 396, "Load next picture and run all" since 397, "Run all without showing steps" since 398).
- **Silver cap annulus closed, widths to the inner ellipse** (CHANGES 381, Uddi 2026-12-06): `CapAnnulus.measure` closes the
  annulus mask (`vision.<vendor>.dost.cap.annulus.close.kernel` 25 on Machine 2; 0 = off = code default / Machine 1) and
  takes the widths from the hole circle to the inner ellipse (`widths.from=ellipse`; `mask` = before). Reference commit
  b0a0532. Sandbox: every good cap OK (plant 5 Dec 4 / 4, repo seated 9 / 9), but the 5 tilted 5 Dec caps OK too and
  DOST_skewed_02 newly OK (offset 6.3): the inner ellipse lies on the bore's edge, not the cap, for tilted and good caps
  alike - the annulus cannot see a cap tipped in the bore. Window: `DryRun_Cap_Seating_UI.py`.
- **Silver (DOST) cap seating by the annulus** (CHANGES 212, Uddi 2026-11-27): `camera/CapAnnulus.py`, default
  `vision.dost.cap.seating.method=annulus` (`colour` = the rules below, kept); since CHANGES 362 the study window's rule
  (stage 1 only: offset 7, score 16, w_opp_max 15, p90 55, width_max 65, width_min / mean 0.70 - **HACK (CHANGES 404, Uddi 2026-12-07):** on Machine 2 (`vision.siemens.dost.cap.annulus.notok.offset` / `.opposite`) the limits were 7 / 15; they are now 8.5 / 17 as a quick fix so that seated silver caps pass (plant 7 Dec: offsets 7.03 / 7.31 / 8.37, w_opp_max 16.74). The offset is measured from the raw hub-hole centre, which jumps ~2 px between the two SAM hole-circle modes (r ~147.4 / ~149.2), while a seated cap already sits ~5 px north of it. A stronger, more robust method must replace it (offset from the hub centre + the cap offset, or a stable hole circle, limits re-set on labelled caps). - islands and stage 2 off -
  all keys; the 27 Nov two-stage rule by its properties); the AND alternative recorded in its docstring. Seated
  DOST_cap_01 reads w_opp_max 15.5 with the sandbox's dark-blob holes (NOT OK) - to be confirmed with the SAM holes. Known miss: a tilted cap with a round, centred rim
  (`DOST_skewed_03`) passes. Brass unchanged.
- **Cap seating by the hub-centre distance** (CHANGES 143, 152): the cap's centre (stage-2 ellipse of the cap mask,
  `camera/CapMaskFinder.py` = the method frozen in CHANGES 139 - 142) must be within 5 px of the hub centre + offset.
  Since CHANGES 152 the hub centre is the circle through the hub's 4 (DOST) / 5 (DOSTPLUS) holes round the cap in the
  cap picture itself (`FindHubHoles.findHoles` - YOLO + MobileSAM since CHANGES 164, `vision.cap.seating.hub.source=cap`; holes not found -> NOT seated), offsets
  `offset.cap.dost` 0.4,-4.8 / `.dostplus` -0.7,-4.4 for the SAM centres since CHANGES 165 (before: 0.2,-0.1 / -0.6,-5.3 for the dark blobs, 27 seated silver / 99 seated brass caps, cap centres with stand-in
  YOLO boxes in the sandbox - confirm on the laptop). `holes.gate.each.combination=True` (CHANGES 157): the hole checks on
  every combination, the most evenly spaced passing one taken; False = CHANGES 152's order. The hub check's centre (`ImageProcessor.hubCentre`) and the
  holes / bolts offsets stay for `source=hubcheck`; those offsets were measured against hub pictures of other parts and
  carry their position (CHANGES 152) - re-measure before using that source. Uddi sends the seating lines of a shift. A
  limit on the share of outline points within 2.5 px still needs the cap pictures labelled seated / skewed.
- **Hub-hole offsets for the new SAM finder** (CHANGES 170, laptop run of 2026-11-20): cap 0.3,-4.7 / -0.7,-4.5, bung
  4.6,-16.8 / 4.7,-16.3 (good-labelled pictures, A05 / C14 / C16 left out), split pin 1.3,-3.6 / 1.9,2.1 (DOSTPLUS not
  measured); area cutoffs 4900 / 6000. Proposed to Uddi, not built: a spread gate (bad bungs A17 / A06 / C15 / C17 gave
  hole sets with spread 2.9 - 4.5; every good picture <= 1.8) and the pick among several hole-radius sets.
- **Hub-hole offsets for the thin SAM finder** (CHANGES 164, 165, now `sam_slow`): set from Uddi's laptop run of 2026-11-19
  (`DryRun_Hub_Holes_SAM.py --wrong-model` / `--seed hubcheck`): cap 0.4,-4.8 / -0.7,-4.4, bung 5.2,-17.9 / 4.5,-15.8,
  split pin 0.9,-3.6 / 1.9,2.1, bolts seed -0.7,4.4 / -0.7,3.7. DOST SAM groups came in three circle radii (147 / 149 /
  161, centres up to ~4.5 px apart in y): 161 is not the holes - gated out (`sam.radius` 140 - 155). After 165 DOST still
  came at r ~147.4 / ~149 with good seeds (whole outline vs its darker lower part): since CHANGES 166 every hole of a
  passing group is refined by a MobileSAM box prompt (`vision.hubholes.sam.refine.*`; sandbox: sd 0.1 - 0.2 px on a still
  part, the r ~149 mode). A laptop re-run of `DryRun_Hub_Holes_SAM.py --wrong-model` gives the DOST offsets (its
  suggestion = dark-blob offset + mean since 166).
- **Bung seated position from the hub's holes** (CHANGES 153): `BungSegmenter.seated_position` = `FindHubHoles.findHoles` in the
  bung picture + `vision.<model>.bung.seating.hub.offset` (5.2,-17.9 / 4.5,-15.8 for the SAM centres, CHANGES 165); `position.source=fixed` = before. The
  user's good / bad labels of 2026-11-18 called A05, C14, C16 (and 3 new pictures) good although the bung sits 18 - 42 px
  off the hub centre like the bad ones. **Settled (Uddi, 2026-11-19):** on those pictures the hole is not visible or
  the label was wrong; NOT OK is right. The bung check is to be strict: the bung must sit straight so that it does not
  fall or unseat between Station 1 (placed) and Station 4 (the 2.5 t hydro-pneumatic press, which can damage the
  machine on a badly seated bung) - never loosen a bung limit to pass a doubtful picture. Confirm the hole step on the
  laptop (YOLO).
- **Bung annulus study** (CHANGES 363, Uddi 2026-12-04): a tilted DOST bung passed the bung check; `_bung_annulus.py` /
  `Study_Bung_Annulus.py` / the "Annulus study" box in `DryRun_Bung_Check_UI.py` measure the ring between the bung and
  the hub's holes as the cap's. Since CHANGES 364 (Uddi 11:00) the window's box "Annulus check (last step)" (ON) makes it
  the last step for a bung OK till then: ring present (>= 5000 px) and unbroken (no ray away from the holes with under
  4 px of ring between R - 45 and R) -> OK, else NOT OK. CHANGES 367: the window's "DOSTPLUS tuned rule" (ON) replaces
  production's DOSTPLUS seating verdict by 2 holes + face outside the oval <= 14% (region e, roundness, stage 2 not
  used), then the annulus check for both models - on Uddi's labelled CSVs every picture right but the 3 "no hole
  pattern" DOSTPLUS. **In production since CHANGES 368** (Uddi 13:09): `camera/BungAnnulus.py` = the last step of both
  bung checks (`vision.<vendor>.<model>.bung.annulus.*`, check True on Machine 2), `vision.<vendor>.dostplus.bung.hubcentre.rule
  =outside` (`.outside.max` 0.14; `twostage` = code default / Machine 1); result picture `CheckBung.drawBungPicture` (hub-hole
  circle blue, reference oval yellow, bung holes green with red centres, annulus green / red). The window's boxes set
  production's switches. Reference commit 9c4a94f.
- **Bung top-face prompt** (CHANGES 371, 5 Dec 2026): new DOST bungs (turned centre, bright machined holes) were all NOT
  OK - "no top-face mask": the one prompt point at the hole-pattern centre gave MobileSAM the centre's turning mark or
  the whole hub. `vision.<vendor>.<model>.bung.seating.face.prompt=points` (Machine 2 DOST; `centre` = before, code
  default, Machine 1, Machine 2 DOSTPLUS until checked on the labelled DOSTPLUS pictures): points on the face at
  `prompt.radius` (70) px round the holes centre every `prompt.step.deg` (45), none within `prompt.hole.clearance`
  (28) px of a bung hole (`BungSegmenter.face_prompt_points`). Reference commit d995384. Known: the annulus mask
  spreads onto the bung's face where the bung touches the ring (north); the new bungs' narrowest ring stretch is
  4.5 - 7.5 px (limit 4) with the plant's hub centres.
- **DOST bung v2** (CHANGES 372, Uddi 2026-12-05; DOSTPLUS to follow once DOST works): `vision.<vendor>.dost.bung.disc.centre.source=hubcheck`
  (Machine 2; `fixed` = code default / Machine 1) - the disc on checkHub()'s hub centre of this cycle, none -> the
  hub-hole circle of the bung picture ("recalibrated"), neither -> NOT OK; holes and seating unchanged; the annulus off for
  DOST, replaced by `camera/BungAnnulus_v2.py` (`dost.bung.breach.*`, run only after holes and seating passed): YOLO +
  MobileSAM on a radius-240 crop round the hub centre, no preprocessing (conf 0.3 / IoU 0.7, grid when under 5 masks,
  masks 5000 - 90000 px); the bung = the mask over the hub centre holding the bung holes, lowest mean blue, ratio to the
  rest <= 0.8; NOT OK if any bung pixel is beyond the hub-hole circle on the east / south / west face (north allowed).
  Reference commit e81d384. Sandbox (grid only - no YOLO): good DOST 0.57 - 0.63 blue ratio, all inside; the tilted 3 Dec
  bung 0.25, 138 px past the west face. Laptop: working (Uddi, 2026-12-05 16:52).
- **DOSTPLUS bung v2** (CHANGES 373, Uddi 2026-12-05 17:02): hub centre first, holes and seating unchanged; the annulus
  call commented out in both checks (code kept; `annulus.check=False`); last step = `BungAnnulus_v2` with
  `dostplus.bung.breach.*` (same values; `north.half.deg=0`: every face judged - his rule names no north exception for
  DOSTPLUS). Both models: the circle judged is 5 px inside the red (hub-hole) circle (`breach.margin=-5`). Reference
  commit a1dc081. Sandbox (grid only): 11 13-Nov DOSTPLUS pictures OK (blue 0.47 - 0.53, nothing past), C15 (bad) 937 px
  and C03 141 px past the north face -> NOT OK; with the north exception both would have passed this step.
  **CHANGES 374 (Uddi 17:24): north not checked for either model** - `dostplus.bung.breach.north.half.deg=45` as DOST's;
  only the east, west and south faces of the circle 5 px inside the red circle. Reference commit 40ce7d8.
  **CHANGES 375 (Uddi 17:38):** the inset is `vision.<vendor>.<dost|dostplus>.bung.breach.circle.inset` = 3 px (replaces
  `breach.margin=-5`); both checks (component press `CheckNoCapBung`, cap press `CheckBung`) already run it. Reference
  commit 7e24a98.

## 9. Testing

- **Setting up a new sandbox: [`docs/sandbox-setup.md`](docs/sandbox-setup.md)** (CHANGES 414) - repo with full history,
  apt (python3-tk, libxcb-cursor0), Python 3.12 with torch / MobileSAM / ultralytics / PySide6, OpenCV 4.11 + numpy 2.x,
  MobileSAM weights, Redis / PostgreSQL (restarted before every run - the sandbox stops daemons), Xvfb, expected counts,
  the docs and TTS tools, PowerShell commands for the laptop, and what the sandbox cannot do.
- Synthetic dry runs: `test/machine2_dryrun/README.md` (and the Machine 1 copy) lists every script and what it
  checks. They need Redis on localhost:6379; the DB ones PostgreSQL on 127.0.0.1:5432 (postgres / postgres). Run from
  the project root unless the README says otherwise (some write image folders relative to the current directory).
- Model-based vision runs need `models/` (MobileSAM nested clones and weights, about 5.8 GB, not in git): on the
  laptop. In the sandbox the MobileSAM weights come from `ChaoningZhang/MobileSAM` (`GIT_LFS_SKIP_SMUDGE=1` clone;
  the weights file is a normal file there); YOLO weights are not available, so the hub check (and bung hole counts)
  cannot be judged there - say so rather than guessing.
- Most used: `Verify_Vision_Config_Equivalence.py` (both folders), `DryRun_IOServer_Fault_Scenarios.py`,
  `DryRun_Knuckle_Frame.py --quick`, `DryRun_Vision_Check_Timeout.py`, `DryRun_Cap_Check.py`,
  `DryRun_Cap_Production_Path.py`, `DryRun_SplitPin_Check_UI.py --auto`, `DryRun_Hub_Holes_SAM.py`, `DryRun_Bearing_Ring_Guard.py`, `DryRun_Camera_State_File.py`, `DryRun_Frontend_Languages.py`,
  `DryRun_All_Checks_UI.py` (window; `--auto` without one).
- Sandbox notes (since CHANGES 414; before, 3.13 had torch and 3.12 Tk only): Python 3.12 has everything - Tk, PySide6
  under Xvfb, torch, MobileSAM, ultralytics; Python 3.13 (`python3`) has neither Tk nor torch - quick scripts only.
  OpenCV must stay 4.11 (requirements.txt); 5.x changes `HoughLinesP`'s output shape. Redis and PostgreSQL may need
  starting: `redis-server --daemonize yes --save ""; service postgresql start`.

## 10. How Uddi likes to work

- Terse replies; diagnosis first; honest uncertainty (say what was not run and why); catch and own mistakes.
- Root causes over workarounds; outline a design before building it when asked.
- Full git command blocks ready to paste, for the laptop (`git pull origin main`, the dry runs to
  run, `runNuitka.bat siemens`). Markdown docs need no separate download: `git pull` brings them.
- Run the relevant dry runs before shipping and report the counts.
