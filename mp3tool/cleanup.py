"""Aufräumen: zeigt, was Platz belegt und gefahrlos weg kann, und entfernt es nach Bestätigung."""
import os
import shutil
import stat
import sys
from pathlib import Path

from .tools import AUDIO_EXT


def _size(p: Path):
    n = b = 0
    for dp, _dn, fn in os.walk(p):
        for f in fn:
            try:
                b += os.path.getsize(os.path.join(dp, f))
                n += 1
            except OSError:
                pass
    return n, b


def _empty_dirs(root: Path):
    """Ordner ohne Dateien (auch verschachtelt), tiefste zuerst."""
    out, seen = [], set()
    for dp, dn, fn in os.walk(root, topdown=False):
        p = Path(dp)
        if p == root or any(part.startswith((".", "_")) for part in p.relative_to(root).parts):
            continue
        if not fn and all((p / d) in seen for d in dn):
            out.append(p)
            seen.add(p)
    return out


def scan(lib: Path, music: Path, ringtone_dir: Path):
    """Ergebnis: Liste von dicts {key, titel, info, pfade, dateien, bytes, empfohlen}."""
    lib, music = Path(lib), Path(music)
    items = []
    for key, base, title in (("trash_lib", lib / "_Dubletten_Papierkorb", "Papierkorb der Dubletten-Bereinigung"),
                             ("trash_old", music / "_Dubletten_Papierkorb",
                              "Alter Papierkorb im Musik-Ordner (aus der Zeit vor der Umstellung)")):
        if base.is_dir():
            n, b = _size(base)
            if n:
                items.append({"key": key, "titel": title, "pfade": [base], "dateien": n, "bytes": b,
                              "info": "Aussortierte doppelte Kopien. Danach ist „Rückgängig“ in Schritt 4 nicht "
                                      "mehr möglich.", "empfohlen": True})
    tmp = lib / ".tmp_iphone"
    if tmp.is_dir():
        n, b = _size(tmp)
        items.append({"key": "tmp", "titel": "Reste einer abgebrochenen iPhone-Sicherung", "pfade": [tmp],
                      "dateien": n, "bytes": b, "info": "Zwischendateien, werden nicht mehr gebraucht.",
                      "empfohlen": True})
    empties = _empty_dirs(lib) if lib.is_dir() else []
    if empties:
        items.append({"key": "empty", "titel": "Leere Ordner in der Bibliothek", "pfade": empties,
                      "dateien": 0, "bytes": 0, "info": f"{len(empties)} Ordner ohne Inhalt (z. B. nach Umsortieren).",
                      "empfohlen": True})
    # Musikdateien direkt im Musik-Ordner außerhalb von Bibliothek/Klingeltönen (Reste der alten Ordner)
    if music.is_dir():
        stray = []
        for p in music.iterdir():
            if p.resolve() in (lib.resolve(), Path(ringtone_dir).resolve()) or p.name.startswith((".", "_")):
                continue
            if p.is_dir() and p.name.lower() != "itunes":
                n, b = _size(p)
                if n and any(Path(f).suffix.lower() in AUDIO_EXT for _d, _x, fs in os.walk(p) for f in fs):
                    stray.append((p, n, b))
        if stray:
            items.append({"key": "stray", "titel": "Alte Musikordner neben der Bibliothek",
                          "pfade": [p for p, _, _ in stray], "dateien": sum(n for _, n, _ in stray),
                          "bytes": sum(b for _, _, b in stray),
                          "info": "Ordner unter „Musik“, deren Inhalt schon in die Bibliothek übernommen sein "
                                  "sollte. Nur löschen, wenn du sicher bist.", "empfohlen": False})
    return items


def _long(p) -> str:
    """Windows: Pfade über 260 Zeichen mit dem Präfix für lange Pfade ansprechen."""
    p = os.path.abspath(str(p))
    if sys.platform.startswith("win") and not p.startswith("\\\\?\\"):
        return "\\\\?\\" + p
    return p


def _force_writable(func, path, *_):
    """Schreibschutz entfernen und Löschen wiederholen (häufig bei kopierten CD-/Mac-Dateien)."""
    try:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        func(path)
    except OSError:
        pass


def _delete(p: Path):
    lp = _long(p)
    if os.path.isdir(lp):
        if sys.version_info >= (3, 12):
            shutil.rmtree(lp, onexc=_force_writable)
        else:
            shutil.rmtree(lp, onerror=_force_writable)
    elif os.path.exists(lp):
        try:
            os.chmod(lp, stat.S_IWRITE | stat.S_IREAD)
        except OSError:
            pass
        os.remove(lp)


def remove(items, log):
    """Entfernt die gewählten Einträge. Gemeldet wird, was tatsächlich weg ist – nicht, was geplant war."""
    freed = fail = 0
    for it in items:
        before = it["bytes"]
        left_files = left_bytes = 0
        for p in it["pfade"]:
            try:
                _delete(p)
            except OSError as e:
                log(f"Nicht vollständig entfernt: {p} ({e})")
            if os.path.exists(_long(p)):
                if os.path.isdir(_long(p)):
                    n, b = _size(Path(_long(p)))
                    left_files += n
                    left_bytes += b
                    # Beispiele nennen, damit man die Ursache sieht
                    shown = 0
                    for dp, _dn, fn in os.walk(_long(p)):
                        for f in fn:
                            if shown < 3:
                                log(f"  bleibt: {os.path.join(dp, f).replace(chr(92) * 2 + '?' + chr(92), '')}")
                                shown += 1
                else:
                    left_files += 1
        fail += left_files
        freed += max(0, before - left_bytes)
        if left_files:
            log(f"{it['titel']}: {left_files} Dateien ließen sich nicht löschen (in Benutzung oder gesperrt?).")
        else:
            log(f"Entfernt: {it['titel']}")
    return {"bytes": freed, "fehler": fail}
