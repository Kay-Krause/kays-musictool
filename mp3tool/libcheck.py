"""Bibliotheks-Übersicht und „Dateien prüfen“ (defekte, stumme oder unvollständige Dateien finden)."""
import csv
import re
import shutil
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from . import cache
from .dedupe import TRASH
from .library import read_many
from .tools import find_exe, iter_audio, run, unique_path

APPLEDOUBLE_MAGIC = b"\x00\x05\x16\x07"
SILENT_DB = -50.0          # lauteste Stelle leiser als das → praktisch kein Ton
LOW_BITRATE = 192


# ======================= Übersicht =======================
def _artist(t):
    return (t.albumartist or t.artist or "").strip()


def overview(lib: Path, progress=None):
    lib = Path(lib)
    files = list(iter_audio(lib))
    infos = read_many(lib, files, progress)
    artists = {_artist(t).casefold() for t in infos if _artist(t)}
    albums = defaultdict(set)
    for t in infos:
        if t.album and t.track:
            albums[(_artist(t), t.album, t.disc or 1)].add(t.track)

    gaps = []
    for (art, alb, disc), tracks in albums.items():
        hi = max(tracks)
        missing = sorted(set(range(1, hi + 1)) - tracks)
        # Nur Alben, von denen schon mindestens 3 Titel und mehr als die Hälfte da sind –
        # sonst wäre jeder einzelne Titel aus einem Album ein „unvollständiges Album“.
        if missing and len(tracks) >= 3 and len(tracks) > len(missing):
            gaps.append({"interpret": art, "album": alb + (f" (CD {disc})" if disc > 1 else ""),
                         "vorhanden": len(tracks), "fehlend": missing})
    gaps.sort(key=lambda g: (g["interpret"].casefold(), g["album"].casefold()))

    q = Counter()
    for t in infos:
        if t.lossless:
            q["verlustfrei"] += 1
        elif t.bitrate >= 256:
            q["256 kbit/s und mehr"] += 1
        elif t.bitrate >= LOW_BITRATE:
            q["192–255 kbit/s"] += 1
        elif t.bitrate >= 128:
            q["128–191 kbit/s"] += 1
        else:
            q["unter 128 kbit/s"] += 1

    def lst(cond):
        return sorted((t for t in infos if cond(t)), key=lambda t: str(t.path).casefold())

    return {
        "titel": len(infos),
        "interpreten": len(artists),
        "alben": len({(_artist(t).casefold(), t.album.casefold()) for t in infos if t.album}),
        "bytes": sum(t.size for t in infos),
        "dauer": sum(t.duration for t in infos),
        "qualitaet": q,
        "listen": {
            "ohne_cover": lst(lambda t: not t.has_cover),
            "ohne_songtext": lst(lambda t: not t.has_lyrics),
            "ohne_titel": lst(lambda t: not t.has_title),
            "ohne_interpret": lst(lambda t: not (t.artist or t.albumartist)),
            "niedrige_qualitaet": lst(lambda t: not t.lossless and 0 < t.bitrate < LOW_BITRATE),
        },
        "alben_luecken": gaps,
    }


# ======================= Dateien prüfen =======================
_RE_MAX = re.compile(r"max_volume:\s*(-?[\d.]+|-inf) dB")
_RE_NS = re.compile(r"n_samples:\s*(\d+)")
_RE_ERR = re.compile(r"error|invalid|corrupt|header missing|could not find|failed", re.I)


def _decode(ffmpeg, path):
    """Datei einmal komplett (schnell) dekodieren: Lesefehler, Lautstärke und echte Länge ermitteln."""
    r = run([ffmpeg, "-hide_banner", "-nostats", "-v", "info", "-i", str(path), "-vn", "-sn", "-dn",
             "-af", "aresample=8000,aformat=channel_layouts=mono,volumedetect", "-f", "null", "-"],
            timeout=600)
    err = r.stderr.decode("utf-8", "replace")
    # ffmpeg baut den Filter manchmal zweimal auf (erste Ausgabe „n_samples: 0“) → jeweils den letzten Wert nehmen
    m = (_RE_MAX.findall(err) or [None])[-1]
    ns = max((int(x) for x in _RE_NS.findall(err)), default=None)
    errors = sum(1 for line in err.splitlines()
                 if _RE_ERR.search(line) and "volumedetect" not in line
                 and not line.startswith((" ", "Input #", "Output #")))
    return {
        "ok": r.returncode == 0 and ns is not None,
        "max_db": (-200.0 if m == "-inf" else float(m)) if m else None,
        "sekunden": ns / 8000 if ns else 0.0,
        "fehler": errors,
    }


