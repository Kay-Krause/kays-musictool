"""Zwischenspeicher: Ergebnisse je Datei merken, solange sie sich nicht ändert
(gleiche Größe und gleiches Änderungsdatum). Spart bei Wiederholungen fast die ganze Zeit."""
import json
import os
import sqlite3
import threading
import time
from pathlib import Path

_lock = threading.Lock()
_conns = {}


def _db(lib: Path):
    key = os.path.normcase(str(Path(lib).resolve()))
    with _lock:
        con = _conns.get(key)
        if con is None:
            Path(lib).mkdir(parents=True, exist_ok=True)
            con = sqlite3.connect(str(Path(lib) / ".cache.sqlite"), check_same_thread=False, timeout=30)
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("CREATE TABLE IF NOT EXISTS c (kind TEXT, path TEXT, sig TEXT, val TEXT, "
                        "ts REAL, PRIMARY KEY(kind, path))")
            _conns[key] = con
        return con


def sig(path) -> str:
    try:
        st = os.stat(path)
        return f"{st.st_size}:{int(st.st_mtime)}"
    except OSError:
        return ""


def get(lib, kind, path):
    s = sig(path)
    if not s:
        return None
    con = _db(lib)
    with _lock:
        row = con.execute("SELECT sig, val, ts FROM c WHERE kind=? AND path=?",
                          (kind, os.path.normcase(str(path)))).fetchone()
    if row and row[0] == s:
        return json.loads(row[1])
    return None


def get_with_age(lib, kind, path):
    """Wie get, liefert zusätzlich das Alter in Tagen."""
    s = sig(path)
    con = _db(lib)
    with _lock:
        row = con.execute("SELECT sig, val, ts FROM c WHERE kind=? AND path=?",
                          (kind, os.path.normcase(str(path)))).fetchone()
    if row and row[0] == s:
        return json.loads(row[1]), (time.time() - row[2]) / 86400
    return None, None


def put(lib, kind, path, value):
    s = sig(path)
    if not s:
        return
    con = _db(lib)
    with _lock:
        con.execute("INSERT OR REPLACE INTO c VALUES (?,?,?,?,?)",
                    (kind, os.path.normcase(str(path)), s, json.dumps(value), time.time()))
        con.commit()


class RateLimit:
    """Höchstens `per_sec` Aufrufe pro Sekunde – auch wenn mehrere Threads gleichzeitig fragen."""

    def __init__(self, per_sec):
        self.interval = self.base = 1.0 / per_sec
        self.next = 0.0
        self.lock = threading.Lock()

    def success(self):
        """Nach erfolgreichen Anfragen langsam wieder zum Normaltempo zurückkehren."""
        with self.lock:
            self.interval = max(self.base, self.interval * 0.98)

    def penalize(self, seconds, slower=0.75, min_per_sec=0.33):
        """Nach „zu viele Anfragen“: Pause einlegen und dauerhaft langsamer werden."""
        with self.lock:
            self.next = max(self.next, time.monotonic() + seconds)
            self.interval = min(1.0 / min_per_sec, self.interval / slower)

    def wait(self):
        with self.lock:
            now = time.monotonic()
            t = max(now, self.next)
            self.next = t + self.interval
        if t > now:
            time.sleep(t - now)
