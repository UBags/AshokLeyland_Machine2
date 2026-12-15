"""
DryRun_Heartbeat_And_Startup - heartbeat reading (readAllHeartbeatsInHeartbeatServer), the heartbeat server loop,
and the MainProgram start-up fix (Redis no longer flushed when a server process re-imports MainProgram).

Needs Redis. No PLC, camera or GUI. Run from the project root:
    python test/machine1_dryrun/DryRun_Heartbeat_And_Startup.py
"""
import os, pathlib, subprocess, sys, threading, time, types

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
if sys.platform != 'win32':
    sys.modules['winsound'] = types.SimpleNamespace(PlaySound=lambda *a, **k: None, SND_FILENAME=0, SND_ASYNC=0,
                                                    Beep=lambda *a: None)

from Configuration import CosThetaConfigurator as C
from redis import Redis
from utils import RedisUtils as RU

r = Redis(C.getInstance().getRedisHost(), C.getInstance().getRedisPort())
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + ("" if ok else f"   [{detail}]"), flush=True)


QUEUES = {'io': RU.io2hbq, 'qrcode': RU.qrcode2hbq, 'camera': RU.camera2hbq, 'db': RU.db2hbq, 'fe': RU.fe2hbq}
SENDERS = {'io': RU.sendHeartbeatFromIOServerToHeartbeatServer,
           'qrcode': RU.sendHeartbeatFromQRCodeServerToHeartbeatServer,
           'camera': RU.sendHeartbeatFromCameraServerToHeartbeatServer,
           'db': RU.sendHeartbeatFromDBServerToHeartbeatServer,
           'fe': RU.sendHeartbeatFromFEServerToHeartbeatServer}


def clear():
    for q in list(QUEUES.values()) + [RU.hb2feq, RU.hb2ioq]:
        r.delete(q)


def send(names, status=RU.ALIVE):
    for n in names:
        SENDERS[n](r, status)


def timed_read(block=500):
    t0 = time.monotonic()
    res = RU.readAllHeartbeatsInHeartbeatServer(r, block=block)
    return res, time.monotonic() - t0


# ---------------------------------------------------------------- H1-H6 readAllHeartbeatsInHeartbeatServer
print("\n=== H1-H6 readAllHeartbeatsInHeartbeatServer ===", flush=True)
clear(); send(QUEUES)
res, dt = timed_read()
check("H1 all five servers sent ALIVE: all True, returned at once", all(res.values()) and dt < 0.2, (res, round(dt, 3)))
check("H1 ... and the heartbeats read are deleted", all(r.xlen(q) == 0 for q in QUEUES.values()),
      {n: r.xlen(q) for n, q in QUEUES.items()})

clear(); send(['io', 'fe'])
res, dt = timed_read()
check("H2 only IO and FE sent: those True, the other three False, returned at once (no 0.5 s wait per dead server)",
      res == {'io': True, 'qrcode': False, 'camera': False, 'db': False, 'fe': True} and dt < 0.2, (res, round(dt, 3)))

clear()
res, dt = timed_read(block=400)
check("H3 nobody sent: all False after waiting the block time (0.4 s)", not any(res.values()) and 0.35 < dt < 1.0,
      (res, round(dt, 3)))

clear(); send(['camera'], RU.DEAD)
res, _ = timed_read()
check("H4 a DEAD heartbeat counts as not alive", res['camera'] is False, res)

clear(); send(['db'], RU.DEAD); send(['db'], RU.ALIVE)
res, _ = timed_read()
check("H5 several heartbeats queued: only the latest counts (DEAD then ALIVE -> True)", res['db'] is True, res)

clear()
def late():
    time.sleep(0.15); send(['qrcode'])
threading.Thread(target=late).start()
res, dt = timed_read(block=1000)
check("H6 nobody sent yet: returns as soon as the first heartbeat arrives", res['qrcode'] is True and dt < 0.6,
      (res, round(dt, 3)))
