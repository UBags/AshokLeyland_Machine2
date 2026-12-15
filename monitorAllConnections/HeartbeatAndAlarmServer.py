from utils.SuppressedExceptions import noteSuppressed   # logs exceptions that are caught and ignored
import threading
import os
import winsound
from typing import Any, Union
from logutils.SlaveLoggers import logBoth
from BaseUtils import getFullyQualifiedName, get_project_root
from Configuration import CosThetaConfigurator
from logutils.Logger import Logger
import time
import BaseUtils  # noqa: F401 - was "from BaseUtils import *"; nothing used from it, imported for its import-time effects
# printBoldGreen is used by the Redis health check ("storing data again"); it came from no star import, so the
# check thread died with NameError the first time Redis recovered (CHANGES 85)
from utils.CosThetaPrintUtils import printBoldGreen, printBoldRed
import sys

import Configuration  # noqa: F401 - was "from Configuration import *"; nothing used from it, imported for its import-time effects

from utils.RedisUtils import (readAlarmInHeartbeatServer, readOkSoundInHeartbeatServer, sendCombinedHeartbeatFromHeartbeatServerToIOServer, sendHeartbeatsFromHeartbeatServerToFEServer, ALIVE, DEAD, readAllHeartbeatsInHeartbeatServer, checkRedisHealth)

CosThetaConfigurator.getInstance()

from redis import Redis
from processors.GenericQueueProcessor import GenericQueueProcessor

