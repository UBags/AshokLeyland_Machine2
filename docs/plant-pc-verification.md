# Machine 2: checks to run on the plant PC before production

These checks cover what the sandbox dry runs cannot: the Nuitka exe, the real GPU, Windows process handling. Run them
once after each new exe is copied to `D:\AshokLeyland`, with the PLC and camera connected and the application
started as usual (TEST mode is enough). Each step says what to look for in the console window and in the log files
(`logs\`). Record the results in the table at the end.

The plant PC has the exe only, not the repo. Step 2b (`PlantPC_Vision_Timing.py`) needs the source: run it on the
laptop, or on any PC with the repo, the models and a GPU like the plant PC's.

## 1. The vision check worker runs inside the exe

The vision checks run in a child process of the camera server (`camera/VisionCheckWorker.py`). It is started with
multiprocessing "spawn", like the servers themselves, but it has not been run inside the exe before.

1. Start the application. In the console, within about 30 s of "Started Camera Server", look for:
   - `Vision check worker process started (pid N); loading the models`
   - `Vision check worker: warm-up of the model-based checks took X s`
   - `Vision check worker ready (pid N)`
2. In Task Manager (Details), there is one more `MainProgram.exe` than before, with that pid.
3. Run one cycle. Every picture check shows OK or NOT OK as usual, and the log has a line like
   `READ_TAKE_PICTURE_FOR_CHECKING_HUB_AND_BOTTOM_BEARING: check 3.10 s in the worker, transfer 0.01 s` for each.

**If the worker does not get ready** (no "ready" line, or every check NOT OK with "vision check worker starting"):
there is no fallback (the thread mode was removed, CHANGES §105): stop, and tell the developer what the console showed.

## 2. Vision check times against the targets

**Targets (Uddi, 2026-11-27, CHANGES 214):** a vision check should take **1.5 s or less** (ideal), and **2 s at most on
average**. `vision.siemens.check.timeout.sec` (12 s) is not a target: it is only the deadline after which the worker
is stopped and the check counted NOT OK (a hung check must not stop the machine). A time "well inside the timeout" says
nothing about meeting the targets.

**2a. On the plant PC (exe):** run 10 cycles, DOST and DOSTPLUS, LHS and RHS. In the log, the line
`<STATE>: check S s in the worker, transfer T s` gives each check's time. For every check:

- S should be 1.5 s or less; its mean over the cycles must be 2 s or less;
- T must be below 1 s (a warning "slow transfer to the worker process" is logged above that).

A check over the 2 s average: find out why (`nvidia-smi`: is the GPU used, is another program using it?) and report
the check and its times - the check itself has to get faster; raising the timeout does not help. Three timeouts in a
row are reported on the screen as "vision checks too slow on this PC".

**2b. With the source (laptop or a PC like the plant PC):**

    python test/machine2_dryrun/PlantPC_Vision_Timing.py

It runs every stored test picture through its check with the real models and prints, per check, the median and
largest time, the transfer time and the margin to the timeout, and marks each check ideal (largest <= 1.5 s), within
average (mean <= 2 s) or OVER. Exit code 1 if a check's mean is over 2 s.

## 3. A server process that dies is restarted

MainProgram's supervisor restarts a server process that dies (at most 10 times an hour per server). In the console
at start-up each process's pid is printed: `Camera process is N`, `QR Code process 1 is N`, `IO process is N`,
`DB process is N`, `Frontend process is N`, `Heartbeat Monitoring process is N`, `Logger process is N`.

For each server, one at a time, with the machine idle at the QR code scan (not during a cycle):

1. In a separate command window: `taskkill /PID N /F` (N = that server's pid).
2. Within about 5 s the console shows `Supervisor: <server> has died (exit code ...); restarting it`, then
   `Supervisor: <server> restarted (pid M; restart 1)`.
3. Within about 30 s (camera: up to a minute, the models load again) the server's tile on the screen is green again,
   and a full cycle runs.

What else to expect while the server is down (the rules of `PLC_Interface_Spec.md` §5.7):

| Server killed | While it is down |
|---|---|
| Camera | tile red, siren; a picture requested meanwhile is NOT OK at once |
| QR code | tile red, siren; no scan is read |
| IO | tile red, siren; the PLC sees the PC's connection-status toggle stop. The restarted IOServer resets its tags and arms the QR code read |
| DB | tile red, siren; "Database down: next cycle on hold" at the top right |
| Frontend | the screen closes and opens again (logged in as the same user) |
| Heartbeat | the tiles keep their last colour for a few seconds, then show no status; after 8 s the IOServer holds the next cycle ("Heartbeat server down") |
| Logging | log lines of the next seconds are kept and written when it is back |

Once **during a cycle**, after the top bearing check: kill the camera server. After its restart the console shows
`Camera server restarted: cycle state taken from ... - QR code ..., pictures [...], bearing ring yes, knuckle frame yes`,
and the nut / washer and later checks of that component work as before (they use the kept pictures, ring and frame).

Then once **during a cycle** (after the knuckle check): kill the frontend. The IOServer aborts the cycle (the PLC
gets the reset); after the frontend is back, the next cycle runs normally.

## 4. A frozen screen counts as frontend down

Not to be provoked on purpose. If the screen ever freezes for more than a minute, the frontend's heartbeat now
reports it as down (`Frontend: the GUI thread has not run for N s - heartbeat DEAD` in the console), and the cycle
in progress is aborted as for a closed frontend. A menu dialog left open (Machine Settings, a report, user accounts,
the manual-abort password prompt) does not count: the screen waits for the dialog, it is not frozen. The same holds for the work threads of the other servers (camera
assessment, DB inserts, IOServer read / write loops, QR code reader): stuck for `heartbeat.work.loop.max.silence.sec`
(60 s), the server is shown down.

## 5. QR codes

Scan five real parts (DOST and DOSTPLUS, LHS and RHS). Each is accepted and the side and model shown match the part.
A scan that is not accepted with a real code: send the code (from the log line `Invalid QRCode ...`) to the developer.

## 6. Knuckle check by segmentation and the frame (Machine 2, CHANGES 102)

The knuckle check (state 3) runs MobileSAM on one picture and gives the later checks their centres for the cycle.

1. Run 3-4 cycles, DOST and DOSTPLUS, LHS and RHS. For each knuckle check the camera server log has
   `CheckKnuckle: SUCCESS - <side> <type> matches the QR code; ... frame: ... camera shift (x, y), rotation ..., scale
   ...; centres: ...`, and before the next checks `Vision centres from the knuckle picture: ...`.
   - The camera shift should stay within about 1-2 px between cycles, the scale within 0.999-1.001.
   - "spindle mask N px away - MORE THAN 6 px: check the part" should not appear (except with a bearing on the spindle).
   - The check time (`READ_TAKE_PICTURE_FOR_CHECKING_KNUCKLE: check S s in the worker`) about 0.5 s on the GPU.
2. A knuckle of the wrong model or side, and the empty fixture: NOT OK with the reason in the log.
3. After a completed and after an aborted cycle the log shows `Vision centres from the properties file (no knuckle
   frame in this cycle)` before the next knuckle check, or the next knuckle check builds a new frame.
4. Keep the knuckle, hub and cap pictures of the same components (saved by the DB server) for 3-4 cycles: they show
   whether the hub follows the spindle 1:1 (the open question of CHANGES 102).

If the knuckle check fails on good parts after the camera was touched ("camera moved N px (limit 40) - set the camera
again"), set the camera back. If it fails for another reason, `vision.siemens.knuckle.method=regions` brings back the
grey-level check of CHANGES 95 (its regions are for the camera position of 13 Nov) and the later checks use the
centres in the properties file.

## 7. Frontend and IOServer in step (state sync, CHANGES 108)

Nothing to do during the run: the frontend logs by itself whenever its state and the IOServer's differ for more than
`frontend.state.sync.grace.sec` (5 s). After a few weeks of production, in the logs folder:

    findstr /C:"STATE-SYNC MISMATCH" /C:"STATE-SYNC GAP" /C:"STATE-SYNC IOSERVER-RESTART" logs\*.log
    findstr /C:"STATE-SYNC CYCLE" logs\*.log | find /c "in sync"
    findstr /C:"STATE-SYNC CYCLE" logs\*.log | find /c "MISMATCH"

Send the lines found (and the IOServer audit lines around each `seq N` they name) to the developer: they decide
whether Plan B (`docs/state_sync.md` §3) is needed.

## 8. Picture clean-up, invalid QR code, DB retries (CHANGES 110)

1. **Picture clean-up.** At start, the console and the log have three lines `Picture clean-up: N trial pictures older
   than 30 days deleted from C:/Temp/TrialImages/ (X MB freed, ...)`, then the same for `Test pictures` and
   `Production pictures` under `C:/AshokLeylandImages/`. The first start after this exe may take a while on a full
   disk (it runs in the background; the application starts normally meanwhile). `C:\AshokLeylandImages\Production\
   FailedRecords\` keeps its files.
2. **Invalid QR code.** At the QR code step, scan a code that is not a component's (any other barcode): the screen
   shows "QR Code not valid" (top right, about 10 s) and the siren sounds as for a NOT OK picture; then scan the
   component's code: the cycle starts and the notice goes.
3. **MainProgram's lines in the log.** MainProgram's red and green console lines (for example `Connected successfully
   to Redis in MainProgram`, a supervisor's "has died; restarting it") are now in the log file too.
4. **DB retries (optional).** With a cycle running, stop the PostgreSQL service for about 5 s and start it again
   before the cycle ends: the record is stored (the DB server's log has `Insert attempt 1 failed ...; will retry in 5 s`
   and then the insert), with its pictures once in the day folder.

## 9. Bung check: holes whatever the bung's angle, new seating tests (CHANGES 115)

On the laptop first (it has the YOLO weights and a GPU), after `git pull`:
1. `python test/machine2_dryrun/DryRun_Bung_Rotation.py` - 23 seated pictures turned in 15 degree steps; the last line
   must say `RESULT: 1104/1104 hole patterns as expected`. The `s` marks (seating NOT SEATED on a turned picture) are
   information only (the picture's light and the hub turn with it).
2. `python test/machine2_dryrun/DryRun_Bung_Check_UI.py`, model Both, the 13 Nov pictures: seated bungs OK as their
   own model, NOT OK as the other; not seated NOT OK. Note the time per picture.

On the Machine 2 PC with the new exe:
3. **Bungs that failed before.** Put a correct bung the way that gave NOT OK before (and turn it through a full turn
   in steps over a few cycles): OK every time.
4. **Log.** Each bung check writes one `[Bung] <model> gamma <g>: ...` line per gamma (masks, candidates with their
   position, distance from the disc centre and area, what was dropped and why, the decision) and the `[CheckBung]
   Seating: ...` line with the four seating values. For any NOT OK on a correct bung, send these lines.
5. **Time.** The bung check's time (the `check time` in the camera server's log) - each gamma now decodes about 220
   point prompts; the check must meet the targets of step 2 (1.5 s ideal, 2 s average; expected: well under a second per gamma on the GPU).
6. **Seated position from the hub's holes (CHANGES 153).** The `[CheckBung] Seating:` line now reads `holes centre
   (x,y) d px from the seated position (x,y; hub from 4 holes (x, y) r .. spread .. gap .. deg, DOST offset (4.9,
   -13.7)) <= 20.0; ...`; a bung lying over the hub's holes gives `seated position unknown: the hub's 4 holes round
   the bung not found (...)` and NOT OK. Laptop: `DryRun_Bung_Hub_Holes.py` (6/6). Send the seating lines of a shift.
   To go back: `vision.siemens.bung.seating.position.source=fixed`.

## 10. Cap seating: brass by fitted circles, silver by two rules, both by the hub-centre distance (CHANGES 128, 129, 143)

On the laptop after `git pull`: `DryRun_Cap_Production_Path.py` (12/12) and `DryRun_Cap_Silver_Seating.py` (6/6),
both with the MobileSAM weights.

On the Machine 2 PC with the new exe:
1. **Seated caps OK.** Run normal production for a shift: brass and silver caps placed correctly are OK.
2. **Tilted silver cap.** Press a silver cap in tilted (one side proud, the bore still covered) and one pushed aside
   (part of the bore visible): both NOT OK.
3. **Log.** Each seating writes `CheckCap seating: ...`. Silver: `top face edge on one circle <fit> >= 0.64`, `hub
   centre uncovered <n> px <= 400 (hub r .., cap outline .. px from hub centre)`; brass: `cap centre to bore centre`.
   Send these lines for a shift (seated caps) and for any wrong verdict - the silver limits were set without
   pictures of a hub and its own cap (the hub picture of the same cycle is used in production).
4. **Time.** Silver seating now runs MobileSAM on two pictures (cap and hub); the cap check's time must meet the
   targets of step 2 (1.5 s ideal, 2 s average). Since CHANGES 212 (annulus seating) the DOST cap check takes 2.06 -
   2.34 s on the laptop GPU - over the targets, accepted by Uddi for now (2026-11-27).
5. **Hub-centre distance (CHANGES 143, 144).** Laptop: `DryRun_Cap_Hub_Distance.py` (11/11; with the YOLO weights it
   uses the real YOLO) and `DryRun_Cap_Hub_Distance_UI.py` (a hub picture and the caps of the same parts: the suggested
   offset and max). Machine 2 PC: the hub check writes `[CheckHubAndBottomBearing] hub centre (x, y) from 4 holes`
   (or bolts, circle r, spread); the cap check's seating line adds `cap centre (x, y) to hub centre (x, y) d px <= 5.0
   (... cap +dx / +dy px; ...)`. The 5 px limit and the zero offsets are not measured yet (no hub and cap pictures of
   the same part): send these lines for a shift of seated caps. If seated caps sit at a steady dx / dy (camera angle:
   holes, bolt tips and the cap face are at three heights), that goes into `vision.siemens.<model>.cap.seating.hub.distance.offset.<holes|bolts>`
   ; to stop the rule, `vision.siemens.cap.seating.hub.distance.check=False`.
   Offsets per hub kind and model (CHANGES 147, keys `vision.<model>.cap.seating.hub.distance.offset.<holes|bolts>`): DOSTPLUS holes 0.1,-1.4
   (CHANGES 146), DOSTPLUS bolts -0.6,2.2 (CHANGES 147: 93 seated brass caps, one hub picture), DOST bolts -0.4,4.9
   (CHANGES 149: 18 seated silver caps of 17 Nov, two hub pictures; the 0.3,-2.7 of CHANGES 145 came from 13 Nov caps
   that sat about 10 px higher), DOST holes 0.3,0.5 (CHANGES 148: 18 seated
   silver caps, one hub picture; the 0.3,-5.2 worked out in CHANGES 147 was wrong). CHANGES 96 measured the stud circle's centre about 7 px above the hole circle's on the same hub: watch
   for seated caps NOT OK with `from N holes` on DOST or `from N bolts` on DOSTPLUS - those need their own offset.
   Pairing by cycle (CHANGES 150): `DryRun_Cap_Hub_Distance_UI.py` "Hub folder (pair by time)..." (`--hub-folder`)
   measures each cap against the hub picture of its own cycle (latest hub picture <= 300 s before, by file-name time),
   as production does. Offsets and max should be re-checked this way: one hub picture for caps of other parts mixes in
   where each part sat (DOST: two positions about 10 px apart, CHANGES 149).
   Hub from the cap picture (CHANGES 151): the hub's holes and bolts are visible round the cap, so the window can take
   the hub centre from the cap picture itself ("Hub from the cap picture", `--hub-from-cap`). Measured that way (study,
   holes by dark blobs) the 9 seated DOST caps of 13 and 17 Nov lie 0.9 - 3.5 px from the hub centre; candidate for
   production once confirmed with the real hub check on the laptop.
   **Since CHANGES 152 production takes the hub centre from the holes round the cap in the cap picture**
   (`vision.siemens.cap.seating.hub.source=cap`, offsets `...offset.cap.dost` 0.2,-0.1 / `.dostplus` -0.6,-5.3, max 5.0).
   The seating line reads `cap centre (x, y) to hub centre (x, y) d px <= 5.0 (hub from 4 cap holes (circle r .., spread
   .., gap .. deg), DOST offset ...)`; holes not found -> `the hub's 4 holes round the cap not found (...)` and NOT OK.
   Laptop: `DryRun_Cap_Hub_Distance_UI.py`, Hub source "cap holes" (the default), model and caps folder only - no hub
   picture. Send the lines of a shift; a seated cap NOT OK by `holes not found` or by a distance above 5 is the thing to
   watch. To go back: `...hub.source=hubcheck`.

## 11. Frontend languages (CHANGES 156)

On the Machine 2 PC, with the new exe:
1. The dist check of `runNuitka.bat` shows `OK: Internal\locale\<kn|ta|hi|te> - frontend language` for each (one line
   per language since CHANGES 485).
2. On the main screen choose ಕನ್ನಡ, தமிழ், हिन्दी in turn: tile titles, results, the instruction, the connection tiles,
   the menus and a notice change language; Kannada, Tamil and Devanagari letters are joined correctly (Nirmala UI) and
   no tile title is cut off. A dialog (e.g. Report) opens in the chosen language and its buttons work.
3. Close and restart the application: it starts in the language chosen last (`D:\AshokLeyland\MainProgram.dist\
   Internal\frontend_language.txt`). The login and mode screens stay English.
4. Run one component in Kannada (or Tamil / Hindi): the database row has `OK` / `Not OK` as before and the log is English.
5. A native speaker of each language reads the screen and the dialogs; wrong words go into the .po files
   (`Internal/locale/<kn|ta|hi|te>/LC_MESSAGES/frontend.po` in the repo, then `python test/i18n/update_frontend_catalogues.py
   --compile`, then a new build).
6. (CHANGES 157) In each language no instruction, connection message, tile title or tile hint is cut off; in Hindi the
   texts are one point smaller than the fit (`language.hindi.fontsize.adjustment=-1`), in the others at the fit.
   Since CHANGES 158: Kannada and Hindi two points smaller (`-2`); the QR code line has the same size in all four
   languages, with room for a 30-character code after "QR CODE :"; the creator line is larger than before.
   Since CHANGES 159: room for 40 characters; the QR code line keeps its start size through every change of language
   and every QR code. The console / log has a line `Frontend fonts (start, en, window W x H): QR n pt / w px, mode ...,
   creator ...` at start and one at each change of language: send these lines if a size looks wrong (a "(drawn n)"
   means Qt draws another size than the one set).
   Reported by Uddi on 2026-11-19: the dialogs show Kannada, Tamil and Hindi correctly.
7. (CHANGES 176) Start in Kannada (and change to Hindi and Tamil on the main screen): the frontend stays up - before
   176 the exe's frontend ended at once (exit code 3221226505, `ucrtbase.dll` 0xc0000409 in the Event Viewer, the
   supervisor restarting it every 10 s). The log has a few `Qt warning (qt.text.font.db): OpenType support missing for
   ...` lines, each once: harmless (Qt then draws the text in Nirmala UI). Any `Qt critical` / `Qt fatal` line: send it.

