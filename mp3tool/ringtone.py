"""iPhone-Klingeltöne (.m4r) erstellen: Abschnitt, Länge, Ein-/Ausblenden, Loop."""
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np

from .tools import IS_WIN, NO_WINDOW, find_exe, run

SR = 44100
MAX_LEN = 39.9   # Apple: Klingeltöne höchstens 40 Sekunden


def ffmpeg():
    exe = find_exe("ffmpeg")
    if not exe:
        raise RuntimeError("ffmpeg nicht gefunden. Bitte setup.bat erneut ausführen.")
    return exe


def decode(path, start=0.0, dur=None, sr=SR, ch=2) -> np.ndarray:
    cmd = [ffmpeg(), "-v", "error", "-ss", f"{max(0, start):.3f}"]
    if dur is not None:
        cmd += ["-t", f"{dur:.3f}"]
    cmd += ["-i", str(path), "-vn", "-f", "f32le", "-ac", str(ch), "-ar", str(sr), "-"]
    r = run(cmd)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode(errors="replace").strip() or "Datei konnte nicht gelesen werden.")
    return np.frombuffer(r.stdout, dtype=np.float32).reshape(-1, ch).copy()


def envelope(path, points=900):
    """Grobe Wellenform (für die Anzeige) und Gesamtlänge in Sekunden."""
    a = decode(path, sr=8000, ch=1)[:, 0]
    length = len(a) / 8000
    if len(a) == 0:
        return np.zeros(points), 0.0
    n = max(1, len(a) // points)
    a = np.abs(a[: n * points]).reshape(-1, n).max(axis=1) if len(a) >= points else np.abs(a)
    return a, length


def build(path, start, length, fade_in=0.0, fade_out=0.0, loop=False, xfade=1.5, norm=False) -> np.ndarray:
    out = _build(path, start, length, fade_in, fade_out, loop, xfade)
    return normalize(out) if norm else out


def _build(path, start, length, fade_in, fade_out, loop, xfade) -> np.ndarray:
    length = min(float(length), MAX_LEN)
    if loop:
        xfade = max(0.1, min(float(xfade), length / 3))
        seg = decode(path, start, length + xfade)
        L, X = int(length * SR), int(xfade * SR)
        if len(seg) < L + X:          # Song zu Ende: Überblendung aus dem Ende nehmen
            X = max(0, len(seg) - L)
        out = seg[:L].copy()
        if X > 0:
            t = np.linspace(0, np.pi / 2, X, dtype=np.float32)[:, None]
            # Gleichleistungs-Überblendung: Anfang blendet ein, das, was nach dem
            # Ende käme, blendet aus -> Ende geht nahtlos in den Anfang über.
            out[:X] = seg[:X] * np.sin(t) + seg[L:L + X] * np.cos(t)
        return out
    out = decode(path, start, length)
    n = len(out)
    if fade_in > 0:
        k = min(n, int(fade_in * SR))
        out[:k] *= np.linspace(0, 1, k, dtype=np.float32)[:, None]
    if fade_out > 0:
        k = min(n, int(fade_out * SR))
        out[n - k:] *= np.linspace(1, 0, k, dtype=np.float32)[:, None]
    return out


def write_wav(a: np.ndarray, path: Path):
    pcm = (np.clip(a, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(a.shape[1])
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def write_m4r(a: np.ndarray, path: Path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg(), "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", str(a.shape[1]), "-i", "-",
           "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", "-f", "ipod", str(path)]
    r = subprocess.run(cmd, input=np.ascontiguousarray(a, dtype=np.float32).tobytes(),
                       capture_output=True, creationflags=NO_WINDOW)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode(errors="replace"))
    return path


class Player:
    """Vorhören. Unter Windows über winsound (Loop ohne Lücke), sonst ffplay."""

    def __init__(self):
        self.tmp = Path(tempfile.gettempdir()) / "mp3tool_vorhoeren.wav"
        self.proc = None

    def play(self, a: np.ndarray, loop=False):
        self.stop()
        write_wav(a, self.tmp)
        if IS_WIN:
            import winsound
            flags = winsound.SND_FILENAME | winsound.SND_ASYNC | (winsound.SND_LOOP if loop else 0)
            winsound.PlaySound(str(self.tmp), flags)
        else:
            exe = find_exe("ffplay")
            if exe:
                self.proc = subprocess.Popen([exe, "-nodisp", "-autoexit", "-loglevel", "quiet",
                                              "-loop", "0" if loop else "1", str(self.tmp)])

    def stop(self):
        if IS_WIN:
            import winsound
            winsound.PlaySound(None, 0)
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
        self.proc = None


def normalize(a: np.ndarray, target_db=-16.0, peak=0.97) -> np.ndarray:
    """Gleicht die Lautstärke an (Ziel-Pegel als RMS), ohne zu übersteuern."""
    rms = float(np.sqrt(np.mean(a.astype(np.float64) ** 2))) if a.size else 0.0
    if rms < 1e-5:
        return a
    gain = 10 ** (target_db / 20) / rms
    mx = float(np.abs(a).max()) * gain
    if mx > peak:
        gain *= peak / mx
    return (a * gain).astype(np.float32)


def suggest_start(path, length) -> float:
    """Vorschlag für den Startpunkt: lauteste Passage der gewählten Länge
    (beim Refrain ist ein Song meist am lautesten – ein Anhaltspunkt, keine Garantie)."""
    sr = 8000
    a = decode(path, sr=sr, ch=1)[:, 0]
    hop = sr // 2
    n = len(a) // hop
    if n < 4:
        return 0.0
    e = np.sqrt((a[: n * hop].reshape(n, hop) ** 2).mean(axis=1))
    w = max(1, int(length * 2))
    if n <= w:
        return 0.0
    win = np.convolve(e, np.ones(w), mode="valid")
    lo = int(n * 0.08)                     # Intro nicht vorschlagen
    i = lo + int(np.argmax(win[lo:])) if lo < len(win) else int(np.argmax(win))
    return i * 0.5


# ---------------------------------------------------------------------------
# Feine Wellenform (für Zoom) und Loop-Analyse
# ---------------------------------------------------------------------------
ENV_RATE = 100          # Punkte pro Sekunde der feinen Wellenform


def fine_envelope(path):
    """Wellenform mit 100 Punkten/Sekunde (Spitzenwert je 10 ms) und Länge in Sekunden."""
    sr = 8000
    a = decode(path, sr=sr, ch=1)[:, 0]
    hop = sr // ENV_RATE
    n = len(a) // hop
    if n == 0:
        return np.zeros(1, dtype=np.float32), 0.0
    env = np.abs(a[: n * hop]).reshape(n, hop).max(axis=1)
    return env.astype(np.float32), len(a) / sr


def analyze(path):
    """Tempo, Taktschläge und Klangmerkmale für Loop-Vorschläge (nur numpy)."""
    sr, n_fft, hop = 11025, 1024, 256
    x = decode(path, sr=sr, ch=1)[:, 0]
    if len(x) < n_fft * 4:
        return None
    n = 1 + (len(x) - n_fft) // hop
    idx = np.arange(n_fft)[None, :] + hop * np.arange(n)[:, None]
    frames = x[idx] * np.hanning(n_fft).astype(np.float32)
    mag = np.abs(np.fft.rfft(frames, axis=1)) ** 2
    freqs = np.fft.rfftfreq(n_fft, 1 / sr)
    edges = np.geomspace(60, 5000, 25)
    bands = np.stack([mag[:, (freqs >= lo) & (freqs < hi)].sum(axis=1) for lo, hi in zip(edges[:-1], edges[1:])], 1)
    logb = np.log1p(bands * 1e3)
    flux = np.maximum(0, np.diff(logb, axis=0)).sum(axis=1)
    flux = np.concatenate([[0], flux])
    flux = (flux - flux.mean()) / (flux.std() + 1e-9)
    fps = sr / hop
    # Tempo über Autokorrelation (60–180 BPM)
    ac = np.correlate(flux, flux, mode="full")[len(flux) - 1:]
    lo, hi = int(fps * 60 / 180), int(fps * 60 / 60)
    lags = np.arange(lo, hi + 1)
    # leichte Bevorzugung von ~120 BPM gegen Oktavfehler
    weight = np.exp(-0.5 * (np.log2((60 * fps / lags) / 120) / 1.0) ** 2)
    period = float(lags[np.argmax(ac[lo:hi + 1] * weight)])
    # feinere Periode durch Parabel-Interpolation
    k = int(period)
    if 1 <= k < len(ac) - 1:
        y0, y1, y2 = ac[k - 1], ac[k], ac[k + 1]
        d = 0.5 * (y0 - y2) / (y0 - 2 * y1 + y2 + 1e-12)
        if abs(d) < 1:
            period = k + d
    # Phase aus den ersten ~20 s, danach Schlag für Schlag nachführen (verhindert Drift)
    head = flux[: int(20 * fps)]
    best, phase = -1e9, 0.0
    for ph in np.arange(0, period, 0.5):
        pos = np.arange(ph, len(head), period).astype(int)
        sc = head[pos].sum()
        if sc > best:
            best, phase = sc, ph
    beat_frames = []
    t = phase
    rad = max(1, int(0.12 * period))
    while t < len(flux):
        i = int(round(t))
        lo_i, hi_i = max(0, i - rad), min(len(flux), i + rad + 1)
        j = lo_i + int(np.argmax(flux[lo_i:hi_i]))
        if flux[j] > 0.5:          # deutlicher Anschlag in der Nähe -> darauf einrasten
            i = j
        beat_frames.append(i)
        t = i + period
    offset = 0.75 * n_fft / sr     # Bildmitte/Anschlag-Versatz der Analysefenster
    beats = np.array(beat_frames) / fps + offset
    rms = np.sqrt(np.mean(frames ** 2, axis=1))
    # Taktanfang: von den 4 möglichen Lagen die mit den kräftigsten Anschlägen
    bf = np.array(beat_frames)
    strength = [flux[bf[k::4]].mean() if len(bf[k::4]) else -1e9 for k in range(4)]
    down = beats[int(np.argmax(strength))::4]
    return {"fps": fps, "feat": logb.astype(np.float32), "rms": rms.astype(np.float32),
            "beats": beats, "downbeats": down, "tempo": 60 * fps / period, "duration": len(x) / sr}


def _win(an, t, sec):
    f = an["feat"]
    i0 = int(round(t * an["fps"]))
    i1 = i0 + max(1, int(sec * an["fps"]))
    if i0 < 0 or i1 > len(f):
        return None
    return f[i0:i1]


def _sim(a, b):
    if a is None or b is None:
        return 0.0
    a = (a - a.mean(axis=1, keepdims=True)).ravel()
    b = (b - b.mean(axis=1, keepdims=True)).ravel()
    return float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))


