"""Steuerung von iTunes für Windows über dessen COM-Schnittstelle.

Ziel: iTunes zeigt danach nur noch auf die bereinigte Bibliothek.
- alle Titel der Bibliothek werden in iTunes aufgenommen
- Playlists bleiben erhalten (Reihenfolge inklusive); Einträge, die auf alte
  Speicherorte oder aussortierte Dubletten zeigen, werden auf die Datei in der
  Bibliothek umgestellt
- die alten iTunes-Einträge werden danach entfernt (nur aus iTunes – die
  Dateien selbst bleiben unangetastet)
- Playlists, deren Name auf der Ausschlussliste steht, werden gelöscht
"""
import os
import shutil
import time
from datetime import datetime
from pathlib import Path

from .library import load_chain, resolve_path
from .tools import IS_WIN, iter_audio

ITTrackKindFile = 1
ITSourceKindAudioCD = 3
ITPlaylistKindUser = 2
PLAYLIST_DIR = "_Playlists_vom_iPhone"


def _key(p) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


def itunes_library_files():
    """Mögliche Speicherorte der iTunes-Mediathekdatei (.itl)."""
    out = []
    for base in (Path.home() / "Music" / "iTunes", Path.home() / "Musik" / "iTunes"):
        out += list(base.glob("*.itl"))
    return out


def backup_itunes_library(log, lib=None):
    """Sichert die iTunes-Mediathekdatei – und, wenn lib angegeben ist, zusätzlich alle Playlists
    als Dateien in der Bibliothek (lassen sich einzeln wiederherstellen)."""
    if lib is not None and IS_WIN:
        try:
            from .playlists import backup_playlists
            backup_playlists(Path(lib), log, auto=True)
        except Exception as e:
            log(f"Playlists konnten nicht als Datei gesichert werden ({e}).")
    files = itunes_library_files()
    if not files:
        return None
    _rename_old_backups(files[0].parent, log)
    dst = files[0].parent / f"Sicherung_KaysMusicTool_{datetime.now():%Y-%m-%d_%H%M%S}"
    dst.mkdir()
    for f in files:
        shutil.copy2(f, dst / f.name)
    log(f"iTunes-Mediathek gesichert nach: {dst}")
    return dst


def _rename_old_backups(folder: Path, log):
    """Sicherungen aus Versionen bis 1.14.1 hießen „Sicherung_iPhoneMusicTool_…“ – einmalig umbenennen."""
    n = 0
    for d in folder.glob("Sicherung_iPhoneMusicTool_*"):
        new = d.with_name(d.name.replace("Sicherung_iPhoneMusicTool_", "Sicherung_KaysMusicTool_", 1))
        if d.is_dir() and not new.exists():
            try:
                d.rename(new)
                n += 1
            except OSError:
                pass
    if n:
        log(f"{n} ältere iTunes-Sicherungen auf den neuen Programmnamen umbenannt.")