def _check_one(lib, ffmpeg, t, thorough):
    """Gibt (Grund, empfohlen) zurück oder None, wenn die Datei in Ordnung ist."""
    p = t.path
    try:
        with open(p, "rb") as fh:
            head = fh.read(4)
    except OSError as e:
        return f"nicht lesbar ({e.strerror or e})", False
    if head == APPLEDOUBLE_MAGIC:
        return "macOS-Begleitdatei – keine Musik", True
    if t.size < 20_000:
        return f"fast leer ({t.size // 1024} KB)" if t.size >= 1024 else f"fast leer ({t.size} Bytes)", True
    if t.duration <= 0 or t.bitrate <= 0:
        quick = ("keine Audiodaten erkennbar (0 Sekunden / 0 kbit/s)", True)
    else:
        quick = None
    if not thorough or not ffmpeg:
        return quick

    res = cache.get(lib, "chk", p)
    if res is None:
        try:
            res = _decode(ffmpeg, p)
        except Exception as e:      # z. B. Zeitüberschreitung
            res = {"ok": False, "max_db": None, "sekunden": 0.0, "fehler": 1, "info": str(e)}
        cache.put(lib, "chk", p, res)

    if not res["ok"] or res["sekunden"] < 1:
        return "lässt sich nicht abspielen", True
    if res["max_db"] is not None and res["max_db"] <= SILENT_DB:
        return f"kein Ton (lauteste Stelle {res['max_db']:.0f} dB)", True
    if t.duration > 30 and res["sekunden"] < 0.5 * t.duration:
        return (f"abgeschnitten: nur {res['sekunden'] / 60:.1f} von {t.duration / 60:.1f} Minuten abspielbar".replace(".", ","),
                True)
    if res["fehler"] >= 20:
        return f"beschädigt ({res['fehler']} Lesefehler)", True
    if res["fehler"] > 0:
        return f"kleine Lesefehler ({res['fehler']}) – meist trotzdem gut abspielbar", False
    if quick:
        return "Dateikopf unvollständig – spielt aber normal ab", False
    return None


def check_files(lib: Path, log, progress, stop, thorough=True, workers=6):
    lib = Path(lib)
    ffmpeg = find_exe("ffmpeg") if thorough else None
    if thorough and not ffmpeg:
        log("ffmpeg nicht gefunden – es wird nur schnell geprüft (setup.bat installiert ffmpeg).")
    files = list(iter_audio(lib))
    log(f"Prüfe {len(files)} Dateien" + (" gründlich (jede Datei einmal komplett) …" if ffmpeg else " …"))
    infos = read_many(lib, files)
    found = []

    def one(t):
        if stop():
            return None
        r = _check_one(lib, ffmpeg, t, bool(ffmpeg))
        return (t, r) if r else None

    with ThreadPoolExecutor(workers) as ex:
        for n, res in enumerate(ex.map(one, infos), 1):
            if res:
                t, (grund, empf) = res
                found.append({"path": t.path, "grund": grund, "empfohlen": empf, "bytes": t.size,
                              "titel": f"{_artist(t) or '?'} – {t.title}"})
            if n % 25 == 0 or n == len(infos):
                progress(n, len(infos))
    found.sort(key=lambda x: (not x["empfohlen"], str(x["path"]).casefold()))
    log(f"Fertig: {len(found)} auffällige Dateien" + (" (abgebrochen)" if stop() else "") + ".")
    return {"treffer": found, "geprueft": len(infos), "abgebrochen": stop()}


def move_to_trash(lib: Path, items, log):
    """Ausgewählte Dateien in den Papierkorb-Ordner verschieben (rückgängig über Schritt 4)."""
    lib = Path(lib)
    trash = lib / TRASH / (datetime.now().strftime("%Y-%m-%d_%H%M%S") + "_Dateien_pruefen")
    trash.mkdir(parents=True, exist_ok=True)
    moved, failed = [], 0
    with (trash / "bericht.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["Datei", "Grund"])
        for it in items:
            p = Path(it["path"])
            try:
                rel = p.relative_to(lib)
            except ValueError:
                rel = Path(p.name)
            dst = unique_path(trash / rel)
            dst.parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.move(str(p), str(dst))
                moved.append(p)
                w.writerow([p, it["grund"]])
            except OSError as e:
                failed += 1
                log(f"Konnte {p} nicht verschieben: {e}")
    log(f"{len(moved)} Dateien nach {trash} verschoben (Bericht: bericht.csv).")
    return {"verschoben": moved, "fehler": failed, "ordner": trash}
