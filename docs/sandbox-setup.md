# Setting up Claude's sandbox for AshokLeyland Machine 2

Instructions from Claude to Claude: how to set up a fresh Linux sandbox (claude.ai / Claude Code cloud session) so that
the repository, every dry run, the frontend under a virtual display, the PostgreSQL / Redis tests, the vision checks with
MobileSAM, the documentation tools and the sound / voice tools all work. Written and tested on 2026-12-07 (CHANGES 414)
on Ubuntu 24.04.5, 2 CPUs, 7 GB RAM, no GPU, Python 3.13.18 (`/usr/local/bin/python3`) and 3.12.3 (`/usr/bin/python3.12`),
Node 22, PostgreSQL 16, Redis 7.0.

Read `CLAUDE.md` first (rules, configuration, open items), then this file. Do the steps in order. Every command is for the
sandbox's bash, from `/home/claude/ashokleyland_machine2` unless it says otherwise. Steps that cannot be done in the
sandbox are listed in section 12 - say so rather than guess.

---

## 0. What runs where (so the setup makes sense)

| Thing | Laptop (Uddi) | Machine 2 PC | Sandbox (this file) |
|---|---|---|---|
| Git repo | `C:\PythonProjects\AshokLeyland_Machine2`, PyCharm, `.venv` | none - only `D:\AshokLeyland\MainProgram.dist` | `/home/claude/ashokleyland_machine2` |
| Python | 3.12 (`.venv`), torch + CUDA | the Nuitka exe | 3.12 for everything (Tk, PySide6, torch, MobileSAM); 3.13 for quick scripts |
| Redis | WSL Ubuntu, localhost:6379 | WSL Ubuntu-22.04 | `redis-server` on localhost:6379 |
| PostgreSQL | 15 on Windows, postgres / postgres for the tests | on the PC | 16, postgres / postgres |
| Display | Windows | Windows | Xvfb (`xvfb-run`) |
| Models (`models/`, ~5.8 GB) | yes (MobileSAM + YOLO ObjectAwareModel) | yes | MobileSAM weights only - **no YOLO weights** |
| Shell for commands given to Uddi | **PowerShell 5.1** (he pastes there) | - | bash |

Commands written for Uddi must be **PowerShell**, not cmd (`%t`, `2>nul`, `for ... do` fail there - 2026-12-07). Never
show the `(.venv) PS C:\...>` prompt inside a command block: he pastes it and PowerShell tries to run it.

---

## 1. The repository

1. Attach it (only way to get git access; do not pre-check with curl / gh):
   `mcp__claude-code-remote__add_repo` with `owner=UBags`, `repo=AshokLeyland_Machine2`, `access=push`
   (Uddi wants Claude to commit and push to `main` himself - push access granted 2026-11-27).
2. Clone exactly as the tool's answer says (one clone, generous timeout, run the `find . -maxdepth 1 -name '*:*'` check
   first in the folder the clone runs from):
   ```bash
   cd /home/claude && find . -maxdepth 1 -name '*:*'
   git clone --depth 1 https://github.com/UBags/ashokleyland_machine2 /home/claude/ashokleyland_machine2   # timeout 600000
   ```
3. `mcp__claude-code-remote__register_repo_root` with `owner=ubags`, `repo=ashokleyland_machine2`,
   `directory=/home/claude/ashokleyland_machine2`. CLAUDE.md then arrives as a system reminder (do not Read it yourself
   unless that fails).
