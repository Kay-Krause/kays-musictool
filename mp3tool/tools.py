"""Hilfsfunktionen: externe Programme finden, Einstellungen, Pfade."""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
IS_WIN = sys.platform.startswith("win")
AUDIO_EXT = {".mp3", ".m4a", ".aac", ".wav", ".aif", ".aiff", ".flac"}
OLD_SETTINGS_FILE = APP_DIR / "einstellungen.json"     # bis 1.12: im Programmordner


def _settings_dir() -> Path:
    """Einstellungen gehören in den Benutzerordner (Programmordner ist ab 1.13 schreibgeschützt)."""
    if IS_WIN and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / "KaysMusicTool"
    return Path.home() / ".kays-musictool"


def _old_settings_files():
    """Frühere Orte der Einstellungen (bis 1.12 Programmordner, 1.13 „iPhone Music Tool“)."""
    olds = []
    if IS_WIN and os.environ.get("APPDATA"):
        olds.append(Path(os.environ["APPDATA"]) / "iPhone Music Tool" / "einstellungen.json")
    olds.append(Path.home() / ".iphone-music-tool" / "einstellungen.json")
    olds.append(APP_DIR / "einstellungen.json")
    return olds


SETTINGS_FILE = _settings_dir() / "einstellungen.json"

# Unter Windows kein Konsolenfenster für ffmpeg/fpcalc aufpoppen lassen
NO_WINDOW = 0x08000000 if IS_WIN else 0


def find_exe(name: str):
    exe = name + (".exe" if IS_WIN else "")
    candidates = [APP_DIR / "tools" / exe]
    p = shutil.which(name)
    if p:
        candidates.insert(0, Path(p))
    if IS_WIN:
        la = os.environ.get("LOCALAPPDATA", "")
        candidates.append(Path(la) / "Microsoft" / "WinGet" / "Links" / exe)
        pkgs = Path(la) / "Microsoft" / "WinGet" / "Packages"
        if pkgs.is_dir():
            candidates += list(pkgs.glob(f"Gyan.FFmpeg*/**/bin/{exe}"))
    for c in candidates:
        if c and Path(c).is_file():
            return str(c)
    return None


def make_writable(path) -> bool:
    """Entfernt den Schreibschutz einer Datei (z. B. von CD/Stick/Download mitkopiert). True, wenn er gesetzt war."""
    import stat
    try:
        mode = os.stat(path).st_mode
        if not mode & stat.S_IWRITE:
            os.chmod(path, mode | stat.S_IWRITE)
            return True
    except OSError:
        pass
    return False


def why_locked(e: Exception) -> str:
    """Verständliche Erklärung für „Zugriff verweigert“."""
    if isinstance(e, PermissionError):
        return ("Zugriff verweigert – die Datei ist vermutlich gerade in einem anderen Programm geöffnet "
                "(z. B. spielt iTunes sie ab) oder Windows blockiert das Schreiben in diesen Ordner")
    return str(e)


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, creationflags=NO_WINDOW, **kw)


def default_settings():
    music = Path.home() / "Music"
    return {
        "bibliothek": str(music / "MusikBibliothek"),
        "amazon_ordner": str(music / "Amazon Music"),
        "klingelton_ordner": str(music / "Klingeltöne"),
        "kontakt_email": "",
    }


def load_settings():
    s = default_settings()
    if not SETTINGS_FILE.exists():
        for old in _old_settings_files():
            if old.exists():
                try:          # alte Einstellungen einmalig übernehmen
                    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(old, SETTINGS_FILE)
                except OSError:
                    pass
                break
    try:
        s.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return s


def save_settings(s):
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(s, indent=2, ensure_ascii=False), encoding="utf-8")


_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def safe_name(s: str, maxlen: int = 80) -> str:
    s = _BAD.sub("_", (s or "").strip())
    s = re.sub(r"\s+", " ", s).strip(" .")
    if not s:
        s = "Unbekannt"
    if s.upper() in _RESERVED:
        s = "_" + s
    return s[:maxlen].rstrip(" .")


def unique_path(p: Path) -> Path:
    if not p.exists():
        return p
    i = 2
    while True:
        q = p.with_name(f"{p.stem} ({i}){p.suffix}")
        if not q.exists():
            return q
        i += 1


def _is_link(path) -> bool:
    try:
        if os.path.islink(path):
            return True
        isj = getattr(os.path, "isjunction", None)      # Python 3.12+
        return bool(isj and isj(path))
    except OSError:
        return True


def iter_audio(root: Path, skip_dirs=("_Dubletten_Papierkorb",)):
    """Alle Musikdateien unter root – ohne Verknüpfungen zu folgen und jede Datei nur einmal."""
    seen = set()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames
                       if d not in skip_dirs and not d.startswith(".") and not _is_link(os.path.join(dirpath, d))]
        for f in filenames:
            if f.startswith("._"):          # macOS-Begleitdateien („AppleDouble“) – keine Musik
                continue
            if Path(f).suffix.lower() in AUDIO_EXT:
                p = Path(dirpath) / f
                try:
                    st = p.stat()
                    ident = (st.st_dev, st.st_ino) if st.st_ino else os.path.normcase(os.path.realpath(p))
                except OSError:
                    continue
                if ident in seen:
                    continue
                seen.add(ident)
                yield p


# Anwendungsschlüssel für AcoustID: gehört zur App und wird mit ihr ausgeliefert
# (https://acoustid.org/webservice). Der persönliche Benutzerschlüssel kommt vom Nutzer.
ACOUSTID_APP_KEY = "NHdJa7VthY"   # Anwendungsschlüssel von Kay Krause (darf mit der App verteilt werden)


def acoustid_app_key(s):
    return ACOUSTID_APP_KEY or (s.get("acoustid_key") or "").strip()