## 12. Exit: the DB server drains, MainProgram waits for it (CHANGES 157)

1. Exit normally: the MainProgram window prints `DB server drained fe2db.q after the stop command (x.x s)` - about 2 s.
2. Stop PostgreSQL (or make it unreachable), run one component to the end, then Exit: the line still says `drained`
   (within a few seconds), and `<basefolder>\Test|Production\FailedRecords\` holds the cycle's record as JSON
   (`_failureReason ... (after the stop command: written to disk without a retry)`), with its picture files.
3. `DB server did not report fe2db.q drained within 20.0 s` or `DB server not running at the stop` is the thing to report.
4. Any `[Configuration] ...` line in the log at start-up names a properties key that is missing or has a value of the
   wrong type: correct the properties file.

## 13. Split pin and washer check (CHANGES 307, 337; before: 162, 173)

The check of unpainted legs (since CHANGES 337 `Study_SplitPin_Steps_NoColour_v2`'s process and values - the side from the QR code since CHANGES 352, the head search of v2 - `vision.siemens.splitpinandwasher.*`),
on the first picture only. On / off: Machine Settings -> "Split Pin and Washer Check" (applies at once, the password
asked again; OFF at every start since CHANGES 370 - `frontend.splitpin.check.on.at.start`; not stored). The old properties key `skip.splitpin.and.washer.check` is gone.
Properties (CHANGES 337): the live `ApplicationConfiguration.properties` takes the split pin section of
`ApplicationConfiguration.Machine2.example.properties` - 32 new keys (`head.top.*`, `head.outline.*`), `red.min` renamed
`region.x.red.outside.min` (75), the 6 `headrule.side.*` / `headrule.paint.s.min` / `.v.min` keys gone. A missing key
falls back to the same value in the code and is named once in the log (`[Configuration] ...`).
On the laptop, `python utils/SyncSplitPinProperties.py` (CHANGES 338) rewrites that section in the three local files
(values tuned locally kept, new keys added, the old ones dropped; each file first copied to `.bak`).

1. On the laptop: `python test\machine2_dryrun\DryRun_SplitPin_Check_UI.py <folder of unpainted pictures> --auto`
   (the study's pictures of 30 Nov): every picture `STUDY identical`, `RESULT: PASS` - the production check gives what
   the study window's Run all gives; the window (without `--auto`) shows the picture the frontend gets: washer outline
   dark green, head oval dark blue, legs red over the plate washer only, line C - A and region X's boundary (the arc
   along the outline and its two lines, CHANGES 348). `DryRun_SplitPin_Switch.py`: `RESULT: PASS`.
2. On the machine: both legs bent round onto the washer -> OK; a leg left straight out over the plate washer -> NOT OK;
   no washer / no pin -> NOT OK. One log line per check: `CheckSplitPinAndWasher: OK|NOT OK in <s> (<model>, QR side <LH|RH|auto>) -
   holes ...; outline ...; inner ...; head ...; masks A / B / joined; regionX red <n> px in region X, <m> outside`.
3. The switch: Machine Settings -> untick "Split Pin and Washer Check" -> password -> the split pin tile's title reads
   "Split Pin & Washer (OFF)"; the next component's split pin step is OK at once (log `check skipped (switched off in
   Machine Settings)`, `Split pin and washer check switched OFF by <user>`), and its DB row has the remark
   "Split pin and washer check OFF (not run)". Tick it again -> the title without "(OFF)", the check runs. Restart the
   application -> ON.
4. Send the lines of a shift (and the pictures of any part judged wrongly). Known from the study: the head finder was
   tuned on RH hubs only - LH
   parts are the ones to watch.

## 14. Hub holes by YOLO + MobileSAM in the cap, bung and split pin checks (CHANGES 164, 168)

**Since CHANGES 169** the finder is `findHolesWithSAM` (wide annulus round the hub-check centre, candidate sets, the holes
by circle radius and smallest total mask area). On the laptop, before the build:
`python test\machine2_dryrun\DryRun_Hub_Holes_SAM.py --wrong-model` - every good picture FOUND (the other model never),
the check time per picture (aim: 0.7 - 0.8 s with the GPU), each gamma's sets (total mask area, circle r), and at the end
the area ranges of hole sets and bolt sets per model: set `vision.<model>.hubholes.holes.area.max` between them (all
three properties files, both prefixes), and the cap / bung / split pin offsets from the printed morphology - SAM means.
Steps 1 - 7 below describe the CHANGES 164 - 166 finder (now `sam_slow`).

On the laptop first (models with the YOLO weights), after `git pull`, **before building the exe**:
1. `python test\machine2_dryrun\DryRun_Hub_Holes_SAM.py --wrong-model` - every picture of the four sets: the holes
   found by SAM wherever the dark-blob finder found them, never the other model's; `RESULT: PASS`.
2. The end of its output prints, per check and model, the mean difference between the two finders' centres and the
   offset that keeps each check's target where it was (`vision.<model>.cap.seating.hub.distance.offset.cap`,
   `vision.<model>.bung.seating.hub.offset`, `vision.<model>.splitpinandwasher.hub.offset`). The values in the properties are
   still those measured with the dark-blob finder (no YOLO in the sandbox): replace them with the laptop's (all three properties
   files, both `allenbradley.` and `siemens.`), then run `DryRun_SplitPin_Check_UI.py --auto`,
   `DryRun_Bung_Hub_Holes.py`, `DryRun_Cap_Hub_Distance.py` and build. Note the sd it prints: the cap rule allows 5 px.
3. `python test\machine2_dryrun\DryRun_Hub_Holes_SAM.py --seed hubcheck` - the real hub check on the hub pictures as the
   seed (as in production); it prints SAM holes - hub check centre for kind holes (about 0) and bolts -> put the bolts
   value in `vision.<model>.hubholes.sam.seed.bolts.offset` (now -0.7,4.4 / -0.7,3.7; DOST from CHANGES 147, DOSTPLUS
   measured on the laptop, one hub picture whose hub check took the bolts).
4. Repeatability: two frames of the same part (e.g. split pin 113431189 / 113432153, or 113447333 / 113448348) should
   give SAM centres within about 1 px of each other.

On the Machine 2 PC with the new exe:
5. The cap seating line (`hub from 4 cap holes (circle r .., spread .., gap .. deg, sam)`), the bung seating line (`...
   deg (sam), DOST offset ...`) and the split pin line (`expectedFrom hub from 4 holes (...) r .. (sam), ...`) appear;
   a good part NOT OK with `the hub's N holes not found (annulus ... from the hub centre given (4 holes): gamma ...)` is
   the thing to report, with the picture.