check("H6 the old reads (5 x 0.5 s when servers are down) would have taken 2.5 s; this read took", dt < 0.6, round(dt, 3))

# ---------------------------------------------------------------- H7-H8 heartbeat server loop
print("\n=== H7-H8 heartbeat server loop ===", flush=True)
from monitorAllConnections.HeartbeatAndAlarmServer import HeartbeatAndAlarmServer
MIN = HeartbeatAndAlarmServer.MINIMUM_CONSECUTIVE_DOWNS_NEEDED_FOR_ALARM
INTERVAL = C.getInstance().getCombinedHeartbeatConnectionStatusSleepInterval()
clear()
stopSending = threading.Event()
sendCamera = threading.Event(); sendCamera.set()


def servers():
    while not stopSending.is_set():
        send([n for n in QUEUES if n != 'camera' or sendCamera.is_set()])
        time.sleep(0.5)


threading.Thread(target=servers, daemon=True).start()
C.getRedisHealthCheckInterval = classmethod(lambda cls: 1.0)       # R: every 1 s here (5 s in production since CHANGES 499)
hb = HeartbeatAndAlarmServer()
hb.start()


def latest(q):
    entries = r.xrevrange(q, count=1)
    if not entries:
        return {}
    return {k.decode(): v.decode() for k, v in entries[0][1].items()}


def wait_for(pred, timeout):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.2)
    return pred()


ok = wait_for(lambda: latest(RU.hb2ioq).get(RU.connectionStatusKeyString) == RU.ALIVE, 3 * INTERVAL + 2)
check("H7 all servers sending: combined status to the IOServer is ALIVE", ok, latest(RU.hb2ioq))
check("H7 ... and every server ALIVE to the frontend",
      all(latest(RU.hb2feq).get(k) == RU.ALIVE for k in (RU.cameraServerStatusKeyString, RU.qrCodeServerStatusKeyString,
                                                         RU.ioServerStatusKeyString, RU.dbServerStatusKeyString)),
      latest(RU.hb2feq))
sendCamera.clear()
ok = wait_for(lambda: latest(RU.hb2ioq).get(RU.connectionStatusKeyString) == RU.DEAD, (MIN + 2) * INTERVAL + 3)
check(f"H8 camera stops: combined DEAD after {MIN} missed checks", ok, latest(RU.hb2ioq))
check("H8 ... and the camera DEAD to the frontend, the others still ALIVE",
      latest(RU.hb2feq).get(RU.cameraServerStatusKeyString) == RU.DEAD
      and latest(RU.hb2feq).get(RU.ioServerStatusKeyString) == RU.ALIVE, latest(RU.hb2feq))
sendCamera.set()
ok = wait_for(lambda: latest(RU.hb2ioq).get(RU.connectionStatusKeyString) == RU.ALIVE, 2 * INTERVAL + 3)
check("H8 camera back: combined ALIVE again", ok, latest(RU.hb2ioq))
stopSending.set()

# ---------------------------------------------------------------- R Redis health check (2026-11-06, section 83)
print("\n=== R. Redis health check (write to a stream nothing else uses, read back) ===", flush=True)
healthy, why = RU.checkRedisHealth(r)
check("R1 checkRedisHealth on a working Redis: OK, and the check entry is not left behind",
      healthy and r.xlen(RU.REDIS_HEALTH_CHECK_STREAM) == 0, why)
check("R2 the heartbeat server reports Redis ALIVE to the IOServer and the frontend",
      wait_for(lambda: latest(RU.hb2ioq).get(RU.redisServerStatusKeyString) == RU.ALIVE
               and latest(RU.hb2feq).get(RU.redisServerStatusKeyString) == RU.ALIVE, 5) and hb.redisChecks >= 1,
      (latest(RU.hb2ioq), hb.redisChecks))
