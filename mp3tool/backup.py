"""Sicherung: Bibliothek, Klingeltöne und iTunes-Mediathek auf ein anderes Laufwerk spiegeln.

- kopiert nur Neues und Geändertes (Größe/Änderungszeit) – Folgeläufe sind schnell
- löscht in der Sicherung nie etwas: Dateien, die es im Original nicht mehr gibt,
  werden (wenn gewünscht) in einen Ordner „_Entfernt_<Datum>“ innerhalb der Sicherung verschoben
"""
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from .tools import IS_WIN, NO_WINDOW

SKIP_DIRS = {"_Dubletten_Papierkorb", ".tmp_iphone"}
SKIP_FILES = {".cache.sqlite", ".cache.sqlite-wal", ".cache.sqlite-shm"}


def itunes_running() -> bool:
    if not IS_WIN:
        return False
    try:
        r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq iTunes.exe"], capture_output=True, text=True,
                           creationflags=NO_WINDOW)
        return "itunes.exe" in r.stdout.lower()
    except Exception:
        return False


def itunes_files():
    for base in (Path.home() / "Music" / "iTunes", Path.home() / "Musik" / "iTunes"):
        if base.is_dir():
            return [p for p in base.iterdir() if p.is_file() and p.suffix.lower() in (".itl", ".xml", ".itdb")]
    return []


def default_target():
    return ""


def _walk(root: Path):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith("_Entfernt_")]
        for f in filenames:
            if f in SKIP_FILES:
                continue
            p = Path(dirpath) / f
            yield p, p.relative_to(root)


def _changed(src: Path, dst: Path) -> bool:
    try:
        a, b = src.stat(), dst.stat()
    except OSError:
        return True
    return a.st_size != b.st_size or abs(a.st_mtime - b.st_mtime) > 2.0   # 2 s Spielraum (Netzlaufwerke)


def plan(sources: dict, target: Path):
    """sources: {Name im Ziel: Quellordner oder Liste von Dateien}. Ergebnis: Liste (src, dst, bytes)."""
    jobs = []
    for name, src in sources.items():
        dst_root = target / name
        items = ([(Path(p), Path(Path(p).name)) for p in src] if isinstance(src, list) else
                 (list(_walk(Path(src))) if Path(src).is_dir() else []))
        for p, rel in items:
            d = dst_root / rel
            if _changed(p, d):
                try:
                    jobs.append((p, d, p.stat().st_size))
                except OSError:
                    pass
    return jobs


def orphans(sources: dict, target: Path):
    """Dateien in der Sicherung, die es im Original nicht mehr gibt."""
    out = []
    for name, src in sources.items():
        dst_root = target / name
        if not dst_root.is_dir():
            continue
        if isinstance(src, list):
            keep = {Path(p).name for p in src}
            out += [p for p in dst_root.iterdir() if p.is_file() and p.name not in keep]
            continue
        for p, rel in _walk(dst_root):
            if not (Path(src) / rel).exists():
                out.append(p)
    return out


def run_backup(sources: dict, target, log, progress, stop=lambda: False, move_orphans=True):
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    log(f"Sicherung nach {target} – vergleiche …")
    jobs = plan(sources, target)
    total = sum(b for _, _, b in jobs) or 1
    from .ui_common import fmt_size
    log(f"{len(jobs)} neue oder geänderte Dateien ({fmt_size(total)}) werden kopiert." if jobs
        else "Alles schon aktuell.")
    done = n = err = 0
    for src, dst, size in jobs:
        if stop():
            log("Abgebrochen – beim nächsten Lauf geht es mit den restlichen Dateien weiter.")
            break
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_name(dst.name + ".kopie_laeuft")
            shutil.copy2(src, tmp)
            os.replace(tmp, dst)               # erst nach vollständigem Kopieren ersetzen
            n += 1
        except OSError as e:
            err += 1
            log(f"Nicht kopiert: {src} ({e})")
        done += size
        progress(done, total)
    moved = 0
    if move_orphans and not stop():
        orph = orphans(sources, target)
        if orph:
            bin_ = target / f"_Entfernt_{datetime.now():%Y-%m-%d_%H%M%S}"
            for p in orph:
                try:
                    rel = p.relative_to(target)
                    d = bin_ / rel
                    d.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(p), str(d))
                    moved += 1
                except OSError:
                    pass
            log(f"{moved} Dateien gibt es im Original nicht mehr – in der Sicherung nach „{bin_.name}“ verschoben "
                "(nicht gelöscht).")
    progress(1, 1)
    return {"kopiert": n, "fehler": err, "verschoben": moved, "bytes": done, "abgebrochen": stop()}
