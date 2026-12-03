"""Titel ergänzen: fehlende Interpreten/Titel, Cover und Songtexte nachtragen.

Quellen:
- AcoustID (Audio-Fingerabdruck -> MusicBrainz-Daten), braucht einen kostenlosen
  Schlüssel von https://acoustid.org (in den Einstellungen eintragen)
- Cover Art Archive (Cover zu MusicBrainz-Veröffentlichungen)
- LRCLIB (freie Songtext-Datenbank) – nur für den privaten Gebrauch
Vorhandene Angaben werden nie überschrieben, nur Lücken gefüllt.
"""
import json
import re
import shutil
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import mutagen
from mutagen.id3 import APIC, ID3, TALB, TIT2, TPE1, USLT, ID3NoHeaderError
from mutagen.mp4 import MP4, MP4Cover

from .library import RENAME_MAP, load_map, read_info, save_map, target_path
from .tools import find_exe, iter_audio, make_writable, run, unique_path, why_locked

UA = "KaysMusicTool/1.14"


def configure(contact_email=""):
    """Programmkennung mit Kontaktadresse – LRCLIB gewährt identifizierten Programmen
    etwa doppelt so viele Abfragen (ca. 90/min statt 45/min)."""
    global UA
    email = (contact_email or "").strip()
    UA = f"KaysMusicTool/1.14 ({email})" if email else "KaysMusicTool/1.14"
    rate = 1.3 if email else 0.7
    LRCLIB_RL.interval = LRCLIB_RL.base = 1.0 / rate
ACOUSTID_URL = "https://api.acoustid.org/v2/lookup"


def _http(url, data=None, timeout=20):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _json(url, data=None):
    return json.loads(_http(url, data).decode("utf-8"))


# ---------- vorhandene Angaben prüfen ----------
def has_lyrics(path: Path) -> bool:
    try:
        f = mutagen.File(path)
        tags = getattr(f, "tags", None) or {}
        return any(str(k).startswith("USLT") for k in tags.keys()) or "\xa9lyr" in tags
    except Exception:
        return False


def needs_names(ti) -> bool:
    """Nur wenn Interpret oder Titel-Tag wirklich fehlen."""
    return not (ti.artist or ti.albumartist) or not ti.has_title


_NUM = re.compile(r"^\s*\d{1,3}\s*[-._)]?\s+")


def guess_from_filename(path: Path):
    """„Interpret - Titel.mp3“ -> (Interpret, Titel); sonst (None, None)."""
    stem = _NUM.sub("", path.stem).replace("_", " ")
    if " - " in stem:
        a, t = stem.split(" - ", 1)
        if a.strip() and t.strip():
            return a.strip(), t.strip()
    return None, None


# ---------- Online-Abfragen ----------
from .cache import RateLimit  # noqa: E402

ACOUSTID_RL = RateLimit(2.8)     # AcoustID: höchstens 3 Anfragen/Sekunde
LRCLIB_RL = RateLimit(0.7)       # LRCLIB: vorsichtig ~40/min; bei HTTP 429 automatisch langsamer
_warned = []


def _lrclib(url, tries=5):
    """LRCLIB-Abfrage mit Rücksicht auf deren Grenzen: bei 429 warten (Retry-After + Zufall) und bremsen."""
    import random
    for attempt in range(tries):
        LRCLIB_RL.wait()
        try:
            r = _json(url)
            LRCLIB_RL.success()
            return r
        except urllib.error.HTTPError as e:
            if e.code == 404:
                LRCLIB_RL.success()
            if e.code != 429 or attempt == tries - 1:
                raise
            try:
                wait = float(e.headers.get("Retry-After") or 30)
            except ValueError:
                wait = 30.0
            LRCLIB_RL.penalize(wait * (1 + random.random() * 0.3))
            if not _warned:
                _warned.append(1)
                _NOTES.append("LRCLIB meldet zu viele Anfragen – Songtexte werden jetzt langsamer abgefragt.")