def suggest_loops(an, target_len=30.0, n=3, max_len=MAX_LEN, min_len=8.0):
    """Loop-Bereiche, deren Ende klanglich gut in den Anfang übergeht – an Takten ausgerichtet.
    Ergebnis: Liste von dicts {start, end, takte, uebergang (0–100), energie}."""
    if not an or len(an["beats"]) < 16:
        return []
    T = 60.0 / an["tempo"]
    bar = 4 * T
    lens = []
    for k in range(1, 64):
        L = k * bar
        if min_len <= L <= max_len:
            lens.append((abs(L - target_len), k, L))
    lens = sorted(lens)[:4]
    if not lens:
        return []
    rms = an["rms"]
    rms_n = rms / (rms.max() + 1e-9)
    fps = an["fps"]
    cands = []
    beats = an.get("downbeats", an["beats"])
    for _, k, L in lens:
        for b in beats:
            e = b + L
            if b < 1.0 or e + 1.0 > an["duration"]:
                continue
            # nach dem Ende soll es klingen wie nach dem Anfang, davor wie davor
            s_after = _sim(_win(an, b, 0.75), _win(an, e, 0.75))
            s_before = _sim(_win(an, b - 0.75, 0.75), _win(an, e - 0.75, 0.75))
            sim = 0.6 * s_after + 0.4 * s_before
            energy = float(rms_n[int(b * fps):int(e * fps)].mean())
            phrase = 0.05 if k % 4 == 0 else (0.02 if k % 2 == 0 else 0.0)   # 4/8/16 Takte klingen runder
            score = 0.75 * sim + 0.25 * energy - 0.02 * abs(L - target_len) + phrase
            cands.append({"start": float(b), "end": float(e), "takte": k, "uebergang": sim,
                          "energie": energy, "score": score})
    cands.sort(key=lambda c: -c["score"])
    out = []
    for c in cands:
        if all(abs(c["start"] - o["start"]) > 4 * T for o in out):
            out.append(c)
        if len(out) >= n:
            break
    for c in out:
        c["uebergang"] = int(round(max(0.0, min(1.0, c["uebergang"])) * 100))
    return out
