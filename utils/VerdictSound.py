"""
The OK sound of the camera server (CHANGES 348, Uddi 2026-12-03): when a vision check's final picture goes to the
frontend as OK, the same short high beep as Study_SplitPin_Steps_NoColour_v2's verdictSound(True) (CHANGES 303) - a
barcode scanner's: 2700 Hz for 90 ms, 5 ms fade in / out, at 60 % of full scale.

NOT OK is not sounded here: it already goes to the heartbeat server's alarm (sendAlarmSignalToHeartbeatServer).

On Windows the sound is played by winsound (part of Python on Windows; no other library) from a daemon thread, so the
camera server is not held up (winsound cannot play a sound from memory asynchronously). Elsewhere nothing is played.
Switched by the tuning key camera.ok.sound (True / False).
"""
import io
import sys
import threading
import wave

import numpy as np

from Configuration import CosThetaConfigurator

OK_SOUND_ON = CosThetaConfigurator.getTuning("camera.ok.sound", True)

_RATE = 22050
_okWav = None


def _okSoundWav() -> bytes:
    """The OK beep as a WAV file in memory (built once): exactly the study's verdictSound(True)."""
    global _okWav
    if _okWav is None:
        t = np.arange(int(_RATE * 0.09)) / _RATE
        sig = 0.6 * np.sin(2 * np.pi * 2700 * t) * np.minimum(1, np.minimum(t, t[-1] - t) / 0.005)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(_RATE)
            w.writeframes((sig * 32767).astype(np.int16).tobytes())
        _okWav = buf.getvalue()
    return _okWav


def playOkSound() -> str:
    """Plays the OK beep without waiting for it. -> how: "winsound", "off" (camera.ok.sound=False) or "not Windows"."""
    if not OK_SOUND_ON:
        return "off"
    if not sys.platform.startswith("win"):
        return "not Windows"
    import winsound
    data = _okSoundWav()

    def play():
        try:
            winsound.PlaySound(data, winsound.SND_MEMORY)
        except Exception:
            pass                      # no sound device: the check result is not affected
    threading.Thread(target=play, daemon=True, name="OkSound").start()
    return "winsound"
