"""Playlists als Dateien sichern und einzeln wiederherstellen."""
import re
import shutil
from datetime import datetime
from pathlib import Path

BACKUP_DIR = "_Playlist_Sicherungen"
IPHONE_DIR = "_Playlists_vom_iPhone"
KEEP_AUTO = 15          # so viele automatische Sicherungen bleiben erhalten

_RE_INF = re.compile(r"#EXTINF:(-?\d+),(.*)$")


def read_m3u(path: Path):
    """→ (Name, [(Pfad, Interpret, Titel, Länge)])"""
    name, entries, meta = Path(path).stem, [], None
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("#PLAYLIST:"):
            name = line[10:].strip() or name
        elif line.startswith("#EXTINF:"):
            m = _RE_INF.match(line)
            if m:
                art, _, ti = m.group(2).partition(" - ")
                meta = (art.strip(), ti.strip(), max(0, int(m.group(1))))
        elif line.startswith("#FEHLT"):
            if meta:
                entries.append(("", *meta))
            meta = None
        elif not line.startswith("#"):
            a, t, d = meta or ("", "", 0)
            entries.append((line, a, t, d))
            meta = None
    return name, entries


def list_backups(lib: Path):
    """→ [{ordner, art, datum, dateien}] – neueste zuerst; dazu die Playlists vom iPhone."""
    lib = Path(lib)
    out = []
    base = lib / BACKUP_DIR
    if base.is_dir():
        for d in sorted((x for x in base.iterdir() if x.is_dir()), reverse=True):
            files = sorted(d.glob("*.m3u8"))
            if not files:
                continue
            kind = "automatisch" if d.name.endswith("_auto") else "von Hand"
            try:
                dt = datetime.strptime(d.name[:17], "%Y-%m-%d_%H%M%S").strftime("%d.%m.%Y %H:%M Uhr")
            except ValueError:
                dt = d.name
            out.append({"ordner": d, "art": f"iTunes-Sicherung ({kind})", "datum": dt, "dateien": files})
    ip = lib / IPHONE_DIR
    if ip.is_dir() and list(ip.glob("*.m3u8")):
        dt = datetime.fromtimestamp(max(f.stat().st_mtime for f in ip.glob("*.m3u8"))).strftime("%d.%m.%Y %H:%M Uhr")
        out.append({"ordner": ip, "art": "vom iPhone (Schritt 1)", "datum": dt,
                    "dateien": sorted(ip.glob("*.m3u8"))})
    return out


def backup_playlists(lib: Path, log, auto=False, progress=None):
    from .itunes import ITunes
    lib = Path(lib)
    d = lib / BACKUP_DIR / (datetime.now().strftime("%Y-%m-%d_%H%M%S") + ("_auto" if auto else ""))
    done = ITunes(log).export_playlists(d, progress)
    if not done:
        shutil.rmtree(d, ignore_errors=True)
        log("Keine Playlists zum Sichern gefunden.")
        return d, []
    log(f"{len(done)} Playlists als Dateien gesichert ({d.name}).")
    if auto:      # alte automatische Sicherungen aufräumen
        autos = sorted(x for x in (lib / BACKUP_DIR).iterdir() if x.is_dir() and x.name.endswith("_auto"))
        for old in autos[:-KEEP_AUTO]:
            shutil.rmtree(old, ignore_errors=True)
    return d, done


def restore(lib: Path, files, mode, log, progress=None):
    """Stellt die Playlists aus den Dateien in iTunes wieder her. mode: „ersetzen“ oder „kopie“."""
    from .itunes import ITunes, backup_itunes_library
    lib = Path(lib)
    backup_itunes_library(log, lib)          # Mediathek + aktueller Stand der Playlists vorher sichern
    it = ITunes(log)
    log("iTunes-Titel werden eingelesen …")
    idx = it._meta_index()
    res = []
    for i, f in enumerate(files, 1):
        name, entries = read_m3u(f)
        try:
            n, missing = it.restore_playlist(entries, name, mode, lib, idx)
        except Exception as e:
            log(f"Playlist „{name}“ nicht wiederhergestellt: {e}")
            res.append((name, -1, 0))
            continue
        msg = f"Playlist „{name}“: {n} Titel wiederhergestellt"
        if missing:
            msg += f", {len(missing)} nicht gefunden (z. B. {'; '.join(missing[:3])})"
        log(msg + ".")
        res.append((name, n, len(missing)))
        if progress:
            progress(i, len(files))
    return res


