"""Alltag-Modus „Neue Musik hinzufügen“: Quelle prüfen (schon vorhanden? bessere Qualität?),
dann nur Neues bzw. Besseres übernehmen, ergänzen und in iTunes aufnehmen – in einem Durchgang."""
import os
import shutil
from collections import defaultdict
from pathlib import Path

from . import dedupe
from .library import (IMPORT_MAP, TrackInfo, load_chain, load_map, read_info, read_many, resolve_path,
                      save_map, target_path)
from .tools import iter_audio, make_writable, unique_path

DUR_TOL = 3.0

NEU, BESSER, VORHANDEN, UEBERNOMMEN, DOPPELT = "neu", "besser", "vorhanden", "übernommen", "doppelt"
LABEL = {
    NEU: "neu",
    BESSER: "bessere Qualität – ersetzt die vorhandene",
    VORHANDEN: "schon in der Bibliothek (gleich gut oder besser)",
    UEBERNOMMEN: "schon früher übernommen",
    DOPPELT: "mehrfach in der Quelle – beste Kopie genommen",
}


def _guess(t: TrackInfo):
    """(Interpret, Titel) aus dem Dateinamen, wenn die Datei keine Angaben hat – sonst None."""
    from .tagger import guess_from_filename
    if t.artist or t.albumartist or t.has_title:
        return None
    a, ti = guess_from_filename(t.path)
    return (a, ti) if a else None


def display(t: TrackInfo) -> str:
    g = _guess(t)
    if g:
        return f"{g[0]} – {g[1]}"
    return f"{t.artist or t.albumartist or '?'} – {t.title}"


def _keys(t: TrackInfo):
    """Vergleichsschlüssel (Interpret, Titel). Ohne Tags aus dem Dateinamen „Interpret - Titel“."""
    g = _guess(t)
    if g:
        return dedupe.norm(g[0]), dedupe.norm(g[1])
    return dedupe.norm(t.artist or t.albumartist), dedupe.title_key(t)


def _long(p: Path) -> str:
    s = str(p)
    if os.name == "nt" and not s.startswith("\\\\?\\"):
        s = "\\\\?\\" + os.path.abspath(s)
    return s


def _copy(src: Path, dst: Path):
    """Kopieren; unter Windows notfalls mit Langpfad-Schreibweise."""
    try:
        shutil.copy2(str(src), str(dst))
    except OSError:
        if os.name != "nt":
            raise
        shutil.copyfile(_long(src), _long(dst))
        try:
            shutil.copystat(_long(src), _long(dst))
        except OSError:
            pass
    make_writable(dst)      # Schreibschutz der Quelle (CD, Stick, Download) nicht mitnehmen


def _nested(a: Path, b: Path):
    a, b = os.path.normcase(str(a.resolve())), os.path.normcase(str(b.resolve()))
    return a == b or a.startswith(b + os.sep) or b.startswith(a + os.sep)