class ITunes:
    def __init__(self, log):
        if not IS_WIN:
            raise RuntimeError("iTunes-Steuerung gibt es nur unter Windows.")
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        self.w = win32com.client
        self.log = log
        try:
            self.app = win32com.client.gencache.EnsureDispatch("iTunes.Application")
        except Exception:
            self.app = win32com.client.Dispatch("iTunes.Application")
        self.lib = self.app.LibraryPlaylist

    def _cast(self, obj, iface):
        try:
            return self.w.CastTo(obj, iface)
        except Exception:
            return obj

    def _wait(self, op, timeout=3600):
        t0 = time.time()
        def busy():
            try:
                return op is not None and bool(op.InProgress)
            except Exception:
                return False
        while busy() and time.time() - t0 < timeout:
            time.sleep(0.3)

    def _loc(self, t):
        if t.Kind != ITTrackKindFile:
            return ""
        return self._cast(t, "IITFileOrCDTrack").Location or ""

    def index(self, progress=None):
        """Pfad -> Track-Objekt aller Dateititel der Mediathek."""
        idx, dead = {}, 0
        tracks = self.lib.Tracks
        n = tracks.Count
        for i in range(1, n + 1):
            if progress and i % 200 == 0:
                progress(i, n)
            t = tracks.Item(i)
            if t.Kind != ITTrackKindFile:
                continue
            loc = self._loc(t)
            if loc:
                idx[_key(loc)] = t
            else:
                dead += 1
        return idx, dead

    def add_files(self, paths, progress=None, idx=None):
        """Fügt Dateien hinzu; trägt die neuen Titel direkt in idx ein (spart erneutes Einlesen).
        Gibt False zurück, wenn idx nicht vollständig aktualisiert werden konnte."""
        paths = [str(p) for p in paths]
        complete = True
        for i in range(0, len(paths), 200):
            op = self.lib.AddFiles(paths[i:i + 200])
            self._wait(op)
            if idx is not None:
                try:
                    tr = op.Tracks
                    for j in range(1, tr.Count + 1):
                        t = tr.Item(j)
                        loc = self._loc(t)
                        if loc:
                            idx[_key(loc)] = t
                except Exception:
                    complete = False
            if progress:
                progress(min(i + 200, len(paths)), len(paths))
        return complete

    @staticmethod
    def _name(obj):
        """Name eines iTunes-Objekts – ohne Fehler, auch wenn es inzwischen gelöscht ist."""
        try:
            return obj.Name
        except Exception:
            return "?"

    def _playlist_collection(self):
        """Playlists der Mediathek – notfalls über die Quellen-Liste, falls der direkte Zugriff klemmt."""
        try:
            pls = self.app.LibrarySource.Playlists
            return pls, int(pls.Count)
        except Exception:
            pass
        srcs = self.app.Sources
        for i in range(1, srcs.Count + 1):
            try:
                src = srcs.Item(i)
                if src.Kind == 1:                       # ITSourceKindLibrary
                    pls = src.Playlists
                    return pls, int(pls.Count)
            except Exception:
                continue
        return None, 0

    def user_playlists(self):
        pls, count = self._playlist_collection()
        result = []
        for i in range(1, count + 1):
            try:
                p = pls.Item(i)
                if p is None or p.Kind != ITPlaylistKindUser:
                    continue
                up = self._cast(p, "IITUserPlaylist")
                _ = up.Name                          # gelöschte Playlists fallen hier heraus
                try:
                    if up.Smart or up.SpecialKind != 0:   # intelligente Playlists/Ordner auslassen
                        continue
                except Exception:
                    pass
                result.append(up)
            except Exception:
                continue                             # von iTunes noch gelistet, aber schon gelöscht
        return result

    def migrate(self, lib: Path, exclude_names, progress=None):
        lib = Path(lib)
        chain = load_chain(lib)

        def resolve(path):
            return resolve_path(lib, path, chain)

        # 1. alle Bibliotheksdateien in iTunes aufnehmen
        self.log("iTunes-Mediathek wird eingelesen …")
        idx, dead = self.index(progress)
        new = [p for p in iter_audio(lib) if _key(p) not in idx and resolve(p) == _key(p)]
        self.log(f"{len(new)} Titel der Bibliothek werden in iTunes aufgenommen …")
        if new:
            if not self.add_files(new, progress, idx):
                idx, dead = self.index()   # Rückfall: komplett neu einlesen

        # 2. Playlists umstellen bzw. ausgeschlossene löschen
        excl = {n.strip().lower() for n in exclude_names if n.strip()}
        n_pl = n_del = 0
        pls = self.user_playlists()
        self.log(f"{len(pls)} Playlists werden geprüft …")
        for pi, pl in enumerate(pls, 1):
            if progress:
                progress(pi, len(pls))
            try:
                name = pl.Name
            except Exception:
                continue
            try:
                if name.strip().lower() in excl:
                    pl.Delete()
                    n_del += 1
                    self.log(f"Playlist „{name}“ gelöscht (Titel bleiben erhalten).")
                    continue
                tr = pl.Tracks
                items = [tr.Item(i) for i in range(1, tr.Count + 1)]
                locs = [_key(lc) if (lc := self._loc(t)) else "" for t in items]
                targets = [resolve(l) if l else None for l in locs]
                if not any(t and t != l for t, l in zip(targets, locs)):
                    continue
                new_order, seen = [], set()
                for t, l, obj in zip(targets, locs, items):
                    k = t or l
                    if k and k in seen:
                        continue
                    seen.add(k)
                    new_order.append(idx.get(t) if t and t in idx else obj)
                for i in range(tr.Count, 0, -1):
                    try:
                        tr.Item(i).Delete()
                    except Exception:
                        pass
                for obj in new_order:
                    try:
                        pl.AddTrack(obj)
                    except Exception:
                        pass
                n_pl += 1
                self.log(f"Playlist „{name}“ auf die Bibliothek umgestellt ({len(new_order)} Titel).")
            except Exception as e:
                self.log(f"Playlist „{name}“ übersprungen: {e}")

        # 2b. Playlists vom iPhone anlegen (falls noch nicht vorhanden)
        existing = set()
        for pl in self.user_playlists():
            try:
                existing.add(pl.Name.strip().lower())
            except Exception:
                pass
        n_new_pl = 0
        for m3u in sorted((lib / PLAYLIST_DIR).glob("*.m3u8")):
            lines = m3u.read_text(encoding="utf-8").splitlines()
            name = next((l[10:] for l in lines if l.startswith("#PLAYLIST:")), m3u.stem)
            if name.strip().lower() in existing or name.strip().lower() in excl:
                self.log(f"iPhone-Playlist „{name}“ gibt es in iTunes schon – übersprungen.")
                continue
            objs = [idx.get(resolve(l)) for l in lines if l and not l.startswith("#")]
            objs = [o for o in objs if o is not None]
            if not objs:
                continue
            pl = self._cast(self.app.CreatePlaylist(name), "IITUserPlaylist")
            for o in objs:
                pl.AddTrack(o)
            n_new_pl += 1
            self.log(f"iPhone-Playlist „{name}“ in iTunes angelegt ({len(objs)} Titel).")

        # 3. alte Einträge entfernen (nur in iTunes, Dateien bleiben) – mit frisch gelesenen Einträgen,
        #    ältere Verweise können nach dem Hinzufügen/Umstellen ungültig sein
        self.log("Alte Einträge werden gesucht …")
        idx, _ = self.index(progress)
        old = [k for k in idx if resolve(k) not in (None, k) and resolve(k) in idx]
        failed = 0
        for k in old:
            try:
                idx[k].Delete()
            except Exception:
                failed += 1
        if failed:
            self.log(f"{failed} alte Einträge ließen sich nicht direkt entfernen – werden über „Leere Einträge "
                     "bereinigen“ nachgeholt.")
        self.log(f"Fertig: {n_pl} Playlists umgestellt, {n_new_pl} vom iPhone angelegt, {n_del} gelöscht, "
                 f"{len(old)} alte Einträge aus iTunes entfernt.")
        if dead:
            self.log(f"Hinweis: {dead} iTunes-Einträge zeigen auf fehlende Dateien (Ausrufezeichen in iTunes).")
        return {"umgestellt": n_pl, "angelegt": n_new_pl, "geloescht": n_del, "entfernt": len(old) - failed}

    # ---------- Hilfen: dauerhafte Kennung ----------
    def pid(self, t):
        """Dauerhafte Kennung eines Eintrags (bleibt gültig, auch wenn sich die Mediathek ändert)."""
        try:
            r = self.app.GetITObjectPersistentIDs(t)
            if isinstance(r, tuple) and len(r) >= 2:
                return (int(r[-2]), int(r[-1]))
        except Exception:
            pass
        try:
            return (int(self.app.ITObjectPersistentIDHigh(t)), int(self.app.ITObjectPersistentIDLow(t)))
        except Exception:
            return ("db", int(t.TrackDatabaseID))

    def by_pid(self, k):
        if k[0] == "db":
            return None
        try:
            return self.lib.Tracks.ItemByPersistentID(k[0], k[1])
        except Exception:
            return None

    # ---------- Dateien wurden verschoben: Einträge mitziehen ----------
    def snapshot(self, progress=None):
        """Vor dem Verschieben: Pfad -> dauerhafte Kennung aller Einträge merken."""
        snap = {}
        tracks = self.lib.Tracks
        n = tracks.Count
        for i in range(1, n + 1):
            try:
                t = tracks.Item(i)
                loc = self._loc(t)
                if loc:
                    snap[_key(loc)] = self.pid(t)
            except Exception:
                continue
            if progress and i % 200 == 0:
                progress(i, n)
        return snap

    def relocate(self, snap, moves, progress=None):
        """moves: {alter Pfad: neuer Pfad}. Stellt die Einträge um (Playlists bleiben unberührt) und
        lässt iTunes die geänderten Angaben (z. B. Interpret) neu aus der Datei lesen."""
        n = 0
        items = list(moves.items())
        for i, (old, new) in enumerate(items, 1):
            k = snap.get(_key(old))
            t = self.by_pid(k) if k else None
            if t is None:
                continue
            try:
                ft = self._cast(t, "IITFileOrCDTrack")
                ft.Location = str(new)
                try:
                    ft.UpdateInfoFromFile()
                except Exception:
                    pass
                n += 1
            except Exception as e:
                self.log(f"iTunes-Eintrag nicht umgestellt ({Path(old).name}): {e}")
            if progress and i % 20 == 0:
                progress(i, len(items))
        self.log(f"iTunes: {n} Einträge auf die neuen Speicherorte umgestellt.")
        return n

    # ---------- Leere Einträge („!“) bereinigen ----------
    def fix_dead(self, progress=None):
        """Einträge, deren Datei fehlt: in Playlists durch dieselbe Aufnahme ersetzen und dann entfernen.
        Gleich = gleicher Titel (ohne „(2)“), Länge ±2 s und ähnlicher Interpret (auch andere Schreibweise)."""
        import re
        from .artists import _compact, _lev, _tokens
        from .dedupe import norm

        def tkey(name):
            return norm(re.sub(r"\s*\(\d{1,2}\)\s*$", "", name or ""))

        def same_artist(a, b):
            ca, cb = _compact(a or ""), _compact(b or "")
            if ca == cb or _tokens(a or "") == _tokens(b or ""):
                return True
            if ca and cb and (ca in cb or cb in ca) and min(len(ca), len(cb)) >= 4:
                return True
            return bool(ca and cb) and _lev(ca, cb, 3) <= 3

        tracks = self.lib.Tracks
        live, dead = {}, []
        n = tracks.Count
        for i in range(1, n + 1):
            try:
                t = tracks.Item(i)
                if t.Kind != ITTrackKindFile:
                    continue
                loc = self._loc(t)
                info = (t.Name, t.Artist, t.Duration)
            except Exception:
                continue
            if loc and os.path.exists(loc):
                live.setdefault(tkey(info[0]), []).append((t, info))
            else:
                dead.append((t, info))
            if progress and i % 200 == 0:
                progress(i, n * 2)
        if not dead:
            self.log("iTunes: keine Einträge mit fehlender Datei.")
            return {"ersetzt": 0, "ohne_ersatz": 0, "playlists": 0, "liste": []}
        repl, no_match, dead_obj = {}, [], {}
        for t, (name, artist, dur) in dead:
            try:
                k = self.pid(t)
            except Exception:
                continue
            dead_obj[k] = t
            cands = [c for c, (_n, a, d) in live.get(tkey(name), [])
                     if abs((d or 0) - (dur or 0)) <= 2 and same_artist(artist, a)]
            if cands:
                repl[k] = cands[0]
            else:
                no_match.append(f"{artist} – {name}")
        # Playlists umstellen (Reihenfolge bleibt) – jede Playlist einzeln abgesichert
        n_pl = 0
        try:
            pls = self.user_playlists()
        except Exception as e:
            self.log(f"Playlists nicht lesbar ({e}) – leere Einträge werden trotzdem entfernt.")
            pls = []
        for pi, pl in enumerate(pls, 1):
            try:
                tr = pl.Tracks
                items = [tr.Item(i) for i in range(1, tr.Count + 1)]
                ids = [self.pid(t) for t in items]
                if not any(i in repl for i in ids):
                    continue
                new_order, seen = [], set()
                for t, i in zip(items, ids):
                    obj = repl.get(i, t)
                    k = self.pid(obj)
                    if k in seen:
                        continue
                    seen.add(k)
                    new_order.append(obj)
                for i in range(tr.Count, 0, -1):
                    tr.Item(i).Delete()
                for obj in new_order:
                    try:
                        pl.AddTrack(obj)
                    except Exception:
                        pass
                n_pl += 1
            except Exception as e:
                self.log(f"Playlist „{self._name(pl)}“ nicht angepasst: {e}")
            if progress:
                progress(n + int(n * pi / max(1, len(pls))), n * 2)
        removed = 0
        for k in repl:
            t = self.by_pid(k) or dead_obj.get(k)
            try:
                t.Delete()
                removed += 1
            except Exception:
                pass            # schon entfernt
        self.log(f"iTunes: {removed} leere Einträge entfernt, {n_pl} Playlists angepasst.")
        if no_match:
            self.log(f"{len(no_match)} leere Einträge ohne passende Datei (bleiben stehen), z. B.: "
                     + "; ".join(no_match[:5]))
        if progress:
            progress(1, 1)
        return {"ersetzt": removed, "ohne_ersatz": len(no_match), "playlists": n_pl, "liste": no_match}

    # ---------- Doppelte Titel in Playlists ----------
    def dedupe_playlists(self, progress=None):
        """Lässt in jeder Playlist jeden Titel nur einmal stehen (erste Position bleibt).
        Gleich = derselbe Eintrag oder gleicher Interpret + Titel (ohne „(2)“) + Länge ±2 s."""
        import re
        from .artists import _compact
        from .dedupe import norm

        def tkey(name):
            return norm(re.sub(r"\s*\(\d{1,2}\)\s*$", "", name or ""))

        pls = self.user_playlists()
        total = changed = 0
        for pi, pl in enumerate(pls, 1):
            name = self._name(pl)
            try:
                tr = pl.Tracks
                seen_ids, seen_keys, drop = set(), [], []
                for i in range(1, tr.Count + 1):
                    t = tr.Item(i)
                    k = self.pid(t)
                    sig = (_compact(t.Artist or ""), tkey(t.Name))
                    dur = t.Duration or 0
                    dup = k in seen_ids or any(s == sig and abs(d - dur) <= 2 for s, d in seen_keys)
                    if dup:
                        drop.append(i)
                    else:
                        seen_ids.add(k)
                        seen_keys.append((sig, dur))
                for i in reversed(drop):          # von hinten löschen, damit die Positionen stimmen
                    tr.Item(i).Delete()
                if drop:
                    changed += 1
                    total += len(drop)
                    self.log(f"Playlist „{name}“: {len(drop)} doppelte Titel entfernt.")
            except Exception as e:
                self.log(f"Playlist „{name}“ übersprungen: {e}")
            if progress:
                progress(pi, len(pls))
        self.log(f"Fertig: {total} doppelte Titel aus {changed} Playlists entfernt (nur aus den Playlists, "
                 "nicht aus der Mediathek).")
        return {"titel": total, "playlists": changed}

    def remove_files(self, paths, progress=None):
        """Entfernt die iTunes-Einträge dieser Dateien (die Dateien selbst bleiben unberührt).
        Erkannt am vollständigen Pfad – und zur Sicherheit auch an Dateiname + Album- und Interpreten-Ordner, falls iTunes
        den Pfad anders schreibt."""
        def tail(p):
            p = Path(str(p).replace("\\", "/"))
            return tuple(os.path.normcase(x) for x in (p.name, p.parent.name, p.parent.parent.name))
        keys = {_key(p) for p in paths}
        tails = {tail(p) for p in paths}
        if not keys:
            return 0
        tracks = self.lib.Tracks
        n = tracks.Count
        removed, hit = 0, set()
        for i in range(n, 0, -1):
            if progress and (n - i) % 200 == 0:
                progress(n - i, n)
            try:
                t = tracks.Item(i)
                if t.Kind != ITTrackKindFile:
                    continue
                loc = self._loc(t)
                if not loc:
                    continue
                tl = tail(loc)
                if _key(loc) in keys or tl in tails:
                    t.Delete()
                    removed += 1
                    hit.add(tl)
            except Exception as e:
                self.log(f"iTunes-Eintrag nicht entfernt: {e}")
        if progress:
            progress(n, n)
        missing = [p for p in paths if tail(p) not in hit]
        self.log(f"{removed} Einträge aus iTunes entfernt." + (
            f" {len(missing)} Dateien hatten keinen iTunes-Eintrag, z. B.: "
            + "; ".join(Path(p).name for p in missing[:5]) if missing else ""))
        return removed

    def remove_dead(self, progress=None):
        """Entfernt alle Einträge, deren Datei fehlt (nur aus iTunes und damit aus den Playlists).
        Gedacht für Reste, für die „Leere Einträge bereinigen“ keine passende Datei gefunden hat."""
        tracks = self.lib.Tracks
        n = tracks.Count
        removed, names = 0, []
        for i in range(n, 0, -1):
            if progress and (n - i) % 200 == 0:
                progress(n - i, n)
            try:
                t = tracks.Item(i)
                if t.Kind != ITTrackKindFile:
                    continue
                loc = self._loc(t)
                if loc and os.path.exists(loc):
                    continue
                names.append(f"{t.Artist} – {t.Name}")
                t.Delete()
                removed += 1
            except Exception as e:
                self.log(f"iTunes-Eintrag nicht entfernt: {e}")
        if progress:
            progress(n, n)
        self.log(f"iTunes: {removed} Einträge ohne Datei entfernt" + (": " + "; ".join(names[:20]) if names else "."))
        return removed

    # ---------- Playlists sichern / wiederherstellen ----------
    def export_playlists(self, out_dir: Path, progress=None):
        """Schreibt jede eigene Playlist als .m3u8 (mit Interpret/Titel/Länge, damit sie sich auch nach
        Umbenennungen wiederfinden lassen). Gibt [(Name, Anzahl Titel)] zurück."""
        from .tools import safe_name, unique_path
        out_dir.mkdir(parents=True, exist_ok=True)
        pls = self.user_playlists()
        done = []
        for i, pl in enumerate(pls, 1):
            name = self._name(pl)
            if name == "?":
                continue
            try:
                tr = pl.Tracks
                lines = ["#EXTM3U", f"#PLAYLIST:{name}"]
                for j in range(1, tr.Count + 1):
                    t = tr.Item(j)
                    try:
                        art, ti, dur = t.Artist or "", t.Name or "", int(t.Duration or 0)
                    except Exception:
                        art, ti, dur = "", "", 0
                    lines.append(f"#EXTINF:{dur},{art} - {ti}".replace("\n", " "))
                    lines.append(self._loc(t) or "#FEHLT")
                f = unique_path(out_dir / f"{safe_name(name)}.m3u8")
                f.write_text("\n".join(lines) + "\n", encoding="utf-8")
                done.append((name, (len(lines) - 2) // 2))
            except Exception as e:
                self.log(f"Playlist „{name}“ nicht gesichert: {e}")
            if progress:
                progress(i, len(pls))
        return done

    def _meta_index(self):
        """Pfad -> Track und (Interpret, Titel) -> [(Track, Länge)] aller vorhandenen Dateititel."""
        import re
        from .artists import _compact
        from .dedupe import norm
        by_loc, by_meta = {}, {}
        tracks = self.lib.Tracks
        for i in range(1, tracks.Count + 1):
            try:
                t = tracks.Item(i)
                if t.Kind != ITTrackKindFile:
                    continue
                loc = self._loc(t)
                if not loc or not os.path.exists(loc):
                    continue
                by_loc[_key(loc)] = t
                k = (_compact(t.Artist or ""), norm(re.sub(r"\s*\(\d{1,2}\)\s*$", "", t.Name or "")))
                by_meta.setdefault(k, []).append((t, int(t.Duration or 0)))
            except Exception:
                continue
        return by_loc, by_meta

    def restore_playlist(self, entries, name, mode, lib: Path, idx=None):
        """entries: [(Pfad, Interpret, Titel, Länge)]. mode: „ersetzen“ oder „kopie“.
        Gibt (gefunden, [nicht gefundene]) zurück."""
        import re
        from .artists import _compact
        from .dedupe import norm
        by_loc, by_meta = idx or self._meta_index()
        chain = load_chain(lib)
        objs, missing, seen = [], [], set()
        for path, art, ti, dur in entries:
            t = None
            if path:
                r = resolve_path(lib, path, chain) or path
                t = by_loc.get(_key(r)) or by_loc.get(_key(path))
            if t is None and ti:
                k = (_compact(art), norm(re.sub(r"\s*\(\d{1,2}\)\s*$", "", ti)))
                cands = [c for c, d in by_meta.get(k, []) if not dur or abs(d - dur) <= 3]
                t = cands[0] if cands else None
            if t is None:
                missing.append(f"{art} – {ti}" if ti else Path(path).stem if path else "?")
                continue
            try:
                k = self.pid(t)
            except Exception:
                missing.append(f"{art} – {ti}")
                continue
            if k in seen:
                continue
            seen.add(k)
            objs.append(t)
        if not objs:
            return 0, missing
        target = None
        if mode == "ersetzen":
            for pl in self.user_playlists():
                if self._name(pl).strip().lower() == name.strip().lower():
                    target = pl
                    break
        if target is not None:
            # Einträge einzeln entfernen; „verwaiste“ Einträge (iTunes: „The track has been deleted“)
            # dürfen den Vorgang nicht abbrechen – sonst bliebe die Playlist halb geleert
            # Einträge einzeln entfernen, die Liste dabei jedes Mal frisch holen. Klappt das nicht,
            # abbrechen, statt Titel doppelt anzufügen.
            for _ in range(10000):
                tr = target.Tracks
                n = tr.Count
                if n == 0:
                    break
                try:
                    tr.Item(n).Delete()
                except Exception as e:
                    raise RuntimeError(f"iTunes lässt die Playlist nicht leeren ({e}); sie wurde nicht weiter "
                                       f"verändert – noch {n} Einträge vorhanden") from e
        else:
            new_name = name if mode == "ersetzen" else f"{name} (wiederhergestellt)"
            target = self._cast(self.app.CreatePlaylist(new_name), "IITUserPlaylist")
        added = 0
        for o in objs:
            try:
                target.AddTrack(o)
                added += 1
            except Exception:
                missing.append(self._name(o))
        return added, missing

    # ---------- Dateien wurden außerhalb von iTunes geändert ----------
    @staticmethod
    def _ts(d):
        """iTunes-Datum (pywintypes) → Sekunden seit 1970."""
        try:
            if getattr(d, "tzinfo", None) is not None:
                return d.timestamp()
            return time.mktime(d.timetuple())
        except Exception:
            return None

    def refresh_changed(self, progress=None, only_count=False, tol=120):
        """Findet Einträge, deren Datei neuer ist als iTunes' „Geändert“-Datum (z. B. weil Cover/Songtexte
        außerhalb von iTunes eingetragen wurden) und lässt iTunes die Angaben neu aus der Datei lesen.
        Rückgabe: {geprueft, geaendert, aktualisiert, beispiele}"""
        tracks = self.lib.Tracks
        n = tracks.Count
        changed, ex = [], []
        for i in range(1, n + 1):
            if progress and i % 200 == 0:
                progress(i, n * (1 if only_count else 2))
            try:
                t = tracks.Item(i)
                if t.Kind != ITTrackKindFile:
                    continue
                loc = self._loc(t)
                if not loc or not os.path.exists(loc):
                    continue
                md = self._ts(t.ModificationDate)
                if md is None:
                    continue
                if os.path.getmtime(loc) > md + tol:
                    changed.append(self.pid(t))
                    if len(ex) < 8:
                        ex.append(f"{t.Artist} – {t.Name}")
            except Exception:
                continue
        res = {"geprueft": n, "geaendert": len(changed), "aktualisiert": 0, "beispiele": ex}
        self.log(f"iTunes: {len(changed)} von {n} Titeln wurden außerhalb von iTunes geändert"
                 + (f" (z. B. {'; '.join(ex[:4])})." if ex else "."))
        if only_count or not changed:
            return res
        done = 0
        for j, k in enumerate(changed, 1):
            t = self.by_pid(k)
            if t is not None:
                try:
                    self._cast(t, "IITFileOrCDTrack").UpdateInfoFromFile()
                    done += 1
                except Exception as e:
                    self.log(f"Nicht neu eingelesen ({t.Name}): {e}")
            if progress and j % 20 == 0:
                progress(n + int(n * j / len(changed)), n * 2)
        res["aktualisiert"] = done
        self.log(f"iTunes: {done} Titel neu aus der Datei eingelesen.")
        return res