_NOTES = []
COVER_RL = RateLimit(2.0)


def fingerprint(lib, path: Path):
    from . import cache
    hit = cache.get(lib, "fpc", path)
    if hit:
        return hit
    exe = find_exe("fpcalc")
    if not exe:
        return None
    r = run([exe, "-json", str(path)], timeout=60)
    if r.returncode != 0:
        return None
    fp = json.loads(r.stdout)
    val = {"duration": fp["duration"], "fingerprint": fp["fingerprint"]}
    cache.put(lib, "fpc", path, val)
    return val


def acoustid_lookup(lib, path: Path, key: str, user_key: str = ""):
    if not key:
        return None
    fp = fingerprint(lib, path)
    if not fp:
        return None
    q = {"client": key, "meta": "recordings releases", "duration": int(fp["duration"]),
         "fingerprint": fp["fingerprint"], "format": "json"}
    if user_key:
        q["user"] = user_key          # ab 01.01.2027 von AcoustID verlangt
    ACOUSTID_RL.wait()
    res = _json(ACOUSTID_URL, urllib.parse.urlencode(q).encode())
    if res.get("status") != "ok":
        raise RuntimeError(res.get("error", {}).get("message", "AcoustID-Fehler"))
    best = None
    for hit in sorted(res.get("results", []), key=lambda h: -h.get("score", 0)):
        if hit.get("score", 0) < 0.7:
            break
        for rec in hit.get("recordings", []) or []:
            if rec.get("title") and rec.get("artists"):
                best = rec
                break
        if best:
            break
    if not best:
        return None
    rels = best.get("releases") or []
    return {
        "title": best["title"],
        "artist": "".join(a.get("name", "") + (a.get("joinphrase") or "") for a in best["artists"]).strip(),
        "album": rels[0].get("title", "") if rels else "",
        "release_ids": [x["id"] for x in rels if x.get("id")][:5],
    }


def fetch_cover(release_ids):
    for rid in release_ids:
        try:
            COVER_RL.wait()
            return _http(f"https://coverartarchive.org/release/{rid}/front-500")
        except urllib.error.HTTPError:
            continue
        except Exception:
            return None
    return None


def fetch_lyrics(artist, title, album="", duration=0.0):
    if not artist or not title:
        return None
    q = {"artist_name": artist, "track_name": title}
    if album:
        q["album_name"] = album
    if duration:
        q["duration"] = int(round(duration))
    try:
        res = _lrclib("https://lrclib.net/api/get?" + urllib.parse.urlencode(q))
        if res.get("plainLyrics"):
            return res["plainLyrics"]
        if res.get("instrumental"):
            return None
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
    res = _lrclib("https://lrclib.net/api/search?" + urllib.parse.urlencode(
        {"artist_name": artist, "track_name": title}))
    for r in res or []:
        if r.get("plainLyrics") and (not duration or abs((r.get("duration") or 0) - duration) <= 3):
            return r["plainLyrics"]
    return None


# ---------- Schreiben ----------
def write_tags(path: Path, artist=None, title=None, album=None, cover=None, lyrics=None):
    make_writable(path)
    ext = path.suffix.lower()
    if ext == ".mp3":
        try:
            t = ID3(path)
        except ID3NoHeaderError:
            t = ID3()
        if title and not t.getall("TIT2"):
            t.add(TIT2(encoding=3, text=title))
        if artist and not t.getall("TPE1"):
            t.add(TPE1(encoding=3, text=artist))
        if album and not t.getall("TALB"):
            t.add(TALB(encoding=3, text=album))
        if cover and not t.getall("APIC"):
            t.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover", data=cover))
        if lyrics and not t.getall("USLT"):
            t.add(USLT(encoding=3, lang="und", desc="", text=lyrics))
        t.save(path, v2_version=3)
        return True
    if ext in (".m4a", ".aac"):
        f = MP4(path)
        if f.tags is None:
            f.add_tags()
        t = f.tags
        for k, v in (("\xa9nam", title), ("\xa9ART", artist), ("\xa9alb", album), ("\xa9lyr", lyrics)):
            if v and not t.get(k):
                t[k] = [v]
        if cover and not t.get("covr"):
            t["covr"] = [MP4Cover(cover, imageformat=MP4Cover.FORMAT_JPEG)]
        f.save()
        return True
    return False