def analyze(src: Path, lib: Path, log, progress, stop=lambda: False, use_fp=True):
    src, lib = Path(src), Path(lib)
    if _nested(src, lib):
        raise RuntimeError("Quelle und Bibliothek dürfen nicht ineinander liegen – bitte einen anderen "
                           "Ordner wählen.")
    files = list(iter_audio(src))
    log(f"{len(files)} Musikdateien in {src} gefunden – Vergleich mit der Bibliothek …")
    if not files:
        return []
    imap, chain = load_map(lib, IMPORT_MAP), load_chain(lib)
    new = read_many(lib, files, lambda i, n: progress(i, n * 3))
    have = read_many(lib, list(iter_audio(lib)), lambda i, n: progress(n + i, n * 3))
    idx = defaultdict(list)
    for t in have:
        idx[_keys(t)].append(t)

    fpr = dedupe.Fingerprinter(lib) if use_fp else None
    if fpr is not None and not fpr.available:
        log("Hinweis: fpcalc nicht gefunden – Vergleich nur über Tags und Länge.")
        fpr = None

    def same(a, b):
        if abs(a.duration - b.duration) > DUR_TOL:
            return False
        if fpr is None:
            return True
        sim = fpr.similarity(fpr.get(a.path), fpr.get(b.path))
        return sim is None or sim >= 0.75      # ohne Fingerabdruck: Tags + Länge entscheiden

    items = []
    for i, t in enumerate(new, 1):
        if stop():
            break
        prev = imap.get(str(t.path))
        if prev and resolve_path(lib, prev, chain):
            items.append({"info": t, "status": UEBERNOMMEN, "match": None})
        else:
            match = next((h for h in sorted(idx.get(_keys(t), []), key=dedupe.quality, reverse=True)
                          if same(t, h)), None)
            if match is None:
                items.append({"info": t, "status": NEU, "match": None})
            elif dedupe.quality(t) > dedupe.quality(match):
                items.append({"info": t, "status": BESSER, "match": match})
            else:
                items.append({"info": t, "status": VORHANDEN, "match": match})
        if i % 10 == 0 or i == len(new):
            progress(2 * len(new) + i, 3 * len(new))

    # Derselbe Titel mehrfach in der Quelle? Nur die beste Kopie nehmen.
    groups = defaultdict(list)
    for it in items:
        if it["status"] in (NEU, BESSER):
            groups[_keys(it["info"])].append(it)
    for g in groups.values():
        if len(g) < 2:
            continue
        g.sort(key=lambda it: dedupe.quality(it["info"]), reverse=True)
        kept = []
        for it in g:
            twin = next((k for k in kept if same(it["info"], k["info"])), None)
            if twin is None:
                kept.append(it)
            else:
                it["status"], it["match"] = DOPPELT, twin["match"]
                it["twin"] = twin

    for it in items:
        it["sel"] = it["status"] in (NEU, BESSER)
    n = defaultdict(int)
    for it in items:
        n[it["status"]] += 1
    log(f"Ergebnis: {n[NEU]} neu, {n[BESSER]} in besserer Qualität, {n[VORHANDEN]} schon vorhanden, "
        f"{n[UEBERNOMMEN]} früher übernommen, {n[DOPPELT]} mehrfach in der Quelle.")
    progress(1, 1)
    return items


