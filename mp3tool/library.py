"""Tags lesen, Dateien einheitlich benennen und in die Bibliothek übernehmen."""
import json
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

import mutagen

from .tools import iter_audio, make_writable, safe_name, unique_path


@dataclass
class TrackInfo:
    path: Path
    artist: str = ""
    albumartist: str = ""
    album: str = ""
    title: str = ""
    track: int = 0
    disc: int = 0
    duration: float = 0.0
    bitrate: int = 0          # kbit/s
    sample_rate: int = 0
    lossless: bool = False
    has_cover: bool = False
    tag_count: int = 0
    has_lyrics: bool = False
    has_title: bool = False
    size: int = 0
    extra: dict = field(default_factory=dict)


def _first(tags, key):
    try:
        v = tags.get(key)
    except Exception:
        return ""
    if not v:
        return ""
    return str(v[0]).strip() if isinstance(v, list) else str(v).strip()


def _num(s):
    try:
        return int(str(s).split("/")[0])
    except (ValueError, TypeError):
        return 0


def read_info(path: Path) -> TrackInfo:
    path = Path(path)
    ti = TrackInfo(path=path)
    try:
        ti.size = path.stat().st_size
    except OSError:
        pass
    try:
        easy = mutagen.File(path, easy=True)
    except Exception:
        easy = None
    if easy is not None:
        info = getattr(easy, "info", None)
        if info is not None:
            ti.duration = float(getattr(info, "length", 0) or 0)
            ti.bitrate = int((getattr(info, "bitrate", 0) or 0) / 1000)
            ti.sample_rate = int(getattr(info, "sample_rate", 0) or 0)
            codec = str(getattr(info, "codec", "")).lower()
            ti.lossless = codec.startswith("alac") or path.suffix.lower() in {".flac", ".wav", ".aif", ".aiff"}
        tags = easy.tags or {}
        ti.artist = _first(tags, "artist")
        ti.albumartist = _first(tags, "albumartist")
        ti.album = _first(tags, "album")
        ti.title = _first(tags, "title")
        ti.track = _num(_first(tags, "tracknumber"))
        ti.disc = _num(_first(tags, "discnumber"))
        ti.tag_count = sum(1 for k in ("artist", "album", "title", "tracknumber", "date", "genre") if _first(tags, k))
    try:
        full = mutagen.File(path)
        t = getattr(full, "tags", None)
        if t is not None:
            keys = list(t.keys())
            ti.has_cover = any(str(k).startswith("APIC") for k in keys) or "covr" in keys
            ti.has_lyrics = any(str(k).startswith("USLT") for k in keys) or "\xa9lyr" in keys
        if getattr(full, "pictures", None):
            ti.has_cover = True
    except Exception:
        pass
    ti.has_title = bool(ti.title)
    if not ti.title:
        ti.title = path.stem
    return ti


_FIELDS = ("artist", "albumartist", "album", "title", "track", "disc", "duration", "bitrate",
           "sample_rate", "lossless", "has_cover", "tag_count", "has_lyrics", "has_title", "size")


def read_info_cached(lib: Path, path: Path) -> TrackInfo:
    from . import cache
    path = Path(path)
    hit = cache.get(lib, "info", path)
    if hit is not None and "has_title" in hit:
        return TrackInfo(path=path, **{k: hit[k] for k in _FIELDS if k in hit})
    ti = read_info(path)
    cache.put(lib, "info", path, {k: getattr(ti, k) for k in _FIELDS})
    return ti


def read_many(lib: Path, paths, progress=None, workers=8):
    """Liest Tags vieler Dateien parallel (mit Zwischenspeicher)."""
    from concurrent.futures import ThreadPoolExecutor
    paths = list(paths)
    out = [None] * len(paths)
    with ThreadPoolExecutor(workers) as ex:
        for n, (i, ti) in enumerate(zip(range(len(paths)),
                                        ex.map(lambda p: read_info_cached(lib, p), paths)), 1):
            out[i] = ti
            if progress and (n % 50 == 0 or n == len(paths)):
                progress(n, len(paths))
    return out


def target_path(lib: Path, ti: TrackInfo) -> Path:
    artist = safe_name(ti.albumartist or ti.artist or "Unbekannter Interpret")
    album = safe_name(ti.album or "Unbekanntes Album")
    nr = ""
    if ti.track:
        nr = (f"{ti.disc}-" if ti.disc > 1 else "") + f"{ti.track:02d} "
    name = safe_name(nr + (ti.title or ti.path.stem), 120)
    return lib / artist / album / (name + ti.path.suffix.lower())


def same_file(a: Path, b: Path) -> bool:
    """Gleiche Aufnahme? Gleiche Größe – oder gleiche Länge und Bitrate, nur andere Tags
    (z. B. weil in einer Kopie schon Cover oder Songtext ergänzt wurden)."""
    try:
        if a.stat().st_size == b.stat().st_size:
            return True
        ia, ib = mutagen.File(a), mutagen.File(b)
        if not ia or not ib:
            return False
        la, lb = ia.info.length, ib.info.length
        ba, bb = getattr(ia.info, "bitrate", 0), getattr(ib.info, "bitrate", 0)
        return abs(la - lb) < 0.5 and ba == bb and ba > 0
    except Exception:
        return False


IMPORT_MAP = "import_zuordnung.json"   # Originalpfad -> Kopie in der Bibliothek (für iTunes)