r.config_set("maxmemory-policy", "noeviction"); r.config_set("maxmemory", "1")    # Redis answers, but stores nothing
try:
    healthy, why = RU.checkRedisHealth(r)
    check("R3 Redis answering PING but refusing writes: the check fails (PING alone would pass)",
          (not healthy) and "memory" in why.lower() and r.ping(), why)
    check("R3 the heartbeat server sees it within its retry interval", wait_for(lambda: hb.redisHealthy is False, 5),
          hb.redisHealthReason)
finally:
    r.config_set("maxmemory", "0")
check("R4 Redis storing again: the heartbeat server reports it healthy again",
      wait_for(lambda: hb.redisHealthy is True, 12) and
      wait_for(lambda: latest(RU.hb2ioq).get(RU.redisServerStatusKeyString) == RU.ALIVE, 5), latest(RU.hb2ioq))
# R6 (2026-11-07): the check thread survives the recovery and sees the next failure too (before section 85 it died with
# NameError on printBoldGreen right after reporting the recovery, so a second failure was never seen)
checksAfterRecovery = hb.redisChecks
check("R6 the Redis check keeps running after a recovery", wait_for(lambda: hb.redisChecks >= checksAfterRecovery + 2, 6),
      f"{checksAfterRecovery} -> {hb.redisChecks}")
r.config_set("maxmemory-policy", "noeviction"); r.config_set("maxmemory", "1")
try:
    check("R6 ... and a second failure is seen", wait_for(lambda: hb.redisHealthy is False, 6), hb.redisHealthReason)
finally:
    r.config_set("maxmemory", "0")
check("R6 ... and the second recovery", wait_for(lambda: hb.redisHealthy is True, 12))
# CHANGES 499: Redis started in WSL after 2 checks in a row with no answer; never more than once a minute; Windows only
from utils.RedisWslRestart import RedisWslStarter
ran, clock = [], [0.0]
settings = dict(on=True, distro="Ubuntu-22.04", service="redis-server", afterFailures=2, minGap=60.0)
st = RedisWslStarter(runner=lambda cmd, timeout: (ran.append(cmd), (0, ""))[1], isWindows=True,
                     clock=lambda: clock[0], settings=lambda: settings)
first = st.onCheck(False)
second = st.onCheck(False)
check("R7 Redis not answering: nothing after 1 check, the WSL start after 2 - exactly the command",
      first is None and second is not None and ran == [["wsl.exe", "-d", "Ubuntu-22.04", "-u", "root", "--exec", "sh", "-c",
                                                        "systemctl reset-failed redis-server 2>/dev/null; "
                                                        "systemctl start redis-server"]], f"{second} {ran}")
clock[0] = 30.0; third = st.onCheck(False)
clock[0] = 61.0; fourth = st.onCheck(False)
check("R7 still not answering: not again within 60 s, again after", third is None and fourth is not None and len(ran) == 2)
st.onCheck(True); clock[0] = 200.0
check("R7 Redis answering resets the count: one failure then is not enough", st.onCheck(False) is None and len(ran) == 2)
notWindows = RedisWslStarter(runner=lambda cmd, timeout: (ran.append(cmd), (0, ""))[1], isWindows=False,
                             clock=lambda: clock[0], settings=lambda: settings)
off = RedisWslStarter(runner=lambda cmd, timeout: (ran.append(cmd), (0, ""))[1], isWindows=True, clock=lambda: clock[0],
                      settings=lambda: dict(settings, on=False))
check("R7 never on another OS, never with redis.wsl.restart.on=False",
      all(x.onCheck(False) is None for x in (notWindows, notWindows, notWindows, off, off, off)) and len(ran) == 2)