4. **Use the exact repository URL** (CLAUDE.md §1; the lower-case clone URL works but GitHub answers "This repository
   moved" on every push):
   ```bash
   cd /home/claude/ashokleyland_machine2
   git remote set-url origin https://github.com/UBags/AshokLeyland_Machine2.git
   git ls-remote origin main          # must print the head of main
   ```
5. **Fetch the full history.** The clone is shallow, and `Verify_Vision_Config_Equivalence.py` runs `git show
   <reference commit>:<file>` for 18 vision files - with a shallow clone it reports "not found in baseline" for each and
   "19 PROBLEM(S)". The repo has ~620 commits:
   ```bash
   git fetch --depth=1000 origin main          # timeout 900000; then:
   git rev-parse --is-shallow-repository       # must print false
   ```
6. Git identity (normally preset in the sandbox; check):
   ```bash
   git config user.name    # Claude
   git config user.email   # noreply@anthropic.com
   ```
   If empty: `git config user.name "Claude"; git config user.email "noreply@anthropic.com"`.
7. Branch: work on `main` (was `machine2-io-fe-db-cam` until 2026-11-22). Pull before starting: `git pull -q origin main`.
8. Pushing: `git -c push.negotiate=true push -q origin main`. Confirm with `git ls-remote origin main` (equal to
   `git rev-parse HEAD`). A "push negotiation failed" warning does not mean the push failed.
9. Commit messages end with the attribution lines the session's system reminder gives (Co-Authored-By and
   Claude-Session). Every change also gets a numbered section at the end of `CHANGES_MACHINE2.md` (CLAUDE.md §6).

What is not in git (all in `.gitignore`): `models/` (section 5), `src/mobile-sam/` (pip's editable MobileSAM checkout,
section 3), `ProjectCopies/` (section 10), `C:/` (a folder literally named `C:` that the dry runs write images into on
Linux - `C:/AshokLeylandImages/...`), `Internal/frontend_language.txt`.

---

## 2. System packages (apt)

The image lacks Tk and one Qt dependency. apt's lists are empty at first, so update before installing:

```bash
apt-get update -q                                    # timeout 200000
apt-get install -y -q python3-tk libxcb-cursor0      # Tk for Python 3.12; libxcb-cursor0 for Qt's xcb plugin
python3.12 -c "import tkinter; print('tk ok')"
```

- `python3-tk` gives Tk to the **system Python 3.12** only (`/usr/bin/python3.12`). Python 3.13 (`/usr/local/bin`) has no Tk
  and none can be installed for it - run anything that needs Tk or FreeSimpleGUI on 3.12.
- Without `libxcb-cursor0` every PySide6 window under Xvfb dies with "Qt fatal: This application failed to start because
  no Qt platform plugin could be initialized" (`QT_DEBUG_PLUGINS=1` shows `libxcb-cursor.so.0: cannot open shared object`).
- Already present: `Xvfb`, `xvfb-run`, `ffmpeg` (/usr/local/bin), `ffprobe`, `redis-server` 7.0, PostgreSQL 16 (`psql`),
  Node 22, `mmdc` (mermaid CLI) in `/home/claude/.npm-global/bin`. `espeak-ng` is not in the repositories; there is no
  `nvidia-smi` (no GPU: torch runs on the CPU).

---

## 3. Python 3.12 - the main environment

Everything (frontend, Tk windows, PostgreSQL, torch, MobileSAM, ultralytics) runs on `python3.12`. Install with
`python3.12 -m pip install --break-system-packages ...`.

### 3.1 From requirements.txt, minus what cannot or should not be installed here

```bash
cd /home/claude/ashokleyland_machine2
grep -viE "^(torch|torchvision|torchaudio|pywin|pywin32|wmi|nvidia|cupy|numba|ultralytics|onnx|tensorrt|comtypes|pyside6|opencv)|win32|^#|^$" \
    requirements.txt | grep -v "^psycopg2==" > /tmp/req312.txt
python3.12 -m pip install --break-system-packages --ignore-installed PyYAML -q -r /tmp/req312.txt     # timeout 900000
```

- `--ignore-installed PyYAML`: Debian's PyYAML has no RECORD file, so pip cannot upgrade it otherwise ("Cannot uninstall
  PyYAML 6.0.1").
- `psycopg2==...` is left out: it builds from source and fails (no pg_config headers). `psycopg2-binary` instead (3.2).
- The list includes `-e git+https://github.com/ChaoningZhang/MobileSAM.git@b01a9cc...#egg=mobile_sam`: pip checks it out
  into `src/mobile-sam/` inside the repo (gitignored) - that is the `mobile_sam` package the vision code imports. It
  brings `timm`, and pip resolves a **CPU / CUDA-132 torch** (2.15 on 2026-12-07; requirements pins 2.11+cu128, which the
  index here does not serve - the newer one works for the dry runs).

### 3.2 The rest, with fixed versions

