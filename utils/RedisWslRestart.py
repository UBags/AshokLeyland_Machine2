# Copyright (c) 2025 Uddipan Bagchi. All rights reserved.
# See LICENSE in the project root for license information.

"""
CHANGES 499 (Uddi 2026-12-15): starting Redis again when it no longer answers.

On the Machine 2 PC Redis runs in WSL (Ubuntu-22.04, systemd as PID 1, redis-server enabled with Restart=always), so a
crashed redis-server is restarted by systemd at once. What nothing restarted was WSL itself stopping (wsl --shutdown, a
WSL crash or update) or systemd giving up on the service (its start limit). The heartbeat server's Redis health check
calls RedisWslStarter.onCheck(reachable) after every check: after redis.wsl.restart.after.failures checks in a row in
which Redis did not answer at all (a PING failing - not a Redis that answers but no longer stores), it runs

    wsl.exe -d <redis.wsl.distro> -u root --exec sh -c "systemctl reset-failed <service>; systemctl start <service>"

which starts the distro if it is down (systemd then starts Redis) and starts the service if systemd gave up. It never
stops or restarts a running Redis (systemctl start on a running service does nothing), so it cannot lose data that a
running Redis still holds. At most once every redis.wsl.restart.min.gap.sec; Windows only (elsewhere it does nothing);
off with redis.wsl.restart.on=False.
"""

import os
import subprocess
import time
from typing import Callable, List, Optional


class RedisWslStarter:
    """Decides when to start Redis in WSL, and does it. runner / isWindows / clock / settings are for the dry runs."""

    def __init__(self, runner: Optional[Callable[[List[str], float], tuple]] = None, isWindows: Optional[bool] = None,
                 clock: Callable[[], float] = time.monotonic, settings: Optional[Callable[[], dict]] = None):
        self.runner = runner or RedisWslStarter._run
        self.isWindows = (os.name == "nt") if isWindows is None else bool(isWindows)
        self.clock = clock
        self.settings = settings or RedisWslStarter._settings
        self.failures = 0                      # checks in a row in which Redis did not answer
        self.lastRunAt: Optional[float] = None
        self.runs = 0

    @staticmethod
    def _settings() -> dict:
        from Configuration import CosThetaConfigurator as C
        return dict(on=C.getRedisWslRestartOn(), distro=C.getRedisWslDistro(), service=C.getRedisWslService(),
                    afterFailures=C.getRedisWslRestartAfterFailures(), minGap=C.getRedisWslRestartMinGap())

    @staticmethod
    def command(distro: str, service: str) -> List[str]:
        return ["wsl.exe", "-d", distro, "-u", "root", "--exec", "sh", "-c",
                f"systemctl reset-failed {service} 2>/dev/null; systemctl start {service}"]

    @staticmethod
    def _run(cmd: List[str], timeout: float) -> tuple:
        """(return code, output) - never raises; no console window on Windows."""
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            done = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=flags)
            out = (done.stdout or b"") + (done.stderr or b"")
            # wsl.exe writes its own messages in UTF-16
            text = out.decode("utf-16-le", errors="ignore") if b"\x00" in out else out.decode("utf-8", errors="ignore")
            return done.returncode, " ".join(text.split())[:300]
        except Exception as e:
            return -1, f"{type(e).__name__}: {e}"

    def onCheck(self, reachable: bool) -> Optional[str]:
        """After each health check. Returns a line describing what was run (for the log), or None."""
        if reachable:
            self.failures = 0
            return None
        self.failures += 1
        s = self.settings()
        if not s["on"] or not self.isWindows or self.failures < max(1, int(s["afterFailures"])):
            return None
        now = self.clock()
        if self.lastRunAt is not None and now - self.lastRunAt < float(s["minGap"]):
            return None
        self.lastRunAt, self.runs = now, self.runs + 1
        cmd = RedisWslStarter.command(s["distro"], s["service"])
        code, output = self.runner(cmd, 60.0)
        return (f"Redis not answering ({self.failures} checks in a row): started it in WSL - {' '.join(cmd[:6])} ... "
                f"-> exit {code}" + (f": {output}" if output else ""))
