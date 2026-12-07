"""
The OK sound (CHANGES 348, Uddi 2026-12-03; played by the heartbeat server since CHANGES 406, asked for by the camera server on oksound.q): when a vision check's final picture goes to the
frontend as OK, the same short high beep as Study_SplitPin_Steps_NoColour_v2's verdictSound(True) (CHANGES 303) - a
barcode scanner's: 2700 Hz for 90 ms, 5 ms fade in / out, at 60 % of full scale.
Since CHANGES 409 production no longer uses playOkSound: the heartbeat server plays wavs/ok_sound.wav
(HeartbeatAndAlarmServer.playOkSoundFile). playOkSound is kept; playVerdictSound is still used by the dry-run windows.

NOT OK is not sounded here: it already goes to the heartbeat server's alarm (sendAlarmSignalToHeartbeatServer).

On Windows the sound is played by winsound (part of Python on Windows; no other library) from a daemon thread, so the
camera server is not held up (winsound cannot play a sound from memory asynchronously). Elsewhere nothing is played.
Switched by the tuning key camera.ok.sound (True / False).

playVerdictSound(ok) (CHANGES 365, Uddi 2026-12-04, for the dry-run windows - the bung window first): OK = that beep,
NOT OK = the study's grating buzz (verdictSound(False): a 110 Hz sawtooth with a little noise, 0.45 s, at 50 %); not
switched by camera.ok.sound (the window has its own box). Since CHANGES 406 the heartbeat server plays the OK beep (the camera server asks for it on oksound.q).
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
_notOkWav = None


def _wav(sig) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(_RATE)
        w.writeframes((sig * 32767).astype(np.int16).tobytes())
    return buf.getvalue()


def _notOkSoundWav() -> bytes:
    """The NOT OK buzz as a WAV file in memory (built once): exactly the study's verdictSound(False)."""
    global _notOkWav
    if _notOkWav is None:
        t = np.arange(int(_RATE * 0.45)) / _RATE
        saw = 2 * ((t * 110) % 1) - 1
        _notOkWav = _wav(0.5 * np.clip(1.5 * saw + 0.25 * np.random.default_rng(0).standard_normal(len(t)), -1, 1))
    return _notOkWav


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


def playVerdictSound(ok: bool) -> str:
    """CHANGES 365: OK beep or NOT OK buzz, without waiting for it (dry-run windows; not switched by camera.ok.sound).
    -> "winsound" or "not Windows"."""
    if not sys.platform.startswith("win"):
        return "not Windows"
    import winsound
    data = _okSoundWav() if ok else _notOkSoundWav()

    def play():
        try:
            winsound.PlaySound(data, winsound.SND_MEMORY)
        except Exception:
            pass
    threading.Thread(target=play, daemon=True, name="VerdictSound").start()
    return "winsound"
