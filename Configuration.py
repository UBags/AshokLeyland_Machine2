import os
import pathlib
import platform
import threading
from pyjavaproperties import Properties
import BaseUtils
from BaseUtils import *
from utils.CosThetaColors import *
from collections.abc import MutableMapping
import numpy as np
import json
from typing import Optional, Any, List, Tuple

# ***********************************

# COSTHETA_CONFIG_FILE (environment) points to another properties file (used by the dry runs)
configFilePath = os.environ.get("COSTHETA_CONFIG_FILE") or (str(BaseUtils.get_project_root()) + '/ApplicationConfiguration.properties')


# ***********************************

class CosThetaConfigurator():
    """
    Singleton configuration manager for CosTheta applications.

    This class handles loading and accessing configuration properties from
    ApplicationConfiguration.properties file. It provides platform detection,
    configuration validation, and type-safe access to all configuration values.

    Usage:
        config = CosThetaConfigurator.getInstance()
        value = config.getSomeProperty()
    """

    __singleton_lock = threading.Lock()
    __singleton_instance: Optional['CosThetaConfigurator'] = None

    isWindowsOS: bool = True
    isUnixOS: bool = False
    isMacOS: bool = False
    osPopulated: bool = False

    # Configuration state
    _configs = Properties()
    _loaded: bool = False
    _reloaded: bool = True
    _lastTimeLoaded: Optional[float] = None
    integrityIsOk: Optional[bool] = None

    # =============================================================================
    # SINGLETON AND INITIALIZATION METHODS
    # =============================================================================

    @classmethod
    def __init__(cls):
        """Initialize the singleton instance."""
        print(CosThetaColors.CGREEN, end="")
        print(CosThetaColors.CBOLD, end="")
        print(CosThetaColors.CEND)
        CosThetaConfigurator.populatePlatform()
        CosThetaConfigurator._loadConfig()
        if CosThetaConfigurator.__singleton_instance is not None:
            raise Exception(
                f"{getFullyQualifiedName(__file__, cls)} is a singleton class! "
                f"It should be accessed via {getFullyQualifiedName(__file__, cls)}.getInstance()")

    @staticmethod
    def getInstance() -> 'CosThetaConfigurator':
        """
        Get the singleton instance of CosThetaConfigurator.

        Returns:
            CosThetaConfigurator: The singleton instance
        """
        if not CosThetaConfigurator.__singleton_instance:
            with CosThetaConfigurator.__singleton_lock:
                if not CosThetaConfigurator.__singleton_instance:
                    CosThetaConfigurator._buildingInstance = True
                    try:
                        CosThetaConfigurator.__singleton_instance = CosThetaConfigurator()
                        CosThetaConfigurator.__singleton_instance.checkIntegrity()
                    finally:
                        CosThetaConfigurator._buildingInstance = False
            CosThetaConfigurator._reportOldVisionKeys(CosThetaConfigurator._oldVisionKeysPending)   # lock released
            CosThetaConfigurator._oldVisionKeysPending = []
        return CosThetaConfigurator.__singleton_instance

    # =============================================================================
    # PLATFORM DETECTION METHODS
    # =============================================================================

    @classmethod
    def populatePlatform(cls) -> None:
        """Detect and cache the current operating system platform."""
        if not CosThetaConfigurator.osPopulated:
            currentPlatform = platform.system().lower()

            if currentPlatform and (('windows' in currentPlatform) or ('nt' in currentPlatform)):
                CosThetaConfigurator.isWindowsOS = True
                CosThetaConfigurator.isUnixOS = False
                CosThetaConfigurator.isMacOS = False
            elif currentPlatform and 'darwin' in currentPlatform:
                CosThetaConfigurator.isWindowsOS = False
                CosThetaConfigurator.isUnixOS = False
                CosThetaConfigurator.isMacOS = True
            elif currentPlatform:
                CosThetaConfigurator.isWindowsOS = False
                CosThetaConfigurator.isUnixOS = True
                CosThetaConfigurator.isMacOS = False

            CosThetaConfigurator.osPopulated = True

    @classmethod
    def isWindows(cls) -> bool:
        """Check if running on Windows OS."""
        CosThetaConfigurator.populatePlatform()
        return CosThetaConfigurator.isWindowsOS

    @classmethod
    def isUnix(cls) -> bool:
        """Check if running on Unix/Linux OS."""
        CosThetaConfigurator.populatePlatform()
        return CosThetaConfigurator.isUnixOS

    @classmethod
    def isLinux(cls) -> bool:
        """Check if running on Linux OS (alias for isUnix)."""
        CosThetaConfigurator.populatePlatform()
        return CosThetaConfigurator.isUnixOS

    @classmethod
    def isMac(cls) -> bool:
        """Check if running on macOS."""
        CosThetaConfigurator.populatePlatform()
        return CosThetaConfigurator.isMacOS

    # =============================================================================
    # CONFIGURATION LOADING METHODS
    # =============================================================================

    # ---- live configuration -------------------------------------------------------------------------------------
    # The properties file is re-read when it changes (checked at most every config.reload.check.interval.sec, by any
    # getValue() call and by the watcher thread every server starts). A new version replaces the old one only if it
    # parses and has at least RELOAD_MIN_KEY_FRACTION of the keys (a file caught half-written by an editor is skipped
    # and picked up on the next check). Listeners (addReloadListener) are told which keys changed, so values that
    # were cached at start-up (vision constants, IOServer intervals, ...) can be refreshed.
    RELOAD_MIN_KEY_FRACTION: float = 0.8
    _reloadLock = threading.RLock()
    _lastCheck: float = 0.0
    _reloadListeners: list = []
    _watcherStarted: bool = False
    lastChangedKeys: list = []

    @classmethod
    def _reloadCheckInterval(cls) -> float:
        try:
            return max(0.5, float(CosThetaConfigurator._configs['config.reload.check.interval.sec'] or 2.0))
        except Exception:
            return 2.0

    @staticmethod
    def _addLegacyBungKeys(props: Properties) -> list:
        """2026-11-17 (CHANGES 125): every 'bunk' in a key became 'bung'. A properties file written before (for example
        the one on the plant PC, if it is not replaced with the new build's) still has the old keys: each old key whose
        new spelling is missing is added under the new spelling with the same value, so nothing falls back to a code
        default. Returns the keys added (logged once per load)."""
        added = []
        try:
            current = dict(props.getPropertyDict())
            for key, value in current.items():
                new = key.replace("BUNK", "BUNG").replace("Bunk", "Bung").replace("bunk", "bung")
                if new != key and new not in current:
                    props.setProperty(new, value)
                    added.append(new)
        except Exception as e:
            print(f"Warning: could not map the old 'bunk' keys to 'bung': {e}")
        if added:
            print(f"Warning: {configFilePath} has {len(added)} old 'bunk' key(s); used as their 'bung' spelling "
                  f"(e.g. {added[0]}). Replace the file with the new build's to remove this message.")
        return added

    @staticmethod
    def _oldVisionKeys(props: Properties) -> list:
        """CHANGES 213: the vision keys are vision.<vendor>[.<model>].<check>... (utils/VisionKeyNames.py). Keys of the
        old form <vendor>.vision.<check>... are not read (one name per value). Returns those found in props (no
        logging: called under _reloadLock; _reportOldVisionKeys reports them after it is released)."""
        try:
            from utils.VisionKeyNames import isOldPropertyKey
            return sorted(k for k in props.getPropertyDict() if isOldPropertyKey(k))
        except Exception as e:
            print(f"Warning: could not check for old-style vision keys: {e}")
            return []

    _buildingInstance = False           # getInstance() holds its lock while __init__ loads the file
    _oldVisionKeysPending: list = []

    @staticmethod
    def _reportOldVisionKeys(old: list) -> None:
        """Reports the old-style vision keys once, with the command that converts the file. The report goes through the
        logger, which reads the configuration: so never while _reloadLock is held, and while getInstance() is still
        building the singleton (its lock held) the keys are kept and reported by getInstance() after it - both were
        deadlocks, found in the CHANGES 213 dry run."""
        if old and CosThetaConfigurator._buildingInstance:
            CosThetaConfigurator._oldVisionKeysPending = list(old)
            return
        if old:
            CosThetaConfigurator.reportConfigurationProblem(
                "vision.old.keys", f"{configFilePath} has {len(old)} old-style vision key(s) (e.g. {old[0]}), which are "
                f"not read since CHANGES 213: vision keys are vision.<vendor>[.<model>].<check>...; convert the file with "
                f"'python utils/VisionKeyNames.py <file>' or replace it with the new build's")

    @classmethod
    def _loadConfig(cls) -> None:
        """Load the configuration file; afterwards re-load it whenever it changes (see above)."""
        import time as _time
        if not CosThetaConfigurator._loaded:
            oldVisionKeys = []
            with CosThetaConfigurator._reloadLock:
                if not CosThetaConfigurator._loaded:
                    try:
                        with open(configFilePath, 'r') as config_file:
                            CosThetaConfigurator._configs.load(config_file)
                            CosThetaConfigurator._addLegacyBungKeys(CosThetaConfigurator._configs)
                            oldVisionKeys = CosThetaConfigurator._oldVisionKeys(CosThetaConfigurator._configs)
                            CosThetaConfigurator._loaded = True
                            CosThetaConfigurator._lastTimeLoaded = pathlib.Path(configFilePath).stat().st_mtime
                    except Exception as e:
                        print(f"Warning: Could not load config file: {e}")
                    CosThetaConfigurator._reloaded = False
                    CosThetaConfigurator._lastCheck = _time.time()
            CosThetaConfigurator._reportOldVisionKeys(oldVisionKeys)     # after the lock: the logger reads the config
            return
        now = _time.time()
        if now - CosThetaConfigurator._lastCheck < CosThetaConfigurator._reloadCheckInterval():
            CosThetaConfigurator._reloaded = False
            return
        if not CosThetaConfigurator._reloadLock.acquire(blocking=False):
            return                                    # another thread is reloading; it will notify
        changed = None
        oldVisionKeys = []
        try:
            CosThetaConfigurator._lastCheck = now
            CosThetaConfigurator._reloaded = False
            lastUpdatedTime = pathlib.Path(configFilePath).stat().st_mtime
            if CosThetaConfigurator._lastTimeLoaded is not None and lastUpdatedTime <= CosThetaConfigurator._lastTimeLoaded:
                return
            fresh = Properties()
            with open(configFilePath, 'r') as config_file:
                fresh.load(config_file)
            CosThetaConfigurator._addLegacyBungKeys(fresh)
            oldVisionKeys = CosThetaConfigurator._oldVisionKeys(fresh)
            old = dict(CosThetaConfigurator._configs.getPropertyDict())
            new = dict(fresh.getPropertyDict())
            if len(new) < CosThetaConfigurator.RELOAD_MIN_KEY_FRACTION * max(1, len(old)):
                print(f"Warning: {configFilePath} has {len(new)} keys (was {len(old)}); not applied - will retry")
                return
            CosThetaConfigurator._configs = fresh
            CosThetaConfigurator._lastTimeLoaded = lastUpdatedTime
            CosThetaConfigurator._reloaded = True
            changed = sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k))
            CosThetaConfigurator.lastChangedKeys = changed
        except Exception as e:
            print(f"Warning: could not re-load {configFilePath}: {e}")
        finally:
            CosThetaConfigurator._reloadLock.release()
        CosThetaConfigurator._reportOldVisionKeys(oldVisionKeys)
        if changed:
            CosThetaConfigurator._notifyReload(changed)

    @classmethod
    def _notifyReload(cls, changed: list) -> None:
        shown = ", ".join(changed[:20]) + (f" ... (+{len(changed) - 20})" if len(changed) > 20 else "")
        hidden = {k for k in changed if k.endswith(".pwd") or "password" in k.lower()}
        message = f"Configuration file changed; {len(changed)} key(s) now in effect: {shown}"
        for k in hidden:
            message = message.replace(k, f"{k} (value not logged)")
        try:
            from logutils.LogSettings import getLogProcess
            if getLogProcess():
                from logutils.SlaveLoggers import SlaveFileLogger
                from logutils.Logger import Logger
                SlaveFileLogger.getInstance().logTakeAction("Configuration", message, Logger.ISSUE)
        except Exception:
            pass
        print(message)
        for listener in list(CosThetaConfigurator._reloadListeners):
            try:
                listener(changed)
            except Exception as e:
                print(f"Warning: configuration reload listener {listener} failed: {e}")

    @classmethod
    def addReloadListener(cls, listener) -> None:
        """listener(changedKeys) is called after the properties file has been re-loaded with changes."""
        if listener not in CosThetaConfigurator._reloadListeners:
            CosThetaConfigurator._reloadListeners.append(listener)

    @classmethod
    def startConfigWatcher(cls) -> None:
        """Background thread that checks the properties file even when nothing calls getValue()."""
        if CosThetaConfigurator._watcherStarted:
            return
        CosThetaConfigurator._watcherStarted = True
        import time as _time

        def watch():
            while True:
                _time.sleep(CosThetaConfigurator._reloadCheckInterval())
                try:
                    CosThetaConfigurator._loadConfig()
                except Exception:
                    pass

        threading.Thread(target=watch, name="Configuration watcher", daemon=True).start()

    @classmethod
    def _getReloaded(cls) -> bool:
        """Check if configuration was recently reloaded."""
        return CosThetaConfigurator._reloaded

    @classmethod
    def _getLoaded(cls) -> bool:
        """Check if configuration has been loaded."""
        return CosThetaConfigurator._loaded

    @classmethod
    def getLastTimeLoaded(cls) -> Optional[float]:
        """Get the timestamp when configuration was last loaded."""
        return CosThetaConfigurator._lastTimeLoaded

    @classmethod
    def _getConfig(cls) -> Tuple[bool, bool, Properties]:
        """
        Get configuration state and properties object.

        Returns:
            Tuple of (loaded, reloaded, configs)
        """
        CosThetaConfigurator._loadConfig()
        return CosThetaConfigurator._loaded, CosThetaConfigurator._reloaded, CosThetaConfigurator._configs

    # =============================================================================
    # CONFIGURATION INTEGRITY CHECK
    # =============================================================================

    @classmethod
    def checkIntegrity(cls) -> Optional[bool]:
        """
        Verify configuration integrity and compatibility.
        Exits program if production mode has incompatible logging settings.

        Returns:
            bool: True if configuration is valid
        """
        print(CosThetaColors.CBOLD, end="")
        print(CosThetaColors.CEND)

        if (CosThetaConfigurator.integrityIsOk is None) or (not CosThetaConfigurator.integrityIsOk):
            appMode = CosThetaConfigurator.getApplicationMode()
            fileLoggingLevel = CosThetaConfigurator.getFileLoggingLevel()
            consoleLoggingLevel = CosThetaConfigurator.getConsoleLoggingLevel()

            prodMode = "PRODUCTION" in appMode
            allowedLoggingModeInProd = (
                    (("CONSIDER_ACTION" in fileLoggingLevel) or ("TAKE_ACTION" in fileLoggingLevel)) and
                    (("CONSIDER_ACTION" in consoleLoggingLevel) or ("TAKE_ACTION" in consoleLoggingLevel))
            )

            if not prodMode or (prodMode and allowedLoggingModeInProd):
                CosThetaConfigurator.integrityIsOk = True
            else:
                print(CosThetaColors.CRED, end="")
                print(CosThetaColors.CBOLD, end="")
                print(f"Application mode is {appMode}, file logging level is {fileLoggingLevel}, "
                      f"console logging level is {consoleLoggingLevel}")
                print("This is an incompatible combination.", end="")
                print(CosThetaColors.CEND, end="")
                CosThetaConfigurator.integrityIsOk = False
                print(CosThetaColors.CRED, end="")
                print(CosThetaColors.CBOLD, end="")
                print("Hence, closing down the program.", end="")
                print(CosThetaColors.CEND)
                sys.exit(0)

        return CosThetaConfigurator.integrityIsOk

    # =============================================================================
    # HELPER METHODS FOR TYPE-SAFE VALUE RETRIEVAL
    # =============================================================================

    PLC_VENDOR_KEY = "plc.vendor"
    PLC_VENDORS = ("allenbradley", "siemens")

    @classmethod
    def getPlcVendor(cls) -> str:
        """Which IOServer MainProgram starts: 'allenbradley' (default) or 'siemens' (plc.vendor). The environment
        variable COSTHETA_PLC_VENDOR, if set, takes precedence (used by the dry runs to test either IOServer)."""
        vendor = os.environ.get("COSTHETA_PLC_VENDOR")
        if not vendor:
            try:
                l, r, c = CosThetaConfigurator._getConfig()
                vendor = c[CosThetaConfigurator.PLC_VENDOR_KEY]
            except Exception:
                vendor = None
        vendor = str(vendor or "allenbradley").strip().lower()
        return vendor if vendor in CosThetaConfigurator.PLC_VENDORS else "allenbradley"

    # Camera and image settings that are per machine (same camera model on both machines today, but either machine's
    # camera / camera settings can change). In ApplicationConfiguration.properties each is written as
    # vision.allenbradley.<key> and vision.siemens.<key>; getValue(<key>) reads the one for this machine.
    PER_MACHINE_CAMERA_AND_IMAGE_KEYS = frozenset(
        ["camera.id", "camera.ip", "camera.port", "camera.uid", "camera.pwd",
         "time.between.pictures.ms", "max.allowed.none.frame.counts.in.camera", "sleeptime.monitor.takepic",
         "check.timeout.sec"]
        + [f"machine.state.{n}.target.{d}" for n in (3, 5, 7, 9, 13, 16, 20, 22, 24) for d in ("width", "height")])

    @classmethod
    def getVisionKeyPrefix(cls) -> str:
        """'allenbradley.' (Machine 1) or 'siemens.' (Machine 2), chosen by the PLC vendor (plc.vendor /
        COSTHETA_PLC_VENDOR). Since CHANGES 213 the vendor is not a prefix of the vision keys but their second part:
        vision.<vendor>[.<model>].<check>... - build a property name with visionPropertyKey()."""
        return f"{cls.getPlcVendor()}."

    @classmethod
    def visionPropertyKey(cls, key: str) -> str:
        """This machine's property for the vision key `key` (as written in the code, without the vendor):
        'vision.dost.cap.radius' -> 'vision.siemens.dost.cap.radius' (CHANGES 213, utils/VisionKeyNames.py)."""
        from utils.VisionKeyNames import propertyKey
        return propertyKey(key, cls.getPlcVendor())

    @classmethod
    def getVisionValue(cls, key: str, default: Any = None) -> Any:
        """Value of the vision parameter `key` (e.g. 'vision.nut.detection.radius') for this machine:
        the property vision.<vendor>.<rest of key> (visionPropertyKey). No fallback to another machine's value;
        `default` if absent."""
        return cls.getValue(cls.visionPropertyKey(key), default=default)

    @classmethod
    def getValue(cls, key: str, default: str = '') -> Any:
        """
        Get a configuration value by key with optional default.

        Args:
            key: Configuration key
            default: Default value if key not found

        Returns:
            Configuration value or default
        """
        key = str(key)
        l, r, c = CosThetaConfigurator._getConfig()
        value = None
        # Camera and image settings are per machine: "camera.ip" is read from "vision.<vendor>.camera.ip"
        # (vision.allenbradley.* = Machine 1, vision.siemens.* = Machine 2). No fallback to the other machine.
        if key in CosThetaConfigurator.PER_MACHINE_CAMERA_AND_IMAGE_KEYS:
            try:
                value = c[CosThetaConfigurator.visionPropertyKey(f"vision.{key}")]
            except Exception:
                value = None
            return default if value is None else value
        # PLC vendor overrides: when the Siemens IOServer is selected (plc.vendor=siemens), a key "siemens.<key>"
        # replaces "<key>" (e.g. its own tag names and PLC IP). The Allen-Bradley values stay the plain keys.
        if key != CosThetaConfigurator.PLC_VENDOR_KEY and not key.startswith("siemens."):
            if CosThetaConfigurator.getPlcVendor() == "siemens":
                try:
                    value = c[f"siemens.{key}"]
                except Exception:
                    value = None
        if value is None:
            try:
                value = c[key]
            except Exception:
                value = None

        if value is None:
            return default
        return value

    @classmethod
    def _getBool(cls, key: str, default: bool) -> bool:
        """
        Helper method to get boolean configuration values.

        Args:
            key: Configuration key
            default: Default boolean value

        Returns:
            bool: Configuration value as boolean
        """
        try:
            val = str(cls.getValue(key, default=str(default)))
            return val.lower() == "true"
        except Exception:
            return default

    @classmethod
    def _getInt(cls, key: str, default: int) -> int:
        """
        Helper method to get integer configuration values.

        Args:
            key: Configuration key
            default: Default integer value

        Returns:
            int: Configuration value as integer
        """
        try:
            return int(cls.getValue(key, default=str(default)))
        except Exception:
            return default

    @classmethod
    def _getFloat(cls, key: str, default: float) -> float:
        """
        Helper method to get float configuration values.

        Args:
            key: Configuration key
            default: Default float value

        Returns:
            float: Configuration value as float
        """
        try:
            return float(cls.getValue(key, default=str(default)))
        except Exception:
            return default

    @classmethod
    def _getString(cls, key: str, default: str) -> str:
        """
        Helper method to get string configuration values.

        Args:
            key: Configuration key
            default: Default string value

        Returns:
            str: Configuration value as string
        """
        return str(cls.getValue(key, default=default))

    @classmethod
    def getKeys(cls, matchingString: str) -> List[str]:
        """
        Get all configuration keys that contain the matching string.

        Args:
            matchingString: String to search for in keys

        Returns:
            List of matching keys
        """
        matchingString = str(matchingString).lower()
        l, r, c = CosThetaConfigurator._getConfig()
        keys = c.keys()
        matchingKeys = [key for key in keys if matchingString in key.lower()]
        return matchingKeys

    # =============================================================================
    # CONFIGURATION KEY DEFINITIONS AND GETTERS
    # =============================================================================
    # All configuration keys are defined as class constants followed by their
    # getter methods. This provides type-safe access and clear documentation.
    # =============================================================================

    # ===== REPORT MONITOR =====
    REPORT_MONITOR_FOUND_KEY = 'report.monitor.found'

    @classmethod
    def getReportMonitorFound(cls) -> bool:
        return cls._getBool(cls.REPORT_MONITOR_FOUND_KEY, False)

    # ===== CAMERA PARAMETERS =====
    CAMERA_ID_KEY = 'camera.id'
    CAMERA_IP_KEY = 'camera.ip'
    CAMERA_PORT_KEY = 'camera.port'
    CAMERA_UID_KEY = 'camera.uid'
    CAMERA_PWD_KEY = 'camera.pwd'
    SAVE_ALL_PICTURES_BECAUSE_ITS_IN_TRIAL_MODE = "save.all.pictures.because.its.in.trial.mode"
    PICTURE_SAVING_DIR_FOR_MODE_TRIAL_KEY = "picture.saving.dir.for.mode.trial"
    MAX_ALLOWED_NONE_FRAME_COUNTS_IN_CAMERA_KEY = "max.allowed.none.frame.counts.in.camera"

    @classmethod
    def getCameraId(cls) -> str:
        return cls._getString(cls.CAMERA_ID_KEY, "Camera_1")

    @classmethod
    def getCameraIP(cls) -> str:
        return cls._getString(cls.CAMERA_IP_KEY, "192.168.1.64")

    @classmethod
    def getCameraPort(cls) -> int:
        return cls._getInt(cls.CAMERA_PORT_KEY, 80)

    @classmethod
    def getCameraUid(cls) -> str:
        return cls._getString(cls.CAMERA_UID_KEY, "admin")

    @classmethod
    def getCameraPwd(cls) -> str:
        return cls._getString(cls.CAMERA_PWD_KEY, "abcd1234")

    @classmethod
    def getMainPictureSavingDirForModeTrial(cls) -> str:
        return cls._getString(cls.PICTURE_SAVING_DIR_FOR_MODE_TRIAL_KEY, "C:/Temp/TrialImages/")

    @classmethod
    def getMaxAllowedNoneFrameCountsInCamera(cls) -> int:
        return cls._getInt(cls.MAX_ALLOWED_NONE_FRAME_COUNTS_IN_CAMERA_KEY, 10)

    @classmethod
    def getSaveAllPicturesBecauseItsInTrialMode(cls) -> bool:
        return cls._getBool(cls.SAVE_ALL_PICTURES_BECAUSE_ITS_IN_TRIAL_MODE, False)

    # Passwords asked by the frontend (read at each use, so a change in the properties file applies at once)
    FRONTEND_ABORT_PASSWORD_KEY = "frontend.abort.password"
    MACHINE_SETTINGS_PASSWORD_KEY = "machine.settings.password"
    MACHINE_SETTINGS_BYPASS_PASSWORD_KEY = "machine.settings.bypass.password"
    VISION_TEST_PASSWORD_KEY = "frontend.vision.test.password"     # CHANGES 416: menu "Test each Vision Check"

    @classmethod
    def getFrontendAbortPassword(cls) -> str:
        return cls._getString(cls.FRONTEND_ABORT_PASSWORD_KEY, "admin123")

    @classmethod
    def getMachineSettingsPassword(cls) -> str:
        return cls._getString(cls.MACHINE_SETTINGS_PASSWORD_KEY, "admin123")

    @classmethod
    def getMachineSettingsBypassPassword(cls) -> str:
        return cls._getString(cls.MACHINE_SETTINGS_BYPASS_PASSWORD_KEY, "admin123")

    @classmethod
    def getVisionTestPassword(cls) -> str:
        return cls._getString(cls.VISION_TEST_PASSWORD_KEY, "costheta@123")

    # ***********************************

    # Application parameters
    APPLICATION_NAME_KEY = 'application.name'
    APPLICATION_MODE_KEY = 'application.mode'
    WINDOW_TITLE_KEY = 'window.title'

    @classmethod
    def getApplicationName(cls) -> str:
        return CosThetaConfigurator.getValue(key=CosThetaConfigurator.APPLICATION_NAME_KEY, default='application')

    @classmethod
    def getApplicationMode(cls) -> str:
        return CosThetaConfigurator.getValue(key=CosThetaConfigurator.APPLICATION_MODE_KEY, default='TEST')

    @classmethod
    def getWindowTitle(cls) -> str:
        return CosThetaConfigurator.getValue(key=CosThetaConfigurator.WINDOW_TITLE_KEY, default='Default Window Title')

    # ***********************************

    # File logutils parameters
    FILE_LOGGINGLEVEL_KEY = 'file.loggingLevel'
    LOGGING_DIRECTORY_KEY = 'logging.directory'
    FILELOGGING_FORMAT_KEY = 'filelogging.format'
    FILELOGGING_DATEFORMAT_KEY = 'filelogging.date.format'
    LOGGINGFILE_SUFFIX_KEY = 'loggingfile.suffix'
    BACKUPLOGS_COUNT_KEY = 'backuplogs.count'

    @classmethod
    def getLoggingDirectory(cls) -> str:
        return CosThetaConfigurator.getValue(key=CosThetaConfigurator.LOGGING_DIRECTORY_KEY, default='logs')

    @classmethod
    def getFileLoggingLevel(cls) -> str:
        return CosThetaConfigurator.getValue(key=CosThetaConfigurator.FILE_LOGGINGLEVEL_KEY, default='WARNING')

    @classmethod
    def getFileLoggingFormat(cls) -> str:
        return CosThetaConfigurator.getValue(key=CosThetaConfigurator.FILELOGGING_FORMAT_KEY,
                                             default='%(name)-35s > [%(levelname)s] [%(asctime)s] : %(message)s')

    @classmethod
    def getFileLoggingDateFormat(cls) -> str:
        return CosThetaConfigurator.getValue(key=CosThetaConfigurator.FILELOGGING_DATEFORMAT_KEY,
                                             default='%Y-%m-%d %H:%M:%S')

    @classmethod
    def getFileLoggingSuffix(cls) -> str:
        return CosThetaConfigurator.getValue(key=CosThetaConfigurator.LOGGINGFILE_SUFFIX_KEY, default='_log')

    @classmethod
    def getBackupLogsCount(cls) -> int:
        try:
            return int(CosThetaConfigurator.getValue(key=CosThetaConfigurator.BACKUPLOGS_COUNT_KEY, default="10"))
        except Exception:
            return 10

    # ***********************************

    # Console logutils parameters
    CONSOLE_LOGGINGLEVEL_KEY = 'console.logginglevel'
    CONSOLELOGGING_FORMAT_KEY = 'consolelogging.format'
    CONSOLELOGGING_DATEFORMAT_KEY = 'consolelogging.date.format'

    @classmethod
    def getConsoleLoggingLevel(cls) -> str:
        return CosThetaConfigurator.getValue(key=CosThetaConfigurator.CONSOLE_LOGGINGLEVEL_KEY, default='WARNING')

    @classmethod
    def getConsoleLoggingFormat(cls) -> str:
        return CosThetaConfigurator.getValue(key=CosThetaConfigurator.CONSOLELOGGING_FORMAT_KEY,
                                             default='%(name)-12s: %(levelname)-8s %(message)s')

    @classmethod
    def getConsoleLoggingDateFormat(cls) -> str:
        return CosThetaConfigurator.getValue(key=CosThetaConfigurator.CONSOLELOGGING_DATEFORMAT_KEY,
                                             default='%d-%m %H:%M:%S.%f')

    # ***********************************

    # Front end parameters
    LABEL_FONTFACE_KEY = 'label.fontface'
    INITIAL_FONTSIZE_KEY = 'initial.fontsize'
    LABEL_INITIAL_HEIGHT_KEY = 'label.initialheight'

    @classmethod
    def getFontFace(cls) -> str:
        return CosThetaConfigurator.getValue(key=CosThetaConfigurator.LABEL_FONTFACE_KEY, default='Courier')

    @classmethod
    def getInitialFontsize(cls) -> int:
        try:
            return int(CosThetaConfigurator.getValue(key=CosThetaConfigurator.INITIAL_FONTSIZE_KEY, default="10"))
        except Exception:
            return 10

    @classmethod
    def getLabelInitialHeight(cls) -> int:
        try:
            return int(CosThetaConfigurator.getValue(key=CosThetaConfigurator.LABEL_INITIAL_HEIGHT_KEY, default="50"))
        except Exception:
            return 50

    # ***********************************

    # Saving images and videos
    BASE_FOLDER_FOR_IMAGES_KEY = 'basefolder.for.images'
    IMAGES_KNUCKLE_FOLDER_KEY = 'images.knuckle.folder'
    FOLDER_FOR_HUB_AND_BOTTOM_BEARING_KEY = 'images.hub.and.bottom.bearing.folder'
    FOLDER_FOR_TOP_BEARING_KEY = 'images.top.bearing.folder'
    IMAGES_NUT_AND_PLATEWASHER_FOLDER_KEY = 'images.nut.and.platewasher.folder'
    IMAGES_SPLITPIN_AND_WASHER_FOLDER_KEY = 'images.splitpin.and.washer.folder'
    IMAGES_CAP_FOLDER_KEY = 'images.cap.folder'
    FOLDER_FOR_BUNG_AND_NO_BUNG_KEY = 'images.bung.and.no.bung.folder'
    IMAGES_OK_FOLDER_KEY = 'images.ok.folder'
    IMAGES_NOTOK_FOLDER_KEY = 'images.notok.folder'

    # Picture clean-up at start-up (utils/PictureRetention.py): pictures older than this many days are deleted;
    # 0 or less turns the clean-up off
    PICTURE_RETENTION_DAYS_TRIAL_KEY = 'picture.retention.days.trial'
    PICTURE_RETENTION_DAYS_MAIN_KEY = 'picture.retention.days.main'

    @classmethod
    def getPictureRetentionDaysTrial(cls) -> float:
        return cls._getFloat(cls.PICTURE_RETENTION_DAYS_TRIAL_KEY, 30.0)

    @classmethod
    def getPictureRetentionDaysMain(cls) -> float:
        return cls._getFloat(cls.PICTURE_RETENTION_DAYS_MAIN_KEY, 60.0)

    @classmethod
    def getBaseFolderForImages(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.BASE_FOLDER_FOR_IMAGES_KEY, default="")

    @classmethod
    def getFolderForKnuckleImages(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.IMAGES_KNUCKLE_FOLDER_KEY, default="1-Knuckle/")

    @classmethod
    def getFolderForHubAndBottomBearingImages(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.FOLDER_FOR_HUB_AND_BOTTOM_BEARING_KEY,
                                             default="2-HubAndBottomBearing/")

    @classmethod
    def getFolderForTopBearingImages(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.FOLDER_FOR_TOP_BEARING_KEY,
                                             default="3-TopBearing/")

    @classmethod
    def getFolderForNutAndPlateWasherImages(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.IMAGES_NUT_AND_PLATEWASHER_FOLDER_KEY,
                                             default="4-NutAndPlateWasher/")

    @classmethod
    def getFolderForSplitPinAndWasherImages(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.IMAGES_SPLITPIN_AND_WASHER_FOLDER_KEY,
                                             default="5-SplitPinAndWasher/")

    @classmethod
    def getFolderForCapImages(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.IMAGES_CAP_FOLDER_KEY, default="6-Cap/")

    @classmethod
    def getFolderForBungAndNoBungImages(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.FOLDER_FOR_BUNG_AND_NO_BUNG_KEY, default="7-BungAndNoBung/")

    @classmethod
    def getImagesOKFolder(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.IMAGES_OK_FOLDER_KEY, default="ok/")

    @classmethod
    def getImagesNotOKFolder(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.IMAGES_NOTOK_FOLDER_KEY, default="notok/")

    # ***********************************

    # Camera status update parameters
    TIME_DURATION_SLEEP_INTERVAL_KEY = 'timeduration.sleepinterval.sec'
    GENERAL_CONNECTION_STATUS_SLEEP_INTERVAL_KEY = 'general.connectionstatus.sleepinterval.sec'
    COMBINED_HEARTBEAT_CONNECTION_STATUS_SLEEP_INTERVAL_KEY = "combinedheartbeat.connectionstatus.sleepinterval.sec"
    FRONTEND_EMERGENCY_CONNECTION_STATUS_SLEEP_INTERVAL_KEY = 'frontend.emergency.status.sleepinterval.sec'
    FRONTEND_FREE_ROTATION_TORQUE_DISPLAY_KEY = 'frontend.free.rotation.torque.display.sec'
    FRONTEND_STATE_SYNC_GRACE_KEY = 'frontend.state.sync.grace.sec'
    OLD_FRONTEND_EMERGENCY_CONNECTION_STATUS_SLEEP_INTERVAL_KEY = 'frontend.connectionstatus.sleepinterval.sec'
    FRONTEND_HEARTBEAT_SLEEP_INTERVAL_KEY = 'frontend.status.sleepinterval.sec'
    CAMERA_CONNECTION_STATUS_SLEEP_INTERVAL_KEY = 'camera.connectionstatus.sleepinterval.sec'
    IO_CONNECTION_STATUS_SLEEP_INTERVAL_KEY = 'costhetaio.connectionstatus.sleepinterval.sec'
    DATABASE_CONNECTION_STATUS_SLEEP_INTERVAL_KEY = "db.connectionstatus.update.sleepinterval.sec"
    CAMERA_TIME_TO_RESPOND_AFTER_POWER_IS_RESTORED_KEY = 'time.takenbycamera.to.respond.after.power.is.restored'
    QRCODE_CONNECTION_STATUS_SLEEP_INTERVAL_KEY = 'qrcode.connectionstatus.update.sleepinterval.sec'
    GET_QRCODE_REQUEST_SLEEP_INTERVAL_KEY = 'qrcode.request.sleepinterval.sec'
    COMBINED_CONNECTION_STATUS_SLEEP_INTERVAL_KEY = 'combined.connection.status.sleepinterval.sec'
    MIN_CONTINUOUS_DISCONNECTIONS_TO_SEND_ALARM_KEY = "min.continuous.disconnections.to.send.alarm"
    LOG_DISCONNECTION_EVERY_N_SECS_KEY = "log.disconnection.every.n.secs"

    @classmethod
    def getTimeDurationSleepInterval(cls) -> float:
        try:
            return float(
                CosThetaConfigurator.getValue(key=CosThetaConfigurator.TIME_DURATION_SLEEP_INTERVAL_KEY,
                                              default="1.0"))
        except Exception:
            return 1.0

    @classmethod
    def getGeneralConnectionStatusSleepInterval(cls) -> float:
        try:
            return float(
                CosThetaConfigurator.getValue(key=CosThetaConfigurator.GENERAL_CONNECTION_STATUS_SLEEP_INTERVAL_KEY,
                                              default="5.0"))
        except Exception:
            return 5.0

    @classmethod
    def getCombinedHeartbeatConnectionStatusSleepInterval(cls) -> float:
        try:
            return float(
                CosThetaConfigurator.getValue(
                    key=CosThetaConfigurator.COMBINED_HEARTBEAT_CONNECTION_STATUS_SLEEP_INTERVAL_KEY,
                    default="2.0"))
        except Exception:
            return 2.0

    @classmethod
    def getFrontEndFreeRotationTorqueDisplaySecs(cls) -> float:
        """Seconds a finished cycle's values and pictures stay in the tiles after "Component Successfully Done" /
        "Not Successfully Done" / "Aborted", which is shown at once (frontend.free.rotation.torque.display.sec, 5.0;
        CHANGES 123 - before, the result box waited this long, 2.0). Read at each use."""
        try:
            return max(0.0, float(CosThetaConfigurator.getValue(CosThetaConfigurator.FRONTEND_FREE_ROTATION_TORQUE_DISPLAY_KEY,
                                                                default="5.0")))
        except Exception:
            return 5.0

    @classmethod
    def getFrontEndStateSyncGraceSecs(cls) -> float:
        """State sync (CHANGES 108): how long the frontend's state may differ from the IOServer's before the
        difference is logged as a STATE-SYNC MISMATCH (frontend.state.sync.grace.sec, 5.0). Read at each use."""
        try:
            return max(0.5, float(CosThetaConfigurator.getValue(CosThetaConfigurator.FRONTEND_STATE_SYNC_GRACE_KEY,
                                                                default="5.0")))
        except Exception:
            return 5.0

    @classmethod
    def getFrontEndEmergencyConnectionStatusSleepInterval(cls) -> float:
        """How often the frontend checks for an emergency abort (frontend.emergency.status.sleepinterval.sec, as in
        production; the earlier key frontend.connectionstatus.sleepinterval.sec is still read if the new one is absent)."""
        try:
            value = CosThetaConfigurator.getValue(key=CosThetaConfigurator.FRONTEND_EMERGENCY_CONNECTION_STATUS_SLEEP_INTERVAL_KEY,
                                                  default=None)
            if value is None or str(value).strip() == "":
                value = CosThetaConfigurator.getValue(
                    key=CosThetaConfigurator.OLD_FRONTEND_EMERGENCY_CONNECTION_STATUS_SLEEP_INTERVAL_KEY, default="1.0")
            return float(value)
        except Exception:
            return 1.0

    @classmethod
    def getFrontEndHeartbeatSleepInterval(cls) -> float:
        """How often the frontend sends its heartbeat to the heartbeat server (frontend.status.sleepinterval.sec)."""
        try:
            return float(CosThetaConfigurator.getValue(key=CosThetaConfigurator.FRONTEND_HEARTBEAT_SLEEP_INTERVAL_KEY,
                                                       default="0.5"))
        except Exception:
            return 0.5

    @classmethod
    def getCameraConnectionStatusSleepInterval(cls) -> float:
        try:
            return float(
                CosThetaConfigurator.getValue(key=CosThetaConfigurator.CAMERA_CONNECTION_STATUS_SLEEP_INTERVAL_KEY,
                                              default="1.0"))
        except Exception:
            return 1.0

    @classmethod
    def getIOConnectionStatusSleepInterval(cls) -> float:
        try:
            return float(CosThetaConfigurator.getValue(key=CosThetaConfigurator.IO_CONNECTION_STATUS_SLEEP_INTERVAL_KEY,
                                                       default="1.0"))
        except Exception:
            return 1.0

    @classmethod
    def getDatabaseConnectionStatusSleepInterval(cls) -> float:
        try:
            return float(
                CosThetaConfigurator.getValue(key=CosThetaConfigurator.DATABASE_CONNECTION_STATUS_SLEEP_INTERVAL_KEY,
                                              default="1.0"))
        except Exception:
            return 1.0

    @classmethod
    def getQRCodeConnectionStatusSleepInterval(cls) -> float:
        try:
            return float(
                CosThetaConfigurator.getValue(key=CosThetaConfigurator.QRCODE_CONNECTION_STATUS_SLEEP_INTERVAL_KEY,
                                              default="1.0"))
        except Exception:
            return 1.0

    @classmethod
    def getTimeTakenByCameraToRespondAfterPowerIsRestored(cls) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=CosThetaConfigurator.CAMERA_TIME_TO_RESPOND_AFTER_POWER_IS_RESTORED_KEY, default="30.0"))
        except Exception:
            return 30.0

    @classmethod
    def getQRCodeRequestSleepInterval(cls) -> float:
        try:
            return float(
                CosThetaConfigurator.getValue(key=CosThetaConfigurator.GET_QRCODE_REQUEST_SLEEP_INTERVAL_KEY,
                                              default="0.1"))
        except Exception:
            return 0.1

    @classmethod
    def getCombinedConnectionStatusUpdateInterval(cls) -> float:
        try:
            return float(
                CosThetaConfigurator.getValue(key=CosThetaConfigurator.COMBINED_CONNECTION_STATUS_SLEEP_INTERVAL_KEY,
                                              default="2.0"))
        except Exception:
            return 2.0

    @classmethod
    def getMinimumContinuousDisconnectionsNeededToSendAlarm(cls) -> int:
        try:
            return int(
                CosThetaConfigurator.getValue(key=CosThetaConfigurator.MIN_CONTINUOUS_DISCONNECTIONS_TO_SEND_ALARM_KEY,
                                              default="5"))
        except Exception:
            return 5

    @classmethod
    def getLogDisconnectionsAfterNSecs(cls) -> int:
        try:
            return int(
                CosThetaConfigurator.getValue(key=CosThetaConfigurator.LOG_DISCONNECTION_EVERY_N_SECS_KEY,
                                              default="10"))
        except Exception:
            return 1

    # ***********************************

    # Splash screen parameters
    SPLASHSCREEN_TIME_KEY = 'splashscreen.time.sec'
    ENDSCREEN_TIME_KEY = 'endscreen.time.sec'

    @classmethod
    def getSplashScreenTime(cls) -> int:
        try:
            return int(CosThetaConfigurator.getValue(key=CosThetaConfigurator.SPLASHSCREEN_TIME_KEY, default="20"))
        except Exception:
            return 20

    @classmethod
    def getEndScreenTime(cls) -> int:
        try:
            return int(CosThetaConfigurator.getValue(key=CosThetaConfigurator.ENDSCREEN_TIME_KEY, default="15"))
        except Exception:
            return 15

    # ***********************************

    # Connection retry parameters
    SHOW_RECONNECT_DIALOG_KEY = 'show.reconnect.dialog'
    WAITTIME_AFTER_RECONNECT_KEY = 'waittime.after.reconnect'
    CONSECUTIVE_CONNECTION_RETRIES_KEY = 'consecutive.connect.retries'
    INTERVAL_BETWEEN_CONNECTION_RETRIES_KEY = 'interval.between.connection.retries.ms'

    @classmethod
    def getShowReconnectDialog(cls) -> bool:
        try:
            value = CosThetaConfigurator.getValue(key=CosThetaConfigurator.SHOW_RECONNECT_DIALOG_KEY, default='false')
        except Exception:
            value = 'false'
        if value.lower() == 'true':
            return True
        return False

    @classmethod
    def getWaittimeAfterReconnect(cls) -> int:
        try:
            return int(
                CosThetaConfigurator.getValue(key=CosThetaConfigurator.WAITTIME_AFTER_RECONNECT_KEY, default="5"))
        except Exception:
            return 5

    @classmethod
    def getConsecutiveConnectionRetries(cls) -> int:
        try:
            return int(
                CosThetaConfigurator.getValue(key=CosThetaConfigurator.CONSECUTIVE_CONNECTION_RETRIES_KEY, default="3"))
        except Exception:
            return 3

    @classmethod
    def getMSIntervalBetweenConnectionRetries(cls) -> int:
        try:
            return int(CosThetaConfigurator.getValue(key=CosThetaConfigurator.INTERVAL_BETWEEN_CONNECTION_RETRIES_KEY,
                                                     default="20"))
        except Exception:
            return 20

    # ***********************************

    # Google Drive connections
    UPLOAD_TO_GOOGLE_DRIVE_KEY = 'upload.to.googledrive'
    GOOGLEDRIVE_UPLOAD_INTERVAL_KEY = 'googledrive.upload.interval.min'

    @classmethod
    def getUploadToGoogleDrive(cls) -> bool:
        try:
            value = CosThetaConfigurator.getValue(key=CosThetaConfigurator.UPLOAD_TO_GOOGLE_DRIVE_KEY, default='false')
        except Exception:
            value = 'false'
        if value.lower() == 'true':
            return True
        return False

    # Delay between pictures and frames of videos
    @classmethod
    def getGoogleDriveUploadInterval(cls) -> int:
        try:
            return int(
                CosThetaConfigurator.getValue(key=CosThetaConfigurator.GOOGLEDRIVE_UPLOAD_INTERVAL_KEY, default="10"))
        except Exception:
            return 10

    # ***********************************

    SLEEP_TIME_FOR_MONITORING_TAKEPICQ_KEY = 'sleeptime.monitor.takepic'
    MAX_ALLOWED_MULTIPLE_FOR_PIC_DELAY_KEY = 'max.allowed.multiple.for.pic.delay'
    MAX_ALLOWED_TIME_TAKING_PICTURE_KEY = 'max.allowed.time.for.taking.picture'
    CUTOFF_TIME_THAT_TRIGGERS_CAMERA_CONNECTION_RENEWAL = 'cutoff.time.that.triggers.camera.connection.renewal'

    @classmethod
    def getSleepTimeForMonitoringTakePicQ(cls) -> float:
        try:
            return float(CosThetaConfigurator.getValue(key=CosThetaConfigurator.SLEEP_TIME_FOR_MONITORING_TAKEPICQ_KEY,
                                                       default="0.02"))
        except Exception:
            return 0.02

    @classmethod
    def getMaxAllowedMultipleForPicDelay(cls) -> float:
        try:
            return float(CosThetaConfigurator.getValue(key=CosThetaConfigurator.MAX_ALLOWED_MULTIPLE_FOR_PIC_DELAY_KEY,
                                                       default="0.7"))
        except Exception:
            return 0.7

    @classmethod
    def getMaxAllowedTimeForTakingPicture(cls) -> float:
        try:
            return float(CosThetaConfigurator.getValue(key=CosThetaConfigurator.MAX_ALLOWED_TIME_TAKING_PICTURE_KEY,
                                                       default="0.15"))
        except Exception:
            return 0.15

    @classmethod
    def getCutoffTimeThatTriggersCameraConnectionRenewal(cls) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=CosThetaConfigurator.CUTOFF_TIME_THAT_TRIGGERS_CAMERA_CONNECTION_RENEWAL,
                default="0.2"))
        except Exception:
            return 0.2

    # ***********************************

    # ADAM_IP and IO CONNECTION RETRY GAP
    ADAM_IP_KEY = 'adam.ip'
    GAP_BETWEEN_CONNECTION_RETRIES = 'gap.between.ioconnection.retries.sec'

    @classmethod
    def getAdamIP(cls) -> str:
        return CosThetaConfigurator.getValue(key=CosThetaConfigurator.ADAM_IP_KEY, default='192.168.1.50')

    @classmethod
    def getGapBetweenConnectionRetriesinIO(cls) -> int:
        try:
            return int(
                CosThetaConfigurator.getValue(key=CosThetaConfigurator.GAP_BETWEEN_CONNECTION_RETRIES, default="5"))
        except Exception:
            return 5

    # ***********************************

    # Light control parameters and addresses
    CONTROL_LIGHTS_KEY = 'control.lights'
    LIGHTS_ON_POSITION_TIME_KEY = 'lights.on.position.time.sec'
    LIGHT1_ADDRESS_KEY = 'light1.address'
    LIGHT2_ADDRESS_KEY = 'light2.address'
    LIGHT1_ACTIVATED_STATE_KEY = 'light1.activated.state'
    LIGHT2_ACTIVATED_STATE_KEY = 'light2.activated.state'

    @classmethod
    def getControlLights(cls) -> bool:
        try:
            value = CosThetaConfigurator.getValue(key=CosThetaConfigurator.CONTROL_LIGHTS_KEY, default='false')
        except Exception:
            value = 'false'
        if value.lower() == 'true':
            return True
        return False

    @classmethod
    def getLightsOnTime(cls) -> float:
        try:
            return float(
                CosThetaConfigurator.getValue(key=CosThetaConfigurator.LIGHTS_ON_POSITION_TIME_KEY, default="0.1"))
        except Exception:
            return 0.1

    @classmethod
    def getLightAddress(cls, lightId: int = 1) -> int:
        attr_name = f"LIGHT{lightId}_ADDRESS_KEY"
        try:
            value = int(CosThetaConfigurator.getValue(getattr(cls, attr_name), default=f"{lightId + 1}"))
        except Exception:
            value = 1
        return value

    @classmethod
    def getLightActivatedState(cls, lightId: int = 1) -> int:
        attr_name = f"LIGHT{lightId}_ACTIVATED_STATE_KEY"
        try:
            value = int(CosThetaConfigurator.getValue(getattr(cls, attr_name), default="1"))
        except Exception:
            value = 1
        return value

    # ***********************************

    # Tower Lamp control parameters and addresses
    CONTROL_TOWER_LAMPS = 'control.towerlamps'
    TOWERLAMP1_GREEN_ADDRESS_KEY = 'towerlamp1.green.address'
    TOWERLAMP1_RED_ADDRESS_KEY = 'towerlamp1.red.address'
    TOWERLAMP2_GREEN_ADDRESS_KEY = 'towerlamp2.green.address'
    TOWERLAMP2_RED_ADDRESS_KEY = 'towerlamp2.red.address'
    TOWERLAMP1_ACTIVATED_STATE_KEY = 'towerlamp1.activated.state'
    TOWERLAMP2_ACTIVATED_STATE_KEY = 'towerlamp2.activated.state'
    GREENLIGHT_DURATION_KEY = 'greenlight.duration.ms'
    REDLIGHT_DURATION_KEY = 'redlight.duration.ms'

    @classmethod
    def getControlTowerlamps(cls) -> bool:
        try:
            value = CosThetaConfigurator.getValue(key=CosThetaConfigurator.CONTROL_TOWER_LAMPS, default='false')
        except Exception:
            value = 'false'
        if value.lower() == 'true':
            return True
        return False

    @classmethod
    def getTowerlampGreenAddress(cls, towerlampId: int = 1) -> int:
        attr_name = f"TOWERLAMP{towerlampId}_GREEN_ADDRESS_KEY"
        try:
            value = int(CosThetaConfigurator.getValue(getattr(cls, attr_name), default=f"{4 + towerlampId}"))
        except Exception:
            value = 1
        return value

    @classmethod
    def getTowerlampRedAddress(cls, towerlampId: int = 1) -> int:
        attr_name = f"TOWERLAMP{towerlampId}_RED_ADDRESS_KEY"
        try:
            value = int(CosThetaConfigurator.getValue(getattr(cls, attr_name), default=f"{6 + towerlampId}"))
        except Exception:
            value = 1
        return value

    @classmethod
    def getTowerlampActivatedState(cls, towerlampId: int = 1) -> int:
        attr_name = f"TOWERLAMP{towerlampId}_ACTIVATED_STATE_KEY"
        try:
            value = int(CosThetaConfigurator.getValue(getattr(cls, attr_name), default="1"))
        except Exception:
            value = 1
        return value

    @classmethod
    def getGreenLightDuration(cls) -> int:
        try:
            return int(CosThetaConfigurator.getValue(key=CosThetaConfigurator.GREENLIGHT_DURATION_KEY, default="800"))
        except Exception:
            return 800

    @classmethod
    def getRedLightDuration(cls) -> int:
        try:
            return int(CosThetaConfigurator.getValue(key=CosThetaConfigurator.REDLIGHT_DURATION_KEY, default="200"))
        except Exception:
            return 200

    # ***********************************

    # Actuator addresses
    ACTUATOR1_OUTPUT_ADDRESS_KEY = 'actuator1.output.address'
    ACTUATOR2_OUTPUT_ADDRESS_KEY = 'actuator2.output.address'
    ACTUATOR1_OUTPUT_ACCEPT_BOTTLES_STATE_KEY = 'actuator1.acceptbottles.state'
    ACTUATOR2_OUTPUT_ACCEPT_BOTTLES_STATE_KEY = 'actuator2.acceptbottles.state'

    ACTUATOR1_INPUT_ADDRESS_KEY = 'actuator_working1.input.address'
    ACTUATOR2_INPUT_ADDRESS_KEY = 'actuator_working2.input.address'
    ACTUATOR1_INPUT_ACCEPT_BOTTLES_STATE_KEY = 'actuator_working1.acceptbottles.state'
    ACTUATOR2_INPUT_ACCEPT_BOTTLES_STATE_KEY = 'actuator_working2.acceptbottles.state'

    @classmethod
    def getActuatorOutputAddress(cls, actuatorId: int = 1) -> int:
        attr_name = f"ACTUATOR{actuatorId}_OUTPUT_ADDRESS_KEY"
        try:
            value = int(CosThetaConfigurator.getValue(getattr(cls, attr_name), default=f"{actuatorId}"))
        except Exception:
            value = 1
        return value

    @classmethod
    def getActuatorWorkingInputAddress(cls, actuatorId: int = 1) -> int:
        attr_name = f"ACTUATOR{actuatorId}_INPUT_ADDRESS_KEY"
        try:
            value = int(CosThetaConfigurator.getValue(getattr(cls, attr_name), default=f"{4 + actuatorId}"))
        except Exception:
            value = 1
        return value

    @classmethod
    def getActuatorOutputAcceptBottlesState(cls, actuatorId: int = 1) -> int:
        attr_name = f"ACTUATOR{actuatorId}_OUTPUT_ACCEPT_BOTTLES_STATE_KEY"
        try:
            value = int(CosThetaConfigurator.getValue(getattr(cls, attr_name), default="1"))
        except Exception:
            value = 1
        return value

    @classmethod
    def getActuatorWorkingInputAcceptBottlesState(cls, actuatorId: int = 1) -> int:
        attr_name = f"ACTUATOR{actuatorId}_INPUT_ACCEPT_BOTTLES_STATE_KEY"
        try:
            value = int(CosThetaConfigurator.getValue(getattr(cls, attr_name), default="1"))
        except Exception:
            value = 1
        return value

    # ***********************************

    # Disc addresses
    DISC1_INPUT_ADDRESS_KEY = 'disc1.input.address'
    DISC2_INPUT_ADDRESS_KEY = 'disc2.input.address'
    DISC1_ACTIVATED_STATE_KEY = 'disc1.activated.state'
    DISC2_ACTIVATED_STATE_KEY = 'disc2.activated.state'

    @classmethod
    def getDiscInputAddress(cls, discId: int = 1) -> int:
        attr_name = f"DISC{discId}_INPUT_ADDRESS_KEY"
        try:
            value = int(CosThetaConfigurator.getValue(getattr(cls, attr_name), default=f"{discId}"))
        except Exception:
            value = 1
        return value

    @classmethod
    def getDiscActivatedState(cls, discId: int = 1) -> int:
        attr_name = f"DISC{discId}_ACTIVATED_STATE_KEY"
        try:
            value = int(CosThetaConfigurator.getValue(getattr(cls, attr_name), default="1"))
        except Exception:
            value = 1
        return value

    # ***********************************

    # Bottle-release input addresses
    BOTTLE_RELEASE1_INPUT_ADDRESS_KEY = 'bottle_release1.input.address'
    BOTTLE_RELEASE2_INPUT_ADDRESS_KEY = 'bottle_release2.input.address'
    BOTTLE_RELEASE1_ACTIVATED_STATE_KEY = 'bottle_release1.activated.state'
    BOTTLE_RELEASE2_ACTIVATED_STATE_KEY = 'bottle_release2.activated.state'

    @classmethod
    def getBottleReleaseInputAddress(cls, bottleReleaseId: int = 1) -> int:
        attr_name = f"BOTTLE_RELEASE{bottleReleaseId}_INPUT_ADDRESS_KEY"
        try:
            value = int(CosThetaConfigurator.getValue(getattr(cls, attr_name), default=f"{2 + bottleReleaseId}"))
        except Exception:
            value = 1
        return value

    @classmethod
    def getBottleReleaseActivatedState(cls, bottleReleaseId: int = 1) -> int:
        attr_name = f"BOTTLE_RELEASE{bottleReleaseId}_ACTIVATED_STATE_KEY"
        try:
            value = int(CosThetaConfigurator.getValue(getattr(cls, attr_name), default="1"))
        except Exception:
            value = 1
        return value

    # ***********************************

    ALL_CONNECTIONS_OUTPUT_ADDRESS_KEY = "allconnections.output.address"
    FALSE_COUNTER_ACTIVATION_LIMIT_KEY = "false.counter.activation.limit"

    @classmethod
    def getAllConnectionsOutputAddress(cls) -> int:
        try:
            value = int(CosThetaConfigurator.getValue("ALL_CONNECTIONS_OUTPUT_ADDRESS_KEY", default="7"))
        except Exception:
            value = 7
        return value

    @classmethod
    def getFalseCounterActivationLimit(cls) -> int:
        try:
            value = int(CosThetaConfigurator.getValue("FALSE_COUNTER_ACTIVATION_LIMIT_KEY", default="2"))
        except Exception:
            value = 2
        return value

    # ***********************************

    # Redis parameters
    REDIS_HOST_KEY = "redisserver.host"
    REDIS_PORT_KEY = "redisserver.port"

    @classmethod
    def getRedisHost(cls) -> str:
        try:
            value = CosThetaConfigurator.getValue(key=CosThetaConfigurator.REDIS_HOST_KEY, default='localhost')
        except Exception:
            value = 'localhost'
        return value

    @classmethod
    def getRedisPort(cls) -> int:
        try:
            return int(CosThetaConfigurator.getValue(key=CosThetaConfigurator.REDIS_PORT_KEY, default="6379"))
        except Exception:
            return 6379

    # ***********************************

    RECORDING1_QUEUE_KEY = "recording1.queue"
    RECORDING2_QUEUE_KEY = "recording2.queue"

    @classmethod
    def getRecordingQueue(cls, cameraId: int = 1) -> str:
        attr_name = f"RECORDING{cameraId}_QUEUE_KEY"
        return CosThetaConfigurator.getValue(getattr(cls, attr_name), default=f"recording{cameraId}.queue")

    # ***********************************

    CAMERA1_TAKE_PIC_QUEUE_KEY = "camera1.takepic.queue"
    CAMERA2_TAKE_PIC_QUEUE_KEY = "camera2.takepic.queue"
    CAMERA1_REQUEST_RESULT_QUEUE_KEY = "camera1.requestresult.queue"
    CAMERA2_REQUEST_RESULT_QUEUE_KEY = "camera2.requestresult.queue"
    CAMERA1_HEARTBEAT_QUEUE_KEY = "camera1.heartbeat.queue"
    CAMERA2_HEARTBEAT_QUEUE_KEY = "camera2.heartbeat.queue"
    CAMERA1_RESULT_QUEUE_KEY = "camera1.result.queue"
    CAMERA2_RESULT_QUEUE_KEY = "camera2.result.queue"

    @classmethod
    def getCameraTakePicQueue(cls, cameraId: int = 1) -> str:
        attr_name = f"CAMERA{cameraId}_TAKE_PIC_QUEUE_KEY"
        return CosThetaConfigurator.getValue(getattr(cls, attr_name), default=f"cam{cameraId}.discinput")

    @classmethod
    def getCameraHeartbeatQueue(cls, cameraId: int = 1) -> str:
        attr_name = f"CAMERA{cameraId}_HEARTBEAT_QUEUE_KEY"
        return CosThetaConfigurator.getValue(getattr(cls, attr_name), default=f"cam{cameraId}.hb")

    @classmethod
    def getCameraRequestResultQueue(cls, cameraId: int = 1) -> str:
        attr_name = f"CAMERA{cameraId}_REQUEST_RESULT_QUEUE_KEY"
        return CosThetaConfigurator.getValue(getattr(cls, attr_name), default=f"cam{cameraId}.request.result")

    @classmethod
    def getCameraResultQueue(cls, cameraId: int = 1) -> str:
        attr_name = f"CAMERA{cameraId}_RESULT_QUEUE_KEY"
        return CosThetaConfigurator.getValue(getattr(cls, attr_name), default=f"cam{cameraId}.result")

    # ***********************************

    ACTUATOR1_HEARTBEAT_QUEUE_KEY = "actuator1.heartbeat.queue"
    ACTUATOR2_HEARTBEAT_QUEUE_KEY = "actuator2.heartbeat.queue"
    ACTUATOR1_ACTION_QUEUE_KEY = "actuator1.action.queue"
    ACTUATOR2_ACTION_QUEUE_KEY = "actuator2.action.queue"
    TOWERLAMP1_ACTION_QUEUE_KEY = "towerlamp1.action.queue"
    TOWERLAMP2_ACTION_QUEUE_KEY = "towerlamp2.action.queue"

    @classmethod
    def getActuatorHeartbeatQueue(cls, cameraId: int = 1) -> str:
        attr_name = f"ACTUATOR{cameraId}_HEARTBEAT_QUEUE_KEY"
        return CosThetaConfigurator.getValue(getattr(cls, attr_name), default=f"act{cameraId}.hb")

    @classmethod
    def getActuatorActionQueue(cls, cameraId: int = 1) -> str:
        attr_name = f"ACTUATOR{cameraId}_ACTION_QUEUE_KEY"
        return CosThetaConfigurator.getValue(getattr(cls, attr_name), default=f"act{cameraId}.action")

    @classmethod
    def getTowerLampActionQueue(cls, cameraId: int = 1) -> str:
        attr_name = f"TOWERLAMP{cameraId}_ACTION_QUEUE_KEY"
        return CosThetaConfigurator.getValue(getattr(cls, attr_name), default=f"tl{cameraId}.action")

    # ***********************************

    BOTTLE_RELEASE1_HEARTBEAT_QUEUE_KEY = "bottle_release1.heartbeat.queue"
    BOTTLE_RELEASE2_HEARTBEAT_QUEUE_KEY = "bottle_release2.heartbeat.queue"

    @classmethod
    def getBottleReleaseHeartbeatQueue(cls, bottleId: int = 1) -> str:
        attr_name = f"BOTTLE_RELEASE{bottleId}_HEARTBEAT_QUEUE_KEY"
        return CosThetaConfigurator.getValue(getattr(cls, attr_name), default=f"bottle{bottleId}.hb")

    # ***********************************

    DATABASE_HEARTBEAT_QUEUE_KEY = "db.heartbeat.queue"
    IO_HEARTBEAT_QUEUE_KEY = "io.heartbeat.queue"
    QRCODE_HEARTBEAT_QUEUE_KEY = "qrcode.heartbeat.queue"

    @classmethod
    def getDatabaseHeartbeatQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.DATABASE_HEARTBEAT_QUEUE_KEY, default="db.hb")

    @classmethod
    def getIOHeartbeatQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.IO_HEARTBEAT_QUEUE_KEY, default="io.hb")

    @classmethod
    def getQRCodeHeartbeatQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.QRCODE_HEARTBEAT_QUEUE_KEY, default="qrcode.hb")

    # ***********************************

    SAVEPICTURE1_QUEUE_KEY = "savepicture1.queue"
    SAVEPICTURE2_QUEUE_KEY = "savepicture2.queue"

    @classmethod
    def getSavePictureQueue(cls, cameraId: int = 1) -> str:
        attr_name = f"SAVEPICTURE{cameraId}_QUEUE_KEY"
        return CosThetaConfigurator.getValue(getattr(cls, attr_name), default=f"save{cameraId}.q")

    # ***********************************

    DATABASE_QUEUE_KEY = "db.queue"

    @classmethod
    def getDatabaseQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.DATABASE_QUEUE_KEY, default="db")

    # ***********************************

    SOUND_QUEUE_KEY = "alarm.queue"
    MONITOR_ALL_CONNECTIONS_QUEUE_KEY = "monitorAllConnections.queue"
    GAP_BETWEEN_CONNECTION_ALARMS_KEY = "gap.between.connection.alarms"

    @classmethod
    def getMonitorAllConnectionsQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.MONITOR_ALL_CONNECTIONS_QUEUE_KEY,
                                             default="monitorAllConnectionsQ")

    @classmethod
    def getConnectionAlarmQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.SOUND_QUEUE_KEY, default="alarmQ")

    @classmethod
    def getGapBetweenConnectionAlarms(cls) -> float:
        try:
            return float(
                CosThetaConfigurator.getValue(CosThetaConfigurator.GAP_BETWEEN_CONNECTION_ALARMS_KEY, default="60.0"))
        except Exception:
            return 60.0

    # ***********************************

    FILE_LOGGING_QUEUE_KEY = "file.logging.queue"

    @classmethod
    def getFileLoggingQueue(cls):
        return CosThetaConfigurator.getValue(CosThetaConfigurator.FILE_LOGGING_QUEUE_KEY, default="filelogging")

    # ***********************************

    CONSOLE_LOGGING_QUEUE_KEY = "console.logging.queue"

    @classmethod
    def getConsoleLoggingQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.CONSOLE_LOGGING_QUEUE_KEY, default="consolelogging")

    # ***********************************

    ALL_CONNECTIONS_QUEUE_KEY = "allconnections.queue"

    @classmethod
    def getAllConnectionsQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.ALL_CONNECTIONS_QUEUE_KEY, default="allQ")

    # ***********************************

    OK_COMMAND_KEY = "ok.command"
    NOT_OK_COMMAND_KEY = "notok.command"
    REQUEST_COMMAND_KEY = "request.command"

    # ***********************************

    @classmethod
    def getOkCommand(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.OK_COMMAND_KEY, default="OK")

    @classmethod
    def getNotOKCommand(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.NOT_OK_COMMAND_KEY, default="NotOK")

    @classmethod
    def getRequestCommand(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.REQUEST_COMMAND_KEY, default="request")

    # STOP COMMUNICATION QUEUES
    STOP_COMMAND_QUEUE_KEY = "stopcommand.queue"
    STOPPED_RESPONSE_QUEUE_KEY = "stoppedresponse.queue"
    START_COMMAND_KEY = "start.command"
    STOP_COMMAND_KEY = "stop.command"
    EXIT_COMMAND_KEY = "exit.command"
    STOPPED_RESPONSE_KEY = "stopped.response"
    REJECT_RESPONSE_KEY = "reject.response"
    UPDATE_VALUE_KEY = "updatevalue.command"
    TAKE_PICTURE_KEY = "takepicture.command"
    READ_QRCODE_KEY = "readqrcode.command"
    NO_ACTION_KEY = "noaction.command"
    MOVE_AHEAD_TO_NEXT_COMMAND_KEY = "move.ahead.to.next.component.command"

    @classmethod
    def getStopCommandQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.STOP_COMMAND_QUEUE_KEY, default="stopcommandQ")

    @classmethod
    def getStoppedResponseQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.STOPPED_RESPONSE_QUEUE_KEY,
                                             default="stoppedresponseQ")

    @classmethod
    def getStartCommand(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.START_COMMAND_KEY, default="start")

    @classmethod
    def getStopCommand(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.STOP_COMMAND_KEY, default="stop")

    @classmethod
    def getExitCommand(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.EXIT_COMMAND_KEY, default="exit")

    @classmethod
    def getStoppedResponse(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.STOPPED_RESPONSE_KEY, default="stopped")

    @classmethod
    def getRejectResponse(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.REJECT_RESPONSE_KEY, default="reject")

    @classmethod
    def getInvalidResult(cls) -> str:
        return "INVALID RESULT"

    @classmethod
    def getInvalidState(cls) -> str:
        return "INVALID STATE"

    @classmethod
    def getUpdateValueCommand(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.UPDATE_VALUE_KEY, default="updatevalue")

    @classmethod
    def getTakePictureCommand(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.TAKE_PICTURE_KEY, default="takepicture")

    @classmethod
    def getReadQRCodeCommand(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.READ_QRCODE_KEY, default="readqrcode")

    @classmethod
    def getNoActionCommand(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.NO_ACTION_KEY, default="noaction")

    @classmethod
    def getMoveAheadToNextComponentCommand(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.MOVE_AHEAD_TO_NEXT_COMMAND_KEY,
                                             default="moveaheadtonextcomponent")

    # ***********************************

    TERMINAL_DEBUG_KEY = "terminal.debug"

    @classmethod
    def getTerminalDebug(cls) -> bool:
        value = CosThetaConfigurator.getValue(CosThetaConfigurator.TERMINAL_DEBUG_KEY, default="False")
        if value.lower() == 'true':
            return True
        return False

    # ***********************************

    POLLING_TIME_FOR_DISC_SIGNAL_KEY = "polling.time.for.disc.signal"
    POLLING_TIME_FOR_BOTTLE_RELEASE_KEY = "polling.time.for.bottle.release"
    POLLING_TIME_FOR_COUNTER_UPDATES_KEY = 'polling.time.for.counter.updates'
    POLLING_TIME_FOR_READING_THREADS_KEY = 'polling.time.for.reading.threads'

    POLLING_TIME_FOR_ACTUATOR_POSITION_KEY = "polling.time.for.actuator.position"
    HOLDING_TIME_FOR_GREEN_SIGNAL_KEY = "holding.time.for.towerlamp.green.signal"
    HOLDING_TIME_FOR_RED_SIGNAL_KEY = "holding.time.for.towerlamp.red.signal"
    HOLDING_TIME_FOR_HOOTER_KEY = "holding.time.for.hooter"
    ANTICIPATED_TIME_FOR_ACTUATOR_ACTIVATION_KEY = "anticipated.time.for.actuator.activation"
    ANTICIPATED_TIME_FOR_BOTTLE_TRAVEL_TO_ACTUATOR_KEY = "anticipated.time.for.bottle.travel.to.actuator"
    WAIT_TIME_BEFORE_ACTUATOR_ACTIVATION_KEY = "wait.time.before.actuator.activation"
    FASTEST_POSSIBLE_TIME_BETWEEN_TAKEPIC_REQUESTS_KEY = "fastest.possible.time.between.takepic.requests"
    FASTEST_POSSIBLE_TIME_BETWEEN_TAKEPIC_AND_BOTTLERELEASE_KEY = "fastest.possible.time.between.takepic.and.bottlerelease"
    TIME_TO_GET_A_PICTURE_KEY = "time.to.get.a.picture"
    MAX_DELAY_ALLOWED_BETWEEN_TAKEPIC_AND_BOTTLERELEASE_KEY = "max.delay.allowed.between.takepic.and.bottlerelease"
    LEFT_DISC_DELAY_TIME_BETWEEN_SIGNAL_AND_TAKE_PIC_KEY = "left.disc.delay.time.between.signal.and.sendtakepic"
    RIGHT_DISC_DELAY_TIME_BETWEEN_SIGNAL_AND_TAKE_PIC_KEY = "right.disc.delay.time.between.signal.and.sendtakepic"
    TIME_BETWEEN_PICTURES_MS_KEY = "time.between.pictures.ms"

    @classmethod
    def getTimeBetweenPicturesInMs(cls) -> float:
        try:
            return float(CosThetaConfigurator.getValue(key=CosThetaConfigurator.TIME_BETWEEN_PICTURES_MS_KEY,
                                                       default="100.0"))
        except Exception:
            return 100.0

    @classmethod   # was missing (fixed in production): CosThetaConfigurator.getPollingTimeForCounterUpdates() raised TypeError
    def getPollingTimeForCounterUpdates(cls) -> float:
        try:
            return float(CosThetaConfigurator.getValue(key=CosThetaConfigurator.POLLING_TIME_FOR_COUNTER_UPDATES_KEY,
                                                       default="0.05"))
        except Exception:
            return 0.05

    @classmethod
    def getPollingTimeForReadingThreads(cls) -> float:
        try:
            return float(CosThetaConfigurator.getValue(key=CosThetaConfigurator.POLLING_TIME_FOR_READING_THREADS_KEY,
                                                       default="0.03"))
        except Exception:
            return 0.03

    @classmethod
    def getPollingTimeForDiscSignal(cls) -> float:
        try:
            return float(CosThetaConfigurator.getValue(key=CosThetaConfigurator.POLLING_TIME_FOR_DISC_SIGNAL_KEY,
                                                       default="0.03"))
        except Exception:
            return 0.03

    @classmethod
    def getPollingTimeForActuatorPosition(cls) -> float:
        try:
            return float(CosThetaConfigurator.getValue(key=CosThetaConfigurator.POLLING_TIME_FOR_ACTUATOR_POSITION_KEY,
                                                       default="0.025"))
        except Exception:
            return 0.025

    @classmethod
    def getPollingTimeForBottleRelease(cls) -> float:
        try:
            return float(CosThetaConfigurator.getValue(key=CosThetaConfigurator.POLLING_TIME_FOR_BOTTLE_RELEASE_KEY,
                                                       default="0.025"))
        except Exception:
            return 0.025

    @classmethod
    def getHoldingTimeForGreenSignal(cls) -> float:
        try:
            return float(CosThetaConfigurator.getValue(key=CosThetaConfigurator.HOLDING_TIME_FOR_GREEN_SIGNAL_KEY,
                                                       default="0.250"))
        except Exception:
            return 0.250

    @classmethod
    def getHoldingTimeForRedSignal(cls) -> float:
        try:
            return float(CosThetaConfigurator.getValue(key=CosThetaConfigurator.HOLDING_TIME_FOR_GREEN_SIGNAL_KEY,
                                                       default="0.1"))
        except Exception:
            return 0.1

    @classmethod
    def getHoldingTimeForHooter(cls) -> float:
        try:
            return float(
                CosThetaConfigurator.getValue(key=CosThetaConfigurator.HOLDING_TIME_FOR_HOOTER_KEY, default="0.05"))
        except Exception:
            return 0.05

    @classmethod
    def getAnticipatedTimeForActuatorActivation(cls) -> float:
        try:
            return float(
                CosThetaConfigurator.getValue(key=CosThetaConfigurator.ANTICIPATED_TIME_FOR_ACTUATOR_ACTIVATION_KEY,
                                              default="0.25"))
        except Exception:
            return 0.25

    @classmethod
    def getAnticipatedTimeForBottleTravelToActuator(cls) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=CosThetaConfigurator.ANTICIPATED_TIME_FOR_BOTTLE_TRAVEL_TO_ACTUATOR_KEY, default="0.3"))
        except Exception:
            return 0.3

    @classmethod
    def getWaitTimeBeforeActuatorActivation(cls) -> float:
        try:
            return float(
                CosThetaConfigurator.getValue(key=CosThetaConfigurator.WAIT_TIME_BEFORE_ACTUATOR_ACTIVATION_KEY,
                                              default="0.05"))
        except Exception:
            return 0.05

    @classmethod
    def getFastestPossibleTimeBetweenTakePicRequests(cls) -> float:
        try:
            return float(
                CosThetaConfigurator.getValue(
                    key=CosThetaConfigurator.FASTEST_POSSIBLE_TIME_BETWEEN_TAKEPIC_REQUESTS_KEY,
                    default="1.0"))
        except Exception:
            return 1.0

    @classmethod
    def getTimeToGetAPicture(cls) -> float:
        try:
            return float(
                CosThetaConfigurator.getValue(key=CosThetaConfigurator.TIME_TO_GET_A_PICTURE_KEY,
                                              default="0.06"))
        except Exception:
            return 0.06

    @classmethod
    def getMaximumAllowedDelayBetweenTakePicAndBottleRelease(cls) -> float:
        # if gap between these 2 signals is more than the max allowed, then bottles will be forcibly rejected
        try:
            return float(
                CosThetaConfigurator.getValue(
                    key=CosThetaConfigurator.MAX_DELAY_ALLOWED_BETWEEN_TAKEPIC_AND_BOTTLERELEASE_KEY,
                    default="15.0"))
        except Exception:
            return 15.0

    @classmethod
    def getFastestPossibleTimeBetweenTakePicAndBottleRelease(cls) -> float:
        try:
            return float(
                CosThetaConfigurator.getValue(
                    key=CosThetaConfigurator.FASTEST_POSSIBLE_TIME_BETWEEN_TAKEPIC_AND_BOTTLERELEASE_KEY,
                    default="1.3"))
        except Exception:
            return 1.3

    @classmethod
    def getLeftDiscDelayTimeBetweenSignalAndSendTakePic(cls) -> float:
        try:
            return float(
                CosThetaConfigurator.getValue(
                    key=CosThetaConfigurator.LEFT_DISC_DELAY_TIME_BETWEEN_SIGNAL_AND_TAKE_PIC_KEY,
                    default="0.2"))
        except Exception:
            return 0.2

    @classmethod
    def getRightDiscDelayTimeBetweenSignalAndSendTakePic(cls) -> float:
        try:
            return float(
                CosThetaConfigurator.getValue(
                    key=CosThetaConfigurator.RIGHT_DISC_DELAY_TIME_BETWEEN_SIGNAL_AND_TAKE_PIC_KEY,
                    default="0.2"))
        except Exception:
            return 0.2

    # ***********************************

    VERIFY_INTEGRITY_KEY = "verify.integrity"

    @classmethod
    def getVerifyIntegrity(cls) -> bool:
        value = CosThetaConfigurator.getValue(CosThetaConfigurator.VERIFY_INTEGRITY_KEY, default="False")
        if value.lower() == 'true':
            return True
        return False

    # ***********************************

    BEEPER_MESSAGE_KEY = "beeper.message"
    BEEPER_REPEATS_KEY = "beeper.repeats"

    @classmethod
    def getHeartbeatBeepMessage(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.BEEPER_MESSAGE_KEY, default="beep")

    @classmethod
    def getBeeperRepeats(cls) -> int:
        try:
            return int(
                CosThetaConfigurator.getValue(key=CosThetaConfigurator.BEEPER_REPEATS_KEY, default="1"))
        except Exception:
            return 1

    # ***********************************

    LEFT_DISC_EXCLUSION_ENTRY_SIDE_POLYGON_KEY = "left.disc.exclusion.polygon.entry.side"
    LEFT_DISC_EXCLUSION_EXIT_SIDE_POLYGON_KEY = "left.disc.exclusion.polygon.exit.side"
    LEFT_DISC_INNER_POLYGONPOINTS_KEY = "left.disc.inner.polygonpoints"
    LEFT_DISC_MIDDLE_POLYGONPOINTS_KEY = "left.disc.middle.polygonpoints"
    LEFT_DISC_OUTER_POLYGONPOINTS_KEY = "left.disc.outer.polygonpoints"

    RIGHT_DISC_EXCLUSION_ENTRY_SIDE_POLYGON_KEY = "right.disc.exclusion.polygon.entry.side"
    RIGHT_DISC_EXCLUSION_EXIT_SIDE_POLYGON_KEY = "right.disc.exclusion.polygon.exit.side"
    RIGHT_DISC_INNER_POLYGONPOINTS_KEY = "right.disc.inner.polygonpoints"
    RIGHT_DISC_MIDDLE_POLYGONPOINTS_KEY = "right.disc.middle.polygonpoints"
    RIGHT_DISC_OUTER_POLYGONPOINTS_KEY = "right.disc.outer.polygonpoints"

    @classmethod
    def getLeftDiscExclusionEntryPolygonPoints(cls, cust_name: str, med_name: str) -> np.ndarray:
        try:
            pointsAsString = CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.LEFT_DISC_EXCLUSION_ENTRY_SIDE_POLYGON_KEY}",
                default="[[1235, 270], [1140, 215], [1170, 160], [965, 80], [965, 45], [800, 30], [800, 10], [1000, 10], [1275, 100]]")
            listOfPoints = json.loads(pointsAsString)
            return np.asarray(listOfPoints, dtype=np.int32)
        except Exception:
            return np.asarray(json.loads(
                "[[1235, 270], [1140, 215], [1170, 160], [965, 80], [965, 45], [800, 30], [800, 10], [1000, 10], [1275, 100]]"),
                dtype=np.int32)

    @classmethod
    def getLeftDiscExclusionExitPolygonPoints(cls, cust_name: str, med_name: str) -> np.ndarray:
        try:
            pointsAsString = CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.LEFT_DISC_EXCLUSION_EXIT_SIDE_POLYGON_KEY}",
                default="[[465, 600], [500, 240], [560, 220], [620, 650]]")
            listOfPoints = json.loads(pointsAsString)
            return np.asarray(listOfPoints, dtype=np.int32)
        except Exception:
            return np.asarray(json.loads("[[465, 600], [500, 240], [560, 220], [620, 650]]"), dtype=np.int32)

    @classmethod
    def getLeftDiscInnerPolygonPoints(cls, cust_name: str, med_name: str) -> np.ndarray:
        try:
            pointsAsString = CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.LEFT_DISC_INNER_POLYGONPOINTS_KEY}",
                default="[[990, 60], [875, 235], [740, 370], [590, 450], [540, 280],[720, 170], [765, 30]]")
            listOfPoints = json.loads(pointsAsString)
            return np.asarray(listOfPoints, dtype=np.int32)
        except Exception:
            return np.asarray(
                json.loads("[[990, 60], [875, 235], [740, 370], [590, 450], [540, 280],[720, 170], [765, 30]]"),
                dtype=np.int32)

    @classmethod
    def getLeftDiscMiddlePolygonPoints(cls, cust_name: str, med_name: str) -> np.ndarray:
        try:
            pointsAsString = CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.LEFT_DISC_MIDDLE_POLYGONPOINTS_KEY}",
                default="[[1150, 165], [1015, 90], [845, 335], [700, 430], [590, 445], [610, 615], [820, 535], [1040, 345]]")
            listOfPoints = json.loads(pointsAsString)
            return np.asarray(listOfPoints, dtype=np.int32)
        except Exception:
            return np.asarray(json.loads(
                "[[1150, 165], [1015, 90], [845, 335], [700, 430], [590, 445], [610, 615], [820, 535], [1040, 345]]"),
                dtype=np.int32)

    @classmethod
    def getLeftDiscOuterPolygonPoints(cls, cust_name: str, med_name: str) -> np.ndarray:
        try:
            pointsAsString = CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.LEFT_DISC_OUTER_POLYGONPOINTS_KEY}",
                default="[[1200, 310], [1180, 395], [1090, 510], [1005, 570], [925, 620], [880, 640], [815, 675], [688, 700], [655, 610], [825, 540], [925, 480], [1035, 350], [1100, 250]]")
            listOfPoints = json.loads(pointsAsString)
            return np.asarray(listOfPoints, dtype=np.int32)
        except Exception:
            return np.asarray(json.loads(
                "[[1200, 310], [1180, 395], [1090, 510], [1005, 570], [925, 620], [880, 640], [815, 675], [688, 700], [655, 610], [825, 540], [925, 480], [1035, 350], [1100, 250]]"),
                dtype=np.int32)

    # ************

    @classmethod
    def getRightDiscExclusionEntryPolygonPoints(cls, cust_name: str, med_name: str) -> np.ndarray:
        try:
            pointsAsString = CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.RIGHT_DISC_EXCLUSION_ENTRY_SIDE_POLYGON_KEY}",
                default="[[20, 300], [70, 220], [60, 210], [235, 110], [220, 80], [390, 10], [230, 10], [7, 130]]")
            listOfPoints = json.loads(pointsAsString)
            return np.asarray(listOfPoints, dtype=np.int32)
        except Exception:
            return np.asarray(
                json.loads("[[20, 300], [70, 220], [60, 210], [235, 110], [220, 80], [390, 10], [230, 10], [7, 130]]"),
                dtype=np.int32)

    @classmethod
    def getRightDiscExclusionExitPolygonPoints(cls, cust_name: str, med_name: str) -> np.ndarray:
        try:
            pointsAsString = CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.RIGHT_DISC_EXCLUSION_EXIT_SIDE_POLYGON_KEY}",
                default="[[755, 570], [755, 500], [735, 505], [740, 400], [720, 395], [730, 260], [665, 275], [665, 400], [630, 410], [625, 550], [570, 550], [570, 645]]")
            listOfPoints = json.loads(pointsAsString)
            return np.asarray(listOfPoints, dtype=np.int32)
        except Exception:
            return np.asarray(json.loads(
                "[[755, 570], [755, 500], [735, 505], [740, 400], [720, 395], [730, 260], [665, 275], [665, 400], [630, 410], [625, 550], [570, 550], [570, 645]]"),
                dtype=np.int32)

    @classmethod
    def getRightDiscInnerPolygonPoints(cls, cust_name: str, med_name: str) -> np.ndarray:
        try:
            pointsAsString = CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.RIGHT_DISC_INNER_POLYGONPOINTS_KEY}",
                default="[[225, 80], [327, 235], [415, 320], [515, 378], [715, 395], [700, 280], [590, 230], [475, 135], [405, 25]]")
            listOfPoints = json.loads(pointsAsString)
            return np.asarray(listOfPoints, dtype=np.int32)
        except Exception:
            return np.asarray(json.loads(
                "[[225, 80], [327, 235], [415, 320], [515, 378], [715, 395], [700, 280], [590, 230], [475, 135], [405, 25]]"),
                dtype=np.int32)

    @classmethod
    def getRightDiscMiddlePolygonPoints(cls, cust_name: str, med_name: str) -> np.ndarray:
        try:
            pointsAsString = CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.RIGHT_DISC_MIDDLE_POLYGONPOINTS_KEY}",
                default="[[70, 215], [180, 370], [315, 485], [410, 520], [485, 535], [705, 535], [705, 440], [485, 400], [310, 275], [210, 120]]")
            listOfPoints = json.loads(pointsAsString)
            return np.asarray(listOfPoints, dtype=np.int32)
        except Exception:
            return np.asarray(json.loads(
                "[[70, 215], [180, 370], [315, 485], [410, 520], [485, 535], [705, 535], [705, 440], [485, 400], [310, 275], [210, 120]]"),
                dtype=np.int32)

    @classmethod
    def getRightDiscOuterPolygonPoints(cls, cust_name: str, med_name: str) -> np.ndarray:
        try:
            pointsAsString = CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.RIGHT_DISC_OUTER_POLYGONPOINTS_KEY}",
                default="[[25, 365], [90, 255], [215, 385], [370, 495], [480, 540], [625, 550], [635, 630], [520, 640], [395, 625], [295, 590], [200,540], [100,450], [30,370]]")
            listOfPoints = json.loads(pointsAsString)
            return np.asarray(listOfPoints, dtype=np.int32)
        except Exception:
            return np.asarray(json.loads(
                "[[25, 365], [90, 255], [215, 385], [370, 495], [480, 540], [625, 550], [635, 630], [520, 640], [395, 625], [295, 590], [200,540], [100,450], [30,370]]"),
                dtype=np.int32)

    # ***********************************

    NO_OF_MEDICINES_KEY = "no.of.medicines"
    MEDICINE_NAME_KEY = "medicine.name.{}"

    @classmethod
    def getNumberOfMedicines(cls) -> int:
        try:
            return int(CosThetaConfigurator.getValue(
                key=CosThetaConfigurator.NO_OF_MEDICINES_KEY, default="1"))
        except Exception:
            return 1

    @classmethod
    def getNameOfMedicine(cls, medNo: int = 1) -> str:
        attr_name: str = CosThetaConfigurator.getValue(key=CosThetaConfigurator.MEDICINE_NAME_KEY,
                                                       default="medicine.name.{}")
        currentKey = attr_name.format(medNo)
        try:
            return CosThetaConfigurator.getValue(key=currentKey, default="Becadexamin")
        except Exception:
            return "Becadexamin"

    # ***********************************

    CONNECTION_STATUS_FONT_MULTIPLE_KEY = "connectionstatus.font.multiple"
    DATETIME_FONT_MULTIPLE_KEY = "datetime.font.multiple"
    COSTHETA_FONT_MULTIPLE_KEY = "costheta.font.multiple"

    @classmethod
    def getConnectionStatusFontMultiple(cls) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=CosThetaConfigurator.CONNECTION_STATUS_FONT_MULTIPLE_KEY, default="1.4"))
        except Exception:
            return 1.4

    @classmethod
    def getDatetimeFontMultiple(cls) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=CosThetaConfigurator.DATETIME_FONT_MULTIPLE_KEY, default="0.5"))
        except Exception:
            return 0.5

    @classmethod
    def getCosthetaFontMultiple(cls) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=CosThetaConfigurator.COSTHETA_FONT_MULTIPLE_KEY, default="1.0"))
        except Exception:
            return 1.0

    # NO OF BOTTLES PER IMAGE
    NO_OF_BOTTLES_PER_IMAGE_KEY = "no.of.bottles.per.image"

    @classmethod
    def getNoOfBottlesPerImage(cls, cust_name: str, med_name: str) -> int:
        try:
            return int(CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.NO_OF_BOTTLES_PER_IMAGE_KEY}",
                default="3"))
        except Exception:
            return 3

    # ***********************************Handling Buffering Delay*********************************

    RIGHT_DISC_FIRST_PICTURE_DELAY_KEY = "right.disc.firstpic.delay"
    LEFT_DISC_FIRST_PICTURE_DELAY_KEY = "left.disc.firstpic.delay"
    INTERIM_PICTURES_DELAY = "interim.pictures.delay"

    @classmethod
    def getRightDiscFirstPictureDelay(cls) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=CosThetaConfigurator.RIGHT_DISC_FIRST_PICTURE_DELAY_KEY, default="0.1"))
        except Exception:
            return 0.1

    @classmethod
    def getLeftDiscFirstPictureDelay(cls) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=CosThetaConfigurator.LEFT_DISC_FIRST_PICTURE_DELAY_KEY, default="1.2"))
        except Exception:
            return 1.2

    @classmethod
    def getInterimPicturesDelay(cls) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=CosThetaConfigurator.INTERIM_PICTURES_DELAY, default="0.1"))
        except Exception:
            return 0.1

    # ***********************************Handling Buffering Delay*********************************
    TIME_TO_DISPLAY_OK_IMAGES = "time.to.display.ok.images"
    TIME_TO_DISPLAY_NOT_OK_IMAGES = "time.to.display.not.ok.images"

    @classmethod
    def getTimeToDisplayOkImages(cls) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=CosThetaConfigurator.TIME_TO_DISPLAY_OK_IMAGES, default="1.0"))
        except Exception:
            return 1.0

    @classmethod
    def getTimeToDisplayNotOkImages(cls) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=CosThetaConfigurator.TIME_TO_DISPLAY_NOT_OK_IMAGES, default="5.0"))
        except Exception:
            return 5.0

    # ***********************************Counting Aid Parameters*********************************

    NEIGHBOURING_DISTANCE_RIGHT_DISC_KEY = "neighbouring.distance.right.disc"
    NEIGHBOURING_DISTANCE_LEFT_DISC_KEY = "neighbouring.distance.left.disc"
    MIN_AREA_FRACTION_RIGHT_DISC_KEY = "min.area.fraction.right.disc"
    MIN_AREA_FRACTION_LEFT_DISC_KEY = "min.area.fraction.left.disc"
    BASE_MIN_AREA_KEY = "base.min.area.size"

    @classmethod
    def getNeighbouringDistanceForRightDisc(cls, cust_name: str, med_name: str) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.NEIGHBOURING_DISTANCE_RIGHT_DISC_KEY}",
                default="55.0"))
        except Exception:
            return 55.0

    @classmethod
    def getNeighbouringDistanceForLeftDisc(cls, cust_name: str, med_name: str) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.NEIGHBOURING_DISTANCE_LEFT_DISC_KEY}",
                default="55.0"))
        except Exception:
            return 55.0

    @classmethod
    def getMinAreaFractionForRightDisc(cls, cust_name: str, med_name: str) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.MIN_AREA_FRACTION_RIGHT_DISC_KEY}",
                default="0.4"))
        except Exception:
            return 0.4

    @classmethod
    def getMinAreaFractionForLeftDisc(cls, cust_name: str, med_name: str) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.MIN_AREA_FRACTION_LEFT_DISC_KEY}",
                default="0.33"))
        except Exception:
            return 0.33

    @classmethod
    def getBaseMinAreaSize(cls, cust_name: str, med_name: str) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.BASE_MIN_AREA_KEY}", default="30.0"))
        except Exception:
            return 30.0

    # ***********************************Desired Capsule Counts *********************************

    RIGHT_DISC_OUTER_COUNT_KEY = "right.disc.outer.count"
    RIGHT_DISC_MIDDLE_COUNT_KEY = "right.disc.middle.count"
    RIGHT_DISC_INNER_COUNT_KEY = "right.disc.inner.count"
    LEFT_DISC_OUTER_COUNT_KEY = "left.disc.outer.count"
    LEFT_DISC_MIDDLE_COUNT_KEY = "left.disc.middle.count"
    LEFT_DISC_INNER_COUNT_KEY = "left.disc.inner.count"

    @classmethod
    def getRightDiscDesiredOuterCount(cls, cust_name: str, med_name: str) -> int:
        try:
            return int(CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.RIGHT_DISC_OUTER_COUNT_KEY}",
                default="60"))
        except Exception:
            return 60

    @classmethod
    def getRightDiscDesiredMiddleCount(cls, cust_name: str, med_name: str) -> int:
        try:
            return int(CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.RIGHT_DISC_MIDDLE_COUNT_KEY}",
                default="60"))
        except Exception:
            return 60

    @classmethod
    def getRightDiscDesiredInnerCount(cls, cust_name: str, med_name: str) -> int:
        try:
            return int(CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.RIGHT_DISC_INNER_COUNT_KEY}",
                default="60"))
        except Exception:
            return 60

    @classmethod
    def getLeftDiscDesiredOuterCount(cls, cust_name: str, med_name: str) -> int:
        try:
            return int(CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.LEFT_DISC_OUTER_COUNT_KEY}",
                default="60"))
        except Exception:
            return 60

    @classmethod
    def getLeftDiscDesiredMiddleCount(cls, cust_name: str, med_name: str) -> int:
        try:
            return int(CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.LEFT_DISC_MIDDLE_COUNT_KEY}",
                default="60"))
        except Exception:
            return 60

    @classmethod
    def getLeftDiscDesiredInnerCount(cls, cust_name: str, med_name: str) -> int:
        try:
            return int(CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.LEFT_DISC_INNER_COUNT_KEY}",
                default="60"))
        except Exception:
            return 60

    # ***********************************Coordinates for Repporting Result*********************************

    RIGHT_DISC_INNER_COORDINATE_KEY = "right.disc.inner.coordinate"
    RIGHT_DISC_MIDDLE_COORDINATE_KEY = "right.disc.middle.coordinate"
    RIGHT_DISC_OUTER_COORDINATE_KEY = "right.disc.outer.coordinate"
    LEFT_DISC_INNER_COORDINATE_KEY = "left.disc.inner.coordinate"
    LEFT_DISC_MIDDLE_COORDINATE_KEY = "left.disc.middle.coordinate"
    LEFT_DISC_OUTER_COORDINATE_KEY = "left.disc.outer.coordinate"

    @classmethod
    def getRightDiscInnerCoordinates(cls, cust_name: str, med_name: str) -> tuple:
        try:
            pointsAsString = CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.RIGHT_DISC_INNER_COORDINATE_KEY}",
                default="[470,270]")
            listOfPoints = json.loads(pointsAsString)
            return tuple(listOfPoints)
        except Exception:
            return tuple(json.loads("[470,270]"))

    @classmethod
    def getRightDiscMiddleCoordinates(cls, cust_name: str, med_name: str) -> tuple:
        try:
            pointsAsString = CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.RIGHT_DISC_MIDDLE_COORDINATE_KEY}",
                default="[355,420]")
            listOfPoints = json.loads(pointsAsString)
            return tuple(listOfPoints)
        except Exception:
            return tuple(json.loads("[355,420]"))

    @classmethod
    def getRightDiscOuterCoordinates(cls, cust_name: str, med_name: str) -> tuple:
        try:
            pointsAsString = CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.RIGHT_DISC_OUTER_COORDINATE_KEY}",
                default="[320,565]")
            listOfPoints = json.loads(pointsAsString)
            return tuple(listOfPoints)
        except Exception:
            return tuple(json.loads("[320,565]"))

    @classmethod
    def getLeftDiscInnerCoordinates(cls, cust_name: str, med_name: str) -> tuple:
        try:
            pointsAsString = CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.LEFT_DISC_INNER_COORDINATE_KEY}",
                default="[830,340]")
            listOfPoints = json.loads(pointsAsString)
            return tuple(listOfPoints)
        except Exception:
            return tuple(json.loads("[830,340]"))

    @classmethod
    def getLeftDiscMiddleCoordinates(cls, cust_name: str, med_name: str) -> tuple:
        try:
            pointsAsString = CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.LEFT_DISC_MIDDLE_COORDINATE_KEY}",
                default="[1010,300]")
            listOfPoints = json.loads(pointsAsString)
            return tuple(listOfPoints)
        except Exception:
            return tuple(json.loads("[1010,300]"))

    @classmethod
    def getLeftDiscOuterCoordinates(cls, cust_name: str, med_name: str) -> tuple:
        try:
            pointsAsString = CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.LEFT_DISC_OUTER_COORDINATE_KEY}",
                default="[1150,280]")
            listOfPoints = json.loads(pointsAsString)
            return tuple(listOfPoints)
        except Exception:
            return tuple(json.loads("[1150,280]"))

    # ***********************************Min and Max Areas for various parts of the disc*********************************

    RIGHT_DISC_OUTER_MINAREA_KEY = "right.disc.outer.minarea"
    RIGHT_DISC_OUTER_MAXAREA_KEY = "right.disc.outer.maxarea"
    RIGHT_DISC_MIDDLE_MINAREA_KEY = "right.disc.middle.minarea"
    RIGHT_DISC_MIDDLE_MAXAREA_KEY = "right.disc.middle.maxarea"
    RIGHT_DISC_INNER_MINAREA_KEY = "right.disc.inner.minarea"
    RIGHT_DISC_INNER_MAXAREA_KEY = "right.disc.inner.maxarea"

    LEFT_DISC_OUTER_MINAREA_KEY = "left.disc.outer.minarea"
    LEFT_DISC_OUTER_MAXAREA_KEY = "left.disc.outer.maxarea"
    LEFT_DISC_MIDDLE_MINAREA_KEY = "left.disc.middle.minarea"
    LEFT_DISC_MIDDLE_MAXAREA_KEY = "left.disc.middle.maxarea"
    LEFT_DISC_INNER_MINAREA_KEY = "left.disc.inner.minarea"
    LEFT_DISC_INNER_MAXAREA_KEY = "left.disc.inner.maxarea"

    @classmethod
    def getLeftDiscOuterMinArea(cls, cust_name: str, med_name: str) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.LEFT_DISC_OUTER_MINAREA_KEY}",
                default="8.0"))
        except Exception:
            return 8.0

    @classmethod
    def getLeftDiscOuterMaxArea(cls, cust_name: str, med_name: str) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.LEFT_DISC_OUTER_MAXAREA_KEY}",
                default="295.0"))
        except Exception:
            return 295.0

    @classmethod
    def getLeftDiscMiddleMinArea(cls, cust_name: str, med_name: str) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.LEFT_DISC_MIDDLE_MINAREA_KEY}",
                default="40.0"))
        except Exception:
            return 40.0

    @classmethod
    def getLeftDiscMiddleMaxArea(cls, cust_name: str, med_name: str) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.LEFT_DISC_MIDDLE_MAXAREA_KEY}",
                default="295.0"))
        except Exception:
            return 295.0

    @classmethod
    def getLeftDiscInnerMinArea(cls, cust_name: str, med_name: str) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.LEFT_DISC_INNER_MINAREA_KEY}",
                default="72.5"))
        except Exception:
            return 72.5

    @classmethod
    def getLeftDiscInnerMaxArea(cls, cust_name: str, med_name: str) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.LEFT_DISC_INNER_MAXAREA_KEY}",
                default="295.0"))
        except Exception:
            return 295.0

    @classmethod
    def getRightDiscOuterMinArea(cls, cust_name: str, med_name: str) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.RIGHT_DISC_OUTER_MINAREA_KEY}",
                default="15.0"))
        except Exception:
            return 15.0

    @classmethod
    def getRightDiscOuterMaxArea(cls, cust_name: str, med_name: str) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.RIGHT_DISC_OUTER_MAXAREA_KEY}",
                default="287.5"))
        except Exception:
            return 287.5

    @classmethod
    def getRightDiscMiddleMinArea(cls, cust_name: str, med_name: str) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.RIGHT_DISC_MIDDLE_MINAREA_KEY}",
                default="15.0"))
        except Exception:
            return 15.0

    @classmethod
    def getRightDiscMiddleMaxArea(cls, cust_name: str, med_name: str) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.RIGHT_DISC_MIDDLE_MAXAREA_KEY}",
                default="293.0"))
        except Exception:
            return 293.0

    @classmethod
    def getRightDiscInnerMinArea(cls, cust_name: str, med_name: str) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.RIGHT_DISC_INNER_MINAREA_KEY}",
                default="72.5"))
        except Exception:
            return 72.5

    @classmethod
    def getRightDiscInnerMaxArea(cls, cust_name: str, med_name: str) -> float:
        try:
            return float(CosThetaConfigurator.getValue(
                key=f"{cust_name.lower()}.{med_name.lower()}.{CosThetaConfigurator.RIGHT_DISC_INNER_MAXAREA_KEY}",
                default="21.0"))
        except Exception:
            return 277.5

    # ***********************************Classification for Invalid Result : To ensure picture does not reflected as Not OK*********************************

    MINIMUM_OUTER_COUNT_KEY = "minimum.outer.count"
    MINIMUM_MIDDLE_COUNT_KEY = "minimum.middle.count"
    MINIMUM_INNER_COUNT_KEY = "minimum.inner.count"

    @classmethod
    def getMinimumOuterCount(cls) -> int:
        try:
            return int(CosThetaConfigurator.getValue(key=CosThetaConfigurator.MINIMUM_OUTER_COUNT_KEY, default="0"))
        except Exception:
            return 0

    @classmethod
    def getMinimumMiddleCount(cls) -> int:
        try:
            return int(CosThetaConfigurator.getValue(key=CosThetaConfigurator.MINIMUM_MIDDLE_COUNT_KEY, default="0"))
        except Exception:
            return 0

    @classmethod
    def getMinimumInnerCount(cls) -> int:
        try:
            return int(CosThetaConfigurator.getValue(key=CosThetaConfigurator.MINIMUM_INNER_COUNT_KEY, default="0"))
        except Exception:
            return 0

    # ***********************************Classification for Reporting and Database Backups *********************************

    REPORT_INVALID_RESULTS_KEY = "report.include.invalidresults"
    AUDIT_REPORT_BASE_DIR_KEY = "audit.report.basedir"
    REPORT_BASE_DIR_KEY = "report.basedir"
    DATABASE_BACKUP_DIR_KEY = "db.backup.dir"

    @classmethod
    def getReportInvalidResults(cls) -> bool:
        try:
            value = CosThetaConfigurator.getValue(key=CosThetaConfigurator.REPORT_INVALID_RESULTS_KEY, default='false')
        except Exception:
            value = 'false'
        if value.lower() == 'true':
            return True
        return False

    @classmethod
    def getBaseDirForReports(cls) -> str:
        return CosThetaConfigurator.getValue(
            key=f"{CosThetaConfigurator.REPORT_BASE_DIR_KEY}",
            default='C:/Temp/Reports/')

    @classmethod   # was missing (fixed in production): CosThetaConfigurator.getBaseDirForAuditReports() raised TypeError
    def getBaseDirForAuditReports(cls) -> str:
        return CosThetaConfigurator.getValue(key=f"{CosThetaConfigurator.AUDIT_REPORT_BASE_DIR_KEY}",
                                             default='C:/Temp/Reports/')

    @classmethod
    def getDatabaseBackupDirectory(cls) -> str:
        return CosThetaConfigurator.getValue(key=CosThetaConfigurator.DATABASE_BACKUP_DIR_KEY,
                                             default='C:/DatabaseBackup/')

    # ***********************************QR Code COM Port *********************************

    QRCODE_PORT_KEY = "qrcode.port"
    QRCODE_BAUD_RATE_KEY = "qrcode.baudrate"
    QRCODE_REGEX_PATTERN_KEY = "qrcode.regex.pattern"
    QRCODE_EXTRACT_DATA_KEY = "qrcode.extractdata"
    QRCODE_NUMBER_OF_CHARACTERS_TO_CHECK_KEY = "qrcode.number.of.characters.to.check"
    QRCODE_PART_MAPPING_PATTERN_KEY = "qrcode.partmapping"

    @classmethod
    def getQRCodePort(cls) -> str:
        return CosThetaConfigurator.getValue(key=f"{CosThetaConfigurator.QRCODE_PORT_KEY}", default='COM1')

    @classmethod
    def getQRCodeBaudRate(cls) -> int:
        try:
            return int(
                CosThetaConfigurator.getValue(key=f"{CosThetaConfigurator.QRCODE_BAUD_RATE_KEY}", default='19200'))
        except Exception:
            return 38400

    @classmethod
    def getQRCodeRegexPatterns(cls) -> list[str]:
        patterns = []
        for i in range(1, 10):
            try:
                aPattern: str = CosThetaConfigurator.getValue(
                    key=f"{CosThetaConfigurator.QRCODE_REGEX_PATTERN_KEY}.{i}", default='')
                if (aPattern is not None) and (aPattern != ''):
                    patterns.append(aPattern.strip())
            except Exception:
                pass
        return patterns

    @classmethod
    def getQRCodeExtractionPatterns(cls) -> list:
        extractionPatterns = []
        for i in range(1, 10):
            try:
                aPattern: str = CosThetaConfigurator.getValue(key=f"{CosThetaConfigurator.QRCODE_EXTRACT_DATA_KEY}.{i}",
                                                              default='')
                # print(f"Got extraction pattern {aPattern}")
                if (aPattern is not None) and (aPattern != ''):
                    index_list = [int(item.strip()) for item in aPattern.strip().split(",")]
                    extractionPatterns.append(index_list)
            except Exception:
                pass
        # print(f"{extractionPatterns = }")
        return extractionPatterns

    @classmethod
    def getNumberOfCharactersToCheckInQRCode(cls) -> int:
        try:
            return int(
                CosThetaConfigurator.getValue(key=f"{CosThetaConfigurator.QRCODE_NUMBER_OF_CHARACTERS_TO_CHECK_KEY}",
                                              default='54'))
        except Exception:
            return 54

    @classmethod
    def getQRCodePartMappingPatterns(cls) -> dict[str, str]:
        partMappings = {}
        for i in range(1, 50):
            try:
                aMapping: str = CosThetaConfigurator.getValue(
                    key=f"{CosThetaConfigurator.QRCODE_PART_MAPPING_PATTERN_KEY}.{i}", default='')
                if (aMapping is not None) and (aMapping != ''):
                    dollarSignSeparatedValues = aMapping.strip().split("$")
                    if len(dollarSignSeparatedValues) == 3:
                        modelAndSideValue = dollarSignSeparatedValues[1]
                        aPattern = modelAndSideValue.strip().split(".")
                        if (len(aPattern) == 3):
                            aKey = f"{dollarSignSeparatedValues[0]}${aPattern[0]}"
                            aValue = f"{aPattern[1]} - {aPattern[2]} - {dollarSignSeparatedValues[2].strip()}"
                            partMappings[aKey] = aValue
            except Exception:
                pass
        return partMappings

    @classmethod
    def getModelNames(cls) -> list[str]:
        """The models made on this machine, in the order they first appear in qrcode.partmapping.1, 2, ...
        (<part number>$<code>.<MODEL>.<SIDE>$<tonnage>), each once, e.g. ["DOST", "DOSTPLUS"]."""
        names = []
        for value in cls.getQRCodePartMappingPatterns().values():        # "<MODEL> - <SIDE> - <tonnage>"
            model = value.split(" - ")[0].strip().upper()
            if model and model not in names:
                names.append(model)
        return names

    NO_OF_HOLES_IN_BUNG_KEY_SUFFIX = "NoOfHolesInBung"

    @classmethod
    def getNoOfHolesInBung(cls, model: str) -> Optional[int]:
        """Holes in the bung of this model (<MODEL>.NoOfHolesInBung, e.g. DOST.NoOfHolesInBung); it chooses the bung
        checks' hole-pattern routine (2: a pair of holes at the configured distance, 4: a square). None if the model
        has no such property (the bung check is then NOT OK: unknown model)."""
        if not model:
            return None
        try:
            v = CosThetaConfigurator.getValue(key=f"{str(model).strip().upper()}.{cls.NO_OF_HOLES_IN_BUNG_KEY_SUFFIX}",
                                              default="")
            return int(str(v).strip()) if str(v).strip() else None
        except Exception:
            return None

    CAP_COLOUR_KEY_SUFFIX = "CapColour"
    CAP_COLOURS = ("silver", "brass")
    DEFAULT_CAP_COLOURS = {"DOST": "silver", "DOSTPLUS": "brass"}

    @classmethod
    def getCapColour(cls, model: str) -> str:
        """The colour of this model's cap (<MODEL>.CapColour = silver | brass, CHANGES 493): the cap check takes it as
        the right cap and judges it with vision.<vendor>.<model>.cap.<colour>.* and that colour's seating. Missing or
        not silver / brass -> the model's default (DOST silver, DOSTPLUS brass; any other model silver), logged once."""
        name = str(model or "").strip().upper()
        default = cls.DEFAULT_CAP_COLOURS.get(name, "silver")
        key = f"{name}.{cls.CAP_COLOUR_KEY_SUFFIX}"
        try:
            v = str(CosThetaConfigurator.getValue(key=key, default="")).strip().lower()
        except Exception:
            v = ""
        if v in cls.CAP_COLOURS:
            return v
        cls.reportConfigurationProblem(key, f"{key} {'missing' if not v else repr(v) + ' is not silver / brass'} - "
                                            f"{default} used")
        return default

    # ***********************************QR Code COM Port *********************************

    READ_QR_CODE_QUEUE_KEY = "read.qrcodeQ"
    SEND_QR_CODE_QUEUE_TO_IO_KEY = "send.qrcodeQ.ioserver"
    SEND_QR_CODE_QUEUE_TO_FE_KEY = "send.qrcodeQ.frontendserver"

    @classmethod
    def getReadQRCodeQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.READ_QR_CODE_QUEUE_KEY, default="readQRCodeq")

    @classmethod
    def getSendQRCodeQueueToIO(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.SEND_QR_CODE_QUEUE_TO_IO_KEY,
                                             default="sendQRCodeq.io")

    @classmethod
    def getSendQRCodeQueueToFrontEnd(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.SEND_QR_CODE_QUEUE_TO_FE_KEY,
                                             default="sendQRCodeq.fe")

    # *********************************** Queue Names *********************************

    IO_2_FRONTEND_QUEUE_KEY = "io.2.frontend.queue"
    IO_2_CAMERA_QUEUE_KEY = "io.2.camera.queue"
    IO_2_QRCODE_QUEUE_KEY = "io.2.qrcode.queue"
    IO_2_QRCODE_ABORT_QUEUE_KEY = "io.2.qrcode.abort.queue"
    IO_2_HEARTBEAT_QUEUE_KEY = "io.2.heartbeat.queue"

    QRCODE_2_IO_QUEUE_KEY = "qrcode.2.io.queue"
    QRCODE_2_FRONTEND_QUEUE_KEY = "qrcode.2.frontend.queue"
    QRCODE_2_HEARTBEAT_QUEUE_KEY = "qrcode.2.heartbeat.queue"
    QRCODE_2_CAMERA_QUEUE_KEY = "qrcode.2.camera.queue"

    FRONTEND_2_IO_QUEUE_KEY = "frontend.2.io.queue"
    FRONTEND_2_DATABASE_QUEUE_KEY = "frontend.2.database.queue"
    FRONTEND_2_HEARTBEAT_QUEUE_KEY = "frontend.2.heartbeat.queue"

    CAMERA_2_IO_QUEUE_KEY = "camera.2.io.queue"
    CAMERA_2_FRONTEND_QUEUE_KEY = "camera.2.frontend.queue"
    CAMERA_2_HEARTBEAT_QUEUE_KEY = "camera.2.heartbeat.queue"

    DATABASE_2_HEARTBEAT_QUEUE_KEY = "database.2.heartbeat.queue"

    HEARTBEAT_2_FRONTEND_QUEUE_KEY = "heartbeat.2.frontend.queue"
    HEARTBEAT_2_IO_QUEUE_KEY = "heartbeat.2.io.queue"

    ALARM_QUEUE_KEY = "alarm.queue"
    OK_SOUND_QUEUE_KEY = "oksound.queue"            # CHANGES 406: camera server -> heartbeat server, OK beep
    VISION_TEST_REQUEST_QUEUE_KEY = "visiontest.request.queue"   # CHANGES 416: vision test window -> test camera server
    VISION_TEST_RESULT_QUEUE_KEY = "visiontest.result.queue"     # CHANGES 416: test camera server -> vision test window
    EMERGENCY_QUEUE_KEY = "emergency.queue"

    @classmethod
    def getIOToFrontEndQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.IO_2_FRONTEND_QUEUE_KEY, default="io2frontend.q")

    @classmethod
    def getIOToCameraQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.IO_2_CAMERA_QUEUE_KEY, default="io2camera.q")

    @classmethod
    def getIOToQRCodeQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.IO_2_QRCODE_QUEUE_KEY, default="io2qrcode.q")

    @classmethod
    def getIOToQRCodeAbortQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.IO_2_QRCODE_ABORT_QUEUE_KEY,
                                             default="io2qrcodeabort.q")

    @classmethod
    def getIOToHeartbeatQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.IO_2_HEARTBEAT_QUEUE_KEY, default="io2hb.q")

    @classmethod
    def getQRCodeToIOQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.QRCODE_2_IO_QUEUE_KEY, default="qrcode2io.q")

    @classmethod
    def getQRCodeToFrontendQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.QRCODE_2_FRONTEND_QUEUE_KEY, default="qrcode2fe.q")

    @classmethod
    def getQRCodeToHeartbeatQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.QRCODE_2_HEARTBEAT_QUEUE_KEY, default="qrcode2hb.q")

    @classmethod
    def getFrontendToIOQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.FRONTEND_2_IO_QUEUE_KEY, default="fe2io.q")

    @classmethod
    def getFrontendToDatabaseQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.FRONTEND_2_DATABASE_QUEUE_KEY, default="fe2db.q")

    @classmethod
    def getQRCodeToCameraQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.QRCODE_2_CAMERA_QUEUE_KEY, default="qrcode2camera.q")

    @classmethod
    def getFrontendToHeartbeatQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.FRONTEND_2_HEARTBEAT_QUEUE_KEY, default="fe2hb.q")

    @classmethod
    def getCameraToIOQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.CAMERA_2_IO_QUEUE_KEY, default="camera2io.q")

    @classmethod
    def getCameraToFrontendQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.CAMERA_2_FRONTEND_QUEUE_KEY, default="camera2fe.q")

    @classmethod
    def getCameraToHeartbeatQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.CAMERA_2_HEARTBEAT_QUEUE_KEY, default="camera2hb.q")

    @classmethod
    def getDatabaseToHeartbeatQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.DATABASE_2_HEARTBEAT_QUEUE_KEY, default="db2hb.q")

    @classmethod
    def getHeartbeatToFrontendQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.HEARTBEAT_2_FRONTEND_QUEUE_KEY, default="hb2fe.q")

    @classmethod
    def getHeartbeatToIOQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.HEARTBEAT_2_IO_QUEUE_KEY, default="hb2io.q")

    @classmethod
    def getAlarmQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.ALARM_QUEUE_KEY, default="alarm.q")

    @classmethod
    def getOkSoundQueue(cls) -> str:
        """CHANGES 406: the camera server asks the heartbeat server to play the OK beep (one per check passed)."""
        return CosThetaConfigurator.getValue(CosThetaConfigurator.OK_SOUND_QUEUE_KEY, default="oksound.q")

    @classmethod
    def getVisionTestRequestQueue(cls) -> str:
        """CHANGES 416: the vision test window (frontend) asks the vision test camera server for a check."""
        return CosThetaConfigurator.getValue(CosThetaConfigurator.VISION_TEST_REQUEST_QUEUE_KEY, default="visiontest.request.q")

    @classmethod
    def getVisionTestResultQueue(cls) -> str:
        """CHANGES 416: the vision test camera server's status and results for the vision test window."""
        return CosThetaConfigurator.getValue(CosThetaConfigurator.VISION_TEST_RESULT_QUEUE_KEY, default="visiontest.result.q")

    @classmethod
    def getEmergencyQueue(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.EMERGENCY_QUEUE_KEY, default="emergency.q")

    # *********************************** PLC-PC Communication Tag names *********************************

    # ==================== QR Code (Step 0) ====================

    PLC_PC_CHECK_QRCODE_KEY = "plc.pc.check.qrcode.tagname"
    PC_PLC_QRCODE_OK_TAGNAME_KEY = "pc.plc.qrcode.ok.tagname"
    PC_PLC_QRCODE_DONE_TAGNAME_KEY = "pc.plc.qrcode.done.tagname"

    # ==================== Check Knuckle (Step 1) ====================
    PLC_PC_CHECK_KNUCKLE_KEY = "plc.pc.check.knuckle.tagname"
    PC_PLC_KNUCKLE_CHECK_OK_TAGNAME_KEY = "pc.plc.knuckle.check.ok.tagname"
    PC_PLC_KNUCKLE_CHECK_DONE_TAGNAME_KEY = "pc.plc.knuckle.check.done.tagname"

    # ==================== Hub Tags (Step 2) ====================
    PLC_PC_CHECK_HUB_KEY = "plc.pc.check.hub.tagname"
    PC_PLC_HUB_CHECK_OK_KEY = "pc.plc.hub.check.ok.tagname"
    PC_PLC_HUB_CHECK_DONE_KEY = "pc.plc.hub.check.done.tagname"

    # ==================== Hub and Second Bearing Tags (Step 3) ====================
    PLC_PC_CHECK_HUB_AND_SECOND_BEARING_KEY = "plc.pc.check.hub.and.second.bearing.tagname"
    PC_PLC_HUB_AND_SECOND_BEARING_CHECK_OK_KEY = "pc.plc.hub.and.second.bearing.check.ok.tagname"
    PC_PLC_HUB_AND_SECOND_BEARING_CHECK_DONE_KEY = "pc.plc.hub.and.second.bearing.check.done.tagname"

    # ==================== Nut and Plate Washer Tags (Step 4) ====================
    PLC_PC_CHECK_NUT_AND_PLATE_WASHER_KEY = "plc.pc.check.nut.and.plate.washer.tagname"
    PC_PLC_NUT_AND_PLATE_WASHER_CHECK_OK_KEY = "pc.plc.nut.and.plate.washer.check.ok.tagname"
    PC_PLC_NUT_AND_PLATE_WASHER_CHECK_DONE_KEY = "pc.plc.nut.and.plate.washer.check.done.tagname"

    # ==================== Station 2 Torque Value Set Tag (Step 5 and 10) ====================
    PLC_PC_STATION2_TORQUE_VALUE_SET_KEY = "plc.pc.station2.torque.value.set.tagname"
    PLC_PC_STATION2_TORQUE_VALUE_KEY = "plc.pc.station2.torque.value.tagname"

    # ==================== Station 3 Free Rotation Done Tag (Step 6) ====================
    PLC_PC_STATION3_ROTATION_DONE_KEY = "plc.pc.station3.rotation.done.tagname"

    # ==================== No Cap Bung Tags (Step 7) ====================
    PLC_PC_CHECK_NO_CAP_BUNG_KEY = "plc.pc.check.no.cap.bung.tagname"
    PC_PLC_NO_CAP_BUNG_CHECK_OK_KEY = "pc.plc.no.cap.bung.check.ok.tagname"
    PC_PLC_NO_CAP_BUNG_CHECK_DONE_KEY = "pc.plc.no.cap.bung.check.done.tagname"

    # ==================== Component Press Done Tag (Step 8) ====================
    PLC_PC_COMPONENT_PRESS_DONE_KEY = "plc.pc.component.press.done.tagname"
    # Read together with the Station 2 torque value (Siemens PLC); empty = not provided by the PLC
    PLC_PC_STATION2_ROTATION_DURING_TIGHTENING_DONE_KEY = "plc.pc.station2.rotation.during.tightening.done.tagname"

    # ==================== No Bung Tags (Step 9) ====================
    PLC_PC_CHECK_NO_BUNG_KEY = "plc.pc.check.no.bung.tagname"
    PC_PLC_NO_BUNG_CHECK_OK_KEY = "pc.plc.no.bung.check.ok.tagname"
    PC_PLC_NO_BUNG_CHECK_DONE_KEY = "pc.plc.no.bung.check.done.tagname"

    # ==================== Split Pin and Washer Tags (Step 11) ====================
    PLC_PC_CHECK_SPLIT_PIN_AND_WASHER_KEY = "plc.pc.check.split.pin.and.washer.tagname"
    PC_PLC_SPLIT_PIN_AND_WASHER_CHECK_OK_KEY = "pc.plc.split.pin.and.washer.check.ok.tagname"
    PC_PLC_SPLIT_PIN_AND_WASHER_CHECK_DONE_KEY = "pc.plc.split.pin.and.washer.check.done.tagname"

    # ==================== Check Cap (Step 12) ====================
    PLC_PC_CHECK_CAP_KEY = "plc.pc.check.cap.tagname"
    PC_PLC_CAP_CHECK_OK_KEY = "pc.plc.cap.check.ok.tagname"
    PC_PLC_CAP_CHECK_DONE_KEY = "pc.plc.cap.check.done.tagname"

    # ==================== Check Cap (Step 13) ====================
    PLC_PC_CHECK_BUNG_KEY = "plc.pc.check.bung.tagname"
    PC_PLC_BUNG_CHECK_OK_KEY = "pc.plc.bung.check.ok.tagname"
    PC_PLC_BUNG_CHECK_DONE_KEY = "pc.plc.bung.check.done.tagname"

    # ==================== Station 3 Torque Value Set Tag (Step 14) ====================
    PLC_PC_CAP_PRESS_DONE_KEY = "plc.pc.cap.press.done.tagname"

    # ==================== Station 3 Torque Value Set Tag (Step 15) ====================
    PLC_PC_STATION3_TORQUE_VALUE_SET_KEY = "plc.pc.station3.torque.value.set.tagname"
    PLC_PC_STATION3_TORQUE_VALUE_KEY = "plc.pc.station3.torque.value.tagname"

    PLC_PC_EMERGENCY_ABORT_KEY = "plc.pc.emergency.abort.tagname"
    PLC_PC_WATCH_TAG_KEY = "plc.pc.watchtag.tagname"
    PC_PLC_CONNECTION_STATUS_KEY = "pc.plc.connection.status.tagname"

    # Rotation Settings Tags (PC writes to PLC)
    PC_PLC_NO_OF_ROTATION1_CCW_KEY = "pc.plc.no.of.rotation1.ccw.tagname"
    PC_PLC_NO_OF_ROTATION1_CW_KEY = "pc.plc.no.of.rotation1.cw.tagname"
    PC_PLC_NO_OF_ROTATION2_CCW_KEY = "pc.plc.no.of.rotation2.ccw.tagname"
    PC_PLC_NO_OF_ROTATION2_CW_KEY = "pc.plc.no.of.rotation2.cw.tagname"
    PC_PLC_LH_RH_SELECTION_KEY = "pc.plc.lh.rh.selection.tagname"
    PC_PLC_ROTATION_UNIT_RPM_KEY = "pc.plc.rotation.unit.rpm.tagname"

    PLC_READ_INTERVAL_KEY = "plc.read.interval"
    PLC_WRITE_INTERVAL_KEY = "plc.write.interval"
    PLC_CONNECTION_CHECK_INTERVAL_KEY = "plc.connection.check.interval"

    PLC_IP_KEY = "plc.ip"
    PLC_DEBUG_KEY = "plc.debug"
    PLC_SLEEPTIME_BETWEEN_OK_AND_DONE_KEY = "plc.sleeptime.between.ok.and.done"
    PLC_SLEEPTIME_BETWEEN_DONE_AND_REREAD_KEY = "plc.sleeptime.between.done.and.re_read"
    PLC_SLEEPTIME_BETWEEN_DONE_AND_RESET_DONE_KEY = "plc.sleeptime.between.done.and.reset_done"
    PLC_VISION_RESULT_RESET_DELAY_KEY = "plc.vision.result.reset.delay.sec"
    PLC_HANDSHAKE_RESET_DELAY_KEY = "plc.handshake.reset.delay.sec"
    PLC_TORQUE_VALUES_RESET_DELAY_KEY = "plc.handshake.torquevalues.reset.delay.sec"
    PLC_COMPONENT_PRESS_RESET_DELAY_KEY = "plc.handshake.componentpress.reset.delay.sec"

    # ==================== Check QR Methods (Step 1) ====================
    @classmethod
    def getPlcPcCheckQRCodeTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_PC_CHECK_QRCODE_KEY, default="PLC_PC_CheckQRCode")

    @classmethod
    def getPcPlcQRCodeOKTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_QRCODE_OK_TAGNAME_KEY,
                                             default="PC_PLC_QRCodeCheckOK")

    @classmethod
    def getPcPlcQRCodeDoneTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_QRCODE_DONE_TAGNAME_KEY,
                                             default="PC_PLC_QRCodeCheckDone")

    # ==================== Check Knuckle Methods (Step 2) ====================

    @classmethod
    def getPlcPcCheckKnuckleTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_PC_CHECK_KNUCKLE_KEY,
                                             default="PLC_PC_CheckKnuckle")

    @classmethod
    def getPcPlcKnuckleCheckOKTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_KNUCKLE_CHECK_OK_TAGNAME_KEY,
                                             default="PC_PLC_KnuckleCheckOK")

    @classmethod
    def getPcPlcKnuckleCheckDoneTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_KNUCKLE_CHECK_DONE_TAGNAME_KEY,
                                             default="PC_PLC_KnuckleCheckDone")

    # ==================== Hub Methods (Step 3) ====================
    @classmethod
    def getPlcPcCheckHubTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_PC_CHECK_HUB_KEY,
                                             default="PLC_PC_CheckHub")

    @classmethod
    def getPcPlcHubCheckOKTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_HUB_CHECK_OK_KEY,
                                             default="PC_PLC_HubCheckOK")

    @classmethod
    def getPcPlcHubCheckDoneTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_HUB_CHECK_DONE_KEY,
                                             default="PC_PLC_HubCheckDone")

    # ==================== Hub and Second Bearing Methods (Step 3) ====================
    @classmethod
    def getPlcPcCheckHubAndSecondBearingTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_PC_CHECK_HUB_AND_SECOND_BEARING_KEY,
                                             default="PLC_PC_CheckBearing")

    @classmethod
    def getPcPlcHubAndSecondBearingCheckOKTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_HUB_AND_SECOND_BEARING_CHECK_OK_KEY,
                                             default="PC_PLC_BearingCheckOK")

    @classmethod
    def getPcPlcHubAndSecondBearingCheckDoneTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_HUB_AND_SECOND_BEARING_CHECK_DONE_KEY,
                                             default="PC_PLC_BearingCheckDone")

    # ==================== Nut and Plate Washer Methods (Step 4) ====================

    @classmethod
    def getPlcPcCheckNutAndPlateWasherTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_PC_CHECK_NUT_AND_PLATE_WASHER_KEY,
                                             default="PLC_PC_CheckNutAndPlateWasher")

    @classmethod
    def getPcPlcNutAndPlateWasherOKTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_NUT_AND_PLATE_WASHER_CHECK_OK_KEY,
                                             default="PC_PLC_NutAndPlateWasherCheckOK")

    @classmethod
    def getPcPlcNutAndPlateWasherDoneTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_NUT_AND_PLATE_WASHER_CHECK_DONE_KEY,
                                             default="PC_PLC_NutAndPlateWasherCheckDone")

    # ==================== Station 2 Torque Value Set Method (Step 5 and 10) ====================
    @classmethod
    def getPlcPcStation2TorqueValueSetTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_PC_STATION2_TORQUE_VALUE_SET_KEY,
                                             default="PLC_PC_Station2TorqueValueSet")

    @classmethod
    def getPlcPcStation2TorqueValueTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_PC_STATION2_TORQUE_VALUE_KEY,
                                             default="PLC_PC_Station2TorqueValue")

    # ==================== Station 3 Rotation Done Method (Step 6) ====================
    @classmethod
    def getPlcPcStation3RotationDoneTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_PC_STATION3_ROTATION_DONE_KEY,
                                             default="PLC_PC_Station3RotationDone")

    # ==================== No Cap Bung Methods (Step 7) ====================
    @classmethod
    def getPlcPcCheckNoCapBungTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_PC_CHECK_NO_CAP_BUNG_KEY,
                                             default="PLC_PC_CheckBunkForComponentPress")

    @classmethod
    def getPcPlcNoCapBungCheckOKTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_NO_CAP_BUNG_CHECK_OK_KEY,
                                             default="PC_PLC_BunkForComponentPressCheckOK")

    @classmethod
    def getPcPlcNoCapBungCheckDoneTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_NO_CAP_BUNG_CHECK_DONE_KEY,
                                             default="PC_PLC_BunkForComponentPressCheckDone")

    # ==================== Component Press Done Method (Step 8) ====================
    @classmethod
    def getPlcPcComponentPressDoneTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_PC_COMPONENT_PRESS_DONE_KEY,
                                             default="PLC_PC_ComponentPressDone")

    @classmethod
    def getPlcPcStation2RotationDuringTighteningDoneTagName(cls) -> str:
        return str(CosThetaConfigurator.getValue(
            CosThetaConfigurator.PLC_PC_STATION2_ROTATION_DURING_TIGHTENING_DONE_KEY, default="PLC_PC_Station2RotationDuringTighteningDone") or "").strip()

    # ==================== No Bung Methods (Step 9) ====================
    @classmethod
    def getPlcPcCheckNoBungTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_PC_CHECK_NO_BUNG_KEY,
                                             default="PLC_PC_CheckNoBunk")

    @classmethod
    def getPcPlcNoBungCheckOKTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_NO_BUNG_CHECK_OK_KEY,
                                             default="PC_PLC_NoBunkCheckOK")

    @classmethod
    def getPcPlcNoBungCheckDoneTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_NO_BUNG_CHECK_DONE_KEY,
                                             default="PC_PLC_NoBunkCheckDone")

    # ==================== Split Pin and Washer Methods (Step 11) ====================
    @classmethod
    def getPlcPcCheckSplitPinAndWasherTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_PC_CHECK_SPLIT_PIN_AND_WASHER_KEY,
                                             default="PLC_PC_CheckSplitPinAndWasher")

    @classmethod
    def getPcPlcSplitPinAndWasherCheckOKTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_SPLIT_PIN_AND_WASHER_CHECK_OK_KEY,
                                             default="PC_PLC_SplitPinAndWasherCheckOK")

    @classmethod
    def getPcPlcSplitPinAndWasherCheckDoneTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_SPLIT_PIN_AND_WASHER_CHECK_DONE_KEY,
                                             default="PC_PLC_SplitPinAndWasherCheckDone")

    # ==================== Cap Methods (Step 12) ====================
    @classmethod
    def getPlcPcCheckCapTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_PC_CHECK_CAP_KEY,
                                             default="PLC_PC_CheckCap")

    @classmethod
    def getPcPlcCapCheckOKTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_CAP_CHECK_OK_KEY,
                                             default="PC_PLC_CapCheckOK")

    @classmethod
    def getPcPlcCapCheckDoneTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_CAP_CHECK_DONE_KEY,
                                             default="PC_PLC_CapCheckDone")

    # ==================== Bung Methods (Step 13) ====================
    @classmethod
    def getPlcPcCheckBungTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_PC_CHECK_BUNG_KEY,
                                             default="PLC_PC_CheckBunkForCapPress")

    @classmethod
    def getPcPlcBungCheckOKTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_BUNG_CHECK_OK_KEY,
                                             default="PC_PLC_BunkForCapPressCheckOK")

    @classmethod
    def getPcPlcBungCheckDoneTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_BUNG_CHECK_DONE_KEY,
                                             default="PC_PLC_BunkForCapPressCheckDone")

    # ==================== Cap Press Done Method (Step 14) ====================
    @classmethod
    def getPlcPcCapPressDoneTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_PC_CAP_PRESS_DONE_KEY,
                                             default="PLC_PC_Station4CapPressDone")

    # ==================== Station 3 Torque Methods (Step 15) ====================
    @classmethod
    def getPlcPcStation3TorqueValueSetTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_PC_STATION3_TORQUE_VALUE_SET_KEY,
                                             default="PLC_PC_Station3TorqueValueSet")

    @classmethod
    def getPlcPcStation3TorqueValueTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_PC_STATION3_TORQUE_VALUE_KEY,
                                                 default="PLC_PC_Station3TorqueValue")

    # ================================================================================
    @classmethod
    def getPlcPcEmergencyAbortTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_PC_EMERGENCY_ABORT_KEY,
                                             default="PLC_PC_EmergencyAbort")

    @classmethod
    def getPlcPcWatchTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_PC_WATCH_TAG_KEY,
                                             default="PLC_PC_WatchTag")

    @classmethod
    def getPcPlcConnectionStatusTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_CONNECTION_STATUS_KEY,
                                             default="PC_PLC_ConnectionStatusTag")

    @classmethod
    def getPlcIP(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_IP_KEY, default="192.168.1.100")

    @classmethod
    def getPlcDebug(cls) -> bool:
        try:
            val = str(CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_DEBUG_KEY, default="False"))
            return True if val.lower() == "true" else False
        except Exception:
            return False

    @classmethod
    def getPlcHandshakeResetDelay(cls) -> float:
        """Seconds after the PC has read a torque value or a press Done before it resets those tags
        (plc.handshake.reset.delay.sec, 0.4): Set False and Value 0.0; Done False. Read at each use."""
        try:
            return max(0.0, float(CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_HANDSHAKE_RESET_DELAY_KEY,
                                                                default="0.4")))
        except Exception:
            return 0.4

    @classmethod
    def getPlcTorqueValuesResetDelay(cls) -> float:
        """Seconds after the PC has read a torque value (Station 2 torque 1 and 2, Station 3 free-rotation torque)
        before it resets Set False, Value 0.0 (Station 2: also RotationDuringTighteningDone False)
        (plc.handshake.torquevalues.reset.delay.sec, 2.0). Read at each use."""
        try:
            return max(0.0, float(CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_TORQUE_VALUES_RESET_DELAY_KEY,
                                                                default="2.0")))
        except Exception:
            return 2.0

    @classmethod
    def getPlcComponentPressResetDelay(cls) -> float:
        """Seconds after the PC has read a press Done (component press, cap press) before it resets Done False
        (plc.handshake.componentpress.reset.delay.sec, 1.5). Read at each use."""
        try:
            return max(0.0, float(CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_COMPONENT_PRESS_RESET_DELAY_KEY,
                                                                default="1.5")))
        except Exception:
            return 1.5

    @classmethod
    def getPlcVisionResultResetDelay(cls) -> float:
        """Superseded by getPlcHandshakeResetDelay() (plc.vision.result.reset.delay.sec is no longer in the properties
        files); kept for callers of the earlier name, and returns the same value."""
        return cls.getPlcHandshakeResetDelay()

    @classmethod
    def getPlcSleepTimeBetweenOKAndDone(cls) -> float:
        """Pause after <Check>OK is written, before the trigger and Done (plc.sleeptime.between.ok.and.done)."""
        try:
            return float(CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_SLEEPTIME_BETWEEN_OK_AND_DONE_KEY,
                                                       default="0.05"))
        except Exception:
            return 0.05

    @classmethod
    def getPlcSleepTimeBetweenDoneAndReRead(cls) -> float:
        """NOT OK: how long Done stays True before it is set False and the state goes back to the take-picture state
        (plc.sleeptime.between.done.and.re_read). Read at each use."""
        try:
            return max(0.0, float(CosThetaConfigurator.getValue(
                CosThetaConfigurator.PLC_SLEEPTIME_BETWEEN_DONE_AND_REREAD_KEY, default="0.3")))
        except Exception:
            return 0.3

    # ---- 2026-11-06: what the IOServer does when another server is down, camera answer timeout, abort tag ----
    PLC_CAMERA_ANSWER_TIMEOUT_KEY = "plc.camera.answer.timeout.sec"
    HEARTBEAT_SERVER_SILENCE_KEY = "ioserver.heartbeat.server.silence.sec"
    PC_PLC_CYCLE_ABORTED_KEY = "pc.plc.cycle.aborted.tagname"
    PC_PLC_SKIP_SECOND_TIGHTENING_KEY = "pc.plc.skip.second.tightening.tagname"
    VISION_CHECK_TIMEOUT_KEY = "check.timeout.sec"                      # per machine: vision.<vendor>.check.timeout.sec
    SUPERVISOR_RESTART_KEY = "supervisor.restart.dead.processes"
    SUPERVISOR_CHECK_INTERVAL_KEY = "supervisor.check.interval.sec"
    SUPERVISOR_MAX_RESTARTS_PER_HOUR_KEY = "supervisor.max.restarts.per.hour"

    @classmethod
    def _floatValue(cls, key: str, default: float, minimum: float = 0.0) -> float:
        try:
            return max(minimum, float(CosThetaConfigurator.getValue(key, default=str(default))))
        except Exception:
            return default

    # Problems with properties values (CHANGES 157): a key that is missing, or a value outside its expected set / type /
    # range. Reported once per process for each key and problem (printed and written to the log file); nothing is
    # logged for a key whose value is present and valid.
    _configurationProblemsReported: set = set()
    _reportingConfigurationProblem = threading.local()

    @classmethod
    def reportConfigurationProblem(cls, key: str, message: str) -> None:
        tag = (str(key), str(message))
        if tag in cls._configurationProblemsReported or getattr(cls._reportingConfigurationProblem, "on", False):
            return
        cls._configurationProblemsReported.add(tag)
        cls._reportingConfigurationProblem.on = True
        try:
            text = f"[Configuration] {message}"
            try:
                print(text, flush=True)
            except Exception:
                pass
            try:
                from logutils.Logger import Logger
                from logutils.SlaveLoggers import SlaveFileLogger
                SlaveFileLogger.getInstance().logTakeNote("Configuration", text, Logger.RISK)
            except Exception:
                pass            # the logging modules are still being imported (a tuning value of their own)
        finally:
            cls._reportingConfigurationProblem.on = False

    _TRUE_TEXTS = ("true", "1", "yes", "on")
    _FALSE_TEXTS = ("false", "0", "no", "off")

    @classmethod
    def getTuning(cls, key: str, default: Any, minimum: Optional[float] = None) -> Any:
        """A tuning value from the properties file, typed like `default` (bool, int, float or str); `default` when the
        key is missing or its value is not of that type (True / False, a whole number, a number), and `minimum` as a
        floor for numbers. A missing key, a value of the wrong type and a value below the minimum are logged
        (reportConfigurationProblem, CHANGES 157); a valid value is not. The named tuning constants of the code
        (timeouts, retry counts and gaps, poll intervals, ports, sizes; CHANGES 154) are read through this, once, when
        their module is imported - a change applies after a restart."""
        try:
            raw = CosThetaConfigurator.getValue(key, default=None)
        except Exception:
            raw = None
        fromFile = False
        if raw is None or str(raw).strip() == "":
            cls.reportConfigurationProblem(key, f"{key} not found in the properties file; default {default!r} used")
            value = default
        else:
            text = str(raw).strip()
            value, problem = default, None
            if isinstance(default, bool):
                if text.lower() in cls._TRUE_TEXTS:
                    value = True
                elif text.lower() in cls._FALSE_TEXTS:
                    value = False
                else:
                    problem = "expected True or False"
            elif isinstance(default, int):
                try:
                    number = float(text)
                    if number != int(number):
                        raise ValueError
                    value = int(number)
                except (ValueError, OverflowError):
                    problem = "expected a whole number"
            elif isinstance(default, float):
                try:
                    value = float(text)
                except ValueError:
                    problem = "expected a number"
            else:
                value = text
            if problem:
                cls.reportConfigurationProblem(key, f"{key}={text!r} not valid ({problem}); default {default!r} used")
                value = default
            else:
                fromFile = True
        if minimum is not None and isinstance(value, (int, float)) and not isinstance(value, bool) and value < minimum:
            if fromFile:
                cls.reportConfigurationProblem(key, f"{key}={value!r} below its minimum {minimum!r}; {minimum!r} used")
            value = type(default)(minimum)
        return value

    @classmethod
    def expectOneOf(cls, key: str, value: Any, choices) -> bool:
        """True when value (compared stripped, lower case) is one of choices; otherwise logged once (CHANGES 157)."""
        if str(value).strip().lower() in tuple(str(c).lower() for c in choices):
            return True
        cls.reportConfigurationProblem(key, f"{key}={value!r} is not one of {', '.join(map(str, choices))}")
        return False

    @classmethod
    def _boolValue(cls, key: str, default: bool) -> bool:
        try:
            value = CosThetaConfigurator.getValue(key, default=str(default))
            return str(value).strip().lower() in ("true", "1", "yes", "on")
        except Exception:
            return default

    @classmethod
    def getPlcCameraAnswerTimeout(cls) -> float:
        """Seconds the IOServer waits for the camera's answer to a picture request before it reports the check NOT OK
        to the PLC (plc.camera.answer.timeout.sec, 20). Longer than the vision check timeout plus the picture-taking
        time, so that the camera server's own NOT OK (check timed out) normally comes first. Read at each use.
        The order is enforced: a value below getMinimumPlcCameraAnswerTimeout() (the vision check timeout plus the
        time to stop a timed-out worker and to take the pictures) is raised to it, and that is printed once."""
        configured = cls._floatValue(cls.PLC_CAMERA_ANSWER_TIMEOUT_KEY, 20.0, minimum=1.0)
        minimum = cls.getMinimumPlcCameraAnswerTimeout()
        if configured >= minimum:
            cls._cameraAnswerTimeoutRaisedFrom = None
            return configured
        if getattr(cls, "_cameraAnswerTimeoutRaisedFrom", None) != configured:
            cls._cameraAnswerTimeoutRaisedFrom = configured
            print(f"{cls.PLC_CAMERA_ANSWER_TIMEOUT_KEY}={configured:g} is below the vision check timeout plus "
                  f"{cls.CAMERA_ANSWER_TIMEOUT_MARGIN_SECS:g} s; {minimum:g} s is used", flush=True)
        return minimum

    WORK_LOOP_MAX_SILENCE_KEY = "heartbeat.work.loop.max.silence.sec"

    @classmethod
    def getWorkLoopMaxSilence(cls) -> float:
        """A server's heartbeat is DEAD while one of its work threads has not been round its loop for this many seconds
        (heartbeat.work.loop.max.silence.sec, 60; utils/WorkerHealth.py). At least the camera answer timeout + 10 s,
        so that a vision check that is timing out is never taken for a stuck camera server."""
        return max(cls._floatValue(cls.WORK_LOOP_MAX_SILENCE_KEY, 60.0, minimum=5.0),
                   cls.getMinimumPlcCameraAnswerTimeout() + 10.0)

    CAMERA_FRAME_MAX_WAIT_KEY = "camera.frame.max.wait.sec"

    @classmethod
    def getCameraFrameMaxWait(cls) -> float:
        """Seconds the camera server waits for a frame that arrived after the picture request (and after the previous
        picture) before it gives up: the check is then NOT OK, "camera stream stalled" (camera.frame.max.wait.sec, 1.0;
        the camera sends about 20 frames a second). Read at each picture."""
        return cls._floatValue(cls.CAMERA_FRAME_MAX_WAIT_KEY, 1.0, minimum=0.1)

    # time to stop a timed-out vision check worker (terminate, then kill: up to 2 x 3 s) and to take the 3 pictures
    CAMERA_ANSWER_TIMEOUT_MARGIN_SECS: float = 8.0

    @classmethod
    def getMinimumPlcCameraAnswerTimeout(cls) -> float:
        """The shortest camera answer timeout that still lets the camera server's own NOT OK (check timed out) arrive
        first: vision.<vendor>.check.timeout.sec + CAMERA_ANSWER_TIMEOUT_MARGIN_SECS (12 + 8 = 20 s)."""
        return cls.getVisionCheckTimeout() + cls.CAMERA_ANSWER_TIMEOUT_MARGIN_SECS

    @classmethod
    def getHeartbeatServerSilenceSecs(cls) -> float:
        """Seconds without a status message from the heartbeat server after which the IOServer takes it as down
        (ioserver.heartbeat.server.silence.sec, 8; the heartbeat server sends one every 2 s). Read at each use."""
        return cls._floatValue(cls.HEARTBEAT_SERVER_SILENCE_KEY, 8.0, minimum=1.0)

    @classmethod
    def getPcPlcSkipSecondTighteningTagName(cls) -> str:
        """Bool the PC writes in state 2: True = this component skips the bung, component press, bung removal and the
        second tightening (the model's Machine Setting "Bypass Component Press and Second Tightening"); the PLC
        branches on it (pc.plc.skip.second.tightening.tagname). Empty, or no address / not on the PLC = full run."""
        return str(CosThetaConfigurator.getValue(cls.PC_PLC_SKIP_SECOND_TIGHTENING_KEY, default="") or "").strip()

    @classmethod
    def getPcPlcCycleAbortedTagName(cls) -> str:
        """Optional bool the PC sets True when it aborts a cycle itself (frontend abort, frontend or heartbeat server
        down, PLC restart) and False when the next QR code is accepted (pc.plc.cycle.aborted.tagname). Empty = the
        PLC has no such tag: nothing is written."""
        return str(CosThetaConfigurator.getValue(cls.PC_PLC_CYCLE_ABORTED_KEY, default="") or "").strip()

    PLC_PC_ALARM_RAISED_KEY = "plc.pc.alarm.raised.tagname"

    @classmethod
    def getPlcPcAlarmRaisedTagName(cls) -> str:
        """CHANGES 483: the PLC's alarm bit - True while an alarm is raised, False once dismissed (plc.pc.alarm.raised.
        tagname; Siemens: its address in IOServerProperties.yaml, M300.2). Optional: empty, no address or not on
        the PLC -> the IOServer's alarm thread stays idle."""
        return str(CosThetaConfigurator.getValue(cls.PLC_PC_ALARM_RAISED_KEY, default="PLC_PC_Alarm_Raised") or "").strip()

    @classmethod
    def getVisionCheckTimeout(cls) -> float:
        """Seconds a vision check may take (vision.<vendor>.check.timeout.sec, 12); after that the check is NOT OK.
        Read at each check."""
        return cls._floatValue(cls.VISION_CHECK_TIMEOUT_KEY, 12.0, minimum=1.0)

    REDIS_HEALTH_CHECK_INTERVAL_KEY = "redis.health.check.interval.sec"

    @classmethod
    def getRedisHealthCheckInterval(cls) -> float:
        """How often the heartbeat server writes to Redis and reads it back (redis.health.check.interval.sec, 5 since
        CHANGES 499; 60 before)."""
        return cls._floatValue(cls.REDIS_HEALTH_CHECK_INTERVAL_KEY, 5.0, minimum=1.0)

    # CHANGES 499: Redis started in WSL when it does not answer (utils/RedisWslRestart.py). Read at each check.
    @classmethod
    def getRedisWslRestartOn(cls) -> bool:
        return cls._boolValue("redis.wsl.restart.on", True)

    @classmethod
    def getRedisWslDistro(cls) -> str:
        value = str(CosThetaConfigurator.getValue("redis.wsl.distro", default="Ubuntu-22.04") or "").strip()
        return value or "Ubuntu-22.04"

    @classmethod
    def getRedisWslService(cls) -> str:
        value = str(CosThetaConfigurator.getValue("redis.wsl.service", default="redis-server") or "").strip()
        return value or "redis-server"

    @classmethod
    def getRedisWslRestartAfterFailures(cls) -> int:
        return int(cls._floatValue("redis.wsl.restart.after.failures", 2, minimum=1))

    @classmethod
    def getRedisWslRestartMinGap(cls) -> float:
        return cls._floatValue("redis.wsl.restart.min.gap.sec", 60.0, minimum=10.0)

    @classmethod
    def getSupervisorRestartDeadProcesses(cls) -> bool:
        """MainProgram restarts a server process that has died (supervisor.restart.dead.processes, True)."""
        return cls._boolValue(cls.SUPERVISOR_RESTART_KEY, True)

    @classmethod
    def getSupervisorCheckInterval(cls) -> float:
        return cls._floatValue(cls.SUPERVISOR_CHECK_INTERVAL_KEY, 2.0, minimum=0.5)

    CAMERA_STATE_FILE_MAX_AGE_KEY = "camera.state.file.max.age.sec"

    @classmethod
    def getCameraStateFileMaxAge(cls) -> float:
        """A restarted camera server uses the cycle state file only if it is not older than this (3600 s; 0 = any)."""
        return cls._floatValue(cls.CAMERA_STATE_FILE_MAX_AGE_KEY, 3600.0, minimum=0.0)

    @classmethod
    def getSupervisorMaxRestartsPerHour(cls) -> int:
        """Restarts of one server within an hour after which MainProgram stops restarting it (10)."""
        try:
            return max(1, int(float(CosThetaConfigurator.getValue(cls.SUPERVISOR_MAX_RESTARTS_PER_HOUR_KEY, default="10"))))
        except Exception:
            return 10

    @classmethod
    def getPlcSleepTimeBetweenDoneAndResetDone(cls) -> float:
        """OK: how long Done stays True before it is set False and the state moves on
        (plc.sleeptime.between.done.and.reset_done). Read at each use."""
        try:
            return max(0.0, float(CosThetaConfigurator.getValue(
                CosThetaConfigurator.PLC_SLEEPTIME_BETWEEN_DONE_AND_RESET_DONE_KEY, default="0.4")))
        except Exception:
            return 0.4

    @classmethod
    def getPlcReadInterval(cls) -> float:
        try:
            return float(CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_READ_INTERVAL_KEY,
                                                       default="0.2"))
        except Exception:
            return 0.2

    @classmethod
    def getPlcWriteInterval(cls) -> float:
        try:
            return float(CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_WRITE_INTERVAL_KEY,
                                                       default="0.1"))
        except Exception:
            return 0.1

    @classmethod
    def getPlcConnectionCheckInterval(cls) -> float:
        try:
            return float(CosThetaConfigurator.getValue(CosThetaConfigurator.PLC_CONNECTION_CHECK_INTERVAL_KEY,
                                                       default="1.0"))
        except Exception:
            return 1.0

    # ==================== Rotation Settings Tag Getters ====================

    # getPcPlcNoOfRotation1CCWTagName / getPcPlcNoOfRotation1CWTagName: defined once, further down (they were
    # defined twice; the later definition, which strips the value, was the one in use)

    @classmethod
    def getPcPlcNoOfRotation2CCWTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_NO_OF_ROTATION2_CCW_KEY,
                                             default="PC_PLC_NoOfRotation2CCW")

    @classmethod
    def getPcPlcNoOfRotation2CWTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_NO_OF_ROTATION2_CW_KEY,
                                             default="PC_PLC_NoOfRotation2CW")

    @classmethod
    def getPcPlcLHRHSelectionTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_LH_RH_SELECTION_KEY,
                                             default="PC_PLC_LH_RH_Selection")

    # ******************** Machine 2: cycle settings written to PLC in state 2 ********************

    PC_PLC_MODEL_SELECTION_KEY = "pc.plc.model.selection.tagname"
    PC_PLC_TIGHTENING_TORQUE1_SETPOINT_KEY = "pc.plc.tightening.torque1.setpoint.tagname"
    PC_PLC_TIGHTENING_TORQUE2_SETPOINT_KEY = "pc.plc.tightening.torque2.setpoint.tagname"
    PC_PLC_ROTATION1_RPM_KEY = "pc.plc.rotation1.rpm.tagname"
    PC_PLC_ROTATION2_RPM_KEY = "pc.plc.rotation2.rpm.tagname"
    TIGHTENING_TORQUE1_SETPOINT_KEY = "tightening.torque1.setpoint.nm"
    TIGHTENING_TORQUE2_SETPOINT_KEY = "tightening.torque2.setpoint.nm"
    ROTATION1_RPM_KEY = "rotation1.rpm"
    ROTATION2_RPM_KEY = "rotation2.rpm"
    SETPOINT_NOT_TO_BE_WRITTEN: float = -1
    # Siemens (Machine 2): one rotation RPM and the two rotation counts (REAL); empty tag name = not on this PLC
    PC_PLC_ROTATION_RPM_KEY = "pc.plc.rotation.rpm.tagname"
    PC_PLC_NO_OF_ROTATION1_CCW_KEY = "pc.plc.no.of.rotation1.ccw.tagname"
    PC_PLC_NO_OF_ROTATION1_CW_KEY = "pc.plc.no.of.rotation1.cw.tagname"
    # Where the state-2 settings come from: "database" (machine_settings, edited in the frontend) or "properties"
    CYCLE_SETTINGS_SOURCE_KEY = "cycle.settings.source"

    # Station 2 first tightening (CHANGES 474): REAL, both PLCs, written in state 2 from machine_settings. Optional tags:
    # Siemens without an address in IOServerProperties.yaml / Allen-Bradley not in the controller -> not written.
    PC_PLC_INITIAL_TIGHTENING_SPEED_KEY = "pc.plc.initial.tightening.speed.tagname"
    PC_PLC_FINAL_TIGHTENING_SPEED_KEY = "pc.plc.final.tightening.speed.tagname"
    PC_PLC_INITIAL_HUB_ROTATION_SPEED_KEY = "pc.plc.initial.hub.rotation.speed.tagname"
    PC_PLC_FINAL_HUB_ROTATION_SPEED_KEY = "pc.plc.final.hub.rotation.speed.tagname"
    PC_PLC_TORQUE_VALUE_FOR_SPEED_CHANGEOVER_KEY = "pc.plc.torque.value.for.speed.changeover.tagname"

    @classmethod
    def getPcPlcInitialTighteningSpeedTagName(cls) -> str:
        return str(CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_INITIAL_TIGHTENING_SPEED_KEY, default="PC_PLC_Initial_Tightening_Speed") or "").strip()

    @classmethod
    def getPcPlcFinalTighteningSpeedTagName(cls) -> str:
        return str(CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_FINAL_TIGHTENING_SPEED_KEY, default="PC_PLC_Final_Tightening_Speed") or "").strip()

    @classmethod
    def getPcPlcInitialHubRotationSpeedTagName(cls) -> str:
        return str(CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_INITIAL_HUB_ROTATION_SPEED_KEY, default="PC_PLC_Initial_Hub_Rotation_Speed") or "").strip()

    @classmethod
    def getPcPlcFinalHubRotationSpeedTagName(cls) -> str:
        return str(CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_FINAL_HUB_ROTATION_SPEED_KEY, default="PC_PLC_Final_Hub_Rotation_Speed") or "").strip()

    @classmethod
    def getPcPlcTorqueValueForSpeedChangeoverTagName(cls) -> str:
        return str(CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_TORQUE_VALUE_FOR_SPEED_CHANGEOVER_KEY, default="PC_PLC_Torque_Value_For_Speed_Changeover") or "").strip()

    @classmethod
    def getPcPlcRotationRPMTagName(cls) -> str:
        return str(CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_ROTATION_RPM_KEY, default="PC_PLC_RotationRPM") or "").strip()

    @classmethod
    def getPcPlcNoOfRotation1CCWTagName(cls) -> str:
        return str(CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_NO_OF_ROTATION1_CCW_KEY, default="PC_PLC_NoOfRotation1CCW") or "").strip()

    @classmethod
    def getPcPlcNoOfRotation1CWTagName(cls) -> str:
        return str(CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_NO_OF_ROTATION1_CW_KEY, default="PC_PLC_NoOfRotation1CW") or "").strip()

    @classmethod
    def getCycleSettingsSource(cls) -> str:
        v = str(CosThetaConfigurator.getValue(CosThetaConfigurator.CYCLE_SETTINGS_SOURCE_KEY, default="properties")).strip().lower()
        return v if v in ("database", "properties") else "properties"

    @classmethod
    def getPcPlcModelSelectionTagName(cls) -> str:
        return str(CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_MODEL_SELECTION_KEY, default="") or "").strip()

    @classmethod
    def getPcPlcTighteningTorque1SetpointTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_TIGHTENING_TORQUE1_SETPOINT_KEY,
                                             default="PC_PLC_TighteningTorque1Setpoint")

    @classmethod
    def getPcPlcTighteningTorque2SetpointTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_TIGHTENING_TORQUE2_SETPOINT_KEY,
                                             default="PC_PLC_TighteningTorque2Setpoint")

    @classmethod
    def getPcPlcRotation1RPMTagName(cls) -> str:
        return str(CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_ROTATION1_RPM_KEY, default="") or "").strip()

    @classmethod
    def getPcPlcRotation2RPMTagName(cls) -> str:
        return str(CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_ROTATION2_RPM_KEY, default="") or "").strip()

    @classmethod
    def _getNumericSetpoint(cls, key: str) -> float:
        """Setpoint from properties; -1 (also used when missing/invalid) means 'do not write to PLC'."""
        try:
            return float(CosThetaConfigurator.getValue(key, default="-1"))
        except (TypeError, ValueError):
            return CosThetaConfigurator.SETPOINT_NOT_TO_BE_WRITTEN

    @classmethod
    def getTighteningTorque1Setpoint(cls) -> float:
        return cls._getNumericSetpoint(CosThetaConfigurator.TIGHTENING_TORQUE1_SETPOINT_KEY)

    @classmethod
    def getTighteningTorque2Setpoint(cls) -> float:
        return cls._getNumericSetpoint(CosThetaConfigurator.TIGHTENING_TORQUE2_SETPOINT_KEY)

    @classmethod
    def getRotation1RPM(cls) -> int:
        return int(cls._getNumericSetpoint(CosThetaConfigurator.ROTATION1_RPM_KEY))

    @classmethod
    def getRotation2RPM(cls) -> int:
        return int(cls._getNumericSetpoint(CosThetaConfigurator.ROTATION2_RPM_KEY))

    @classmethod
    def getPcPlcRotationUnitRPMTagName(cls) -> str:
        return CosThetaConfigurator.getValue(CosThetaConfigurator.PC_PLC_ROTATION_UNIT_RPM_KEY,
                                             default="PC_PLC_RotationUnitRPM")

    # *********************************** Target width and height for Machine States *********************************

    MACHINE_STATE_3_TARGET_WIDTH_KEY: str = "machine.state.3.target.width"
    MACHINE_STATE_3_TARGET_HEIGHT_KEY: str = "machine.state.3.target.height"

    MACHINE_STATE_5_TARGET_WIDTH_KEY: str = "machine.state.5.target.width"
    MACHINE_STATE_5_TARGET_HEIGHT_KEY: str = "machine.state.5.target.height"

    MACHINE_STATE_7_TARGET_WIDTH_KEY: str = "machine.state.7.target.width"
    MACHINE_STATE_7_TARGET_HEIGHT_KEY: str = "machine.state.7.target.height"

    MACHINE_STATE_9_TARGET_WIDTH_KEY: str = "machine.state.9.target.width"
    MACHINE_STATE_9_TARGET_HEIGHT_KEY: str = "machine.state.9.target.height"

    MACHINE_STATE_13_TARGET_WIDTH_KEY: str = "machine.state.13.target.width"
    MACHINE_STATE_13_TARGET_HEIGHT_KEY: str = "machine.state.13.target.height"

    MACHINE_STATE_16_TARGET_WIDTH_KEY: str = "machine.state.16.target.width"
    MACHINE_STATE_16_TARGET_HEIGHT_KEY: str = "machine.state.16.target.height"

    MACHINE_STATE_20_TARGET_WIDTH_KEY: str = "machine.state.20.target.width"
    MACHINE_STATE_20_TARGET_HEIGHT_KEY: str = "machine.state.20.target.height"

    MACHINE_STATE_22_TARGET_WIDTH_KEY: str = "machine.state.22.target.width"
    MACHINE_STATE_22_TARGET_HEIGHT_KEY: str = "machine.state.22.target.height"

    MACHINE_STATE_24_TARGET_WIDTH_KEY: str = "machine.state.24.target.width"
    MACHINE_STATE_24_TARGET_HEIGHT_KEY: str = "machine.state.24.target.height"

    @classmethod
    def getTargetWidthAndHeight(cls, currentMachineState: int) -> Tuple[int, int]:
        attr_name_width = f"MACHINE_STATE_{currentMachineState}_TARGET_WIDTH_KEY"
        attr_name_height = f"MACHINE_STATE_{currentMachineState}_TARGET_HEIGHT_KEY"
        targetWidth: int = int(CosThetaConfigurator.getValue(getattr(cls, attr_name_width), default="1080"))
        targetHeight: int = int(CosThetaConfigurator.getValue(getattr(cls, attr_name_height), default="720"))
        return targetWidth, targetHeight

    # *********************************** max seconds to wait for camera feedback *********************************

    MAX_SECONDS_TO_WAIT_FOR_CAMERA_FEEDBACK_KEY: str = "max.seconds.to.wait.for.camera.feedback"

    @classmethod
    def getMaxSecondsToWaitForCameraFeedback(cls) -> float:
        return float(CosThetaConfigurator.getValue(CosThetaConfigurator.MAX_SECONDS_TO_WAIT_FOR_CAMERA_FEEDBACK_KEY,
                                                   default="5"))

    # *********************************** max seconds to wait for camera feedback *********************************

    @classmethod
    def getInstructionForState(cls, stateNumber: int) -> str:
        key = f"state.{stateNumber}.instruction"
        return CosThetaConfigurator.getValue(key, default="NO INSTRUCTION AVAILABLE")

    # *********************************** CAP CHECK PARAMETERS *********************************
    # The cap check reads its settings per machine (vision.allenbradley.cap.* / vision.siemens.cap.*) through
    # camera/VisionConfig.py, like the other vision checks.
    # *********************************** CAP CHECK PARAMETERS DONE *********************************





    # Washer presence detection control
    CHECK_WASHERS_PRESENCE_IN_NUT_AND_PLATE_WASHER_KEY = "check.washers.presence.in.nutandplatewasher"

    @classmethod
    def getCheckWashersPresenceInNutAndPlateWasher(cls) -> bool:
        """
        Get whether to perform washer presence detection in nut and plate washer check.

        If True: Perform full washer detection using color analysis
        If False: Return result based only on nut detection

        Returns:
            bool: True to check washer presence, False to skip washer check
        """
        return cls._getBool(cls.CHECK_WASHERS_PRESENCE_IN_NUT_AND_PLATE_WASHER_KEY, True)