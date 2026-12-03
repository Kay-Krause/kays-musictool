"""Gemeinsame Kleinigkeiten für die Oberfläche."""
import os
import subprocess
from pathlib import Path

from .tools import IS_WIN

BLUE = "#1F4E79"
GREEN = "#1b7f3b"
ORANGE = "#b45309"


def open_folder(p):
    p = Path(p)
    p.mkdir(parents=True, exist_ok=True)
    if IS_WIN:
        os.startfile(str(p))
    else:
        subprocess.Popen(["xdg-open", str(p)])


def open_file(p):
    """Datei mit dem Standardprogramm öffnen (z. B. PDF)."""
    if IS_WIN:
        os.startfile(str(p))
    else:
        subprocess.Popen(["xdg-open", str(p)])


def open_url(url):
    import webbrowser
    webbrowser.open(url)


def fmt_t(s):
    s = max(0.0, float(s))
    return f"{int(s // 60)}:{s % 60:04.1f}"


def parse_t(txt):
    txt = txt.strip().replace(",", ".")
    if ":" in txt:
        m, s = txt.split(":", 1)
        return int(m) * 60 + float(s)
    return float(txt)


def fmt_size(b):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if b < 1024 or unit == "TB":
            return f"{b:.0f} {unit}" if unit in ("B", "KB") else f"{b:.1f} {unit}".replace(".", ",")
        b /= 1024


def progress_row(parent, app):
    """Fortschrittsbalken mit Prozent- und Zeitanzeige für Unterfenster (spiegelt den Fortschritt des Hauptfensters)."""
    import tkinter.ttk as ttk
    fr = ttk.Frame(parent)
    fr.bar = ttk.Progressbar(fr, mode="determinate")
    fr.bar.pack(side="left", fill="x", expand=True)
    fr.lbl = ttk.Label(fr, text="", width=30, anchor="e", font=("Segoe UI", 10, "bold"))
    fr.lbl.pack(side="right", padx=(10, 0))
    app.pb_views.append(fr)
    return fr