```bash
python3.12 -m pip install --break-system-packages -q PySide6==6.9.1 multimethod==2.0 psycopg2-binary babel \
    qimage2ndarray python-xlib FreeSimpleGUI pyjavaproperties redis
python3.12 -m pip install --break-system-packages -q "numpy>=2,<2.3"
python3.12 -m pip install --break-system-packages -q ultralytics==8.0.200        # the camera server imports it
# ultralytics pulls opencv-python 5.x: OpenCV MUST stay 4.11 (5.x changes HoughLinesP's output shape - CLAUDE.md §9)
python3.12 -m pip uninstall --break-system-packages -y -q opencv-python opencv-python-headless
python3.12 -m pip install --break-system-packages -q --no-deps opencv-python-headless==4.11.0.86
```

- **numpy 2.x on 3.12:** requirements pins numpy 1.26.4, but the OpenCV 4.11 wheel here is built against numpy 2 -
  with 1.26 every import of `cv2` fails with "numpy._core.multiarray failed to import" (`BaseUtils.py` imports cv2, so
  every dry run dies). Use numpy 2.0 - 2.2.
- **opencv:** only `opencv-python-headless==4.11.0.86` may be installed (two cv2 distributions overwrite each other; the
  headless one needs no libGL). Uninstall both, then install the headless one with `--no-deps` (else pip pulls numpy /
  opencv again). Re-check after every later `pip install` - anything depending on `opencv-python` brings 5.x back.

### 3.3 Check

```bash
python3.12 - <<'EOF'
import importlib
for m in ['torch','torchvision','cv2','numpy','PySide6','ultralytics','mobile_sam','timm','redis','psycopg2',
          'pyjavaproperties','FreeSimpleGUI','tkinter','yaml','scipy','pyS7','pycomm3','serial','babel','qimage2ndarray',
          'multimethod','Xlib','psutil','dateutil']:
    try:
        mod = importlib.import_module(m); print(f"{m:18} {getattr(mod, '__version__', 'ok')}")
    except Exception as e:
        print(f"{m:18} MISSING {type(e).__name__}: {e}")
EOF
```
Expected on 2026-12-07: torch 2.15.0, cv2 **4.11.0**, numpy **2.2.6**, PySide6 6.9.1, ultralytics 8.0.200, mobile_sam ok,
timm 1.0.24, FreeSimpleGUI 5.1.0, tkinter ok, pyS7 ok, pycomm3 1.2.14. (scikit-image is not needed.)
The FutureWarnings of timm / torch.jit on import are harmless.

---

## 4. Python 3.13 (`python3`) - quick scripts only

`python3` is 3.13: no Tk (cannot be added) and, in this image, no torch. Use it for scripts that need neither (Redis
helpers, quick checks, the TTS in section 9). What was installed on it on 2026-12-07:

```bash
pip install --break-system-packages -q pyjavaproperties redis numpy PySide6==6.9.1 multimethod==2.0 psycopg2-binary \
    babel opencv-python-headless==4.11.0.86 python-xlib screeninfo qimage2ndarray
```

Frontend widgets can be imported on 3.13 only with stand-ins for `tkinter` (used by `frontend/CosThetaMonitorDimensions.py`
for the screen size) and `FreeSimpleGUI` (imports tkinter submodules) - see `/home/claude/scratch/test_tiles.py` /
`test_bypass_logic.py` style:
```python
import sys, types
class _Tk:
    def winfo_screenwidth(self): return 1920
    def winfo_screenheight(self): return 1080
    def winfo_screenmmwidth(self): return 510
    def winfo_screenmmheight(self): return 287
    def destroy(self): pass
    def withdraw(self): pass
    def update(self): pass
sys.modules["tkinter"] = types.SimpleNamespace(Tk=_Tk)
class _Any(types.ModuleType):
    def __getattr__(self, n): return _AnyObj()
class _AnyObj:
    def __call__(self, *a, **k): return _AnyObj()
    def __getattr__(self, n): return _AnyObj()
    def __iter__(self): return iter(())
sys.modules["FreeSimpleGUI"] = _Any("FreeSimpleGUI")
sys.modules.setdefault("winsound", types.SimpleNamespace(PlaySound=lambda *a, **k: None, SND_FILENAME=0x20000,
                       SND_NODEFAULT=0x2, SND_ASYNC=1, SND_MEMORY=4, Beep=lambda *a: None))
```
Prefer 3.12 (section 3), which needs none of this.