def repair_after_moves(lib: Path, it, snap, backup_dir: Path, mapping, log, progress=None):
    """Nach dem Aussortieren von Dubletten iTunes anpassen, OHNE Playlists zu leeren:
    - Playlists, die die aussortierte Fassung enthalten, aber nicht die behaltene, bekommen die behaltene
      dazu (iTunes kann nur ans Ende anfügen).
    - Danach wird der alte Eintrag aus der Mediathek gelöscht (verschwindet damit aus allen Playlists).
    - Ist die behaltene Datei nicht in iTunes aufzunehmen, wird der alte Eintrag stattdessen auf die
      behaltene Datei umgestellt – dann bleibt alles an seinem Platz.
    mapping: {aussortierte Datei: behaltene Datei}. backup_dir bleibt als Sicherung für den Notfall."""
    from .itunes import _key
    from .library import load_chain, resolve_path
    lib = Path(lib)
    chain = load_chain(lib)
    by_loc, _ = it._meta_index()
    keep_of = {}
    for old, new in mapping.items():
        keep_of[_key(old)] = resolve_path(lib, new, chain) or new
    missing = sorted({k for k in keep_of.values() if _key(k) not in by_loc and Path(k).exists()})
    if missing:
        log(f"{len(missing)} behaltene Titel werden in iTunes aufgenommen …")
        try:
            it.add_files(missing)
        except Exception as e:
            log(f"Aufnehmen in iTunes fehlgeschlagen: {e}")
        by_loc, _ = it._meta_index()

    # alte Kennung -> behaltener Eintrag
    pairs, relocate = {}, {}
    for old_k, new in keep_of.items():
        pid = snap.get(old_k)
        if pid is None:
            continue
        kt = by_loc.get(_key(new))
        if kt is None:
            relocate[old_k] = new
        else:
            try:
                pairs[pid] = (kt, it.pid(kt))
            except Exception:
                relocate[old_k] = new

    n_add = n_pl = 0
    if pairs:
        pls = it.user_playlists()
        for i, pl in enumerate(pls, 1):
            try:
                tr = pl.Tracks
                pids = set()
                for j in range(1, tr.Count + 1):
                    try:
                        pids.add(it.pid(tr.Item(j)))
                    except Exception:
                        continue
                added = 0
                for old_pid, (kt, kpid) in pairs.items():
                    if old_pid in pids and kpid not in pids:
                        pl.AddTrack(kt)
                        pids.add(kpid)
                        added += 1
                if added:
                    n_pl += 1
                    n_add += added
                    log(f"Playlist „{it._name(pl)}“: {added} behaltene Fassung(en) ergänzt (am Ende).")
            except Exception as e:
                log(f"Playlist „{it._name(pl)}“ nicht angepasst: {e}")
            if progress:
                progress(i, len(pls))

    n_del = 0
    for old_pid in pairs:
        t = it.by_pid(old_pid)
        if t is None:
            continue
        try:
            t.Delete()
            n_del += 1
        except Exception as e:
            log(f"Alter iTunes-Eintrag nicht entfernt: {e}")
    n_rel = 0
    if relocate:
        moves = {}
        for old_k, new in relocate.items():
            moves[old_k] = new
        snap_k = {k: v for k, v in snap.items()}
        n_rel = it.relocate(snap_k, moves, progress)
    log(f"iTunes: {n_del} alte Einträge entfernt, {n_add} behaltene Fassungen in {n_pl} Playlists ergänzt"
        + (f", {n_rel} Einträge auf die behaltene Datei umgestellt" if n_rel else "") + ".")
    return {"playlists": n_pl, "entfernt": n_del, "umgestellt": n_rel, "fehlend": 0}
