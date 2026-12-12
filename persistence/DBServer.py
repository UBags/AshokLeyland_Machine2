import sys
import time
import threading
import os
from typing import Union
from datetime import datetime

import numpy as np
import psycopg2
from psycopg2 import Error
import pprint

from redis import Redis

# From persistence package
import persistence
from persistence.Persistence import (setDatabaseName, makeFoldersForImages, getDatabaseName, getSchemaName, getDataSubFolder, checkConnection, PersistentDBConnection, checkIfDatabaseExists, checkIfQRCodeExists, insertData, getFolderForKnuckleImages, getFolderForHubAndBottomBearingImages, getFolderForTopBearingImages, getFolderForNutAndPlateWasherImages, getFolderForSplitPinAndWasherImages, getFolderForCapImages, getFolderForBungAndNoBungImages)

# From utils package
from utils.QRCodeHelper import getModel_LHSRHS_AndTonnage
from utils.CosThetaFileUtils import (
    getFileNameForSaving,
    saveFileWithFullPath,
)
from utils.RedisUtils import (
    readCycleSettingsForQRCode,
    readDataInDatabaseServerFromFEServer,
    acknowledgeRecordInDatabaseServer,
    fe2dbq,
    sendHeartbeatFromDBServerToHeartbeatServer,
    getStopCommandFromQueue,
    sendStoppedResponseFromDatabaseServer,
    validate_image,
    ALIVE,
    DEAD,
)

# From BaseUtils
from BaseUtils import getFullyQualifiedName, getCurrentTime

from utils.CosThetaPrintUtils import (printBoldBlue,
    printBlue,
    printBoldGreen,
    printBoldRed,
    printBoldYellow
)

# From logutils
from logutils.SlaveLoggers import (
    SlaveFileLogger,
    SlaveConsoleLogger,
    Logger,
)

# From Configuration
from Configuration import CosThetaConfigurator
CosThetaConfigurator.getInstance()  # needs to be called to ensure that configurations are properly loaded

class _RecordSkipped(Exception):
    """This record's attempt ended early and was already counted (handleFailedInsert)."""