from Configuration import CosThetaConfigurator as _CC
check("R8 the properties: health check every 5 s; WSL start on, Ubuntu-22.04 / redis-server, after 2, gap 60",
      float(_CC.getValue(_CC.REDIS_HEALTH_CHECK_INTERVAL_KEY)) == 5.0 and _CC.getRedisWslRestartOn() and _CC.getRedisWslDistro() == "Ubuntu-22.04"
      and _CC.getRedisWslService() == "redis-server" and _CC.getRedisWslRestartAfterFailures() == 2
      and _CC.getRedisWslRestartMinGap() == 60.0 and isinstance(getattr(hb, "redisWslStarter", None), RedisWslStarter))
src = (ROOT / "MainProgram.py").read_text(encoding="utf-8")
check("R5 MainProgram checks Redis (write / read back) at start-up, after clearing it, before any server starts",
      "checkRedisHealth(redisConnection)" in src.split("def main()")[1].split("Process(target=startTheLoggingServer")[0])
hb.stopped = True

# ---------------------------------------------------------------- H9 MainProgram import does not flush Redis
print("\n=== H9 MainProgram start-up ===", flush=True)
r.set("dryrun:H9:marker", "kept")
src = (ROOT / "MainProgram.py").read_text(encoding="utf-8")
moduleLevel = src.split("\ndef main():")[0]
check("H9 no flushdb / clearQueues in MainProgram's module-level code (re-run by every spawned server process)",
      "redisConnection.flushdb()" not in moduleLevel and "\nclearQueues(" not in moduleLevel
      and "    clearQueues(redisConnection)" not in moduleLevel.split("def startTheLoggingServer")[0])
mainBody = src.split("\ndef main():")[1]
check("H9 main() still clears Redis once, before any server is started",
      mainBody.index("clearQueues(redisConnection)") < mainBody.index("Process(target="))
probe = subprocess.run([sys.executable, "-c", "import MainProgram"], cwd=str(ROOT), capture_output=True, text=True,
                       timeout=120, env={**os.environ, "PYTHONPATH": str(ROOT), "QT_QPA_PLATFORM": "offscreen"})
check("H9 importing MainProgram (what a spawned server process does) leaves Redis intact",
      r.get("dryrun:H9:marker") == b"kept", (probe.returncode, probe.stderr[-300:]))
r.delete("dryrun:H9:marker")

# ---------------------------------------------------------------- H10 database backup at shutdown (2026-11-07)
print("\n=== H10 shutdown: stop command -> processes ended -> database backup ===", flush=True)
probeCode = r'''
import sys, threading, time, types
try:
    import tkinter                      # the popups need it; not used by the shutdown path tested here
except ImportError:
    stub = types.ModuleType("frontend.SimplePopups")
    for name in ("showApplicationStartingScreen", "chooseMode", "showErrorMessage", "showMessage",
                 "flashSimpleMessage", "login", "loginStraightThrough"):
        setattr(stub, name, lambda *a, **k: None)
    sys.modules["frontend.SimplePopups"] = stub
import MainProgram as M
calls = []
M.getStopCommandFromQueue = lambda conn, block=1: ("t", True)
M.sendStopCommand = lambda conn, aProducer="": calls.append("stop sent")
M.doBackup = lambda *a, **k: calls.append("backup")
M.CosThetaConfigurator.getEndScreenTime = classmethod(lambda cls: 0)
M.databaseServerStoppedSince = lambda conn, since: calls.append("drain asked") is None   # the DB server reports drained
_sleep = time.sleep
M.time.sleep = lambda s: _sleep(min(s, 0.05))
t = threading.Thread(target=M.monitorStop, args=(None, [], time.time()), daemon=True)
t.start(); t.join(10)
print("CALLS", sorted(set(calls)), "ALIVE", t.is_alive())
# the wait itself (CHANGES 157): drained after 1 s -> ends at the 2 s minimum; drained at once -> 2 s; never -> the
# maximum; the process gone -> at the minimum, "not running"
from utils.ShutdownWait import waitForDatabaseServer
class Clock:
    t = 0.0
    def now(self): return self.t
    def sleep(self, s): self.t += s
class Proc:
    def __init__(self, alive): self.alive = alive
    def is_alive(self): return self.alive
def run(drainedAt, alive=True):
    c = Clock()
    return waitForDatabaseServer(lambda: c.t >= drainedAt, lambda: Proc(alive), 2.0, 20.0, poll=0.25, clock=c.now,
                                 sleep=c.sleep)          # 0.25 s steps: exact in binary
w = [run(1.0), run(0.0), run(5.0), run(99.0), run(99.0, alive=False)]
print("WAITS", [(o, round(s, 1)) for o, s in w])
'''
probe = subprocess.run([sys.executable, "-c", probeCode], cwd=str(ROOT), capture_output=True, text=True, timeout=120)
line = [l for l in probe.stdout.splitlines() if l.startswith("CALLS")]
check("H10 stop command in MainProgram's monitorStop thread: processes ended, then the database backed up",
      bool(line) and "'stop sent'" in line[0] and "'backup'" in line[0] and "'drain asked'" in line[0]
      and "ALIVE False" in line[0], line[0] if line else probe.stderr[-400:])
