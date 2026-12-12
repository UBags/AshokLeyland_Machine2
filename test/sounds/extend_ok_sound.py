# CHANGES 476: made wavs/ok_sound.wav from wavs/ok_sound_636ms_original.wav:
#   python test/sounds/extend_ok_sound.py wavs/ok_sound_636ms_original.wav wavs/ok_sound.wav 175
"""Lengthen the OK beep's loud steady part: repeat a stretch of it that is a whole number of the tone's periods
(chosen by correlation), joined with 1 ms crossfades. argv: source, destination, milliseconds to add."""
import numpy as np, wave, sys
src, dst, add_ms = sys.argv[1], sys.argv[2], float(sys.argv[3])
w = wave.open(src); sr, ch, sw, n = w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()
x = np.frombuffer(w.readframes(n), dtype=np.int16).reshape(-1, ch).astype(np.float64); w.close()
m = x.mean(1)
t1 = int(0.050 * sr)                                       # the loud steady part is 0.05 - 0.11 s
win = int(0.008 * sr)
best = None
for L in range(int(sr * 0.020), int(sr * 0.055)):          # the repeated stretch: 20 - 55 ms, best-matching length
    if t1 + L + win > int(0.115 * sr):
        break
    a, b = m[t1:t1 + win], m[t1 + L:t1 + L + win]
    c = np.dot(a, b) / np.sqrt(np.dot(a, a) * np.dot(b, b))
    if best is None or c > best[0]:
        best = (c, L)
corr, L = best
copies = max(1, round(add_ms / 1000 * sr / L))
fade = int(0.001 * sr)
loop = x[t1:t1 + L]
y = x[:t1 + L].copy()
for _ in range(copies):
    ramp = np.linspace(0, 1, fade)[:, None]
    y[-fade:] = y[-fade:] * (1 - ramp) + loop[:fade] * ramp       # blend the join
    y = np.vstack([y, loop[fade:]])
y = np.vstack([y, x[t1 + L:]])
print(f"stretch {L} samples ({L / sr * 1000:.1f} ms, correlation {corr:.4f}), {copies} copies, added "
      f"{(len(y) - len(x)) / sr * 1000:.1f} ms: {len(x) / sr:.3f} s -> {len(y) / sr:.3f} s")
y = np.clip(np.round(y), -32768, 32767).astype(np.int16)
o = wave.open(dst, "wb"); o.setnchannels(ch); o.setsampwidth(sw); o.setframerate(sr); o.writeframes(y.tobytes()); o.close()