6. Times: the cap, bung and split pin checks each run YOLO + MobileSAM on the annulus now (up to 6 gammas, first success
   wins); their check times must meet the targets of step 2 (1.5 s ideal, 2 s average).
8. (CHANGES 182) The centre now comes from the picture being checked: the cap / bung / split pin log lines say `seed this
   picture: 4 bolts (r .., spread .., gamma ..)` (or holes); `the hub check (given) ... (this picture: ...)` means pass 1
   found no set there and the cycle's hub check was used. Note the check times (one more pass per picture: about
   0.3 - 0.5 s each on the laptop is expected). `vision.siemens.hubholes.centre.source=hubcheck` goes back.
9. (CHANGES 183; switched off in 184, `refine.checks=none` - nothing to verify) Split pin only: its holes refined - the split pin log line says `refined (moved .. px; unrefined (..)
   r ..)`; the DOST circle radius should come in one mode (no r ~148 / ~149 split), the refine adds a few tenths of a
   second on the GPU. (The `SPLITPIN OFFSET <model>` line of `DryRun_SplitPin_Check_UI.py --auto` is gone since CHANGES
   307; the offset `vision.siemens.<model>.splitpinandwasher.hub.offset` comes from `DryRun_Hub_Holes_SAM.py`, step 2.)
   `vision.siemens.hubholes.refine.checks=` (empty) goes back.
