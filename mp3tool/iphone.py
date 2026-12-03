"""Musik vom iPhone auf den PC sichern (über USB, Open Source: pymobiledevice3).

Voraussetzung unter Windows: iTunes ist installiert (bringt den Apple-USB-Treiber
"Apple Mobile Device Service" mit). Das iPhone muss entsperrt sein und dem PC
vertrauen ("Diesem Computer vertrauen?" -> Vertrauen).

Gelesen wird nur. Auf dem iPhone wird nichts verändert.
"""
import asyncio
import json
import shutil
import sqlite3
from pathlib import Path

from .library import load_chain, read_info, resolve_path, same_file, target_path
from .tools import AUDIO_EXT, safe_name, unique_path

MUSIC_ROOT = "iTunes_Control/Music"
MANIFEST = ".iphone_import.json"
DB_DIR = "iTunes_Control/iTunes"
DB_NAME = "MediaLibrary.sqlitedb"
PLAYLIST_DIR = "_Playlists_vom_iPhone"


class IPhoneError(Exception):
    pass


def _friendly(exc: Exception) -> str:
    name = type(exc).__name__
    if name in ("NoDeviceConnectedError", "DeviceNotFoundError", "ConnectionFailedError"):
        return "Kein iPhone gefunden. Bitte per USB-Kabel anschließen und entsperren."
    if name in ("PairingDialogResponsePendingError", "NotPairedError", "PasswordRequiredError"):
        return "Bitte auf dem iPhone „Diesem Computer vertrauen“ bestätigen und erneut starten."
    if name == "UserDeniedPairingError":
        return "Die Verbindung wurde auf dem iPhone abgelehnt. iPhone ab- und wieder anstecken und „Vertrauen“ wählen."
    if name in ("MuxException", "ConnectionRefusedError", "ConnectionFailedToUsbmuxdError"):
        return "Der Apple-USB-Dienst antwortet nicht. Ist iTunes installiert? Ggf. PC neu starten."
    return f"{name}: {exc}"