class HeartbeatAndAlarmServer(GenericQueueProcessor):

    logSource = getFullyQualifiedName(__file__)

    beepMessage = CosThetaConfigurator.getInstance().getHeartbeatBeepMessage()
    windows = CosThetaConfigurator.getInstance().isWindows()
    linux = CosThetaConfigurator.getInstance().isLinux()
    mac = CosThetaConfigurator.getInstance().isMac()
    wavDirectory = get_project_root() +"/wavs/"
    disconnectedSoundFile = f"{wavDirectory}Siren.wav"
    connectedSoundFile = f"{wavDirectory}System is ready.wav"
    badComponentSoundFile = f"{wavDirectory}BadComponent.wav"
    okSoundFile = f"{wavDirectory}ok_sound.wav"         # CHANGES 409: the OK sound of a vision check passed
    okSoundOn: bool = CosThetaConfigurator.getTuning("camera.ok.sound", True)
    chooseModeSoundFile = f"{wavDirectory}Choose Test or Production.wav"   # CHANGES 410: the mode dialog's sound
    # CHANGES 410: "System is ready" once every connection has been green this long after any time they were not (start
    # included); 0 = never played
    readySoundAfterSecs: float = CosThetaConfigurator.getTuning("heartbeat.ready.sound.after.sec", 5.0)

    MINIMUM_CONSECUTIVE_DOWNS_NEEDED_FOR_ALARM: int = CosThetaConfigurator.getInstance().getMinimumContinuousDisconnectionsNeededToSendAlarm()

    def __init__(self, name: str = "HeartbeatServerAndAlarm", consumer: Any = None, timeout : int = 1, sleepTime : float = 0.00, max_size=8, **kwargs):

        GenericQueueProcessor.__init__(self, name=name, consumer=consumer, sleepTime=sleepTime, timeout=timeout,
                                       monitorRedisQueueForStopping=True, max_size=max_size, **kwargs)
        HeartbeatAndAlarmServer.logSource = getFullyQualifiedName(__file__, __class__)

        # self.connAlarmQ = CosThetaConfigurator.getInstance().getSoundQueue()
        self.redisConnectionQ = None
        self.clientRedisConnectedQ = False
        self.connectToRedis()
        logBoth('logInfo', HeartbeatAndAlarmServer.logSource, "Started Heartbeat and Alarm Server", Logger.GENERAL)

        self.qrCodeServerConnectionStatus : bool = False
        self.cameraServerConnectionStatus: bool = False
        self.ioServerConnectionStatus: bool = False
        self.databaseServerConnectionStatus: bool = False
        self.frontendServerConnectionStatus: bool = False

        self.consecutiveQRCodeServerConnectionDown : int = 0
        self.consecutiveCameraServerConnectionStatusDown : int = 0
        self.consecutiveIOServerConnectionStatusDown : int = 0
        self.consecutiveDatabaseServerConnectionStatusDown : int = 0
        self.consecutiveFrontendServerConnectionStatusDown : int = 0

        # Redis health: written and read back every redis.health.check.interval.sec (60 s; every 10 s while it fails)
        self.redisHealthy: bool = True
        self.redisHealthReason: str = ""
        self.redisChecks: int = 0
        # CHANGES 410: "System is ready" - set before the monitoring thread starts, which reads them
        self.readySoundPending: bool = True          # not all green since the last "System is ready" (or since start)
        self.allGreenSince: Union[float, None] = None    # time.monotonic() since when every connection is green
        self.seenAlive: set = set()                  # servers heard ALIVE at least once since this server started
        self.launchRedisHealthCheckThread()
        self.launchConnectionAlarmMonitoringThread()
        self.launchThreadForBadComponentAlarm()
        self.launchThreadForOkSound()
        logBoth('logCritical', HeartbeatAndAlarmServer.logSource, "************", Logger.SUCCESS)
        logBoth('logCritical', HeartbeatAndAlarmServer.logSource, "Started Connection and Alarm Monitoring Thread", Logger.SUCCESS)
        logBoth('logCritical', HeartbeatAndAlarmServer.logSource, "************", Logger.SUCCESS)


        self.gapBetweenConnectionProblemAlarms : float = CosThetaConfigurator.getInstance().getGapBetweenConnectionAlarms() # secs
        self.alarmSoundedAtLeastOnceForCurrentDisconnection : bool = False
        self.lastTimeAlarmSoundedInSecs = time.time()
        # print(HeartbeatServerAndAlarm.disconnectedSoundFile)

    def connectToRedis(self, forceRenew = False):
        if forceRenew:
            self.redisConnectionQ = None
            self.clientRedisConnectedQ = False
        if not self.clientRedisConnectedQ:
            try:
                self.redisConnectionQ = Redis(GenericQueueProcessor.redisHost, GenericQueueProcessor.redisPort, retry_on_timeout=True)
                self.clientRedisConnectedQ = True
            except Exception:
                self.clientRedisConnectedQ = False
                logBoth('logTakeAction', HeartbeatAndAlarmServer.logSource, 'Could not get Redis Connection', Logger.PROBLEM)
                # pass


    def addItem(self, item: Any) -> Union[Any, None]:
        return super().addItem(HeartbeatAndAlarmServer.beepMessage)

    def clearQueue(self):
        self.processingQueue.queue.clear()

    def launchRedisHealthCheckThread(self):
        """Redis is checked every redis.health.check.interval.sec (5 s since CHANGES 499; 60 before): an entry is
        written to a stream nothing else uses (redis.healthcheck.q) and read back (checkRedisHealth). A failure -
        Redis not reachable, or reachable but no longer storing (out of memory, persistence error) - is reported in
        the status messages to the IOServer (no new cycle starts) and the frontend (notice), sounds the siren, and is
        printed (the central log goes through Redis too). While it fails, it is checked every 10 s (or the interval, if
        shorter). CHANGES 499: its own connection with 2 s timeouts; after redis.wsl.restart.after.failures checks in a row
        with Redis not answering at all, utils/RedisWslRestart starts WSL / the redis-server service (Windows)."""
        objRef = self

        from utils.RedisWslRestart import RedisWslStarter
        objRef.redisWslStarter = RedisWslStarter()

        def check():
            interval = CosThetaConfigurator.getInstance().getRedisHealthCheckInterval()
            # CHANGES 499: a connection of its own with timeouts (the shared one has none, so a hung Redis held this
            # check up for good)
            connection = None
            while not objRef.stopped:
                if connection is None:
                    connection = Redis(GenericQueueProcessor.redisHost, GenericQueueProcessor.redisPort,
                                       socket_timeout=2.0, socket_connect_timeout=2.0)
                healthy, why = checkRedisHealth(connection)
                objRef.redisChecks += 1
                if healthy != objRef.redisHealthy:
                    objRef.redisHealthy, objRef.redisHealthReason = healthy, why
                    if healthy:
                        printBoldGreen("Redis check: storing data again")
                    else:
                        printBoldRed(f"Redis check FAILED: {why}")
                        objRef.addItem(HeartbeatAndAlarmServer.beepMessage)
                    try:
                        logBoth('logInfo' if healthy else 'logCritical', HeartbeatAndAlarmServer.logSource,
                                "Redis check: OK again" if healthy else f"Redis check FAILED: {why}",
                                Logger.SUCCESS if healthy else Logger.PROBLEM)
                    except Exception:
                        noteSuppressed()
                if not healthy:
                    objRef.connectToRedis(forceRenew=True)
                    try:
                        reachable = bool(connection.ping())
                    except Exception:
                        reachable = False
                    if not reachable:
                        connection = None
                else:
                    reachable = True
                # CHANGES 499: Redis not answering at all for a few checks -> started in WSL (utils/RedisWslRestart.py)
                try:
                    done = objRef.redisWslStarter.onCheck(reachable)
                except Exception as e:
                    done = f"starting Redis in WSL failed: {type(e).__name__}: {e}"
                if done:
                    printBoldRed(done)
                    try:
                        logBoth('logCritical', HeartbeatAndAlarmServer.logSource, done, Logger.PROBLEM)
                    except Exception:
                        noteSuppressed()
                wait = interval if healthy else min(10.0, interval)
                end = time.monotonic() + wait
                while not objRef.stopped and time.monotonic() < end:
                    time.sleep(0.5)

        threading.Thread(name="Redis Health Check Thread", target=check, daemon=True).start()

    def launchConnectionAlarmMonitoringThread(self):
        objRef = self

        def monitorConnections():
            monitoringTimeGap = CosThetaConfigurator.getInstance().getCombinedHeartbeatConnectionStatusSleepInterval()
            logBoth('logInfo', HeartbeatAndAlarmServer.logSource,
                    f'Heartbeat monitoring interval: {monitoringTimeGap}s', Logger.GENERAL)

            counter: int = 0
            while not objRef.stopped:
                counter += 1
                startTime = time.monotonic()
                try:
                    # One multi-stream read instead of 5 sequential reads (each of which could block 0.5 s when a
                    # server was down, so one dead server delayed the status of all the others). Waits at most the
                    # monitoring interval, and only when no server has sent a heartbeat.
                    statuses = readAllHeartbeatsInHeartbeatServer(
                        objRef.redisConnectionQ,
                        block=int(monitoringTimeGap * 1000)
                    )

                    objRef.qrCodeServerConnectionStatus = statuses['qrcode']
                    objRef.cameraServerConnectionStatus = statuses['camera']
                    objRef.ioServerConnectionStatus = statuses['io']
                    objRef.databaseServerConnectionStatus = statuses['db']
                    objRef.frontendServerConnectionStatus = statuses['fe']

                    # ── update consecutive-down counters ─────────────────────────
                    def _update(current_status, counter_attr):
                        if not current_status:
                            setattr(objRef, counter_attr, getattr(objRef, counter_attr) + 1)
                        else:
                            setattr(objRef, counter_attr, 0)

                    _update(objRef.qrCodeServerConnectionStatus, 'consecutiveQRCodeServerConnectionDown')
                    _update(objRef.cameraServerConnectionStatus, 'consecutiveCameraServerConnectionStatusDown')
                    _update(objRef.ioServerConnectionStatus, 'consecutiveIOServerConnectionStatusDown')
                    _update(objRef.databaseServerConnectionStatus, 'consecutiveDatabaseServerConnectionStatusDown')
                    _update(objRef.frontendServerConnectionStatus, 'consecutiveFrontendServerConnectionStatusDown')

                    _MIN_ = HeartbeatAndAlarmServer.MINIMUM_CONSECUTIVE_DOWNS_NEEDED_FOR_ALARM

                    maxDisconnectionNumber = max(
                        objRef.consecutiveQRCodeServerConnectionDown,
                        objRef.consecutiveCameraServerConnectionStatusDown,
                        objRef.consecutiveIOServerConnectionStatusDown,
                        objRef.consecutiveDatabaseServerConnectionStatusDown,
                        objRef.consecutiveFrontendServerConnectionStatusDown,
                    )
                    if maxDisconnectionNumber > 10 and maxDisconnectionNumber % 10 == 0:
                        logBoth('logInfo', HeartbeatAndAlarmServer.logSource,
                                f"consecutiveDown: QR={objRef.consecutiveQRCodeServerConnectionDown}, "
                                f"Cam={objRef.consecutiveCameraServerConnectionStatusDown}, "
                                f"IO={objRef.consecutiveIOServerConnectionStatusDown}, "
                                f"DB={objRef.consecutiveDatabaseServerConnectionStatusDown}, "
                                f"FE={objRef.consecutiveFrontendServerConnectionStatusDown}",
                                Logger.GENERAL)

                    # ── send aggregated status to FE and IO ───────────────────────
                    sendHeartbeatsFromHeartbeatServerToFEServer(
                        redisConnection=objRef.redisConnectionQ,
                        cameraServerStatus=ALIVE if objRef.consecutiveCameraServerConnectionStatusDown < _MIN_ else DEAD,
                        qrCodeServerStatus=ALIVE if objRef.consecutiveQRCodeServerConnectionDown < _MIN_ else DEAD,
                        ioServerStatus=ALIVE if objRef.consecutiveIOServerConnectionStatusDown < _MIN_ else DEAD,
                        dbServerStatus=ALIVE if objRef.consecutiveDatabaseServerConnectionStatusDown < _MIN_ else DEAD,
                        redisStatus=ALIVE if objRef.redisHealthy else DEAD,
                    )

                    allok = all([
                        objRef.consecutiveQRCodeServerConnectionDown < _MIN_,
                        objRef.consecutiveCameraServerConnectionStatusDown < _MIN_,
                        objRef.consecutiveIOServerConnectionStatusDown < _MIN_,
                        objRef.consecutiveDatabaseServerConnectionStatusDown < _MIN_,
                        objRef.consecutiveFrontendServerConnectionStatusDown < _MIN_,
                        objRef.redisHealthy,
                    ])

                    # the combined status and each server's own: the IOServer acts per server (camera down -> the
                    # picture is NOT OK, DB down -> next cycle held, frontend down -> abort; QR code: nothing)
                    sendCombinedHeartbeatFromHeartbeatServerToIOServer(
                        redisConnection=objRef.redisConnectionQ,
                        combinedConnectionStatus=ALIVE if allok else DEAD,
                        serverStatuses={
                            "camera": ALIVE if objRef.consecutiveCameraServerConnectionStatusDown < _MIN_ else DEAD,
                            "qrcode": ALIVE if objRef.consecutiveQRCodeServerConnectionDown < _MIN_ else DEAD,
                            "io": ALIVE if objRef.consecutiveIOServerConnectionStatusDown < _MIN_ else DEAD,
                            "db": ALIVE if objRef.consecutiveDatabaseServerConnectionStatusDown < _MIN_ else DEAD,
                            "fe": ALIVE if objRef.consecutiveFrontendServerConnectionStatusDown < _MIN_ else DEAD,
                            "redis": ALIVE if objRef.redisHealthy else DEAD,
                        },
                    )

                    objRef.clearQueue()

                    # CHANGES 410: "System is ready" after every connection has been green for readySoundAfterSecs
                    objRef.seenAlive.update(name for name, alive in statuses.items() if alive)
                    objRef.readySoundStep(allok, time.monotonic())

                    if not allok:
                        if not objRef.alarmSoundedAtLeastOnceForCurrentDisconnection:
                            objRef.addItem(HeartbeatAndAlarmServer.beepMessage)
                            objRef.alarmSoundedAtLeastOnceForCurrentDisconnection = True
                            objRef.lastTimeAlarmSoundedInSecs = time.time()
                        else:
                            if time.time() - objRef.lastTimeAlarmSoundedInSecs > objRef.gapBetweenConnectionProblemAlarms:
                                objRef.addItem(HeartbeatAndAlarmServer.beepMessage)
                                objRef.lastTimeAlarmSoundedInSecs = time.time()
                        if maxDisconnectionNumber > 1 and maxDisconnectionNumber % 3 == 0:
                            logBoth('logTakeAction', HeartbeatAndAlarmServer.logSource,
                                    f'Connections NOT all OK: '
                                    f'QR={objRef.qrCodeServerConnectionStatus}, '
                                    f'Cam={objRef.cameraServerConnectionStatus}, '
                                    f'IO={objRef.ioServerConnectionStatus}, '
                                    f'DB={objRef.databaseServerConnectionStatus}, '
                                    f'FE={objRef.frontendServerConnectionStatus}',
                                    Logger.PROBLEM)
                    else:
                        objRef.alarmSoundedAtLeastOnceForCurrentDisconnection = False
                        if counter % 50 == 0:
                            logBoth('logTakeNote', HeartbeatAndAlarmServer.logSource,
                                    'All connections are ok', Logger.SUCCESS)

                except Exception as e:
                    logBoth('logTakeAction', HeartbeatAndAlarmServer.logSource,
                            f'Problem in monitorConnections: {e}', Logger.PROBLEM)
                    objRef.connectToRedis()

                # ── precise sleep: subtract actual elapsed time ───────────────────
                elapsed = time.monotonic() - startTime
                sleepTime = monitoringTimeGap - elapsed
                if sleepTime > 0:
                    time.sleep(sleepTime)

        monitoringThread = threading.Thread(
            name="Connection Alarm Monitoring Thread",
            target=monitorConnections,
            args=(),
            daemon=True,
        )
        monitoringThread.start()

    def launchThreadForBadComponentAlarm(self):
        objRef = self
        def sniffForAlarm():
            while not objRef.stopped:
                try:
                    alarmSignalReceived = readAlarmInHeartbeatServer(objRef.redisConnectionQ)
                    if alarmSignalReceived:
                        if HeartbeatAndAlarmServer.linux:
                            os.system(
                                '( speaker-test -t sine -f 1500 >/dev/null) & pid=$! ; sleep 0.4s ; kill -9 $pid ')
                        #       check sudo apt install beep
                        #       Then, use os.system("beep -f 1500 -l 400")
                        elif HeartbeatAndAlarmServer.windows:
                            # for i in range(CosThetaConfigurator.getInstance().getBeeperRepeats()):
                            #     winsound.Beep(1500, 500)
                            #     time.sleep(0.5)
                            winsound.PlaySound(HeartbeatAndAlarmServer.badComponentSoundFile, winsound.SND_FILENAME)

                except Exception:
                    objRef.connectToRedis(forceRenew=True)
                try:
                    time.sleep(1.0)
                except Exception:
                    noteSuppressed()
        monitorAlarmThread = threading.Thread(name="Alarm Monitoring Thread", target=sniffForAlarm, args=(), daemon = True)
        monitorAlarmThread.start()

    def launchThreadForOkSound(self):
        """CHANGES 406 / 409: the OK sound for every vision check passed, asked for by the camera server on oksound.q -
        one place, one sound for every OK. Since CHANGES 409 the sound is wavs/ok_sound.wav (playOkSoundFile; before:
        utils/VerdictSound.playOkSound's generated beep). OKs that arrive while it plays give one sound after it."""
        objRef = self
        if HeartbeatAndAlarmServer.okSoundOn and not os.path.isfile(HeartbeatAndAlarmServer.okSoundFile):
            logBoth('logCritical', HeartbeatAndAlarmServer.logSource,
                    f"OK sound file missing: {HeartbeatAndAlarmServer.okSoundFile} - no OK sound will be played", Logger.ISSUE)

        def listenForOk():
            while not objRef.stopped:
                try:
                    if readOkSoundInHeartbeatServer(objRef.redisConnectionQ, block=500):
                        objRef.playOkSoundFile()
                except Exception:
                    objRef.connectToRedis(forceRenew=True)
                    time.sleep(0.5)

        threading.Thread(name="OK Sound Thread", target=listenForOk, daemon=True).start()

    READY_SOUND_SERVERS = ("qrcode", "camera", "io", "db", "fe")

    def readySoundStep(self, allok: bool, now: float) -> bool:
        """CHANGES 410: called by the connection monitoring thread after each status round. Green = the same `allok` as
        the combined status (every server's lamp up and Redis healthy) and, since the lamps count a server as up until
        it has missed min.continuous.disconnections.to.send.alarm heartbeats, every server heard ALIVE at least once
        since this server started. Not green -> "System is ready" is due again; green for readySoundAfterSecs -> it is
        played once (its own thread; the monitoring loop does not wait). -> True when it was played now."""
        green = allok and all(name in self.seenAlive for name in HeartbeatAndAlarmServer.READY_SOUND_SERVERS)
        if not green:
            if not self.readySoundPending:
                logBoth('logInfo', HeartbeatAndAlarmServer.logSource,
                        "Connections not all green - 'System is ready' again once all are green for "
                        f"{HeartbeatAndAlarmServer.readySoundAfterSecs:g} s", Logger.GENERAL)
            self.readySoundPending = True
            self.allGreenSince = None
            return False
        if self.allGreenSince is None:
            self.allGreenSince = now
        if not self.readySoundPending or HeartbeatAndAlarmServer.readySoundAfterSecs <= 0:
            return False
        if now - self.allGreenSince < HeartbeatAndAlarmServer.readySoundAfterSecs:
            return False
        self.readySoundPending = False
        logBoth('logInfo', HeartbeatAndAlarmServer.logSource,
                f"All connections green for {HeartbeatAndAlarmServer.readySoundAfterSecs:g} s - 'System is ready'",
                Logger.SUCCESS)
        threading.Thread(name="Ready Sound", target=HeartbeatAndAlarmServer.playSoundFile,
                         args=(HeartbeatAndAlarmServer.connectedSoundFile,), daemon=True).start()
        return True

    @staticmethod
    def playSoundFile(path: str, wait: bool = True) -> str:
        """CHANGES 410: plays a WAV file (winsound, SND_NODEFAULT: never Windows' default sound in its place); wait=False
        returns at once (SND_ASYNC). -> "winsound", "missing" (no file) or "not Windows"."""
        if not HeartbeatAndAlarmServer.windows:
            return "not Windows"
        if not os.path.isfile(path):
            try:
                logBoth('logCritical', HeartbeatAndAlarmServer.logSource, f"Sound file missing: {path}", Logger.ISSUE)
            except Exception:
                noteSuppressed()
            return "missing"
        try:
            winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_NODEFAULT | (0 if wait else winsound.SND_ASYNC))
        except Exception:
            noteSuppressed()              # no sound device: nothing else is affected
        return "winsound"

    @staticmethod
    def playOkSoundFile() -> str:
        """CHANGES 409: plays wavs/ok_sound.wav and returns when it has played (called from the OK Sound Thread, so
        nothing else waits). -> how: "winsound", "off" (camera.ok.sound=False), "missing" (no file) or "not Windows".
        SND_NODEFAULT: never Windows' default sound in its place."""
        if not HeartbeatAndAlarmServer.okSoundOn:
            return "off"
        if not HeartbeatAndAlarmServer.windows:
            return "not Windows"
        if not os.path.isfile(HeartbeatAndAlarmServer.okSoundFile):
            return "missing"
        try:
            winsound.PlaySound(HeartbeatAndAlarmServer.okSoundFile, winsound.SND_FILENAME | winsound.SND_NODEFAULT)
        except Exception:
            noteSuppressed()              # no sound device: the check result is not affected
        return "winsound"

    def preWorkLoop(self):
        return

    def processItem(self, item : Any) -> Any :
        if HeartbeatAndAlarmServer.linux:
            os.system('( speaker-test -t sine -f 1500 >/dev/null) & pid=$! ; sleep 0.4s ; kill -9 $pid ')
        #       check sudo apt install beep
        #       Then, use os.system("beep -f 1500 -l 400")
        elif HeartbeatAndAlarmServer.windows:
            # for i in range(CosThetaConfigurator.getInstance().getBeeperRepeats()):
            #     winsound.Beep(1500, 500)
            #     time.sleep(0.5)
            winsound.PlaySound(HeartbeatAndAlarmServer.disconnectedSoundFile, winsound.SND_FILENAME)
        return None

    def postWorkLoop(self):
        return

def playChooseModeSound() -> str:
    """CHANGES 410: "Choose Test or Production" as the mode dialog comes up - called by MainProgram just before
    chooseMode(), when the heartbeat server's process is not running yet (it starts after the login), so this one sound is
    played in MainProgram's process; the file and the player stay here with every other sound. Does not wait."""
    return HeartbeatAndAlarmServer.playSoundFile(HeartbeatAndAlarmServer.chooseModeSoundFile, wait=False)

def startHeartbeatAndAlarmServer():
    hdServer=HeartbeatAndAlarmServer()
    hdServer.start()
    logBoth('logInfo', HeartbeatAndAlarmServer.logSource, "Started HeartbeatAndAlarmServer", Logger.GENERAL)
    hdServer.join()
    sys.exit(0)

# testRedisConnection = Redis(CosThetaConfigurator.getInstance().getRedisHost(), CosThetaConfigurator.getInstance().getRedisPort(), retry_on_timeout=True)
# testRedisConnection.flushdb()
# clearQueues(testRedisConnection)
# startHeartbeatServerAndAlarm()