7. To go back: `vision.siemens.hubholes.method=morphology` (with the offsets of CHANGES 152, 153, 163:
   cap 0.2,-0.1 / -0.6,-5.3; bung 4.9,-13.7 / 4.2,-16.0; split pin 1.8,1.6).

## 15. Start-up: backup beside the login, launcher polling every 2 s (CHANGES 174)
1. Copy the new `Start-Hub-And-Disc-application - Production.vbs` into `shell:startup` (it is not inside the exe).
2. Cold start. In the MainProgram console / log: "Backing up database in the background..." before the mode dialog,
   then "Database backup at start-up done in N s" - usually while the mode or login dialog is open.
3. If the login was quicker than the backup: "Waited N s for the database backup before starting the DB server" -
   the camera, QR, IO, frontend and heartbeat servers are already up then; only the DB server waits.
4. Report N (the backup time) and the waited seconds; with the launcher log, they say where the start-up time goes.

## 16. Start-up check of the model files (CHANGES 175)
1. Normal start: the MainProgram console shows "Model files present: 2 of 2 under <exe folder>/models" first.
2. On the laptop (no `models` folder inside `MainProgram.dist`) or with `models` renamed on the plant PC: the console lists
   the missing files, a red message "The models directory is missing or incomplete ..." is on the screen for 5 s, then
   MainProgram exits; no server process is started (no camera-server restarts). Rename `models` back afterwards.