def load_map(lib: Path, name: str) -> dict:
    try:
        return json.loads((Path(lib) / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_map(lib: Path, name: str, data: dict):
    (Path(lib) / name).write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")


def import_files(files, lib: Path, log, move=False):
    """Übernimmt einzelne Dateien (z. B. frisch von CD eingelesen) in die Bibliothek; gibt die neuen Pfade zurück."""
    lib = Path(lib)
    lib.mkdir(parents=True, exist_ok=True)
    mapping = load_map(lib, IMPORT_MAP)
    out = []
    for f in files:
        f = Path(f)
        dst = unique_path(target_path(lib, read_info(f)))
        dst.parent.mkdir(parents=True, exist_ok=True)
        (shutil.move if move else shutil.copy2)(str(f), str(dst))
        make_writable(dst)
        mapping[str(f)] = str(dst)
        out.append(dst)
    save_map(lib, IMPORT_MAP, mapping)
    log(f"{len(out)} Titel in die Bibliothek übernommen.")
    return out


def import_folder(src: Path, lib: Path, log, progress=None, move=False):
    """Kopiert alle Audiodateien aus src sortiert nach Interpret/Album in lib."""
    src, lib = Path(src), Path(lib)
    if os.path.normcase(str(lib.resolve())).startswith(os.path.normcase(str(src.resolve()))) or \
            os.path.normcase(str(src.resolve())).startswith(os.path.normcase(str(lib.resolve()))):
        log("Quellordner und Bibliothek dürfen nicht ineinander liegen. Bitte einen anderen Ordner wählen.")
        return 0
    files = list(iter_audio(src))
    log(f"{len(files)} Musikdateien in {src} gefunden …")
    lib.mkdir(parents=True, exist_ok=True)
    mapping = load_map(lib, IMPORT_MAP)
    chain = load_chain(lib)   # bereits übernommen und danach umbenannt/aussortiert? -> nicht erneut kopieren
    n_new = n_skip = 0
    for i, f in enumerate(files, 1):
        prev = mapping.get(str(f))
        if prev and resolve_path(lib, prev, chain):
            dst = Path(prev)
            n_skip += 1
        elif (dst := target_path(lib, read_info(f))).exists() and same_file(f, dst):
            n_skip += 1
        else:
            dst = unique_path(dst)
            dst.parent.mkdir(parents=True, exist_ok=True)
            (shutil.move if move else shutil.copy2)(str(f), str(dst))
            make_writable(dst)
            n_new += 1
        mapping[str(f)] = str(dst)
        if progress:
            progress(i, len(files))
    save_map(lib, IMPORT_MAP, mapping)
    log(f"{n_new} Titel übernommen, {n_skip} waren schon vorhanden.")
    return n_new


DEDUPE_MAP = "dubletten_zuordnung.json"   # aussortierte Dublette -> behaltene Datei
RENAME_MAP = "umbenannt_zuordnung.json"   # alter Name -> neuer Name (nach Tag-Ergänzung)


def _nk(p) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


def load_chain(lib: Path) -> dict:
    chain = {}
    for name in (IMPORT_MAP, DEDUPE_MAP, RENAME_MAP):
        for a, b in load_map(lib, name).items():
            if _nk(a) != _nk(b):
                chain[_nk(a)] = b
    return chain


def resolve_path(lib: Path, path, chain=None):
    """Folgt Übernahme-, Dubletten- und Umbenennungs-Zuordnungen bis zur aktuellen Datei.
    Gibt den Pfad (normalisiert) zurück oder None, wenn die Datei nicht mehr existiert."""
    chain = load_chain(lib) if chain is None else chain
    k, seen = _nk(path), set()
    while k in chain and k not in seen:
        seen.add(k)
        k = _nk(chain[k])
    return k if os.path.exists(k) else None


def undo_renames(lib: Path, log):
    """Macht alle Umbenennungen/Verschiebungen aus „Titel ergänzen“ rückgängig.
    Die ergänzten Tags (Cover, Songtexte, Namen) bleiben in den Dateien."""
    lib = Path(lib)
    mapping = load_map(lib, RENAME_MAP)
    n_ok = n_skip = 0
    left = {}
    for old, new in reversed(list(mapping.items())):
        o, nw = Path(old), Path(new)
        if nw.exists() and not o.exists():
            o.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(nw), str(o))
            n_ok += 1
            d = nw.parent                       # leer gewordene Ordner aufräumen
            for _ in range(2):
                try:
                    d.rmdir()
                except OSError:
                    break
                d = d.parent
        else:
            n_skip += 1
            left[old] = new
    save_map(lib, RENAME_MAP, dict(reversed(list(left.items()))))
    log(f"{n_ok} Dateien an ihren ursprünglichen Platz zurückgelegt"
        + (f", {n_skip} ließen sich nicht zurücklegen (Ziel belegt oder Datei fehlt)." if n_skip else "."))
    return n_ok, n_skip


def remove_appledouble(lib: Path, log):
    """Räumt versehentlich übernommene macOS-Begleitdateien („._Name.mp3“) aus der Bibliothek.
    Sie werden in den Papierkorb-Ordner verschoben, nicht gelöscht."""
    from datetime import datetime
    lib = Path(lib)
    mapping = load_map(lib, IMPORT_MAP)
    junk = {k: v for k, v in mapping.items() if Path(k).name.startswith("._")}
    if not junk:
        return 0
    trash = lib / "_Dubletten_Papierkorb" / (datetime.now().strftime("%Y-%m-%d_%H%M%S") + "_macOS-Begleitdateien")
    n = 0
    for k, v in junk.items():
        p = Path(v)
        if p.exists() and p.stat().st_size < 2_000_000:
            try:
                rel = p.relative_to(lib)
            except ValueError:
                rel = Path(p.name)
            dst = unique_path(trash / rel)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(p), str(dst))
            n += 1
        mapping.pop(k, None)
    save_map(lib, IMPORT_MAP, mapping)
    if n:
        log(f"{n} macOS-Begleitdateien („._…“, keine Musik) aus der Bibliothek entfernt (in den Papierkorb-Ordner).")
    return n