`winsound` exists only on Windows: every dry run that imports the heartbeat server or MainProgram stands it in itself on
Linux. A script of your own must do the same (above) before importing `monitorAllConnections.HeartbeatAndAlarmServer`.

---

## 5. Models

`camera/ModelManager.py` loads two files relative to the project root (`models.required.files` in the properties; sizes
checked by `utils/ModelsCheck.py` at MainProgram's start):

| File | Size on the plant PC | Sandbox |
|---|---|---|
| `models/MobileSAM/weights/mobile_sam.pt` | 40,728,226 | **yes** - in the MobileSAM GitHub repo as a normal file |
| `models/MobileSAM/MobileSAMv2/weight/ObjectAwareModel.pt` (YOLO) | 140,395,126 | **no** - distributed outside GitHub; not reachable |

```bash
cd /home/claude/ashokleyland_machine2
mkdir -p models
GIT_LFS_SKIP_SMUDGE=1 git clone -q --depth 1 https://github.com/ChaoningZhang/MobileSAM models/MobileSAM   # timeout 600000
ls -l models/MobileSAM/weights/mobile_sam.pt          # 40728226 bytes
```

Consequences of the missing YOLO weights (say so in reports, never guess around it):
- `ModelManager.load_models()` raises "YOLO not found" - production paths that need it cannot run here.
- The hub check (`checkHub()`), the YOLO+SAM hub-hole finder (`FindHubHoles.findHolesWithSAM`), bung hole counts, the cap
  face check's face mask (comes from YOLO boxes) cannot be judged in the sandbox.
- Dry runs that take `--sam <path>` and `--holes morphology` use MobileSAM alone and the old dark-blob hole finder with its
  own offsets: e.g. `--sam models/MobileSAM/weights/mobile_sam.pt --holes morphology`.
- MobileSAM runs on the CPU: ~8 - 9 s per knuckle picture (the GPU laptop: well under 1.5 s). Do not report sandbox times
  against the 1.5 s / 2 s targets (CLAUDE.md §5) - say they are CPU times.

---

## 6. Services: Redis and PostgreSQL

Both must run for most dry runs (Redis on localhost:6379; PostgreSQL on 127.0.0.1:5432, user postgres / password postgres).

```bash
redis-server --daemonize yes --save ""                            # no RDB dumps
service postgresql start
sudo -u postgres psql -c "ALTER USER postgres PASSWORD 'postgres';"   # once per sandbox: the tests log in with it
redis-cli ping                                                    # PONG
PGPASSWORD=postgres psql -h 127.0.0.1 -U postgres -c "select 1" -tA   # 1
```

**The sandbox stops background daemons between tool calls** (seen several times on 2026-12-07: "Error 111 connecting to
localhost:6379", "connection to server ... port 5432 failed: Connection refused" in the middle of a series). Put this guard
in front of every test command:

```bash
redis-cli ping >/dev/null 2>&1 || redis-server --daemonize yes --save "" >/dev/null
service postgresql status >/dev/null 2>&1 || service postgresql start >/dev/null
redis-cli config set maxmemory 0 >/dev/null     # DryRun_Heartbeat_And_Startup sets maxmemory 1 for its R tests
```

The databases the code uses (`ashok_leyland_test`, `ashok_leyland_production`, `dryrun_*`) are created by the code / the
tests themselves (`setDatabaseName(createDB=True)`, the DB dry runs). Nothing else to load.

---

## 7. Running things

### 7.1 General rules

- Run from the project root (`cd /home/claude/ashokleyland_machine2`); the scripts set `sys.path` and `os.chdir` to it.
- Dry-run copies exist in `test/machine1_dryrun` (Allen-Bradley) and `test/machine2_dryrun` (Siemens), identical apart from
  paths; most take `COSTHETA_PLC_VENDOR` from their folder. `DryRun_Vision_Check_Timeout.py` and
  `DryRun_IOServer_Fault_Scenarios.py` on Machine 1 need `COSTHETA_PLC_VENDOR=allenbradley` set explicitly. **A test change
  goes into both copies.**
- Anything with a window (PySide6 frontend, Tk dry-run windows, FreeSimpleGUI dialogs): under Xvfb -
  `xvfb-run -a -s "-screen 0 1920x1080x24" python3.12 ...`. Offscreen Qt (`QT_QPA_PLATFORM=offscreen`) works for widget
  renders without Tk.
- Long runs: give `timeout` up to 600000 ms in the foreground; longer ones go to the background and are lost a few minutes
  after the reply. `DryRun_FEServer_Cycles.py` ~3 min, `DryRun_Knuckle_Frame.py --quick` >10 min on the CPU.
- **The sandbox sets `PYTHONUNBUFFERED=1`** (Uddi's laptop does not). Output that is lost on the laptop because it was
  still in a buffer (a script ending with `os._exit`, a killed process) is never lost here. To run as on the laptop:
  `env -u PYTHONUNBUFFERED PYTHONIOENCODING=cp1252 python3.12 script.py > file.log 2>&1` (CHANGES 415: since then
  redirected output is line-buffered by `BaseUtils.useUtf8ConsoleOutput()`, so this must give the full log).
- **Reproduce Windows' output encoding** when a laptop log shows encoding trouble: Windows writes a redirected stdout in
  cp1252. `PYTHONIOENCODING=cp1252 python3.12 script.py > file.log 2>&1` reproduces it (CHANGES 413: since then
  `BaseUtils.useUtf8ConsoleOutput()` switches redirected streams to UTF-8, so this must pass).
- Compare against the code before a change with `git stash` / run / `git stash pop` when a test fails, to tell an old failure
  from a new one - and say which it was.

### 7.2 The frontend set (all must pass; counts as of CHANGES 413)

```bash
cd /home/claude/ashokleyland_machine2
for t in DryRun_FEServer_Cycles DryRun_Frontend_Languages DryRun_Qt_Messages DryRun_SplitPin_Switch \
         DryRun_State_Sync_Monitor DryRun_Camera_Reboot DryRun_Models_Check DryRun_Startup_Backup \
         DryRun_Heartbeat_And_Startup DryRun_FEServer_To_DBServer_Pipeline DryRun_All_Servers_Integrated_Cycle; do
  redis-cli ping >/dev/null 2>&1 || redis-server --daemonize yes --save "" >/dev/null
  service postgresql status >/dev/null 2>&1 || service postgresql start >/dev/null
  redis-cli config set maxmemory 0 >/dev/null
  # as on the laptop: buffered, cp1252 output into a file
  env -u PYTHONUNBUFFERED PYTHONIOENCODING=cp1252 timeout 900 xvfb-run -a -s "-screen 0 1920x1080x24" \
      python3.12 test/machine2_dryrun/$t.py > /tmp/fe_$t.log 2>&1
  echo "$t exit $?: $(grep -E '^RESULT|passed$|passed, |^FAIL|SKIPPED|^DB row|UnicodeEncodeError' /tmp/fe_$t.log | cut -c1-120 | tr '\n' ' ')"
done
```

| Script | Expected |
|---|---|
| `DryRun_FEServer_Cycles.py` | RESULT 196/196 (both folders; 185 before CHANGES 480 / 481, 183 before 476, 182 before 475, 181 before 474) |
| `DryRun_Frontend_Languages.py` | RESULT 100/100 (both folders) |
| `DryRun_Qt_Messages.py` | 16/16 passed |
| `DryRun_SplitPin_Switch.py` | 42 passed, 0 skipped, RESULT: PASS (W4 needs ultralytics importable; without it 32 passed + W4 skipped) |
| `DryRun_State_Sync_Monitor.py` | RESULT 15/15 |
| `DryRun_Camera_Reboot.py` | 26 passed, RESULT: PASS |
| `DryRun_Models_Check.py` | 23/23 passed |
| `DryRun_Startup_Backup.py` | 16/16 passed (B5 / B6 need PostgreSQL) |
| `DryRun_Heartbeat_And_Startup.py` | RESULT 29/29 (the "Redis check FAILED: OutOfMemoryError" lines are its R tests) |
| `DryRun_FEServer_To_DBServer_Pipeline.py` | prints `DB row: (...)` (no RESULT line) |
| `DryRun_All_Servers_Integrated_Cycle.py` | `RESULT plc sequence completed: True`, `RESULT DB row: (...)`, `RESULT state sync ...: in sync` |

The same for Uddi's laptop is PowerShell - see section 11.

### 7.3 Other dry runs used most (CLAUDE.md §9)

- `test/machine{1,2}_dryrun/Verify_Vision_Config_Equivalence.py` -> `RESULT: ALL EQUIVALENT` on both. Needs the full
  history (section 1.5). Run after any change to a vision file or a vision key; the reference-commit procedure is in
  CLAUDE.md §5.
- `DryRun_Tuning_Keys.py` (both) -> 326/326 (every `getTuning` key in the three properties files, value = code default; since
  CHANGES 484 T8: each `*.example` file equals its properties file apart from the `CHANGE_ME` passwords). A new key of any
  kind goes into the six properties files (live, Machine1, Machine2 and the three `*.example`).
- `DryRun_IOServer_Fault_Scenarios.py`, `DryRun_Vision_Check_Timeout.py` (Machine 1 copies with
  `COSTHETA_PLC_VENDOR=allenbradley`).
- `DryRun_Knuckle_Frame.py --quick` -> RESULT: PASS (MobileSAM on the CPU, >10 min).
- Vision dry runs with a picture folder take `--sam models/MobileSAM/weights/mobile_sam.pt` and, where the YOLO hole finder
  would be used, `--holes morphology`.
- The interactive windows (`DryRun_*_UI.py`, `Study_*.py`, `Test_FEServer_*_UI.py`) need a person; drive their logic
  headless on 3.12 (or render under Xvfb and screenshot, section 8) and say the window itself was not used.

---

## 8. Looking at the frontend (screenshots)

Render widgets offscreen and save a PNG to look at with the Read tool (and send with SendUserFile):

```bash
cat > /home/claude/scratch/render_tiles.py <<'EOF'
import sys, os
sys.path.insert(0, "/home/claude/ashokleyland_machine2"); os.chdir("/home/claude/ashokleyland_machine2")
from PySide6.QtWidgets import QApplication
from frontend.newwidgets.CosThetaResultsContainer import CosThetaResultsContainer
app = QApplication.instance() or QApplication(sys.argv)
rc = CosThetaResultsContainer(); rc.resize(1600, 700); rc.show()
for _ in range(5): app.processEvents()
rc.setPressAndTightening2Bypassed()            # whatever state is to be shown
for _ in range(5): app.processEvents()
rc.grab().save("/home/claude/scratch/tiles.png")
EOF
xvfb-run -a -s "-screen 0 1920x1080x24" python3.12 /home/claude/scratch/render_tiles.py
```
In such a standalone render the fonts are not fitted (`calculateAndSetIdealFontsForTitlesAndResults` is not called), so
long titles are cut - say so when sending one.

---

## 9. Sounds and voice files (`wavs/`)

- Production plays every sound through `monitorAllConnections/HeartbeatAndAlarmServer.py` with winsound (Windows only):
  `Siren.wav`, `BadComponent.wav`, `ok_sound.wav` (CHANGES 409), `System is ready.wav` (CHANGES 410); the one exception,
  `Choose Test or Production.wav`, is played by MainProgram through the same module (CHANGES 410). The sandbox can test the
  calls with winsound stood in (section 4), never the sound itself.
- Inspecting / converting audio: `ffmpeg`, `ffprobe`; decode to raw PCM and measure with numpy, e.g. the loudness per 50 ms
  (how the OK beep was cut, CHANGES 409):
  ```bash
  ffmpeg -v error -y -i in.mp3 -f s16le -ac 1 /tmp/raw.pcm
  ffmpeg -v error -y -i in.mp3 -t 0.636 -c:a pcm_s16le out.wav        # winsound needs PCM WAV
  ```
- Format of the existing voice files: `System is ready.wav` / `System disconnected.wav` = 24 kHz mono 16-bit PCM, female
  voice (pitch ~215 Hz), peak ~0.51. Match new voice files to that.
- **Making a voice file (TTS)** - Kokoro ONNX (Hugging Face is blocked; the model files are on GitHub releases):
  ```bash
  mkdir -p /tmp/tts && cd /tmp/tts
  curl -sSL -m 300 -o kokoro-v1.0.onnx https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx
  curl -sSL -m 120 -o voices-v1.0.bin  https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin
  pip install --break-system-packages -q kokoro-onnx soundfile          # on python3 (3.13)
  python3 - <<'EOF'
  import soundfile as sf, numpy as np
  from kokoro_onnx import Kokoro
  k = Kokoro("/tmp/tts/kokoro-v1.0.onnx", "/tmp/tts/voices-v1.0.bin")
  s, sr = k.create("Choose Test or Production.", voice="af_heart", speed=0.95, lang="en-us")   # 24 kHz
  idx = np.where(np.abs(s) > 0.01)[0]; s = s[max(idx[0] - int(0.03*sr), 0): idx[-1] + int(0.08*sr)]   # trim silence
  s = s / np.abs(s).max() * 0.51                                                                   # loudness as the others
  sf.write("/home/claude/ashokleyland_machine2/wavs/NEW NAME.wav", s, sr, subtype="PCM_16")
  EOF
  ```
  `af_heart` = female US voice like the existing ones. Claude cannot listen: send the file to Uddi to check the
  pronunciation. `piper-tts` installs but its voices are on Hugging Face (blocked); espeak-ng is not in apt.
- `runNuitka.bat` copies `wavs\` into the exe (`--include-data-dir=wavs=wavs`) - a new file there needs no build change.

---

## 10. Documentation tools

- **Code graph** (CLAUDE.md top: must be kept in step when a process, queue, key, thread, check or state changes):
  ```bash
  python3 docs/code_graph/tools/graph.py .                                  # writes tools/graph.json (do not commit it)
  python3 docs/code_graph/tools/mermaid_modules.py > docs/code_graph/6_modules.mmd
  rm -f docs/code_graph/tools/graph.json
  cd docs/code_graph && mmdc -i 6_modules.mmd -o 6_modules.svg -b white -p <(echo '{"args":["--no-sandbox"]}') && cd ../..
  python3 docs/code_graph/tools/build_doc.py                               # CODE_GRAPH.src.md + *.mmd -> CODE_GRAPH.md
  ```
  Diagrams 1 - 5 (`1_runtime.mmd` ... `5_cycle.mmd`) are hand-written: edit them, then the same `mmdc` line for their SVG.
  `mmdc` needs the puppeteer `--no-sandbox` argument as root. If `mmdc` is missing: `npm i -g @mermaid-js/mermaid-cli`.
  The live module count (96 of 463 as of CHANGES 409) appears in `CODE_GRAPH.src.md` §0 and CLAUDE.md's header - update
  both when `graph.py` prints a new count.
- **Docs to keep in step** (CLAUDE.md §6): `docs/HLD.md`, `docs/LLD.md`, `docs/PLC_Interface_Spec.md`, `docs/state_sync.md`,
  `docs/plant-pc-verification.md` (a new step per change to be checked on the plant, and the row in CLAUDE.md §7),
  `docs/vision_positions_machine2.md`, the two `test/machine*_dryrun/README.md`, `CHANGES_MACHINE2.md`.
- **claude.ai Project copies** ("Ashok Leyland - Machine 2", docs under `claude/`): `python3 docs/tools/make_project_copies.py`
  writes the seven copies into `ProjectCopies/` (gitignored). The `Projects` tool's `project_write` replaces a doc in full
  and needs the whole text read at once; the LLD and the change log are too large for that - tell Uddi which copies are
  stale rather than writing partial ones.
- **Memory** for this Project lives under `/projects/01a18c88-f635-7623-870a-ded46072ac09/` (writes outside it are refused).
  The facts about this codebase are in `areas/ashokleyland-machine2.md` and `preferences.md` there.

---

## 11. Commands for Uddi's laptop (PowerShell 5.1, `.venv` active)

Always a complete block he can paste, no prompt text, PowerShell syntax. Redirect a script's output through `cmd /c` so the
log is plain text (PowerShell 5.1's own `>` writes UTF-16 and wraps Python's stderr in error records):

```powershell
cd C:\PythonProjects\AshokLeyland_Machine2
git pull origin main
New-Item -ItemType Directory -Force C:\Temp\fe_tests | Out-Null
Remove-Item C:\Temp\fe_tests\*.log -ErrorAction SilentlyContinue
$tests = 'DryRun_FEServer_Cycles','DryRun_Frontend_Languages','DryRun_Qt_Messages','DryRun_SplitPin_Switch','DryRun_State_Sync_Monitor','DryRun_Camera_Reboot','DryRun_Models_Check','DryRun_Startup_Backup','DryRun_Heartbeat_And_Startup','DryRun_FEServer_To_DBServer_Pipeline','DryRun_All_Servers_Integrated_Cycle'
foreach ($t in $tests) { Write-Host "Running $t ..."; cmd /c "python test\machine2_dryrun\$t.py > C:\Temp\fe_tests\$t.log 2>&1"; Write-Host "  exit $LASTEXITCODE" }
Select-String -Path C:\Temp\fe_tests\*.log -Pattern '^RESULT','^FAIL','SKIPPED','\d+/\d+ passed','\d+ passed, \d+ failed','^DB row','UnicodeEncodeError' | ForEach-Object { "$($_.Filename): $($_.Line)" }
```
To see the end of one log: `Get-Content C:\Temp\fe_tests\<name>.log -Tail 25`. Build after the tests: `runNuitka.bat siemens`
(and `runNuitkaForOtherServices.bat siemens` when OtherServices changed). The plant PC gets the copied
`MainProgram.dist` - no git there.

On the laptop: Redis in WSL must be running, PostgreSQL 15 (`C:\Program Files\PostgreSQL\15\bin`, on PATH) must accept
postgres / postgres for the DB tests, and `models\` is present (YOLO included), so W4 and the vision dry runs run in full.

---

## 12. What the sandbox cannot do (say so; do not work around it)

- YOLO (`ObjectAwareModel.pt`) - see section 5: hub check, YOLO+SAM hub holes, bung hole counts, cap face masks.
- GPU timings - CPU only; check times are not comparable with the 1.5 s / 2 s targets.
- The real PLC (S7-1515 / Micro850), the Hikvision camera (RTSP, ISAPI reboot / presets), the QR scanner on COM3 - the dry
  runs simulate them.
- Windows-only behaviour: winsound (sounds), `taskkill`, the Nuitka exe, `.vbs` launchers, Qt's native Windows platform.
- Listening to audio, or judging a translation as a native speaker.
- Network: only package registries and GitHub (and GitHub release downloads) are reachable; Hugging Face, Google Drive
  and other hosts are refused by the proxy (`[agent-proxy] ... connect_rejected, HTTP 403`). Do not retry another way.

---

## 13. Quick checklist for a new session

```bash
# 1. repo (add_repo + clone + register_repo_root first, section 1)
cd /home/claude/ashokleyland_machine2
git remote set-url origin https://github.com/UBags/AshokLeyland_Machine2.git
git fetch --depth=1000 origin main && git rev-parse --is-shallow-repository       # false
# 2. apt
apt-get update -q && apt-get install -y -q python3-tk libxcb-cursor0
# 3. python 3.12 (section 3.1 / 3.2 / 3.3)
# 4. models
mkdir -p models && GIT_LFS_SKIP_SMUDGE=1 git clone -q --depth 1 https://github.com/ChaoningZhang/MobileSAM models/MobileSAM
# 5. services
redis-server --daemonize yes --save ""; service postgresql start
sudo -u postgres psql -c "ALTER USER postgres PASSWORD 'postgres';"
# 6. smoke test
python3.12 test/machine2_dryrun/Verify_Vision_Config_Equivalence.py | tail -1     # RESULT: ALL EQUIVALENT
python3.12 test/machine2_dryrun/DryRun_Tuning_Keys.py | tail -1                   # RESULT 326/326 checks passed
xvfb-run -a -s "-screen 0 1920x1080x24" python3.12 test/machine2_dryrun/DryRun_FEServer_Cycles.py | grep '^RESULT'   # 196/196
```