waits = [l for l in probe.stdout.splitlines() if l.startswith("WAITS")]
check("H10b wait for the DB server's drain: at least 2 s, ends when drained, at most 20 s, early if its process is gone",
      bool(waits) and waits[0] == "WAITS [('drained', 2.0), ('drained', 2.0), ('drained', 5.0), ('timed out', 20.0), "
      "('not running', 2.0)]", waits[0] if waits else probe.stderr[-400:])

# ---------------------------------------------------------------- H11 trial picture saving notice at start-up (2026-11-15)
print("\n=== H11 start-up notice: images ALSO saved in the trial folder ===", flush=True)
probeCode = r'''
import sys, types
stub = types.ModuleType("frontend.SimplePopups")
for name in ("showApplicationStartingScreen", "chooseMode", "showErrorMessage", "showMessage", "flashSimpleMessage", "login", "loginStraightThrough"):
    setattr(stub, name, lambda *a, **k: None)
sys.modules["frontend.SimplePopups"] = stub
import MainProgram as M
shown = []
M.flashSimpleMessage = lambda message, auto_close_duration=None, **k: shown.append((message, auto_close_duration))
C = M.CosThetaConfigurator
C.getSaveAllPicturesBecauseItsInTrialMode = classmethod(lambda cls: True)
C.getMainPictureSavingDirForModeTrial = classmethod(lambda cls: "C:/Temp/TrialImages/")
on = M.showTrialPictureSavingNotice()
C.getSaveAllPicturesBecauseItsInTrialMode = classmethod(lambda cls: False)
off = M.showTrialPictureSavingNotice()
print("SHOWN", on, off, shown)
src = open("MainProgram.py", encoding="utf-8").read()
print("CALLED", src.index("showTrialPictureSavingNotice()\n") > src.index('flashSimpleMessage(message, auto_close_duration=2)'))
'''
probe = subprocess.run([sys.executable, "-c", probeCode], cwd=str(ROOT), capture_output=True, text=True, timeout=120)
line = [l for l in probe.stdout.splitlines() if l.startswith("SHOWN")]
called = [l for l in probe.stdout.splitlines() if l.startswith("CALLED")]
check("H11 save.all.pictures... True: 'Images will ALSO be saved in <folder>' flashed for 2 s; False: nothing shown",
      bool(line) and "True False" in line[0] and "Images will ALSO be saved in" in line[0] and "TrialImages" in line[0]
      and ", 2)" in line[0] and line[0].count("Images will ALSO") == 1, line[0] if line else probe.stderr[-400:])
check("H11 shown at start-up after the 'Running application in ... mode' message", bool(called) and "True" in called[0],
      called[0] if called else probe.stderr[-400:])

print(f"\nRESULT {sum(results)}/{len(results)} checks passed", flush=True)
os._exit(0 if all(results) else 1)