async def _backup(lib: Path, log, progress, stop, ringtone_dir=None):
    from pymobiledevice3.lockdown import create_using_usbmux
    from pymobiledevice3.services.afc import AfcService

    ld = await create_using_usbmux()
    try:
        try:
            log(f"Verbunden: {ld.display_name} (iOS {ld.product_version})")
        except Exception:
            pass
        async with AfcService(lockdown=ld) as afc:
            try:
                folders = sorted(f for f in await afc.listdir(MUSIC_ROOT) if f.upper().startswith("F"))
            except Exception:
                raise IPhoneError("Auf dem iPhone wurde keine per iTunes übertragene Musik gefunden.")
            files = []
            for f in folders:
                for n in await afc.listdir(f"{MUSIC_ROOT}/{f}"):
                    if Path(n).suffix.lower() in AUDIO_EXT:
                        files.append(f"{MUSIC_ROOT}/{f}/{n}")
            log(f"{len(files)} Musikdateien auf dem iPhone gefunden.")

            lib.mkdir(parents=True, exist_ok=True)
            man_path = lib / MANIFEST
            try:
                manifest = json.loads(man_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                manifest = {}
            tmp_dir = lib / ".tmp_iphone"
            tmp_dir.mkdir(exist_ok=True)
            n_new = n_skip = n_err = 0
            chain = load_chain(lib)          # einmal laden, nicht pro Datei
            for i, dev_path in enumerate(files, 1):
                if stop():
                    log("Abgebrochen. Beim nächsten Start geht es an dieser Stelle weiter.")
                    break
                try:
                    st = await afc.stat(dev_path)
                    size = int(st.get("st_size", 0))
                    known = manifest.get(dev_path)
                    if known and known.get("size") == size and resolve_path(lib, known["local"], chain):
                        n_skip += 1
                    else:
                        data = await afc.get_file_contents(dev_path)
                        tmp = tmp_dir / Path(dev_path).name
                        tmp.write_bytes(data)
                        ti = read_info(tmp)
                        dst = target_path(lib, ti)
                        if dst.exists() and same_file(tmp, dst):
                            tmp.unlink()
                            n_skip += 1
                        else:
                            dst = unique_path(dst)
                            dst.parent.mkdir(parents=True, exist_ok=True)
                            shutil.move(str(tmp), str(dst))
                            n_new += 1
                        manifest[dev_path] = {"size": size, "local": str(dst)}
                        if i % 25 == 0:
                            man_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
                except Exception as e:  # einzelne Datei überspringen, Rest weiter
                    n_err += 1
                    log(f"Fehler bei {dev_path}: {e}")
                progress(i, len(files))
            man_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            shutil.rmtree(tmp_dir, ignore_errors=True)
            log(f"Musik: {n_new} neu gesichert, {n_skip} schon vorhanden, {n_err} Fehler.")
            n_pl = 0
            if not stop():
                log("Musik fertig kopiert – Playlists werden gelesen …")
                try:
                    n_pl = await _playlists(afc, lib, manifest, log)
                except Exception as e:
                    log(f"Playlists konnten nicht gelesen werden: {type(e).__name__}: {e}")
            n_rt = 0
            if ringtone_dir and not stop():
                try:
                    n_rt = await _ringtones(afc, Path(ringtone_dir), log)
                except Exception as e:
                    log(f"Klingeltöne konnten nicht gelesen werden: {e}")
            return {"neu": n_new, "vorhanden": n_skip, "fehler": n_err, "playlists": n_pl,
                    "toene": n_rt, "abgebrochen": stop()}
    finally:
        try:
            r = ld.close()
            if asyncio.iscoroutine(r):
                await r
        except Exception:
            pass


async def _playlists(afc, lib: Path, manifest: dict, log) -> int:
    """Liest die Playlists aus der Musik-Datenbank des iPhones und speichert sie als .m3u8."""
    work = lib / ".iphone_db"
    work.mkdir(exist_ok=True)
    for suffix in ("", "-wal", "-shm"):
        try:
            data = await afc.get_file_contents(f"{DB_DIR}/{DB_NAME}{suffix}")
            (work / f"{DB_NAME}{suffix}").write_bytes(data)
        except Exception:
            if suffix == "":
                raise IPhoneError("Musik-Datenbank des iPhones nicht gefunden.")
    con = sqlite3.connect(str(work / DB_NAME))
    try:
        return _read_playlists(con, lib, manifest, log, work)
    finally:
        con.close()


def _cols(con, table):
    return [r[1] for r in con.execute(f'PRAGMA table_info("{table}")')]


def _read_playlists(con, lib, manifest, log, work) -> int:
    tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    schema_txt = "\n".join(f"{t}: {', '.join(_cols(con, t))}" for t in tables)
    (work / "schema.txt").write_text(schema_txt, encoding="utf-8")

    def need(cond, what):
        if not cond:
            raise IPhoneError(f"Unbekannter Aufbau der iPhone-Datenbank ({what}). "
                              f"Bitte die Datei {work / 'schema.txt'} an Claude schicken.")

    need("container" in tables, "container")
    ccols = _cols(con, "container")
    name_col = next((c for c in ("name", "title") if c in ccols), None)
    need(name_col and "container_pid" in ccols, "container-Spalten")
    it_table = next((t for t in ("container_item", "container_items") if t in tables), None)
    need(it_table, "container_item")
    icols = _cols(con, it_table)
    pos_col = next((c for c in ("position", "position_uuid") if c in icols), None)
    need("container_pid" in icols and "item_pid" in icols, "container_item-Spalten")

    # Dateiname je Titel (item_extra.location), Ordner optional über base_location
    need("item_extra" in tables and "location" in _cols(con, "item_extra"), "item_extra.location")
    loc_of = {pid: loc for pid, loc in con.execute("SELECT item_pid, location FROM item_extra") if loc}
    folder_of = {}
    try:
        bcols = _cols(con, "base_location")
        pcol = next(c for c in ("path", "location") if c in bcols)
        bases = dict(con.execute(f'SELECT base_location_id, "{pcol}" FROM base_location'))
        for pid, bid in con.execute("SELECT item_pid, base_location_id FROM item"):
            if bid in bases and bases[bid]:
                folder_of[pid] = str(bases[bid]).strip("/")
    except Exception:
        pass

    chain = load_chain(lib)              # einmal laden, nicht pro Playlist-Eintrag
    by_name = {}
    for dev_path, info in manifest.items():
        by_name.setdefault(Path(dev_path).name.upper(), []).append((dev_path, info["local"]))

    def local_for(pid):
        loc = loc_of.get(pid)
        if not loc:
            return None
        if pid in folder_of:
            hit = manifest.get(f"{folder_of[pid]}/{loc}")
            if hit:
                return resolve_path(lib, hit["local"], chain)
        cands = by_name.get(Path(loc).name.upper(), [])
        if len(cands) == 1:
            return resolve_path(lib, cands[0][1], chain)
        return None

    where = []
    if "distinguished_kind" in ccols:
        where.append("COALESCE(distinguished_kind,0)=0")
    if "is_hidden" in ccols:
        where.append("COALESCE(is_hidden,0)=0")
    sql = f'SELECT container_pid, "{name_col}" FROM container' + (" WHERE " + " AND ".join(where) if where else "")
    out_dir = lib / PLAYLIST_DIR
    out_dir.mkdir(exist_ok=True)
    n = 0
    for cpid, name in con.execute(sql).fetchall():
        if not name:
            continue
        order = f' ORDER BY "{pos_col}"' if pos_col else ""
        pids = [r[0] for r in con.execute(f'SELECT item_pid FROM "{it_table}" WHERE container_pid=?{order}', (cpid,))]
        if not pids:
            continue
        if len(loc_of) > 50 and len(pids) >= 0.95 * len(loc_of):
            log(f"„{name}“ enthält praktisch die ganze Mediathek – wird nicht als Playlist übernommen.")
            continue
        paths = [p for p in (local_for(pid) for pid in pids) if p]
        missing = len(pids) - len(paths)
        lines = ["#EXTM3U", f"#PLAYLIST:{name}"] + [str(p) for p in paths]
        (out_dir / f"{safe_name(name)}.m3u8").write_text("\n".join(lines) + "\n", encoding="utf-8")
        n += 1
        log(f"Playlist „{name}“: {len(paths)} Titel" + (f" ({missing} nicht zuordenbar)" if missing else ""))
    log(f"{n} Playlists vom iPhone gespeichert (Ordner {PLAYLIST_DIR}).")
    return n


RINGTONE_DIR = "iTunes_Control/Ringtones"
RINGTONE_PLIST = "iTunes_Control/iTunes/Ringtones.plist"


async def _ringtones(afc, dest: Path, log) -> int:
    """Kopiert die per iTunes übertragenen Klingeltöne (.m4r) vom iPhone – mit ihren echten Namen."""
    import plistlib
    try:
        files = [f for f in await afc.listdir(RINGTONE_DIR) if f.lower().endswith(".m4r")]
    except Exception:
        log("Auf dem iPhone wurden keine übertragenen Klingeltöne gefunden.")
        return 0
    names = {}
    try:
        pl = plistlib.loads(await afc.get_file_contents(RINGTONE_PLIST))
        for fname, info in (pl.get("Ringtones") or {}).items():
            if isinstance(info, dict) and info.get("Name"):
                names[fname.upper()] = info["Name"]
    except Exception:
        log("Namensliste der Klingeltöne nicht lesbar – Dateien behalten ihre Kurznamen.")
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    n = 0
    for f in files:
        try:
            data = await afc.get_file_contents(f"{RINGTONE_DIR}/{f}")
            name = safe_name(names.get(f.upper(), Path(f).stem))
            target = dest / f"{name}.m4r"
            if target.exists() and target.stat().st_size == len(data):
                continue
            unique_path(target).write_bytes(data)
            n += 1
        except Exception as e:
            log(f"Klingelton {f} nicht kopierbar: {e}")
    log(f"{n} Klingeltöne vom iPhone gesichert nach {dest}.")
    return n


async def _ringtone_job(dest, log):
    from pymobiledevice3.lockdown import create_using_usbmux
    from pymobiledevice3.services.afc import AfcService
    ld = await create_using_usbmux()
    try:
        async with AfcService(lockdown=ld) as afc:
            return await _ringtones(afc, Path(dest), log)
    finally:
        try:
            r = ld.close()
            if asyncio.iscoroutine(r):
                await r
        except Exception:
            pass


def backup_ringtones(dest, log):
    try:
        return asyncio.run(_ringtone_job(dest, log))
    except Exception as e:
        log(_friendly(e))
        return None


def device_status():
    """Kurzer Verbindungsstatus für die Anzeige: (verbunden, Text)."""
    async def _check():
        from pymobiledevice3.usbmux import list_devices
        devs = [d for d in await list_devices() if str(getattr(d, "connection_type", "USB")).upper() == "USB"]
        if not devs:
            return False, "Kein iPhone verbunden – bitte per USB-Kabel anschließen und entsperren."
        return True, "iPhone verbunden ✓"
    try:
        return asyncio.run(_check())
    except Exception as e:
        if type(e).__name__ in ("ConnectionFailedToUsbmuxdError", "MuxException", "ConnectionRefusedError",
                                "FileNotFoundError"):
            return False, "Apple-USB-Dienst nicht erreichbar – ist iTunes installiert?"
        return False, "iPhone-Status unbekannt."


def backup_iphone(lib: Path, log, progress, stop=lambda: False, ringtone_dir=None):
    try:
        return asyncio.run(_backup(Path(lib), log, progress, stop, ringtone_dir))
    except IPhoneError as e:
        log(str(e))
        return {"fehlermeldung": str(e)}
    except Exception as e:
        log(_friendly(e))
        return {"fehlermeldung": _friendly(e)}