def apply(lib: Path, items, opts, log, progress, stop=lambda: False):
    """opts: tags (bool), tag_opts (dict für tagger.enrich), itunes (bool)."""
    lib = Path(lib)
    sel = [it for it in items if it["sel"]]
    repl = [it for it in sel if it["status"] == BESSER and it["match"] is not None
            and Path(it["match"].path).exists()]
    res = {"neu": 0, "ersetzt": 0, "itunes": False, "fehler": 0}
    missing_src = [it for it in sel if not Path(it["info"].path).exists()]
    if sel and len(missing_src) == len(sel):
        log(f"Die Quelle ist nicht mehr erreichbar (z. B. {missing_src[0]['info'].path}). "
            "Ist der Stick bzw. die Festplatte noch angeschlossen? Bitte neu prüfen.")
        res["fehler"] = len(sel)
        return res

    it_app = snap = None
    if opts.get("itunes"):
        from .itunes import ITunes, backup_itunes_library
        try:
            backup_itunes_library(log, lib)
            it_app = ITunes(log)
            if repl:
                log("iTunes-Einträge werden vorgemerkt …")
                snap = it_app.snapshot(progress)
        except Exception as e:
            log(f"iTunes nicht erreichbar ({e}) – nur die Dateien werden übernommen. Danach Schritt 5 ausführen.")
            it_app = None

    # 1) kopieren
    imap = load_map(lib, IMPORT_MAP)
    copied = {}
    for i, it in enumerate(sel, 1):
        if stop():
            break
        src = Path(it["info"].path)
        try:
            info = read_info(src)
            guess = _guess(info)
            if guess:                       # ohne Tags: Interpret/Titel aus „Interpret - Titel.mp3“
                info.artist, info.title = guess
            dst = unique_path(target_path(lib, info))
            dst.parent.mkdir(parents=True, exist_ok=True)
            _copy(src, dst)
            if guess:
                from .tagger import write_tags
                try:
                    write_tags(dst, guess[0], guess[1])
                except Exception as e:
                    log(f"{dst.name}: Interpret/Titel nicht eingetragen ({e})")
            imap[str(src)] = str(dst)
            copied[id(it)] = dst
        except OSError as e:
            res["fehler"] += 1
            why = ""
            if not src.exists():
                why = " – die Quelldatei ist nicht (mehr) erreichbar"
            elif "dst" in locals() and not dst.parent.exists():
                why = f" – Zielordner fehlt: {dst.parent}"
            log(f"Konnte {src} nicht kopieren nach {locals().get('dst', '?')}: {e}{why}")
        progress(i, len(sel) * 3)
    # nicht Übernommenes, das es schon gibt, merken – damit es beim nächsten Mal gleich als „übernommen“ gilt
    for it in items:
        if not it["sel"] and it["status"] == VORHANDEN and it["match"] is not None:
            imap[str(it["info"].path)] = str(it["match"].path)
    save_map(lib, IMPORT_MAP, imap)
    log(f"{len(copied)} Dateien in die Bibliothek kopiert.")

    # 2) ergänzen (nur die neuen Dateien)
    if opts.get("tags") and copied and not stop():
        from .tagger import enrich
        log("Titel ergänzen (nur die neuen Dateien) …")
        enrich(lib, opts.get("tag_opts", {}), log,
               lambda a, b: progress(len(sel) + int(len(sel) * a / max(1, b)), len(sel) * 3),
               stop, only=list(copied.values()))
    chain = load_chain(lib)

    def final(p):
        r = resolve_path(lib, p, chain)
        return Path(r) if r else Path(p)

    # 3) bessere Versionen ersetzen die alten: alte Datei in den Papierkorb-Ordner (rückgängig über
    #    Schritt 4), neue Datei an deren Namen, iTunes-Eintrag (und damit die Playlists) umstellen
    moves = {}
    if repl:
        import csv
        from datetime import datetime
        from .library import DEDUPE_MAP, RENAME_MAP
        trash = lib / dedupe.TRASH / (datetime.now().strftime("%Y-%m-%d_%H%M%S") + "_Neue_Musik")
        trash.mkdir(parents=True, exist_ok=True)
        dmap, rmap = load_map(lib, DEDUPE_MAP), load_map(lib, RENAME_MAP)
        with (trash / "bericht.csv").open("w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh, delimiter=";")
            w.writerow(["Behalten", "Qualität behalten", "Verschoben", "Qualität verschoben"])
            for it in repl:
                if id(it) not in copied:
                    continue
                old, f = Path(it["match"].path), final(copied[id(it)])
                try:
                    rel = old.relative_to(lib)
                except ValueError:
                    rel = Path(old.name)
                dst = unique_path(trash / rel)
                dst.parent.mkdir(parents=True, exist_ok=True)
                try:
                    shutil.move(str(old), str(dst))
                except OSError as e:
                    res["fehler"] += 1
                    log(f"Konnte {old} nicht in den Papierkorb-Ordner verschieben: {e}")
                    continue
                want = target_path(lib, read_info(f))
                if os.path.normcase(str(want)) != os.path.normcase(str(f)) and not want.exists():
                    want.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(f), str(want))
                    rmap[str(f)] = str(want)
                    f = want
                dmap[str(old)] = str(f)
                moves[str(old)] = str(f)
                w.writerow([f, dedupe.describe(read_info(f)), old, dedupe.describe(it["match"])])
        save_map(lib, DEDUPE_MAP, dmap)
        save_map(lib, RENAME_MAP, rmap)
        res["ersetzt"] = len(moves)
        log(f"{len(moves)} ältere Versionen nach {trash} verschoben.")
        if it_app is not None and snap and moves:
            try:
                it_app.relocate(snap, moves, progress)
            except Exception as e:
                log(f"iTunes konnte nicht umgestellt werden ({e}) – danach Schritt 5 ausführen.")

    # 4) neue Titel in iTunes aufnehmen
    repl_ids = {id(it) for it in repl}
    new_paths = [final(copied[id(it)]) for it in sel if id(it) in copied and id(it) not in repl_ids]
    res["neu"] = len(new_paths)
    if it_app is not None:
        try:
            if new_paths:
                it_app.add_files(new_paths, lambda a, b: progress(2 * len(sel) + int(len(sel) * a / max(1, b)),
                                                                   len(sel) * 3))
            res["itunes"] = True
        except Exception as e:
            log(f"iTunes konnte die neuen Titel nicht aufnehmen ({e}) – danach Schritt 5 ausführen.")
    progress(1, 1)
    log(f"Fertig: {res['neu']} neue Titel, {res['ersetzt']} durch bessere Versionen ersetzt.")
    return res
