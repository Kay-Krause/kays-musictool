"""Dubletten finden und jeweils die beste Version behalten."""
import csv
import os
import json
import re
import shutil
import unicodedata
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import numpy as np

from . import cache
from .library import TrackInfo, read_many
from .tools import find_exe, iter_audio, run, unique_path

TRASH = "_Dubletten_Papierkorb"
MAPPING = "dubletten_zuordnung.json"   # alter Pfad -> behaltener Pfad (für iTunes)

_BRACKET_NOISE = re.compile(r"[\(\[][^\)\]]*(remaster|album version|single version|explicit|clean)[^\)\]]*[\)\]]", re.I)
_SUFFIX_NOISE = re.compile(r"\s+-\s+.*(remaster|album version|single version).*$", re.I)
_FEAT = re.compile(r"\s*[\(\[]?\b(feat\.?|ft\.?|featuring)\b.*$", re.I)


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    s = _BRACKET_NOISE.sub("", s)
    s = _SUFFIX_NOISE.sub("", s)
    s = _FEAT.sub("", s)
    s = s.lower().replace("&", " and ")
    s = re.sub(r"^the\s+", "", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return s.strip()


_COPY_NO = re.compile(r"\s*\(\d{1,2}\)\s*$")          # „Titel (2)“ – Kopie-Nummer
_TRACK_NO = re.compile(r"^\s*\d{1,3}\s*[-._)]?\s+")    # „05 Titel“ – Tracknummer


def title_key(t: TrackInfo) -> str:
    """Titel für den Vergleich – bei fehlendem Titel-Tag aus dem Dateinamen, ohne Tracknummer und Kopie-Nummer."""
    title = t.title if getattr(t, "has_title", True) else t.path.stem
    title = _COPY_NO.sub("", title)
    if not getattr(t, "has_title", True):
        title = _TRACK_NO.sub("", title)
        artist = norm(t.artist or t.albumartist)
        if " - " in title:                                  # „Interpret - Titel“
            a, b = title.split(" - ", 1)
            if not artist or norm(a) == artist:
                title = b
    return norm(title)


def quality(t: TrackInfo):
    """Je größer, desto besser."""
    return (t.lossless, t.bitrate, t.sample_rate, t.has_cover, t.tag_count, t.duration)


# ---------- Audio-Fingerabdruck (Chromaprint / fpcalc) ----------
class Fingerprinter:
    def __init__(self, lib=None):
        self.exe = find_exe("fpcalc")
        self.lib = lib
        self.cache = {}

    @property
    def available(self):
        return self.exe is not None

    def get(self, path: Path):
        if path in self.cache:
            return self.cache[path]
        raw = cache.get(self.lib, "fp", path) if self.lib else None
        if raw is None:
            try:
                r = run([self.exe, "-raw", "-json", "-length", "120", str(path)], timeout=60)
                if r.returncode == 0:
                    raw = json.loads(r.stdout)["fingerprint"]
                    if self.lib:
                        cache.put(self.lib, "fp", path, raw)
            except Exception:
                raw = None
        fp = (np.array(raw, dtype=np.int64) & 0xFFFFFFFF).astype(np.uint32) if raw else None
        self.cache[path] = fp
        return fp

    def precompute(self, paths, progress=None):
        """Fingerabdrücke parallel auf allen Prozessorkernen berechnen."""
        from concurrent.futures import ThreadPoolExecutor
        paths = list(paths)
        with ThreadPoolExecutor(max(2, os.cpu_count() or 4)) as ex:
            for n, _ in enumerate(ex.map(self.get, paths), 1):
                if progress and (n % 10 == 0 or n == len(paths)):
                    progress(n, len(paths))

    @staticmethod
    def similarity(a, b, max_shift=20):
        """Anteil gleicher Bits bei bester Verschiebung (1.0 = identisch, ~0.5 = verschieden)."""
        if a is None or b is None or len(a) < 20 or len(b) < 20:
            return None
        best = 0.0
        for off in range(-max_shift, max_shift + 1):
            x = a[max(0, off):]
            y = b[max(0, -off):]
            n = min(len(x), len(y))
            if n < 20:
                continue
            xor = np.bitwise_xor(x[:n], y[:n])
            bits = np.unpackbits(xor.view(np.uint8)).sum()
            best = max(best, 1.0 - bits / (32.0 * n))
        return best


_ANY_BRACKET = re.compile(r"\s*[\(\[][^\)\]]*[\)\]]")
_ANY_SUFFIX = re.compile(r"\s+-\s+.*$")
_ARTIST_SPLIT = re.compile(r"\s*(?:&|\+|,|/|\bx\b|\bund\b|\band\b|\bwith\b|\bvs\.?\b|\bfeat\.?|\bft\.?)\s*", re.I)


def loose_key(t: TrackInfo):
    """Großzügiger Schlüssel: nur der erste Interpret, Titel ohne jeden Zusatz in Klammern oder nach „ - “."""
    artist = _ARTIST_SPLIT.split(t.artist or t.albumartist or "")[0]
    title = t.title if getattr(t, "has_title", True) else t.path.stem
    title = _COPY_NO.sub("", title)
    if not getattr(t, "has_title", True):
        title = _TRACK_NO.sub("", title)
        if " - " in title:
            title = title.split(" - ", 1)[1]
    title = _ANY_SUFFIX.sub("", _ANY_BRACKET.sub("", title))
    return norm(artist), norm(title)


def _cluster(g, dur_tol, fpr, fp_min):
    g = sorted(g, key=lambda t: t.duration)
    clusters = []
    for t in g:
        for c in clusters:
            ref = c[0]
            if abs(t.duration - ref.duration) > dur_tol:
                continue
            if fpr is not None:
                sim = fpr.similarity(fpr.get(ref.path), fpr.get(t.path))
                if sim is not None and sim < fp_min:
                    continue
            c.append(t)
            break
        else:
            clusters.append([t])
    return [c for c in clusters if len(c) > 1]


def find_duplicates(lib: Path, log, progress, use_fingerprint=True, dur_tol=3.0, fp_min=0.75,
                    loose=False, loose_tol=10.0):
    from .library import remove_appledouble
    remove_appledouble(lib, log)
    files = list(iter_audio(lib))
    log(f"{len(files)} Dateien werden geprüft …")
    infos = read_many(lib, files, lambda i, n: progress(i, n * 2))

    by_key = defaultdict(list)
    for t in infos:
        by_key[(norm(t.artist or t.albumartist), title_key(t))].append(t)

    fpr = Fingerprinter(lib) if use_fingerprint else None
    if fpr is not None and not fpr.available:
        log("Hinweis: fpcalc nicht gefunden – Vergleich nur über Tags und Länge.")
        fpr = None

    groups = []
    cand = [g for g in by_key.values() if len(g) > 1]
    if fpr is not None:
        need = set()
        for g in cand:
            for a in g:
                if any(b is not a and abs(a.duration - b.duration) <= dur_tol for b in g):
                    need.add(a.path)
        log(f"Audio-Fingerabdruck für {len(need)} mögliche Dubletten (parallel) …")
        fpr.precompute(sorted(need), lambda i, n: progress(n + i, n * 2))
    for c in (c for g in cand for c in _cluster(g, dur_tol, fpr, fp_min)):
        c.sort(key=quality, reverse=True)
        groups.append({"keep": c[0], "drop": c[1:]})

    if loose:
        # Zweite, großzügigere Stufe: nur Vorschläge, nicht vorausgewählt
        dropped = {t.path for g in groups for t in g["drop"]}
        group_of = {}
        for i, g in enumerate(groups):
            for t in [g["keep"], *g["drop"]]:
                group_of[t.path] = i
        by_loose = defaultdict(list)
        for t in infos:
            if t.path not in dropped:
                by_loose[loose_key(t)].append(t)
        lc = [g for k, g in by_loose.items() if len(g) > 1 and k[1]]
        if fpr is not None:
            need = {a.path for g in lc for a in g
                    if any(b is not a and abs(a.duration - b.duration) <= loose_tol for b in g)}
            if need:
                log(f"Mögliche Dubletten: Fingerabdruck für {len(need)} weitere Titel …")
                fpr.precompute(sorted(need))
        n_loose = 0
        for c in (c for g in lc for c in _cluster(g, loose_tol, fpr, fp_min)):
            # nur, wenn das nicht schon eine sichere Gruppe ist
            if len({group_of.get(t.path, ("x", t.path)) for t in c}) < 2:
                continue
            c.sort(key=quality, reverse=True)
            groups.append({"keep": c[0], "drop": c[1:], "moeglich": True})
            n_loose += 1
        log(f"{n_loose} mögliche Dubletten (großzügigere Prüfung) – bitte vorher anhören.")
    progress(1, 1)
    sure = [g for g in groups if not g.get("moeglich")]
    n_drop = sum(len(g["drop"]) for g in sure)
    log(f"{len(sure)} Titel sicher mehrfach vorhanden, {n_drop} schlechtere Kopien können weg.")
    return groups


def describe(t: TrackInfo) -> str:
    q = "verlustfrei" if t.lossless else f"{t.bitrate} kbit/s"
    return f"{q}, {t.sample_rate/1000:.1f} kHz{', Cover' if t.has_cover else ''}"


def execute(lib: Path, groups, log, itunes_hook=None):
    """Schlechtere Kopien in den Papierkorb-Ordner verschieben (nichts wird gelöscht)."""
    lib = Path(lib)
    trash = lib / TRASH / datetime.now().strftime("%Y-%m-%d_%H%M%S")
    mapping = {str(d.path): str(g["keep"].path) for g in groups for d in g["drop"]}
    mp = lib / MAPPING
    try:
        old = json.loads(mp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    old.update(mapping)
    mp.write_text(json.dumps(old, indent=1, ensure_ascii=False), encoding="utf-8")
    if itunes_hook:
        itunes_hook(mapping)   # vorher, solange iTunes die alten Dateien noch findet
    report = trash / "bericht.csv"
    trash.mkdir(parents=True, exist_ok=True)
    moved = 0
    with report.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["Behalten", "Qualität behalten", "Verschoben", "Qualität verschoben"])
        for g in groups:
            k = g["keep"]
            for d in g["drop"]:
                try:
                    rel = d.path.relative_to(lib)
                except ValueError:
                    rel = Path(d.path.name)
                dst = unique_path(trash / rel)
                dst.parent.mkdir(parents=True, exist_ok=True)
                try:
                    shutil.move(str(d.path), str(dst))
                    moved += 1
                    w.writerow([k.path, describe(k), d.path, describe(d)])
                except OSError as e:
                    log(f"Konnte {d.path} nicht verschieben: {e}")
    mp = lib / MAPPING
    try:
        old = json.loads(mp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    old.update(mapping)
    mp.write_text(json.dumps(old, indent=1, ensure_ascii=False), encoding="utf-8")
    log(f"{moved} Dateien nach {trash} verschoben. Bericht: {report.name}")
    return trash


def list_runs(lib: Path):
    """Bisherige Bereinigungen (neueste zuerst): [(Ordner, Anzahl Dateien)]."""
    root = Path(lib) / TRASH
    if not root.is_dir():
        return []
    runs = []
    for d in sorted((p for p in root.iterdir() if p.is_dir()), reverse=True):
        n = sum(1 for f in d.rglob("*") if f.is_file() and f.name != "bericht.csv")
        if n:
            runs.append((d, n))
    return runs


def restore(lib: Path, run_dir: Path, log):
    """Holt alle Dateien einer Bereinigung an ihren alten Platz zurück."""
    lib, run_dir = Path(lib), Path(run_dir)
    mp = lib / MAPPING
    try:
        mapping = json.loads(mp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        mapping = {}
    norm_keys = {os.path.normcase(k): k for k in mapping}
    n = 0
    for f in sorted(run_dir.rglob("*")):
        if not f.is_file() or f.name == "bericht.csv":
            continue
        dst = lib / f.relative_to(run_dir)
        orig = dst
        if dst.exists():
            dst = unique_path(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(f), str(dst))
        n += 1
        k = norm_keys.get(os.path.normcase(str(orig)))
        if k:
            mapping.pop(k, None)
    mp.write_text(json.dumps(mapping, indent=1, ensure_ascii=False), encoding="utf-8")
    shutil.rmtree(run_dir, ignore_errors=True)
    log(f"{n} Dateien zurückgeholt.")
    return n