# ---------- Hauptfunktion ----------
RETRY_DAYS = 30   # nicht gefundene Titel erst nach 30 Tagen erneut online suchen


def enrich(lib: Path, opts: dict, log, progress, stop=lambda: False, workers=6, only=None):
    """opts: names, covers, lyrics (bool), acoustid_key, acoustid_user_key (str).
    only: nur diese Dateien bearbeiten (z. B. frisch hinzugefügte)."""
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from . import cache
    from .library import read_many

    lib = Path(lib)
    configure(opts.get("kontakt_email", ""))
    key = (opts.get("acoustid_key") or "").strip()
    ukey = (opts.get("acoustid_user_key") or "").strip()
    if opts.get("names") and not key:
        log("Hinweis: Ohne AcoustID-Schlüssel werden Interpret/Titel nur aus Dateinamen "
            "der Form „Interpret - Titel“ ergänzt (Schlüssel: siehe Einstellungen).")
    files = [Path(p) for p in only] if only is not None else list(iter_audio(lib))
    files = [p for p in files if p.suffix.lower() in (".mp3", ".m4a", ".aac") and p.exists()]
    log(f"Bibliothek: {lib}")
    log(f"{len(files)} Dateien werden geprüft …")
    infos = read_many(lib, files, lambda i, n: progress(i, n * 4))

    todo = []
    for ti in infos:
        tried, age = cache.get_with_age(lib, "tagtry", ti.path)
        tried = tried if (tried and age is not None and age < RETRY_DAYS) else {}
        w = {"names": bool(opts.get("names") and needs_names(ti) and not tried.get("names")),
             "cover": bool(opts.get("covers") and not ti.has_cover and key and not tried.get("cover")),
             "lyrics": bool(opts.get("lyrics") and not ti.has_lyrics and not tried.get("lyrics"))}
        if any(w.values()):
            todo.append((ti, w))
    log(f"{len(todo)} Dateien brauchen Ergänzungen – Abfragen laufen parallel.")

    rename = load_map(lib, RENAME_MAP)
    stats = {"namen": 0, "cover": 0, "texte": 0, "umbenannt": 0, "nicht_gefunden": 0, "fehler": 0,
             "verschwunden": 0}
    lock = threading.Lock()
    done_n = [0]
    net_ok, net_err, abort = [0], [0], [False]
    chain_cache = [None]
    base = len(infos)

    def work(item):
        ti, w = item
        if stop() or abort[0]:
            return
        p = ti.path
        if not p.exists():
            # inzwischen verschoben? Über die gespeicherten Zuordnungen am neuen Platz suchen
            from .library import load_chain, resolve_path
            with lock:
                if chain_cache[0] is None:
                    chain_cache[0] = load_chain(lib)
            moved = resolve_path(lib, p, chain_cache[0])
            if moved and Path(moved).exists():
                p = Path(moved)
                ti = read_info(p)
            else:
                with lock:
                    stats["verschwunden"] += 1
                    if stats["verschwunden"] <= 3:
                        log(f"Datei nicht mehr vorhanden, übersprungen: {p}")
                return
        tried = dict(w)

        def net(fn, what, *a):
            """Online-Abfrage; Fehler zählen, aber den Rest der Datei trotzdem bearbeiten."""
            try:
                r = fn(*a)
                with lock:
                    net_ok[0] += 1
                return r
            except urllib.error.HTTPError as e:
                if e.code == 401 or e.code == 403:
                    log(f"{what}: Zugriff verweigert – Schlüssel prüfen ({e}).")
                else:
                    log(f"{p.name} – {what}: {e}")
            except Exception as e:
                with lock:
                    net_err[0] += 1
                    if net_err[0] >= 15 and net_ok[0] == 0 and not abort[0]:
                        abort[0] = True
                        log("Keine Verbindung zu den Online-Diensten – bitte Internetverbindung prüfen. "
                            "Vorgang wird beendet; beim nächsten Start geht es weiter.")
                if not abort[0]:
                    log(f"{p.name} – {what}: {e}")
            tried[{"Titelerkennung": "names", "Cover": "cover", "Songtext": "lyrics"}[what]] = False
            return None

        try:
            artist = ti.artist or ti.albumartist
            title = ti.title if ti.has_title else ""
            album = ti.album
            meta = None
            if (w["names"] or w["cover"]) and key:
                meta = net(acoustid_lookup, "Titelerkennung", lib, p, key, ukey)
                if meta is None and not tried["names"]:
                    tried["cover"] = False
            new_artist = new_title = new_album = None
            if w["names"]:
                if meta:
                    new_artist = None if artist else meta["artist"]
                    new_title = None if title else meta["title"]
                    new_album = None if album else meta["album"]
                else:
                    a, t = guess_from_filename(p)
                    new_artist, new_title = (None if artist else a), (None if title else t)
            artist, title = artist or new_artist, title or new_title
            cover = net(fetch_cover, "Cover", meta["release_ids"]) if (w["cover"] and meta) else None
            lyrics = None
            if w["lyrics"] and artist and title and not abort[0]:
                lyrics = net(fetch_lyrics, "Songtext", artist, title, album or new_album or "", ti.duration)
            if any((new_artist, new_title, new_album, cover, lyrics)):
                write_tags(p, new_artist, new_title, new_album, cover, lyrics)
            final = p
            if new_artist or new_title or new_album:
                with lock:
                    dst = target_path(lib, read_info(p))
                    if dst != p:
                        dst = unique_path(dst)
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        shutil.move(str(p), str(dst))
                        rename[str(p)] = str(dst)
                        stats["umbenannt"] += 1
                        final = dst
            # merken, was erfolgreich versucht wurde – nicht Gefundenes wird nicht jedes Mal neu gesucht
            cache.put(lib, "tagtry", final, tried)
            with lock:
                stats["namen"] += bool(new_artist or new_title or new_album)
                stats["cover"] += bool(cover)
                stats["texte"] += bool(lyrics)
                if w["names"] and tried["names"] and not (new_artist or new_title):
                    stats["nicht_gefunden"] += 1
        except Exception as e:
            with lock:
                stats["fehler"] += 1
            log(f"{p.name}: {why_locked(e)} ({e})" if isinstance(e, PermissionError) else f"{p.name}: {e}")
        finally:
            with lock:
                done_n[0] += 1
                n = done_n[0]
                if n % 20 == 0:
                    save_map(lib, RENAME_MAP, rename)
            while _NOTES:
                log(_NOTES.pop())
            progress(base + n * 3 * base // max(1, len(todo)), base * 4)

    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(work, todo))
    save_map(lib, RENAME_MAP, rename)
    progress(1, 1)
    if stop():
        log("Abgebrochen – beim nächsten Start geht es mit den restlichen Titeln weiter.")
    log(f"Ergänzt: {stats['namen']}× Interpret/Titel, {stats['cover']} Cover, {stats['texte']} Songtexte; "
        f"{stats['nicht_gefunden']} nicht erkannt, {stats['fehler']} Fehler.")
    if stats["verschwunden"]:
        log(f"{stats['verschwunden']} Dateien waren während des Laufs nicht mehr an ihrem Platz "
            f"(von einem anderen Programm verschoben?) – sie werden beim nächsten Lauf neu erfasst.")
    return stats