## 17. Camera reboot from Machine Settings (CHANGES 177)
1. Between components (QR code awaited): Machine Settings -> password -> Reboot Camera -> the password again (the
   prompt names the camera's IP and says entering it is the final confirmation). "The camera is rebooting ..." shown;
   the frontend log has "Camera reboot asked by <user> from Machine Settings: Camera reboot: accepted by ...".
2. The camera tile shows the camera down and then back; the camera server log shows its reconnect; note the minutes until
   the picture is back. The next component's vision checks pass.
3. Wrong password -> "Wrong password: the camera was not rebooted", nothing sent. During a cycle -> the button says
   "A component is in the cycle ..." and nothing is asked or sent.
4. Should the camera refuse (HTTP 401 / 403): the reason is shown; check `vision.siemens.camera.uid` / `.pwd` and that
   the camera user may reboot (Hikvision: Configuration -> User Management, the admin user can).

## 18. DOSTPLUS bung on the hub centre (CHANGES 220)
Before the build: the live `ApplicationConfiguration.properties` and the build copies must hold the 8
`vision.siemens.dostplus.bung.method` / `.hubcentre.*` keys (`method=hubcentre`); without them DOSTPLUS runs the old
way and a `[Configuration]` line names the missing keys.
1. Laptop: `DryRun_Bung_Check_UI.py` on the good / bad DOSTPLUS pictures in `OK` / `NOT_OK` subfolders: the
   "SUMMARY (production)" line should give every picture as labelled (the study's verdicts of 27 Nov); the TIMES lines
   give the check times (targets 1.5 s / 2 s average).
2. Plant, DOSTPLUS parts: `[CheckBung]` / `[CheckNoCapBung]` summary lines with `hub (...) r ... (sam); holes centre ...
   dx ... dy ... region e ...` and the deciding stage; a bung whose hub holes are not found: "the hub's holes not
   found ..., bung not checked" (NOT OK). Picture: hub-hole circle, yellow oval and orange region round the hub
   centre, top face green / red, no text.
3. Send the summary lines of a shift (good and NOT OK) for a check of the limits.
4. DOST parts: lines as before (unchanged).

## 19. Camera to preset 1 at READ_QR_CODE (CHANGES 354)
1. Laptop, with the camera reachable: `python camera/CameraPreset.py --list` (the camera's presets: 1 must be the
   position the vision checks were set on), then `python camera/CameraPreset.py --preset 2` and
   `python camera/CameraPreset.py` (back to 1): the camera moves, "accepted" each time.
2. Plant: move the camera to preset 2 (the earlier script); start the application -> the camera goes to preset 1; the
   log has "Camera preset 1: accepted by http://192.168.250.64/ISAPI/PTZCtrl/channels/1/presets/1/goto (OK)".
3. Move it to preset 2 again during a cycle; finish (or abort) the cycle -> the camera goes back to preset 1 as the
   machine waits for the next QR code; the same line in the log. Note how long the move takes against the time to
   the first vision check.
4. Camera off the network: the cycle carries on as before, a "no answer" line after 5 s, nothing held up.

## 20. Cap check: hub holes first, circles on the cap's place (CHANGES 358)
1. Laptop: `DryRun_Cap_Check.py` and `DryRun_Cap_Check_UI.py` on the 3 Dec cap pictures - each `CheckCap summary` line
   ends "circles at (x, y) from hub holes (...) + the cap's offset"; verdicts as before.
2. Watch the brass "cap centre to bore centre" values against before: the bore circle can jump between two edges
   (r ~116 and ~110) when the unwrap centre moves by 2 - 4 px (found in the sandbox) - a seated brass cap read 9.6 px
   instead of 1.9 with the centre 4 px low.
3. Plant: a shift's cap lines; any "the hub's holes not found ... circles on vision.cap.center" warning.

## 21. DOST cap check as the study (CHANGES 362)
1. Laptop: `python test/machine2_dryrun/DryRun_Cap_Holes_Start.py` (13/13) and `DryRun_Cap_Production_Path.py` (YOLO +
   MobileSAM holes, the hub check's centre from the real checkHub()): the seated DOST caps OK - DOST_cap_01 read
   w_opp_max 15.5 > 15 with the sandbox's dark-blob holes; the log line shows its value with the SAM holes.
2. Laptop: `Study_Cap_Annulus_UI.py` on the 3 Dec / 13 Nov folders - the window starts with production's rule (islands
   off, width_max 65, p90 55, w_opp_max 15, width_min / mean 0.70, stage 2 off); its verdicts are the cap check's.
3. Plant: the cap seating lines of a shift - "search from the hub check ..." in each, no "no hub centre from this
   cycle's hub check" warnings, any DOST "holes not found" NOT OK; the cap check's time (one checkHub()-steps pass fewer).

## 22. Bung checks: DOSTPLUS rule outside, annulus last step, new picture (CHANGES 368)
1. Laptop: `DryRun_Bung_Check_UI.py` (both boxes ON = the properties) on the labelled 3 Dec / 13 Nov folders: DOST and
   DOSTPLUS verdicts as in CHANGES 367 (DOST 12 / 12 good OK, 23 / 23 bad NOT OK; DOSTPLUS 21 / 24 good OK - the 3 "no
   hole pattern" -, 28 / 28 bad NOT OK); TIMES lines: the "annulus" step's time and the check's total against 1.5 s / 2 s.
2. Plant: the result picture on the frontend for both bung checks - hub-hole circle blue, reference oval yellow, the bung's
   holes green with red centres, the annulus green / red (red marks where broken); no text.
3. Plant: `[CheckBung] Annulus: ...` / `[CheckNoCapBung] Annulus: ...` lines of a shift; DOSTPLUS seating lines say
   "rule outside"; no `[Configuration]` lines for the new keys.

## 23. DOST bung: disc on the hub-check centre, breach check instead of the annulus (CHANGES 372)
1. Laptop: `DryRun_Bung_Check_UI.py` on DOST folders (good and bad, the 5 Dec and 3 Dec pictures): BREACH lines and the
   bung_breach csv - good bungs OK, the tilted 3 Dec bung (749326) NOT OK; the "breach" time in the TIMES lines against
   1.5 s / 2 s (YOLO runs here, unlike the sandbox).
2. Plant: `[CheckNoCapBung] Disc: ...` (from checkHub() of this cycle) and `Breach: ...` lines of a shift; the picture: the
   bung's outline green / red, no annulus.

## 24. Breach check on the circle 5 px inside, DOSTPLUS too, annulus off (CHANGES 373)
1. Laptop: `DryRun_Bung_Check_UI.py` on labelled DOST and DOSTPLUS folders (13 Nov, 3 Dec, 5 Dec): BREACH lines and the
   bung_breach csv as labelled - in particular the bad DOSTPLUS bungs that only the annulus caught (3 Dec 858141, 693850)
   and C15 / C03 (13 Nov); breach times in TIMES.
2. Plant: `Breach:` lines for both models ("judged at r ..."), no `Annulus:` lines.

## Results

| Step | Date | Exe build | Result | Notes |
|---|---|---|---|---|
| 1 Worker in the exe | 2026-11-15 | | Passed | Reported by Uddi: the worker runs inside the exe |
| 2a Check times (largest per check) | 2026-11-15 | | Passed | Reported by Uddi: response times fast (per-check times not recorded). Judged then against the 12 s timeout; the targets since 2026-11-27 are 1.5 s / 2 s average: re-check with the per-check times |
| 3 Restart: camera / QR / IO / DB / frontend / heartbeat / logging | | | | |
| 3 Camera server killed during a cycle (state taken back) | | | | |
| 3 Frontend killed during a cycle | | | | |
| 5 Real QR codes | | | | |
| 6 Knuckle frame (shift, scale, check time; wrong part NOT OK) | | | | |
| 7 State sync after a few weeks (MISMATCH / GAP lines, cycles in sync) | | | | |
| 8 Picture clean-up lines; invalid QR notice + siren; MainProgram lines in the log; DB retry | | | | |
| 9 Bung: rotation dry run and Bung_Check_UI on the laptop; failing bungs now OK; [Bung] lines; check time | | | | |
| 10 Cap seating: seated brass / silver OK; tilted and pushed-aside silver NOT OK; seating lines; check time; hub-centre distance lines (CHANGES 143) | | | | |
| 11 Frontend languages: dist check; the five languages (Telugu: step 41) on screen and in a dialog; restart keeps the choice; DB row and log English; native-speaker review (CHANGES 156) | 2026-11-19 | | Dialogs: passed | Reported by Uddi: the dialogs come out correctly in the Indic scripts; the rest not reported yet |
| 12 Exit: drained line; with PostgreSQL down the record in FailedRecords; no `[Configuration]` lines (CHANGES 157) | | | | |
| 13 Split pin and washer (CHANGES 307, unpainted legs): laptop `--auto` on the 30 Nov pictures every picture as the study; legs bent round OK, a leg out over the plate washer NOT OK, no washer / pin NOT OK; the Machine Settings switch ("(OFF)", remark in the DB row, ON after a restart); log lines of a shift | | | | |
| 14 Hub holes by YOLO + MobileSAM: laptop dry run PASS and its offsets put in the properties; repeatability; seating / split pin lines with (sam); check times (CHANGES 164) | 2026-11-19 | | Laptop: found on every good picture, other model never; offsets set (CHANGES 165) | Reported by Uddi: `--wrong-model` 161 compared, 7 not found (6 bad bungs, 1 NOT OK split pin); `--seed hubcheck` 10/10. Re-run after 165: every good picture found, the other model never; DOST centres still in two modes -> per-hole refinement (CHANGES 166). CHANGES 166 refinement superseded: Uddi found the thin-annulus finder slow and wrong (2026-11-20) -> new finder (CHANGES 169); laptop run of 2026-11-20 with it (Uddi): 163 pictures, 0.5 - 0.7 s each (3 - 4 s when not found), every good picture found, the other model never; cutoffs and offsets set (CHANGES 170). Plant not yet |
| 15 Start-up: backup in the background, its time; any wait before the DB server; launcher polling every 2 s (CHANGES 174) | | | | |
| 16 Model files: present line at start; missing -> message 5 s, exit, nothing started (CHANGES 175) | | | | |
| 17 Camera reboot from Machine Settings: accepted line, minutes until the picture is back, reconnect, next cycle OK; wrong password / during a cycle nothing sent (CHANGES 177) | | | | |
| 18 DOSTPLUS bung on the hub centre: keys in the properties; laptop SUMMARY (production) as labelled, check times; plant summary lines of a shift (CHANGES 220) | | | | Study runs on the laptop of 26 / 27 Nov (Uddi): 9 good / 5 bad DOSTPLUS pictures as labelled with the frozen limits (CHANGES 216 - 219) |
| 19 Camera to preset 1 at READ_QR_CODE: --list / --preset on the laptop, preset 1 at start and after every cycle / abort, accepted lines, camera off -> no hold-up (CHANGES 354) | | | | |
| 20 Cap check: holes first (circles from hub holes in the summary lines), brass cap-to-bore values as before, no holes-not-found warnings (CHANGES 358) | | | | |
| 21 DOST cap as the study: search from the hub check's centre, the window's rule; seated caps OK (DOST_cap_01), study = production, check times (CHANGES 362) | | | | |
| 22 Bung checks: DOSTPLUS rule outside, annulus last step (both models), new picture; window verdicts as CHANGES 367, check times (CHANGES 368) | | | | |
| 23 DOST bung: disc on checkHub()'s centre, breach check (YOLO + MobileSAM bung mask inside the hub-hole circle E/S/W) instead of the annulus; laptop verdicts, check times (CHANGES 372) | | | | |
| 24 Breach check on the circle inside the hub-hole circle (`breach.circle.inset`, 3 px since CHANGES 375), DOSTPLUS too (east / west / south only since CHANGES 374), annulus call commented out; laptop verdicts as labelled, check times (CHANGES 373) | | | | |
| 25 Silver cap seating: annulus mask closed (`dost.cap.annulus.close.kernel` 25), widths from the hole circle to the inner ellipse (`widths.from=ellipse`); laptop `DryRun_Cap_Seating_UI.py` on good and tilted caps, check times; plant: the cap seating lines of a shift ("closed with a 25 px kernel; widths from the ellipse") (CHANGES 381) | | | | |
| 26 Silver cap face check after SEATED (`dost.cap.face.check`): laptop `DryRun_Cap_Seating_UI.py` with Face check on, good and tilted caps - mask counts ("(yolo)" in the FACE lines), face beyond the rim per side, verdicts as labelled, the extra time per check; plant: "face check:" in the cap seating lines (CHANGES 382) | | | | |
| 27 Cap steps window (`DryRun_Cap_Steps_UI.py`): on the laptop, the face-check failures stepped through - which step goes wrong (masks kept / dropped and why, face and cap, rim walk, dropped rim points, circles); no plant run (CHANGES 385) | | | | |
| 33 Test each Vision Check: password, ready, each check in order, refusals, cycle undisturbed, server gone on close (CHANGES 416, 417) | Plant 8 Dec 08:02: ready in 8 s; knuckle 1.11 s, hub OK 1.06 s, top bearing 0.75 s; close: server ended by itself in 0.5 s (exit 0), worker pid ended, nothing left over. Not yet: the other checks, refusals, a cycle meanwhile |
| 11.7 Frontend in Kannada / Hindi / Tamil in the exe: stays up; `Qt warning` lines once each (CHANGES 176) | 2026-11-20 | before 176 | Cause confirmed | Reported by Uddi: the old exe started with `QT_LOGGING_RULES=*=false` did not crash and switched through all four languages. The new exe (handler) still to be run |

## Step 29 - Knuckle lower arm (CHANGES 405)

On the laptop: `python test\machine2_dryrun\DryRun_Knuckle_Arm_UI.py` on `test\machine2_dryrun\knuckle_images` and on the 7 Dec 14:00 - 14:03 knuckle pictures: every side as labelled (RHS for the plant pictures), the right arm's mask on the arm only (green), check times. On the plant: the `CheckKnuckle:` lines of a shift - no "lower arm not found" on a knuckle resting on the back rest.

## Step 30 - OK sound from wavs/ok_sound.wav (CHANGES 409)

On the plant PC after the new exe: `D:\AshokLeyland\MainProgram.dist\wavs\ok_sound.wav` present (the build checks `wavs\`);
every vision check passed gives the short scanner beep (about 0.15 s heard, 0.64 s file - since CHANGES 476 about 0.3 s
heard, 0.79 s file; since CHANGES 477 a steady 990 Hz tone of about 1 s, 1.62 s file; the earlier files kept as
`ok_sound_790ms_lengthened.wav` / `ok_sound_636ms_original.wav`), a skipped split pin check none;
no "OK sound file missing" line in the log. `camera.ok.sound=False` in the properties -> no OK sound.

## Step 31 - "System is ready" and "Choose Test or Production" (CHANGES 410)

On the plant PC after the new exe: "Choose Test or Production" (a voice, 1.5 s) as the mode dialog comes up; "System is
ready" 5 - 7 s after every lamp is green at start (log: "All connections green for 5 s - 'System is ready'"). During a
shift: a server killed (or the camera unplugged) -> its lamp red, the siren, "Connections not all green" in the log; once it
is back and every lamp green, "System is ready" again. A single missed heartbeat (lamp stays green) -> nothing.

## Step 33 - Test each Vision Check (CHANGES 416)

Machine Settings -> Test each Vision Check, password costheta@123 (wrong -> "Wrong password", not opened). The window
reports "ready; camera connected" (first start loads the models: up to a minute or two). Choose the component, then in
order: Knuckle, Hub and bottom bearing, Top bearing, Nut and plate washer, the bungs, split pin, cap - each "Take Picture
and Check Image" gives OK / NOT OK, the picture and its time (against 1.5 s / 2 s). Top bearing / nut / cap before what
they need -> "run first: ...", no picture. A cycle running meanwhile is not disturbed (no picture, result or sound of the
test reaches it). Close the window (also once while it is still starting): the log has "[VisionTest] stopped (pid N): camera stream closed,
vision check worker pid M ended" and "Vision test camera server pid N ended by itself in x s (exit code 0); its processes
ended: ..." - no "terminated", "killed" or "LEFT OVER" (CHANGES 417); Task Manager shows no extra MainProgram.exe.

## Step 32 - Bypass tiles at the QR code (CHANGES 411)

With "Bypass Component Press and Second Tightening" on for a model: scan a component of that model - the 4 tiles (Bung -
Comp Press, Component Press, Remove bung, Tightening Torque 2) go dark grey with no text and "Bypassed" below as soon as
the QR code is shown, before the knuckle picture; the frontend log has "Bypass tiles shown for <QR>: machine settings
(database)". A component of a model not bypassed: the 4 tiles stay waiting. If the PLC cannot be told to bypass ("Bypass
not possible ... full run" notice), the tiles go back to waiting at the knuckle OK ("Bypass tiles cleared").
Since CHANGES 476 the 4 tiles are not shown at all for a bypassed component: the other 10 fill the grid in 2 rows of 5
(knuckle, hub, top bearing, nut, Torque 1 / split pin, cap, bung, cap press, free rotation); the next component not
bypassed gets all 14 back in 2 rows of 7.

## Step 34 - Split pin check v5 in production (CHANGES 459)

On the laptop first (PowerShell, from the repo):
`python test\machine2_dryrun\DryRun_SplitPin_Check_UI.py test\machine2_dryrun\splitpin_images_30nov --auto --side RH`
-> every picture "STUDY identical", RESULT: PASS (production = study v5 stage by stage, the masks of each gamma included);
the same with `--side auto` and on a folder of labelled good / bad pictures; the verdicts as v5's window.

On the plant PC with the new exe (both machines; Machine 2 first):
- the worker's start: "PyTorch capped at 90% of the GPU's ... GB (... GB; models.gpu.memory.fraction 0.9, at least 0.8 GB left free)" (CHANGES 471), "3 model sets (MobileSAM +
  YOLO) on cuda in ... s", "split pin model sets warmed up in ... s"; the worker still ready well inside its start-up time;
- every split pin check: the verdict line with method v5 and the values, and the `CheckSplitPinAndWasher (v5) time:` line -
  the times against 1.5 s ideal / 2 s average; no "GPU out of memory" line; the other checks' times as before;
- parallel against sequential on the RTX 5060 Ti: `vision.siemens.splitpinandwasher.v5.parallel=False` for part of a shift
  (restart after the change), the time lines compared;
- good split pins OK, legs not bent round / no pin NOT OK; the picture: washer outline dark green, the head's mask painted
  green (a fallback head: its oval's outline green; CHANGES 467), legs green on an OK picture / red on a NOT OK one,
  region X's boundary green / red, no values on it;
- Machine Settings -> Test each Vision Check: the split pin test before the hub test -> "run first: Hub and bottom bearing
  with an OK result (its hub centre is needed)"; after the hub test OK it runs.

## Step 35 - Gamma batches in the hub-hole search and the bung checks (CHANGES 460)

On the laptop first (PowerShell, from the repo):
`python test\machine2_dryrun\DryRun_Gamma_Batches.py` -> every line SAME, RESULT PASS (each bung picture through both bung
checks and each cap picture's hub-hole search, one gamma after another against three at a time); the two time columns
and the asked / from cache / computed counts (one computed search per kind and picture). `--masks` first for a quick check.

On the plant PC with the new exe (Machine 2 first): cap, bung and split pin verdicts as before on a shift; the
`CheckBung` / `CheckNoCapBung` / cap check times against 1.5 s / 2 s and against the shift before; no "GPU out of memory"
line; `vision.siemens.hubholes.gammas.parallel=False` and `vision.siemens.bung.gammas.parallel=False` for part of a shift
(restart) to compare times.

## Step 36 - Bung check combined (CHANGES 461 - 465)

On the laptop first (PowerShell, from the repo):
`python test\machine2_dryrun\DryRun_Bung_Check_Combined_UI.py <labelled folder>` - Run all with "Compare with old": the new
and the old verdicts against the OK / NOT_OK labels, the pictures where they differ, the times (target 1.5 s ideal / 2 s
average), the hub's holes found; the masks of each gamma in the middle panel. The labelled DOST and DOSTPLUS folders of
13 Nov, 3 Dec and 5 Dec, the tilted 3 Dec bung and the bad DOSTPLUS bungs (858141, 693850, C15, C03) in particular.

On the plant PC with the new exe, only once the laptop verdicts are right: cap-press bung verdicts of a shift, the
`[BungHoles]` and `[CheckBung] summary ... (combined check, x s)` lines; `vision.siemens.bung.check.method=old` (restart)
goes back to the check before 461.

CHANGES 463: Run all twice with "Compare with old" off - "Gamma 2 alone first" on and off - and compare the step 1 times
(segmentation) and the verdicts (must be the same); the text box's times line and the `[CheckBung] Breach times:` lines
show where the breach step's time goes (set_image, YOLO, boxes, grid, rest). "Batched masks (v5)" on (CHANGES 464:
the faster with gamma 2 alone first).

CHANGES 465: the component press (state 13) runs the same combined check. Laptop: the window's "Press" box set to
"component" (or `--press component`), Run all with "Compare with old" on the labelled DOST / DOSTPLUS folders - verdicts
and times as the cap press. Plant: the `[CheckNoCapBung] summary ... (combined check, x s)` lines of a shift;
`vision.siemens.bung.check.method=old` (restart) takes both presses back to the checks before 461.

## Step 37 - Station 2 tightening / hub rotation speeds and changeover torque (CHANGES 474)

On the laptop (PowerShell, from the repo): `python test\machine2_dryrun\DryRun_IOServer_Fault_Scenarios.py` (P1 - P4)
and `python test\machine2_dryrun\DryRun_DBServer_And_Persistence.py` (section 9) - every check PASS.

On the plant PC with the new exe:
1. Since CHANGES 482 the five have addresses (DB101,LR192 / LR254 since CHANGES 487 - LREAL in the PLC - / R262 / R266 /
   R270); on the HMI the initial speed reads 30 (not 4 294 967 296), the final 1.0: no "Optional tag ... not
   written" line for them. At the first start with this exe the log has "Machine settings for DOST / DOSTPLUS ...:
   final_tightening_speed 20 -> 1, torque_for_speed_changeover 3 -> 1.5 (outside the ranges of the properties file)".
2. Machine Settings (DOST, then DOSTPLUS): the five fields show 30.00 / 1.00 / 60.00 / 60.00 / 1.50 with the ranges
   15 - 30, 0.1 - 1.5, 30 - 120, 30 - 120, 0.1 - 2 in their labels; out-of-range values, a final
   tightening speed not below the initial one, a changeover torque not below Torque 1 are refused with a message; a valid
   change is saved and shown again on reopening.
3. The five addresses are in `IOServerProperties.yaml` (the two tightening speeds LReal, the other three Real in the PLC; the file is
   `MainProgram.dist\costhetaio\siemens\IOServerProperties.yaml`): the "Wrote cycle settings to PLC for ..." line lists the five tags with the
   model's values; the PLC (TIA watch table) holds them before QRCodeCheckOK; the nut runner and hub change speed at the
   changeover torque in the first tightening.
4. The component's record (CSV export / web service): the five `setting_*` columns hold the values written.

## Step 38 - PLC alarms (CHANGES 483; the CHANGES 475 tag tables replaced)

On the laptop: `python test\machine2_dryrun\DryRun_PLC_Alarms.py` - RESULT 51/51; scenario Q of the fault scenarios
(`$env:COSTHETA_DRYRUN_SCENARIOS="Q"`) - 8/8 (CHANGES 494).

On the plant PC with the new exe (the tables are made and the points seeded at start-up):
1. Alarms -> Alarm Definitions as an Operator: disabled; as an Administrator / Supervisor: the machine settings
   password, then 48 rows (25 alarms, 23 empty = reserve), grouped by fault family (Cap Pressing Unit first, reserve
   last), then by address; the descriptions of CHANGES 494 (e.g. "Emergency Pressed in Push Button Station ..."). Change
   the description of one, reopen: kept.
2. Raise an alarm on the machine (e.g. press an emergency button): within about 1 - 2 s (the bit read every 1 s, CHANGES 496) the notice area right of the QR code
   flashes "PLC alarm: Emergency Pressed in ..."; with two alarms, "PLC alarm 1/2: ..." and "2/2: ..." at once, a line
   each (CHANGES 495). Worst case to the screen about 2.5 s: the bit read every 1 s, the frontend's alarm worker every
   0.5 s, the notices every 1 s.
   IOServer log "PLC alarm raised: DB600,X1.0 ..."; frontend log "PLC alarm raised: ...". CHANGES 494: with the alarm
   still raised, raise a second (e.g. the light curtain) - within ~1 - 2 s both are shown at once, a line each ("PLC alarm
   1/2", "2/2"; CHANGES 495 - the area scrolls when they do not fit; View Alarms shows the open ones in red) and
   the IOServer logs "PLC alarm points changed (alarm still raised): now ...; new ..."; clear one - it leaves the
   notices, its View Alarms row dismissed then. The notice area is a quarter of the top row (mode 30 %, QR code 35 %,
   language 10 %), the same width with and without a notice; a long list scrolls (the font stays, CHANGES 495).
3. Dismiss it on the HMI: the notice goes; "PLC alarm dismissed" in both logs. Alarms -> View Alarms: the row with both
   times and the minutes; Statistics: per alarm / per fault family, the counts and the mean / median minutes.
4. Close the frontend while an alarm is raised: View Alarms after the restart shows it dismissed at the closing time; if
   the alarm is still raised, it is shown and recorded again - the new row starting at the closing time (CHANGES 497).
4a. CHANGES 498: switch the PC off (or end MainProgram in Task Manager) while an alarm is raised; at the next start
   the console shows "1 PLC alarm(s) left open by the previous run dismissed in ashok_leyland_..." and View Alarms has
   the row dismissed at that start; an alarm still raised then is recorded as a new row. IOServer log: "PLC alarm points
   read from the database: 48" at start.
4c. CHANGES 499 (with an alarm raised): in a Windows terminal `wsl -d Ubuntu-22.04 -u root systemctl stop redis-server`.
   Within about 10 s the heartbeat log has "Redis not answering (2 checks in a row): started it in WSL ... -> exit 0",
   Redis is back, the siren stops; the IOServer log has "Redis restarted: PLC alarm state sent again (raised: ...)" and
   the alarm is still on the screen. Then `wsl --shutdown` (WSL itself down): the same within about 10 - 20 s (the
   distro starting). Not checked yet: that `wsl.exe -u root` works from MainProgram's user without a prompt.
4b. CHANGES 497: with an alarm raised, end the IOServer in Task Manager (the supervisor restarts it) and dismiss the alarm
   on the HMI before it is back: the notice goes when the IOServer is back and the row is dismissed (before 497 it stayed).
5. TIA: `M300.2` (CHANGES 492) and the DB600 bits as the IOServer reads them (the bits are read as bytes DB600,B0 - B5).

## Step 39 - Bypass grid, PLC alarm notice, longer OK beep (CHANGES 476)

1. A component of a model with "Bypass Component Press and Second Tightening": 10 tiles in 2 rows of 5 from the QR code
   on, the pictures and results in them as usual; the next component of a model without it: 14 tiles in 2 rows of 7.
   If the IOServer runs the full cycle after all (bypass tag not on the PLC), the grid goes back to 14 at the knuckle OK.
   Since CHANGES 480 the 10-tile grid is the default screen (start, waiting for a QR code, after every cycle): a model
   with the bypass stays at 10; a model without it goes to 14 as soon as its QR code is in ("Bypass tiles cleared for
   <QR>: machine settings (database): full run" in the frontend log); the tile fonts are the same in both grids.
2. The OK beep (`wavs\ok_sound.wav`; since CHANGES 477 the 1.62 s 990 Hz beep, its 0.29 s lead-in silence giving a
   sleeping audio device time to wake): heard clearly after every passed check at the station, also after a long pause.
3. The PLC alarm notice: built in CHANGES 483 - checked in step 38.

## Step 40 - Position Camera (CHANGES 481)

1. Machine Settings -> Position Camera -> Move to Preset 2 while the screen waits for a QR code: the password
   (`machine.settings.password`), then the camera moves to preset 2; the message says it goes back to preset 1 at the next
   QR code; frontend log "Position Camera: preset 2 asked by <user>" and "Position Camera: Camera preset 2: accepted by ...".
2. The same during a cycle: refused ("only while the machine waits for a QR code"), nothing moves; a wrong password:
   refused, nothing moves.
3. Scan the next QR code: the camera goes back to preset 1 before the knuckle picture (log "QR code read with the camera
   off the cycle's preset - sending it to preset 1" and "Camera back to the cycle's preset at the QR code: ... accepted").
   Watch that the knuckle picture is taken at preset 1 (the camera's move takes about a second or two).
4. Move to Preset 1 from the menu: no move at the next QR code. Camera switched off: an error message, nothing held up.

## Step 41 - Telugu (CHANGES 485)

On the plant PC with the new exe:
1. The `runNuitka.bat` dist check lists `OK: Internal\locale\te - frontend language`.
2. The dropdown has తెలుగు last (its tooltip "English / ಕನ್ನಡ / தமிழ் / हिन्दी / తెలుగు"); choose it: tile titles, results, the
   instruction, the connection tiles, the menus, a notice and a dialog (e.g. Machine Settings) in Telugu; the letters
   joined correctly (Nirmala UI covers Telugu) and nothing cut off; the log line `Frontend fonts (language changed, te ...)`
   - send it with a photo of the screen: the Telugu size adjustment (`language.telugu.fontsize.adjustment`, -2 as
   Kannada) was set in the sandbox with Noto Sans Telugu, not Nirmala UI.
3. Restart: it starts in Telugu. One component run in Telugu: the database row and the log English.
4. A native Telugu speaker reads the screen and the dialogs (the translations are drafts, like the other three); wrong
   words go into `Internal/locale/te/LC_MESSAGES/frontend.po`, then `python test/i18n/update_frontend_catalogues.py
   --compile` and a new build.

## Step 42 - DOSTPLUS to a silver cap (CHANGES 493 / 500) - only when the switchover happens

Not to be done with `DOSTPLUS.CapColour=silver` alone: the silver seating limits (annulus, face check) are DOST's for
every model and `vision.siemens.dostplus.cap.silver.*` are copies of DOST's values (checklist in CLAUDE.md / LLD /
`CheckCap.checkCap`). In order:
1. Cap pictures of seated and of tilted silver-capped DOSTPLUS parts from the machine (`Cap/` trial pictures), labelled.
2. Laptop: `python test\machine2_dryrun\DryRun_Cap_Seating_UI.py --model DOSTPLUS` (and `DryRun_Cap_Steps_UI.py --model
   DOSTPLUS` for the failures): 5 holes found on every picture; seated -> OK, tilted -> NOT OK with DOST's limits; the csv
   (`cap_seating_results/`, column `model`) and the check times.
3. Laptop, `DOSTPLUS.CapColour=silver` in its properties: `DryRun_Hub_Holes_SAM.py` on the seated pictures - the
   suggested `vision.siemens.dostplus.cap.silver.seating.hub.distance.offset.cap`.
4. If 2 shows DOST's limits do not fit DOSTPLUS: per-model annulus / face keys are built first (a vision logic change).
5. Then `DOSTPLUS.CapColour=silver` and the measured values in the properties file, uploaded to the PC; a shift's
   `CheckCap summary: ... model DOSTPLUS, cap silver expected ...` lines with their seating reasons sent back.

## Step 43 - DOSTPLUS to the 4-hole bung (CHANGES 501, 502) - only when the switchover happens

The new DOSTPLUS bung is DOST's 4-hole bung (Ashok Leyland standardising); a hard switch. The switch itself is
`DOSTPLUS.NoOfHolesInBung=4`, which also puts DOSTPLUS's 4-hole seating values in force
(`vision.<vendor>.dostplus.bung.4.seating.face.prompt` / `.4.seating.reference.oval` / `.4.hubcentre.outside.max`, CHANGES
502) - starting values, not measured on DOSTPLUS's hub, so they are checked first (checklist in CLAUDE.md / LLD). In order:
1. Pictures of seated and of tilted 4-hole bungs on DOSTPLUS parts at both presses (`NoCapBung` / bung trial
   pictures), labelled.
2. Laptop, `DOSTPLUS.NoOfHolesInBung=4` in its properties: `python test\machine2_dryrun\DryRun_Bung_Check_Combined_UI.py
   <folder> --model DOSTPLUS --press cap` (and `--press component`): the 4 holes found as a square on every picture;
   seated -> OK, tilted -> NOT OK; with `seating.face.prompt` centre and points; the outside shares against 0.14; times.
3. The `.4.` values corrected where they do not fit (face prompt, reference oval, outside.max) and
   `DOSTPLUS.NoOfHolesInBung=4` into the properties file together, uploaded to the PC; a shift's `[CheckBung]` / `[CheckNoCapBung]` lines for DOSTPLUS sent back.