class DataPersistence():
    logSource = getFullyQualifiedName(__file__)
    # was a fixed 5 s sleep between single reads
    IDLE_POLL_SECS : float = CosThetaConfigurator.getTuning("db.idle.poll.sec", 1.0, minimum=0.05)
    # after this, the record is written to disk (FailedRecords/) and removed from the queue
    MAX_INSERT_ATTEMPTS : int = CosThetaConfigurator.getTuning("db.insert.max.attempts", 3, minimum=1)
    # gap between two attempts at the same record (CHANGES 110; was back to back)
    INSERT_RETRY_GAP_SECS : float = CosThetaConfigurator.getTuning("db.insert.retry.gap.sec", 5.0, minimum=0.0)

    def __init__(self, mode: str, username: str | None, **kwargs) -> None:
        super().__init__()
        from logutils.LogSettings import setLogProcess
        setLogProcess("dbserver")         # per-server log level, crash capture, live configuration
        self.mode : str = mode
        self.username : str = username
        DataPersistence.logSource = getFullyQualifiedName(__file__, __class__)
        setDatabaseName(self.mode)
        makeFoldersForImages(self.mode)
        # printBoldBlue(f"{getCurrentMode() = }, {getDatabaseName() = }, {getDataSubFolder() = }")
        # print(f"{getFolderForKnuckleImages() = }")
        self.kwargs = kwargs
        self.stopped : bool = False
        self.stopRequested : bool = False
        # an insert failed after the stop command: the database is taken as down for the rest of the drain, and the
        # records still on fe2db.q go to FailedRecords/ without another attempt (CHANGES 157)
        self.failedAfterStop : bool = False
        self.failedAttempts : dict = {}
        self.savedPictureFiles : dict = {}    # messageId -> {column: picture file}: saved once, reused on a retry
        self.heartbeatDbConnection = None     # the heartbeat thread's kept-open connection, made there (CHANGES 110)
        self.hostname : str = CosThetaConfigurator.getInstance().getRedisHost()
        self.port : int = CosThetaConfigurator.getInstance().getRedisPort()
        # printBoldYellow(f"Reached 1 in DataPersistence")
        self.redisConnection : Union[Redis, None] = None
        self.clientRedisConnected : bool = False
        self.heartbeatRedisConnection : Union[Redis, None] = None
        self.heartbeatRedisConnected : bool = False
        # printBoldYellow(f"Reached 2 in DataPersistence")
        self.connectToRedis(True)
        # printBoldYellow(f"Reached 3 in DataPersistence")
        self.startPersistenceAndHeartbeatThreads()
        self.currentModelName : str | None = None
        SlaveFileLogger.getInstance().logInfo(DataPersistence.logSource,
                                              "Started DB Server",
                                              Logger.GENERAL)
        SlaveConsoleLogger.getInstance().logInfo(DataPersistence.logSource,
                                                 "Started DB Server",
                                                 Logger.GENERAL)
        # printBoldYellow(f"Reached 6 in DataPersistence")
        printBoldBlue("*****************")
        printBlue("Started DB Server")
        printBoldBlue("*****************")
        # printBoldYellow(f"Reached 7 in DataPersistence")

        # printAllVariables()

    # def stop(self) -> None:
    #     self.stopped = True
    #     # printBoldRed("Stopping DB Server")
    #     print("DEBUG: Stop flag set to True")
    #
    #     # Add thread joining
    #     if hasattr(self, 'persistence_thread') and self.persistence_thread:
    #         print("DEBUG: Waiting for persistence thread to finish...")
    #         self.persistence_thread.join(timeout=5)
    #         print("DEBUG: Persistence thread finished")

    def stop(self) -> None:
        import sys

        print("=" * 60)
        print("DEBUG: stop() called")
        print(f"DEBUG: Current stopped state: {self.stopped}")
        self.stopped = True
        print("DEBUG: Stop flag set to True")

        # List all active threads
        print(f"DEBUG: Active threads before join: {threading.active_count()}")
        for t in threading.enumerate():
            print(f"  - Thread: {t.name}, daemon={t.daemon}, alive={t.is_alive()}")

        # Join the main work thread
        if hasattr(self, 'threadForDoingMainWork') and self.threadForDoingMainWork:
            print(
                f"DEBUG: Waiting for threadForDoingMainWork to finish (alive={self.threadForDoingMainWork.is_alive()})...")
            self.threadForDoingMainWork.join(timeout=5)
            if self.threadForDoingMainWork.is_alive():
                print("WARNING: threadForDoingMainWork did not terminate within timeout!")
            else:
                print("DEBUG: threadForDoingMainWork finished")
        else:
            print("DEBUG: threadForDoingMainWork not found")

        # Join the heartbeat thread
        if hasattr(self, 'heartbeatThread') and self.heartbeatThread:
            print(f"DEBUG: Waiting for heartbeatThread to finish (alive={self.heartbeatThread.is_alive()})...")
            self.heartbeatThread.join(timeout=5)
            if self.heartbeatThread.is_alive():
                print("WARNING: heartbeatThread did not terminate within timeout!")
            else:
                print("DEBUG: heartbeatThread finished")
        else:
            print("DEBUG: heartbeatThread not found")

        # List remaining active threads
        print(f"DEBUG: Active threads after join: {threading.active_count()}")
        for t in threading.enumerate():
            print(f"  - Thread: {t.name}, daemon={t.daemon}, alive={t.is_alive()}")
        print("=" * 60)

    def connectToRedis(self, forceRenew=False) -> None:
        if forceRenew:
            self.redisConnection = None
            self.clientRedisConnected = False
            self.heartbeatRedisConnection = None
            self.heartbeatRedisConnected = False
        if not self.clientRedisConnected:
            try:
                self.redisConnection = Redis(self.hostname, self.port, retry_on_timeout=True)
                self.clientRedisConnected = True
                SlaveFileLogger.getInstance().logTakeNote(DataPersistence.logSource,
                                                          f"Redis Connection in {DataPersistence.logSource} is {self.redisConnection} in process {os.getpid()}",
                                                          Logger.SUCCESS)
                SlaveConsoleLogger.getInstance().logTakeAction(DataPersistence.logSource,
                                                               f"Redis Connection in {DataPersistence.logSource} is {self.redisConnection} in process {os.getpid()}",
                                                               Logger.SUCCESS)
            except Exception:
                self.clientRedisConnected = False
                SlaveFileLogger.getInstance().logTakeAction(DataPersistence.logSource,
                                                            f"Could not get Redis Connection in {DataPersistence.logSource} in process {os.getpid()}",
                                                            Logger.PROBLEM)
                SlaveConsoleLogger.getInstance().logTakeAction(DataPersistence.logSource,
                                                               f"Could not get Redis Connection in {DataPersistence.logSource} in process {os.getpid()}",
                                                               Logger.PROBLEM)
        if not self.heartbeatRedisConnected:
            try:
                self.heartbeatRedisConnection = Redis(self.hostname, self.port, retry_on_timeout=True)
                self.heartbeatRedisConnected = True
                SlaveFileLogger.getInstance().logTakeNote(DataPersistence.logSource,
                                                          f"Redis Connection in {DataPersistence.logSource} is {self.heartbeatRedisConnection} in process {os.getpid()}",
                                                          Logger.SUCCESS)
                SlaveConsoleLogger.getInstance().logTakeAction(DataPersistence.logSource,
                                                               f"Redis Connection in {DataPersistence.logSource} is {self.heartbeatRedisConnection} in process {os.getpid()}",
                                                               Logger.SUCCESS)
            except Exception:
                self.heartbeatRedisConnected = False
                SlaveFileLogger.getInstance().logTakeAction(DataPersistence.logSource,
                                                            f"Could not get Redis Connection for heartneat in {DataPersistence.logSource} in process {os.getpid()}",
                                                            Logger.PROBLEM)
                SlaveConsoleLogger.getInstance().logTakeAction(DataPersistence.logSource,
                                                               f"Could not get Redis Connection for heartneat in {DataPersistence.logSource} in process {os.getpid()}",
                                                               Logger.PROBLEM)

    def saveKnuckleImage(self, image: Union[np.ndarray, None]):
        if validate_image(image):
            fName = getFileNameForSaving()
            if self.currentModelName is not None:
                fName = f"{getFolderForKnuckleImages()}{self.currentModelName}/{fName}"
            else:
                fName = f"{getFolderForKnuckleImages()}{fName}"
            # printBoldYellow(f"Trying to save image to path {fName}")
            saveFileWithFullPath(image, fName)
            return fName
        return ""

    def saveHubAndBottomBearingImage(self, image: Union[np.ndarray, None]):
        if validate_image(image):
            fName = getFileNameForSaving()
            if self.currentModelName is not None:
                fName = f"{getFolderForHubAndBottomBearingImages()}{self.currentModelName}/{fName}"
            else:
                fName = f"{getFolderForHubAndBottomBearingImages()}{fName}"
            saveFileWithFullPath(image, fName)
            return fName
        return ""

    def saveTopBearingImage(self, image: Union[np.ndarray, None]):
        if validate_image(image):
            fName = getFileNameForSaving()
            if self.currentModelName is not None:
                fName = f"{getFolderForTopBearingImages()}{self.currentModelName}/{fName}"
            else:
                fName = f"{getFolderForTopBearingImages()}{fName}"
            saveFileWithFullPath(image, fName)
            return fName
        return ""

    def saveNutAndPlateWasherImage(self, image: Union[np.ndarray, None]):
        if validate_image(image):
            fName = getFileNameForSaving()
            if self.currentModelName is not None:
                fName = f"{getFolderForNutAndPlateWasherImages()}{self.currentModelName}/{fName}"
            else:
                fName = f"{getFolderForNutAndPlateWasherImages()}{fName}"
            saveFileWithFullPath(image, fName)
            return fName
        return ""

    def saveSplitPinAndWasherImages(self, image: Union[np.ndarray, None]):
        if validate_image(image):
            fName = getFileNameForSaving()
            if self.currentModelName is not None:
                fName = f"{getFolderForSplitPinAndWasherImages()}{self.currentModelName}/{fName}"
            else:
                fName = f"{getFolderForSplitPinAndWasherImages()}{fName}"
            saveFileWithFullPath(image, fName)
            return fName
        return ""

    def saveCapImage(self, image: Union[np.ndarray, None]):
        if validate_image(image):
            fName = getFileNameForSaving()
            if self.currentModelName is not None:
                fName = f"{getFolderForCapImages()}{self.currentModelName}/{fName}"
            else:
                fName = f"{getFolderForCapImages()}{fName}"
            saveFileWithFullPath(image, fName)
            return fName
        return ""

    def saveBungAndNoBungImage(self, image: Union[np.ndarray, None]):
        if validate_image(image):
            fName = getFileNameForSaving()
            if self.currentModelName is not None:
                fName = f"{getFolderForBungAndNoBungImages()}{self.currentModelName}/{fName}"
            else:
                fName = f"{getFolderForBungAndNoBungImages()}{fName}"
            saveFileWithFullPath(image, fName)
            return fName
        return ""

    def doWork(self) -> None:
        SlaveFileLogger.getInstance().logTakeNote(DataPersistence.logSource,
                                                  "In DBServer, starting doWork",
                                                  Logger.GENERAL)
        SlaveConsoleLogger.getInstance().logTakeNote(DataPersistence.logSource,
                                                     "In DBServer, starting doWork",
                                                     Logger.SUCCESS)
        # printBoldYellow(f"Starting doWork() in DataPersistence")
        savedRecords : int = 0
        hadData : bool = False
        while not self.stopped:
            self.lastWorkLoopAt = time.monotonic()
            # Pending records are processed back-to-back (FIFO); the loop only idles when fe2db.q is empty.
            if not hadData:
                if self.stopRequested:
                    printBoldRed("DBServer: fe2db.q drained after stop command; stopping")
                    self.stopped = True
                    self.reportDrained()
                    break
                time.sleep(DataPersistence.IDLE_POLL_SECS)
            if self.stopped:
                print("DEBUG: doWork detected stop flag, exiting")
                break
            hadData = False
            messageId = None
            try:
                genuineDataReceived = False
                try:
                    (genuineDataReceived, timeOfMessage, qrCode,
                            knucklePicture, knuckleCheckResult, knuckleCheckDatetime,
                            hubAndBottomBearingPicture, hubAndBottomBearingCheckResult, hubAndBottomBearingCheckDatetime,
                            topBearingPicture, topBearingCheckResult, topBearingCheckDatetime,
                            nutAndPlateWasherPicture, nutAndPlateWasherCheckResult, nutAndPlateWasherCheckDatetime,
                            tighteningTorque1, tighteningTorque1Result, tighteningTorque1Datetime,
                            componentPressBungPicture, componentPressBungCheckResult, componentPressBungCheckDatetime,
                            componentPressDone, componentPressDoneDatetime,
                            noBungPicture, noBungCheckResult, noBungCheckDatetime,
                            tighteningTorque2, tighteningTorque2Result, tighteningTorque2Datetime,
                            splitPinAndWasherPicture, splitPinAndWasherCheckResult, splitPinAndWasherCheckDatetime,
                            capPicture, capCheckResult, capCheckDatetime,
                            capPressBungPicture, capPressBungCheckResult, capPressBungCheckDatetime,
                            capPressDone, capPressDoneDatetime,
                            freeRotationTorque1, freeRotationTorque1Result, freeRotationTorque1Datetime,
                            overallResult, tighteningTorque1RotationDone, tighteningTorque2RotationDone,
                            aborted, abortReason, bypassed, recordRemarks,
                            messageId) = readDataInDatabaseServerFromFEServer(
                                redisConnection=self.redisConnection, deleteAfterRead=False, returnMessageId=True,
                                returnRotationDone=True, returnAbort=True, returnBypassed=True, returnRemarks=True)
                except Exception as e:
                    printBoldYellow(f"Encountered exception {e} in readDataInDatabaseServerFromFEServer()")

                # printBoldYellow(f"Read data in doWork() of DataPersistence")

                if genuineDataReceived:
                    hadData = True
                    model, lhs_rhs, tonnage = getModel_LHSRHS_AndTonnage(qrCode)
                    self.currentModelName = model
                    # printBoldGreen(f"Successfully fetched data from the queue in doWork()")
                    # The pictures are saved once per record: a retried insert reuses the files (before, every attempt
                    # saved them again). A save that fails (disk full) counts as a failed attempt, with the retry gap.
                    pictureFiles = self.savedPictureFiles.get(messageId)
                    if pictureFiles is None:
                        try:
                            pictureFiles = {
                                "check_knuckle_imagefile": self.saveKnuckleImage(knucklePicture),
                                "check_hub_and_bottom_bearing_imagefile": self.saveHubAndBottomBearingImage(hubAndBottomBearingPicture),
                                "check_top_bearing_imagefile": self.saveTopBearingImage(topBearingPicture),
                                "check_nut_and_platewasher_imagefile": self.saveNutAndPlateWasherImage(nutAndPlateWasherPicture),
                                "check_bung_for_component_press_imagefile": self.saveBungAndNoBungImage(componentPressBungPicture),
                                "check_no_bung_imagefile": self.saveBungAndNoBungImage(noBungPicture),
                                "check_splitpin_and_washer_imagefile": self.saveSplitPinAndWasherImages(splitPinAndWasherPicture),
                                "check_cap_imagefile": self.saveCapImage(capPicture),
                                "check_bung_cap_press_imagefile": self.saveBungAndNoBungImage(capPressBungPicture),
                            }
                        except Exception as saveError:
                            self.currentModelName = None
                            self.handleFailedInsert(messageId, qrCode, f"pictures could not be saved ({saveError!r})")
                            raise _RecordSkipped() from saveError
                        if messageId is not None:
                            self.savedPictureFiles[messageId] = pictureFiles
                        SlaveFileLogger.getInstance().logInfo(DataPersistence.logSource,
                                                              "Finished savings images",
                                                              Logger.SUCCESS)
                    if self.stopRequested and self.failedAfterStop:
                        # the database already failed during this drain: to disk at once (MainProgram is waiting)
                        self.currentModelName = None
                        self.handleFailedInsert(messageId, qrCode, "not tried: an insert already failed after the "
                                                                   "stop command")
                        raise _RecordSkipped()
                    knucklePictureFile : str = pictureFiles["check_knuckle_imagefile"]
                    hubAndBottomBearingPictureFile : str = pictureFiles["check_hub_and_bottom_bearing_imagefile"]
                    topBearingPictureFile : str = pictureFiles["check_top_bearing_imagefile"]
                    nutAndPlateWasherPictureFile : str = pictureFiles["check_nut_and_platewasher_imagefile"]
                    bungForComponentPressFile : str = pictureFiles["check_bung_for_component_press_imagefile"]
                    noBungFile : str = pictureFiles["check_no_bung_imagefile"]
                    splitPinAndWasherFile : str = pictureFiles["check_splitpin_and_washer_imagefile"]
                    capPictureFile = pictureFiles["check_cap_imagefile"]
                    bungCapPressFile : str = pictureFiles["check_bung_cap_press_imagefile"]
                    # tStamp = getYMDHMSmFormatFromTimeDotTime(timeOfMessage)[:-4]
                    tStamp = datetime.fromtimestamp(float(timeOfMessage)).strftime('%Y-%m-%d %H:%M:%S')
                    from logutils.LogSettings import setLocalCycleContext
                    setLocalCycleContext(qrCode)      # this record's QR code on every log line while storing it
                    qrCodeExists = checkIfQRCodeExists(qr_code=qrCode, db_name=getDatabaseName())

                    # print("=" * 80)
                    # print("DEBUG: About to call insertData()")
                    # print(f"db_name = {getDatabaseName()}")
                    # print(f"qr_code = {qrCode}")
                    # print(f"model_name = {model}")
                    # print(f"component_assembly_start_datetime = {tStamp}")
                    # print(f"check_knuckle_result = {knuckleCheckResult}")
                    # print(f"check_knuckle_datetime = {knuckleCheckDatetime}")
                    # print("=" * 80)

                    # machine settings the IOServer wrote to the PLC for this component (state 2); None if not published
                    cycleSettings = readCycleSettingsForQRCode(self.redisConnection, qrCode)
                    try:
                        success = insertData(
                            db_name = getDatabaseName(),
                            qr_code = qrCode,
                            model_name = model,
                            lhs_rhs= lhs_rhs,
                            model_tonnage = tonnage,
                            component_assembly_start_datetime = tStamp,
                            check_knuckle_imagefile = knucklePictureFile,
                            check_knuckle_result = knuckleCheckResult,
                            check_knuckle_datetime = knuckleCheckDatetime,
                            check_hub_and_bottom_bearing_imagefile = hubAndBottomBearingPictureFile,
                            check_hub_and_bottom_bearing_result = hubAndBottomBearingCheckResult,
                            check_hub_and_bottom_bearing_datetime = hubAndBottomBearingCheckDatetime,
                            check_top_bearing_imagefile = topBearingPictureFile,
                            check_top_bearing_result = topBearingCheckResult,
                            check_top_bearing_datetime = topBearingCheckDatetime,
                            check_nut_and_platewasher_imagefile = nutAndPlateWasherPictureFile,
                            check_nut_and_platewasher_result = nutAndPlateWasherCheckResult,
                            check_nut_and_platewasher_datetime = nutAndPlateWasherCheckDatetime,
                            nut_tightening_torque_1 = float(tighteningTorque1),
                            nut_tightening_torque_1_result = tighteningTorque1Result,
                            nut_tightening_torque_1_datetime = tighteningTorque1Datetime,
                            check_bung_for_component_press_imagefile= bungForComponentPressFile,
                            check_bung_for_component_press_result= componentPressBungCheckResult,
                            check_bung_for_component_press_datetime= componentPressBungCheckDatetime,
                            component_press_done = componentPressDone,
                            component_press_datetime = componentPressDoneDatetime,
                            check_no_bung_imagefile= noBungFile,
                            check_no_bung_result= noBungCheckResult,
                            check_no_bung_datetime= noBungCheckDatetime,
                            nut_tightening_torque_2 = float(tighteningTorque2),
                            nut_tightening_torque_2_result = tighteningTorque2Result,
                            nut_tightening_torque_2_datetime = tighteningTorque2Datetime,
                            check_splitpin_and_washer_imagefile = splitPinAndWasherFile,
                            check_splitpin_and_washer_result = splitPinAndWasherCheckResult,
                            check_splitpin_and_washer_datetime = splitPinAndWasherCheckDatetime,
                            check_cap_imagefile = capPictureFile,
                            check_cap_result = capCheckResult,
                            check_cap_datetime = capCheckDatetime,
                            check_bung_cap_press_imagefile= bungCapPressFile,
                            check_bung_cap_press_result= capPressBungCheckResult,
                            check_bung_cap_press_datetime= capPressBungCheckDatetime,
                            cap_press_done = capPressDone,
                            cap_press_datetime = capPressDoneDatetime,
                            free_rotation_torque_1 = float(freeRotationTorque1),
                            free_rotation_torque_1_result = freeRotationTorque1Result,
                            free_rotation_torque_1_datetime = freeRotationTorque1Datetime,
                            ok_notok_result = overallResult,
                            username = self.username,
                            # the frontend's remarks (CHANGES 307: split pin check switched off) after DUPLICATE
                            remarks = "; ".join(r for r in ("DUPLICATE" if qrCodeExists else "", recordRemarks) if r)[:255],
                            setting_rotation_rpm = cycleSettings.get("rotation_rpm"),
                            setting_tightening_torque1_setpoint = cycleSettings.get("tightening_torque1_setpoint"),
                            setting_tightening_torque2_setpoint = cycleSettings.get("tightening_torque2_setpoint"),
                            setting_no_of_rotation1_ccw = cycleSettings.get("no_of_rotation1_ccw"),
                            setting_no_of_rotation1_cw = cycleSettings.get("no_of_rotation1_cw"),
                            setting_rotation_order = cycleSettings.get("rotation_order"),
                            # Station 2 first tightening speeds / changeover torque written (CHANGES 474)
                            setting_initial_tightening_speed = cycleSettings.get("initial_tightening_speed"),
                            setting_final_tightening_speed = cycleSettings.get("final_tightening_speed"),
                            setting_initial_hub_rotation_speed = cycleSettings.get("initial_hub_rotation_speed"),
                            setting_final_hub_rotation_speed = cycleSettings.get("final_hub_rotation_speed"),
                            setting_torque_for_speed_changeover = cycleSettings.get("torque_for_speed_changeover"),
                            nut_tightening_torque_1_rotation_done = tighteningTorque1RotationDone,
                            nut_tightening_torque_2_rotation_done = tighteningTorque2RotationDone,
                            aborted = aborted, abort_reason = abortReason,
                            bypassed_press_and_tightening2 = bypassed)
                        if success:
                            acknowledgeRecordInDatabaseServer(self.redisConnection, messageId)
                            self.failedAttempts.pop(messageId, None)
                            self.savedPictureFiles.pop(messageId, None)
                            savedRecords += 1
                            printBoldGreen(f"Inserted record number {savedRecords} successfully in database")
                            SlaveFileLogger.getInstance().logInfo(DataPersistence.logSource,
                                                                  f"Inserted record number {savedRecords} successfully in database",
                                                                  Logger.SUCCESS)
                        else:
                            printBoldYellow(f"Record not inserted for QR code {qrCode}")
                            SlaveFileLogger.getInstance().logTakeAction(DataPersistence.logSource,
                                                                  "Failed to insert record in database",
                                                                  Logger.ISSUE)
                            self.handleFailedInsert(messageId, qrCode, "insertData() returned False")
                        self.currentModelName = None
                    except (Exception, Error) as error:
                        printBoldRed(f"Error {error} while inserting data for QR code {qrCode} in schema {getSchemaName()} in database {getDatabaseName()} due to {error}")
                        SlaveFileLogger.getInstance().logTakeNote(DataPersistence.logSource,
                                                                  f"Error {error} while inserting data for QR code {qrCode} in schema {getSchemaName()} in database {getDatabaseName()} due to {error}",
                                                                  Logger.RISK)
                        SlaveConsoleLogger.getInstance().logTakeNote(DataPersistence.logSource,
                                                                     f"Error {error} while inserting data for QR code {qrCode} in schema {getSchemaName()} in database {getDatabaseName()} due to {error}",
                                                                     Logger.RISK)
                        self.currentModelName = None
                        self.handleFailedInsert(messageId, qrCode, f"{error}")
                else:
                    # printBoldYellow(f"No data received in doWork() - waiting...")
                    pass

                if (savedRecords % 50 == 0):
                    SlaveConsoleLogger.getInstance().logInfo(DataPersistence.logSource,
                                                             f"Saved {savedRecords} records overall since the last start",
                                                             Logger.SUCCESS)
                else:
                    # print(f"Got None in {id}")
                    pass

            except _RecordSkipped:
                pass                                    # already counted as a failed attempt (handleFailedInsert)
            except (Exception, Error) as error1:
                printBoldRed(f"Error in DBServer in process {os.getpid()} due to {error1}")
                SlaveFileLogger.getInstance().logTakeAction(DataPersistence.logSource,
                                                            f"Error in DBServer in process {os.getpid()} due to {error1}",
                                                            Logger.PROBLEM)
                SlaveConsoleLogger.getInstance().logTakeAction(DataPersistence.logSource,
                                                               f"Error in DBServer in process {os.getpid()} due to {error1}",
                                                               Logger.PROBLEM)
            try:
                _, shallStop = getStopCommandFromQueue(self.redisConnection)
                if shallStop and not self.stopRequested:
                    printBoldRed(f"Got stop command in process {os.getpid()} in DBServer; draining fe2db.q first")
                    self.stopRequested = True
            except Exception:
                self.connectToRedis(True)
        printBoldRed("In DBServer, stopping doWork")
        print("DEBUG: Exiting doWork loop")

    def handleFailedInsert(self, messageId, qrCode: str, reason: str) -> None:
        """A failed insert leaves the record on fe2db.q to be retried. After MAX_INSERT_ATTEMPTS it is written as JSON to
        <basefolder><Test|Production>/FailedRecords/ (images are already on disk) and removed, so one bad record cannot
        block the queue and nothing is silently lost."""
        if messageId is None:
            return
        attempts = self.failedAttempts.get(messageId, 0) + 1
        self.failedAttempts[messageId] = attempts
        if self.stopRequested:
            # after the stop command no retry: MainProgram ends the servers once the queue is drained (or its wait
            # runs out), and the next start flushes Redis - so the record goes to disk now (CHANGES 157)
            self.failedAfterStop = True
            reason = f"{reason} (after the stop command: written to disk without a retry)"
        elif attempts < DataPersistence.MAX_INSERT_ATTEMPTS:
            printBoldYellow(f"Insert attempt {attempts} failed for QR {qrCode}; will retry in "
                            f"{DataPersistence.INSERT_RETRY_GAP_SECS:g} s ({reason})")
            self._waitBeforeRetry()
            return
        try:
            import json
            folder = f"{CosThetaConfigurator.getInstance().getBaseFolderForImages()}{getDataSubFolder()}FailedRecords/"
            os.makedirs(folder, exist_ok=True)
            entries = self.redisConnection.xrange(fe2dbq, min=messageId, max=messageId, count=1)
            record = {}
            if entries:
                for k, v in entries[0][1].items():
                    key = k.decode("utf-8") if isinstance(k, bytes) else str(k)
                    if isinstance(v, bytes) and v[:4] == b"\x89PNG":
                        record[key] = f"<png image, {len(v)} bytes - file in _pictureFiles>"
                    else:
                        record[key] = v.decode("utf-8", errors="replace") if isinstance(v, bytes) else str(v)
            record["_failureReason"] = reason
            record["_attempts"] = attempts
            # where this record's pictures were saved (column -> file; "" = no picture), so the record can be
            # entered later with its pictures
            record["_pictureFiles"] = dict(self.savedPictureFiles.get(messageId) or {})
            safeQR = "".join(ch if ch.isalnum() else "_" for ch in (qrCode or "noQR"))[:60]
            fileName = f"{folder}{datetime.now().strftime('%Y-%m-%d-%H-%M-%S')}_{safeQR}.json"
            with open(fileName, "w", encoding="utf-8") as f:
                json.dump(record, f, indent=2)
            acknowledgeRecordInDatabaseServer(self.redisConnection, messageId)
            self.failedAttempts.pop(messageId, None)
            self.savedPictureFiles.pop(messageId, None)
            msg = f"Record for QR {qrCode} could not be stored after {attempts} attempts; written to {fileName}"
            printBoldRed(msg)
            SlaveFileLogger.getInstance().logTakeAction(DataPersistence.logSource, msg, Logger.PROBLEM)
            SlaveConsoleLogger.getInstance().logTakeAction(DataPersistence.logSource, msg, Logger.PROBLEM)
        except Exception as e:
            printBoldRed(f"Could not write failed record for QR {qrCode} to disk: {e}; it stays on {fe2dbq}")
            if self.stopRequested:                      # _waitBeforeRetry returns at once after a stop command
                time.sleep(0.5)
            else:
                self._waitBeforeRetry()                 # e.g. disk full: do not spin on the same record

    def reportDrained(self) -> None:
        """fe2db.q is drained after the stop command: tell MainProgram, which waits for this before ending the server
        processes (CHANGES 157)."""
        try:
            sent = sendStoppedResponseFromDatabaseServer(self.redisConnection)
        except Exception as e:
            sent = False
            printBoldRed(f"DBServer: could not send the stopped response ({e})")
        message = ("fe2db.q drained after the stop command; stopped response sent to MainProgram" if sent else
                   "fe2db.q drained after the stop command; the stopped response could not be sent")
        try:
            SlaveFileLogger.getInstance().logInfo(DataPersistence.logSource, message,
                                                  Logger.SUCCESS if sent else Logger.RISK)
        except Exception:
            pass

    def _waitBeforeRetry(self) -> None:
        """The gap before the next attempt at a failed record (ends early when the server is stopped or a stop command
        came: the next attempt is then the last one, CHANGES 157)."""
        end = time.monotonic() + DataPersistence.INSERT_RETRY_GAP_SECS
        while not self.stopped and not self.stopRequested and time.monotonic() < end:
            self.lastWorkLoopAt = time.monotonic()      # waiting on purpose: not a stuck work thread
            time.sleep(0.1)

    def sendHeartbeat(self) -> None:
        sleepTime = CosThetaConfigurator.getInstance().getDatabaseConnectionStatusSleepInterval()
        if getattr(self, "heartbeatDbConnection", None) is None:
            self.heartbeatDbConnection = PersistentDBConnection()     # this thread's own connection
        while not self.stopped:
            try:
                # one kept-open connection, checked with SELECT 1 (was a new connection every interval; CHANGES 110)
                connected = self.heartbeatDbConnection.check(getDatabaseName())
                if connected and self.workers.problemsLogged(log=lambda m: printBoldRed(m)):
                    connected = False            # the thread that saves the records died or is stuck
                if connected:
                    # printBoldGreen(f"Connected. Sending heartbeat with OK")
                    if self.heartbeatRedisConnected:
                        sendHeartbeatFromDBServerToHeartbeatServer(self.heartbeatRedisConnection, ALIVE)
                    else:
                        self.connectToRedis(forceRenew=True)
                else:
                    # printBoldRed(f"Not Connected. Sending heartbeat with Not OK")
                    if self.heartbeatRedisConnected:
                        sendHeartbeatFromDBServerToHeartbeatServer(self.heartbeatRedisConnection, DEAD)
                    else:
                        self.connectToRedis(forceRenew=True)
            except Exception:
                SlaveFileLogger.getInstance().logTakeAction(DataPersistence.logSource,
                                                            "Could not send heartbeat from DBServer",
                                                            Logger.PROBLEM)
                SlaveConsoleLogger.getInstance().logTakeAction(DataPersistence.logSource,
                                                               "Could not send heartbeat from DBServer",
                                                               Logger.PROBLEM)
                printBoldRed("Could not send heartbeat from DBServer")
            try:
                _, shallStop = getStopCommandFromQueue(self.heartbeatRedisConnection)
                if shallStop and not self.stopRequested:
                    # Do not stop here: the main work thread drains fe2db.q first, then sets self.stopped
                    printBoldRed(f"Got stop command in process {os.getpid()} in DBServer (heartbeat thread)")
                    self.stopRequested = True
            except Exception:
                self.connectToRedis(True)
            # time.sleep(sleepTime)
            for _ in range(int(sleepTime * 10)):  # Check every 0.1 seconds
                if self.stopped:
                    break
                time.sleep(0.1)

    DAY_CHECK_INTERVAL_SECS: float = CosThetaConfigurator.getTuning("db.day.check.interval.sec", 60.0, minimum=1.0)

    def watchForNewDay(self) -> None:
        """Images are saved in a folder per day (<base>/<mode>/<step>/<YYYY-MM-DD>/). The folders were worked out once,
        when the DB server started, so on a PC that stays on, every image after midnight went into the start day's
        folder. This thread wakes up every DAY_CHECK_INTERVAL_SECS (60 s), keeps the date of its last wake-up, and
        when the date has changed since then it makes the new day's folders (makeFoldersForImages) - the images saved
        from then on go there."""
        lastDate = datetime.now().date()
        while not self.stopped:
            for _ in range(int(DataPersistence.DAY_CHECK_INTERVAL_SECS * 2)):
                if self.stopped:
                    return
                time.sleep(0.5)
            try:
                today = datetime.now().date()
                if today != lastDate:
                    makeFoldersForImages(self.mode)
                    message = (f"New day ({lastDate} -> {today}): images are now saved under "
                               f"{getFolderForKnuckleImages()} and the other {today} folders")
                    printBoldGreen(message)
                    SlaveFileLogger.getInstance().logTakeNote(DataPersistence.logSource, message, Logger.SUCCESS)
                    lastDate = today
            except Exception as e:
                printBoldRed(f"Could not make the image folders of the new day: {e}")      # tried again next minute

    def startPersistenceAndHeartbeatThreads(self) -> None:
        # the record-saving thread, for the heartbeat (DEAD while it is not running or stuck: utils/WorkerHealth.py)
        from utils.WorkerHealth import WorkerWatch
        self.lastWorkLoopAt = time.monotonic()
        self.workers = WorkerWatch("DB server")
        self.workers.add("saving records (doWork)", lambda: getattr(self, "threadForDoingMainWork", None),
                         lastTick=lambda: self.lastWorkLoopAt)
        self.dayWatchThread = threading.Thread(name='Image folder day change', target=self.watchForNewDay,
                                               args=(), daemon=True)
        self.dayWatchThread.start()
        self.threadForDoingMainWork = threading.Thread(
            name='Thread for saving images and updating the database',
            target=self.doWork,
            args=(), daemon=True)
        self.heartbeatThread = threading.Thread(name=f'Heartbeat - {DataPersistence.logSource}',
                                                target=self.sendHeartbeat,
                                                args=(), daemon=True)
        self.threadForDoingMainWork.start()
        # printBoldYellow(f"Reached 4 in DataPersistence")
        self.heartbeatThread.start()
        # printBoldYellow(f"Reached 5 in DataPersistence")

    def printData(self) -> None:
        try:
            print(checkConnection(db_name=getDatabaseName()))
            print(checkIfDatabaseExists("ashok_leyland_production"))
            print(getCurrentTime())
            print(f"{getFolderForKnuckleImages() = }")
            print(f"{getFolderForHubAndBottomBearingImages() = }")
            print(f"{getFolderForTopBearingImages() = }")
            print(f"{getFolderForNutAndPlateWasherImages() = }")
            print(f"{getFolderForSplitPinAndWasherImages() = }")
            print(f"{getFolderForCapImages() = }")
            print(f"{getFolderForBungAndNoBungImages() = }")
        except (Exception, Error) as error:
            SlaveFileLogger.getInstance().logTakeNote(DataPersistence.logSource,
                                                      f"Error {error} while executing printData()",
                                                      Logger.RISK)
            SlaveConsoleLogger.getInstance().logTakeNote(DataPersistence.logSource,
                                                         f"Error {error} while executing printData()",
                                                         Logger.RISK)


def startDBServer(mode: str = "Test", username: str | None = "admin") -> None:
    dbServer = DataPersistence(mode=mode, username=username)
    dbServer.threadForDoingMainWork.join()
    sys.exit(0)

# startDBServer()