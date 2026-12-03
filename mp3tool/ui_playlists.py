"""Fenster „Playlists sichern / wiederherstellen“."""
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from . import playlists
from .tools import IS_WIN
from .ui_common import BLUE, GREEN, ORANGE, open_folder, progress_row


class PlaylistWindow(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.backups, self.files = [], []
        self.title("Playlists sichern / wiederherstellen – Kay's MusicTool")
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{min(1000, sw - 60)}x{min(700, sh - 110)}+60+30")
        self.transient(app)
        f = ttk.Frame(self, padding=(16, 12))
        f.pack(fill="both", expand=True)

        bottom = ttk.Frame(f)
        bottom.pack(side="bottom", fill="x")
        opt = ttk.LabelFrame(bottom, text=" Wiederherstellen ", padding=10)
        opt.pack(fill="x", pady=(8, 0))
        self.v_mode = tk.StringVar(value="ersetzen")
        ttk.Radiobutton(opt, variable=self.v_mode, value="ersetzen", text="Vorhandene Playlist mit gleichem "
                        "Namen ersetzen (fehlt sie, wird sie neu angelegt)").pack(anchor="w")
        ttk.Radiobutton(opt, variable=self.v_mode, value="kopie", text="Zusätzlich als Kopie anlegen "
                        "(„Name (wiederhergestellt)“) – die vorhandene bleibt unverändert").pack(anchor="w")
        row = ttk.Frame(opt)
        row.pack(fill="x", pady=(8, 0))
        ttk.Button(row, text="↺ Angehakte Playlists wiederherstellen", style="Big.TButton",
                   command=self.run_restore).pack(side="left")
        progress_row(bottom, app).pack(fill="x", pady=(8, 0))
        self.status = ttk.Label(bottom, text="", style="Result.TLabel", wraplength=960, justify="left")
        self.status.pack(anchor="w", pady=(6, 0))

        ttk.Label(f, text="🎶 Playlists sichern / wiederherstellen", style="H1.TLabel").pack(anchor="w")
        ttk.Label(f, wraplength=960, justify="left", text=(
            "Bevor die App etwas an iTunes ändert, sichert sie alle Playlists automatisch als Dateien "
            "(die letzten 15 Sicherungen bleiben). Hier kannst du zusätzlich von Hand sichern und einzelne "
            "Playlists zurückholen – auch die Playlists, die in Schritt 1 vom iPhone gelesen wurden. "
            "Titel werden über den Speicherort und notfalls über Interpret, Titel und Länge wiedergefunden."
        )).pack(anchor="w", pady=(4, 8))
        top = ttk.Frame(f)
        top.pack(fill="x")
        ttk.Button(top, text="💾 Playlists jetzt sichern", style="Big.TButton", command=self.run_backup
                   ).pack(side="left")
        ttk.Button(top, text="Ordner öffnen", command=self.open_dir).pack(side="left", padx=8)

        pane = ttk.Frame(f)
        pane.pack(fill="both", expand=True, pady=(10, 0))
        pane.columnconfigure(0, weight=2)
        pane.columnconfigure(1, weight=3)
        pane.rowconfigure(1, weight=1)
        ttk.Label(pane, text="① Sicherung wählen", font=("Arial", 10, "bold")).grid(row=0, column=0, sticky="w")
        ttk.Label(pane, text="② Playlists anhaken (Doppelklick)", font=("Arial", 10, "bold")).grid(
            row=0, column=1, sticky="w", padx=(10, 0))
        self.bk = ttk.Treeview(pane, columns=("datum", "art", "n"), show="headings", height=10, selectmode="browse")
        for c, t, w in (("datum", "Datum", 170), ("art", "Art", 190), ("n", "Playlists", 70)):
            self.bk.heading(c, text=t)
            self.bk.column(c, width=w, stretch=c == "art")
        self.bk.grid(row=1, column=0, sticky="nsew")
        self.bk.bind("<<TreeviewSelect>>", self.show_files)
        right = ttk.Frame(pane)
        right.grid(row=1, column=1, sticky="nsew", padx=(10, 0))
        self.pl = ttk.Treeview(right, columns=("an", "name", "n"), show="headings", height=10)
        for c, t, w in (("an", "", 36), ("name", "Playlist", 300), ("n", "Titel", 70)):
            self.pl.heading(c, text=t)
            self.pl.column(c, width=w, stretch=c == "name")
        sb = ttk.Scrollbar(right, orient="vertical", command=self.pl.yview)
        self.pl.configure(yscrollcommand=sb.set)
        self.pl.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.pl.bind("<Double-1>", self.toggle)
        r2 = ttk.Frame(pane)
        r2.grid(row=2, column=1, sticky="w", padx=(10, 0), pady=(4, 0))
        ttk.Button(r2, text="alle anhaken", command=lambda: self.set_all(True)).pack(side="left")
        ttk.Button(r2, text="keine", command=lambda: self.set_all(False)).pack(side="left", padx=6)
        self.load()

    # ---------- Liste ----------
    def load(self):
        self.backups = playlists.list_backups(Path(self.app.s["bibliothek"]))
        self.bk.delete(*self.bk.get_children())
        for i, b in enumerate(self.backups):
            self.bk.insert("", "end", iid=str(i), values=(b["datum"], b["art"], len(b["dateien"])))
        self.pl.delete(*self.pl.get_children())
        if self.backups:
            self.bk.selection_set("0")
        else:
            self.status.configure(foreground=BLUE, text="Noch keine Sicherung vorhanden – „Playlists jetzt "
                                                        "sichern“ legt die erste an.")

    def show_files(self, _e=None):
        sel = self.bk.selection()
        self.pl.delete(*self.pl.get_children())
        if not sel:
            return
        self.files = self.backups[int(sel[0])]["dateien"]
        for i, fp in enumerate(self.files):
            try:
                name, entries = playlists.read_m3u(fp)
            except OSError:
                continue
            self.pl.insert("", "end", iid=str(i), values=("☐", name, len(entries)))

    def toggle(self, _e=None):
        for iid in self.pl.selection():
            v = list(self.pl.item(iid, "values"))
            v[0] = "☐" if v[0] == "☑" else "☑"
            self.pl.item(iid, values=v)

    def set_all(self, on):
        for iid in self.pl.get_children():
            v = list(self.pl.item(iid, "values"))
            v[0] = "☑" if on else "☐"
            self.pl.item(iid, values=v)

    def open_dir(self):
        d = Path(self.app.s["bibliothek"]) / playlists.BACKUP_DIR
        d.mkdir(parents=True, exist_ok=True)
        open_folder(d)

    # ---------- Aktionen ----------
    def _need_win(self):
        if not IS_WIN:
            messagebox.showinfo("Nur Windows", "Diese Funktion gibt es nur unter Windows mit iTunes.", parent=self)
            return False
        return True

    def run_backup(self):
        if not self._need_win():
            return
        lib = Path(self.app.s["bibliothek"])

        def done(r):
            if r is None or not self.winfo_exists():
                return
            d, lst = r
            self.load()
            self.status.configure(foreground=GREEN if lst else ORANGE,
                                  text=f"✓ {len(lst)} Playlists gesichert." if lst else
                                  "Keine Playlists gefunden.")
        self.app.task(lambda: playlists.backup_playlists(lib, self.app.log, False, self.app.progress), done)

    def run_restore(self):
        if not self._need_win():
            return
        files = [self.files[int(i)] for i in self.pl.get_children() if self.pl.item(i, "values")[0] == "☑"]
        if not files:
            messagebox.showinfo("Nichts angehakt", "Bitte links eine Sicherung wählen und rechts Playlists "
                                "anhaken (Doppelklick).", parent=self)
            return
        mode = self.v_mode.get()
        names = [self.pl.item(i, "values")[1] for i in self.pl.get_children()
                 if self.pl.item(i, "values")[0] == "☑"]
        txt = ", ".join(names[:8]) + (" …" if len(names) > 8 else "")
        if not messagebox.askyesno("Wiederherstellen?", (
                f"{len(files)} Playlists wiederherstellen:\n{txt}\n\n"
                + ("Gleichnamige Playlists in iTunes werden dabei ersetzt. " if mode == "ersetzen" else
                   "Sie werden als „… (wiederhergestellt)“ zusätzlich angelegt. ")
                + "Vorher werden die iTunes-Mediathek und der jetzige Stand der Playlists gesichert. "
                  "iTunes wird dafür geöffnet – bitte währenddessen nichts anklicken."), parent=self):
            return
        lib = Path(self.app.s["bibliothek"])

        def done(res):
            if res is None or not self.winfo_exists():
                return
            ok = sum(1 for _n, k, _m in res if k > 0)
            err = [n for n, k, _m in res if k < 0]
            miss = sum(m for _n, _k, m in res)
            self.load()
            txt = f"{'✓' if not err else '⚠'} {ok} von {len(res)} Playlists wiederhergestellt"
            if miss:
                txt += f", {miss} Titel nicht gefunden"
            if err:
                txt += f". Fehler bei: {', '.join(err[:6])}{' …' if len(err) > 6 else ''}"
            txt += " (Details im Hauptfenster)." if (miss or err) else ". Danach das iPhone synchronisieren."
            self.status.configure(foreground=ORANGE if (miss or err) else GREEN, text=txt)
        self.app.task(lambda: playlists.restore(lib, files, mode, self.app.log, self.app.progress), done)
