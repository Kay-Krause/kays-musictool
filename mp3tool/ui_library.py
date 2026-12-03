"""Fenster „Bibliothek“: Übersicht und „Dateien prüfen“."""
import os
import subprocess
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from . import libcheck
from .tools import IS_WIN
from .ui_common import BLUE, GREEN, ORANGE, fmt_size, open_folder, progress_row


def show_in_folder(path):
    p = Path(path)
    if IS_WIN and p.exists():
        subprocess.Popen(["explorer", "/select,", str(p)])
    else:
        open_folder(p.parent)


def play(path):
    if IS_WIN:
        os.startfile(str(path))
    else:
        subprocess.Popen(["xdg-open", str(path)])


def fmt_long(sec):
    h = int(sec // 3600)
    d, h = divmod(h, 24)
    m = int(sec % 3600 // 60)
    return (f"{d} Tage {h} Std." if d else f"{h} Std. {m} Min.")


LISTS = [("ohne_cover", "Ohne Cover"), ("ohne_songtext", "Ohne Songtext"),
         ("ohne_titel", "Ohne Titel-Angabe (nur Dateiname)"), ("ohne_interpret", "Ohne Interpret"),
         ("niedrige_qualitaet", f"Unter {libcheck.LOW_BITRATE} kbit/s")]


class LibraryWindow(tk.Toplevel):
    def __init__(self, app, tab=0):
        super().__init__(app)
        self.app = app
        self.title("Bibliothek – Kay's MusicTool")
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{min(1060, sw - 60)}x{min(720, sh - 110)}+40+20")
        self.transient(app)
        self.ov = None
        self.hits = []
        f = ttk.Frame(self, padding=(16, 12))
        f.pack(fill="both", expand=True)
        # unten zuerst packen, damit es bei kleinen Bildschirmen sichtbar bleibt
        bottom = ttk.Frame(f)
        bottom.pack(side="bottom", fill="x")
        progress_row(bottom, app).pack(fill="x", pady=(8, 0))
        self.nb = ttk.Notebook(f)
        self.nb.pack(fill="both", expand=True)
        self._tab_overview()
        self._tab_check()
        self.nb.select(tab)
        if tab == 0:
            self.load_overview()

    def select(self, tab):
        self.nb.select(tab)
        self.lift()

    # ---------------- Übersicht ----------------
    def _tab_overview(self):
        f = ttk.Frame(self.nb, padding=12)
        self.nb.add(f, text="  📊 Übersicht  ")
        top = ttk.Frame(f)
        top.pack(fill="x")
        self.stat_lbls = {}
        for col, (k, t) in enumerate((("titel", "Titel"), ("interpreten", "Interpreten"), ("alben", "Alben"),
                                      ("bytes", "Größe"), ("dauer", "Spieldauer"))):
            box = tk.Frame(top, bg="#eaf1f8", padx=14, pady=8)
            box.grid(row=0, column=col, padx=(0, 8), sticky="nsew")
            top.columnconfigure(col, weight=1)
            lbl = tk.Label(box, text="…", bg="#eaf1f8", fg=BLUE, font=("Segoe UI", 16, "bold"))
            lbl.pack(anchor="w")
            tk.Label(box, text=t, bg="#eaf1f8", fg="#555", font=("Segoe UI", 9)).pack(anchor="w")
            self.stat_lbls[k] = lbl
        self.q_lbl = ttk.Label(f, text="", style="Info.TLabel", wraplength=980, justify="left")
        self.q_lbl.pack(anchor="w", pady=(10, 6))
        ttk.Label(f, foreground="#666", text="Aufklappen mit ▸ · Doppelklick auf einen Titel zeigt ihn im "
                  "Explorer").pack(anchor="w")
        tf = ttk.Frame(f)
        tf.pack(fill="both", expand=True, pady=(4, 0))
        self.ov_tree = ttk.Treeview(tf, columns=("info",), show="tree headings", height=12)
        self.ov_tree.heading("#0", text="Lücken und Auffälligkeiten")
        self.ov_tree.heading("info", text="Datei / Details")
        self.ov_tree.column("#0", width=380)
        self.ov_tree.column("info", width=560)
        sb = ttk.Scrollbar(tf, orient="vertical", command=self.ov_tree.yview)
        self.ov_tree.configure(yscrollcommand=sb.set)
        self.ov_tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.ov_tree.bind("<<TreeviewOpen>>", self._fill_branch)
        self.ov_tree.bind("<Double-1>", self._ov_double)
        b = ttk.Frame(f)
        b.pack(anchor="w", pady=(10, 0))
        ttk.Button(b, text="↻ Aktualisieren", command=self.load_overview).pack(side="left")
        ttk.Button(b, text="Lücken füllen → Schritt 3 „Titel ergänzen“", command=self.goto_tags
                   ).pack(side="left", padx=8)
        ttk.Button(b, text="🔍 Dateien prüfen", command=lambda: self.nb.select(1)).pack(side="left")

    def load_overview(self):
        lib = Path(self.app.s["bibliothek"])
        for l in self.stat_lbls.values():
            l.configure(text="…")
        self.q_lbl.configure(text="Bibliothek wird gelesen …", foreground=BLUE)
        self.app.task(lambda: libcheck.overview(lib, self.app.progress), self.show_overview)

    def show_overview(self, ov):
        if not ov or not self.winfo_exists():
            return
        self.ov = ov
        sl = self.stat_lbls
        sl["titel"].configure(text=f"{ov['titel']:,}".replace(",", "."))
        sl["interpreten"].configure(text=f"{ov['interpreten']:,}".replace(",", "."))
        sl["alben"].configure(text=f"{ov['alben']:,}".replace(",", "."))
        sl["bytes"].configure(text=fmt_size(ov["bytes"]))
        sl["dauer"].configure(text=fmt_long(ov["dauer"]))
        order = ["verlustfrei", "256 kbit/s und mehr", "192–255 kbit/s", "128–191 kbit/s", "unter 128 kbit/s"]
        q = ov["qualitaet"]
        self.q_lbl.configure(foreground="black", text="Qualität:  " + "   ·   ".join(
            f"{k}: {q[k]}" for k in order if q.get(k)))
        t = self.ov_tree
        t.delete(*t.get_children())
        for key, title in LISTS:
            n = len(ov["listen"][key])
            iid = t.insert("", "end", iid=key, text=f"{'⚠' if n else '✓'}  {title}  ({n})", open=False)
            if n:
                t.insert(iid, "end", iid=key + "#dummy", text="…")
        gaps = ov["alben_luecken"]
        iid = t.insert("", "end", iid="alben", text=f"{'⚠' if gaps else '✓'}  Alben mit fehlenden Titeln  "
                                                    f"({len(gaps)})")
        for i, g in enumerate(gaps):
            miss = ", ".join(str(x) for x in g["fehlend"][:12]) + (" …" if len(g["fehlend"]) > 12 else "")
            t.insert(iid, "end", iid=f"alb#{i}", text=f"{g['interpret']} – {g['album']}",
                     values=(f"{g['vorhanden']} vorhanden, es fehlt Nr. {miss}",))

    def _fill_branch(self, _e=None):
        t = self.ov_tree
        key = t.focus()
        if not self.ov or key not in self.ov["listen"] or not t.exists(key + "#dummy"):
            return
        t.delete(key + "#dummy")
        lib = Path(self.app.s["bibliothek"])
        for i, ti in enumerate(self.ov["listen"][key]):
            try:
                rel = ti.path.relative_to(lib)
            except ValueError:
                rel = ti.path
            extra = f"  ({ti.bitrate} kbit/s)" if key == "niedrige_qualitaet" else ""
            t.insert(key, "end", iid=f"{key}#{i}", text=f"{ti.artist or '?'} – {ti.title}{extra}",
                     values=(str(rel),))

    def _ov_double(self, _e=None):
        iid = self.ov_tree.focus()
        if "#" not in iid or not self.ov:
            return
        key, i = iid.split("#", 1)
        if key in self.ov["listen"] and i.isdigit():
            show_in_folder(self.ov["listen"][key][int(i)].path)

    def goto_tags(self):
        self.app.show(2)
        self.app.lift()

    # ---------------- Dateien prüfen ----------------
    def _tab_check(self):
        f = ttk.Frame(self.nb, padding=12)
        self.nb.add(f, text="  🔍 Dateien prüfen  ")
        ttk.Label(f, wraplength=980, justify="left", text=(
            "Findet Dateien, die nicht in Ordnung sind: beschädigt, ohne Ton, abgeschnitten, fast leer oder "
            "macOS-Begleitdateien (keine Musik). Solche Dateien können auch das Synchronisieren mit dem iPhone "
            "aufhalten. Was sicher defekt ist, ist angehakt; Fragliches (braun) nicht – Doppelklick ändert den "
            "Haken. Angehakte Dateien kommen in den Papierkorb-Ordner der Bibliothek; zurückholen geht in "
            "Schritt 4 unter „Rückgängig“.")).pack(anchor="w")
        opt = ttk.Frame(f)
        opt.pack(fill="x", pady=(8, 4))
        self.v_thorough = tk.BooleanVar(value=True)
        ttk.Checkbutton(opt, variable=self.v_thorough, text="Gründlich prüfen (jede Datei einmal komplett "
                        "durchlaufen lassen)").pack(anchor="w")
        ttk.Label(opt, foreground="#666", wraplength=940, justify="left", text="Beim ersten Mal dauert das eine Weile, danach werden nur neue "
                  "oder geänderte Dateien geprüft. Ohne Haken: schnelle Prüfung in Sekunden, findet aber nur "
                  "grobe Fehler.").pack(anchor="w", padx=(22, 0))
        b = ttk.Frame(f)
        b.pack(anchor="w", pady=(4, 8))
        ttk.Button(b, text="🔍 Prüfung starten", style="Big.TButton", command=self.run_check).pack(side="left")
        ttk.Button(b, text="Abbrechen", command=self.app.do_stop).pack(side="left", padx=8)
        tf = ttk.Frame(f)
        tf.pack(fill="both", expand=True)
        cols = ("an", "grund", "titel", "datei")
        self.ck_tree = ttk.Treeview(tf, columns=cols, show="headings", height=10)
        for c, t, w in zip(cols, ("", "Problem", "Titel", "Datei"), (36, 430, 220, 300)):
            self.ck_tree.heading(c, text=t)
            self.ck_tree.column(c, width=w, stretch=c != "an")
        sb = ttk.Scrollbar(tf, orient="vertical", command=self.ck_tree.yview)
        self.ck_tree.configure(yscrollcommand=sb.set)
        self.ck_tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.ck_tree.tag_configure("frag", foreground="#8a5a00")
        self.ck_tree.bind("<Double-1>", self._toggle)
        b2 = ttk.Frame(f)
        b2.pack(fill="x", pady=(8, 0))
        ttk.Button(b2, text="▶ Anhören", command=self._play).pack(side="left")
        ttk.Button(b2, text="Im Ordner zeigen", command=self._reveal).pack(side="left", padx=6)
        self.v_itunes = tk.BooleanVar(value=IS_WIN and self.app.done("itunes"))
        cb = ttk.Checkbutton(b2, text="auch aus iTunes entfernen", variable=self.v_itunes)
        cb.pack(side="left", padx=(16, 0))
        if not IS_WIN:
            cb.state(["disabled"])
        ttk.Button(b2, text="🗑 Angehakte in den Papierkorb-Ordner", style="Big.TButton",
                   command=self.run_move).pack(side="right")
        self.ck_status = ttk.Label(f, text="", style="Result.TLabel", wraplength=980, justify="left")
        self.ck_status.pack(anchor="w", pady=(8, 0))

    def run_check(self):
        if not self.app.guard():
            return
        lib = Path(self.app.s["bibliothek"])
        thorough = self.v_thorough.get()
        self.ck_tree.delete(*self.ck_tree.get_children())
        self.ck_status.configure(text="Prüfung läuft …", foreground=BLUE)
        self.app.task(lambda: libcheck.check_files(lib, self.app.log, self.app.progress,
                                                   lambda: self.app.stop_flag, thorough), self.show_check)

    def show_check(self, r):
        if not r or not self.winfo_exists():
            return
        self.hits = r["treffer"]
        lib = Path(self.app.s["bibliothek"])
        self.ck_tree.delete(*self.ck_tree.get_children())
        for i, h in enumerate(self.hits):
            try:
                rel = h["path"].relative_to(lib)
            except ValueError:
                rel = h["path"]
            self.ck_tree.insert("", "end", iid=str(i), tags=() if h["empfohlen"] else ("frag",),
                                values=("☑" if h["empfohlen"] else "☐", h["grund"], h["titel"], str(rel)))
        n_sel = sum(1 for h in self.hits if h["empfohlen"])
        pre = "⚠ Abgebrochen – " if r["abgebrochen"] else ""
        if not self.hits:
            self.ck_status.configure(foreground=GREEN if not r["abgebrochen"] else ORANGE,
                                     text=f"{pre}✓ {r['geprueft']} Dateien geprüft – alles in Ordnung.")
        else:
            self.ck_status.configure(foreground=ORANGE, text=(
                f"{pre}{r['geprueft']} Dateien geprüft: {len(self.hits)} auffällig, davon {n_sel} sicher defekt "
                f"(angehakt). Mit „▶ Anhören“ kannst du einzelne vorher prüfen."))

    def _sel_hit(self):
        sel = self.ck_tree.selection()
        if not sel:
            messagebox.showinfo("Zeile wählen", "Bitte zuerst eine Zeile anklicken.", parent=self)
            return None
        return self.hits[int(sel[0])]

    def _toggle(self, _e=None):
        for iid in self.ck_tree.selection():
            v = list(self.ck_tree.item(iid, "values"))
            v[0] = "☐" if v[0] == "☑" else "☑"
            self.ck_tree.item(iid, values=v)

    def _play(self):
        h = self._sel_hit()
        if h:
            play(h["path"])

    def _reveal(self):
        h = self._sel_hit()
        if h:
            show_in_folder(h["path"])

    def run_move(self):
        sel = [self.hits[int(i)] for i in self.ck_tree.get_children()
               if self.ck_tree.item(i, "values")[0] == "☑"]
        if not sel:
            messagebox.showinfo("Nichts angehakt", "Bitte mindestens eine Datei anhaken.", parent=self)
            return
        use_it = self.v_itunes.get() and IS_WIN
        if not messagebox.askyesno("In den Papierkorb-Ordner?", (
                f"{len(sel)} Dateien ({fmt_size(sum(h['bytes'] for h in sel))}) in den Papierkorb-Ordner der "
                "Bibliothek verschieben?" + ("\n\nIhre Einträge werden auch aus iTunes (und damit aus den "
                                             "Playlists) entfernt. Vorher wird die iTunes-Mediathek gesichert."
                                             if use_it else "") +
                "\n\nZurückholen: Schritt 4 → „Rückgängig“."), parent=self):
            return
        lib = Path(self.app.s["bibliothek"])

        def work():
            if use_it:
                from .itunes import ITunes, backup_itunes_library
                try:
                    backup_itunes_library(self.app.log, lib)
                    ITunes(self.app.log).remove_files([h["path"] for h in sel], self.app.progress)
                except Exception as e:
                    self.app.log(f"iTunes konnte nicht angepasst werden ({e}) – danach in Schritt 5 "
                                 "„Leere Einträge (!) bereinigen“ ausführen.")
            return libcheck.move_to_trash(lib, sel, self.app.log)

        def done(r):
            if not r:
                return
            moved = {os.path.normcase(str(p)) for p in r["verschoben"]}
            keep = [h for h in self.hits if os.path.normcase(str(h["path"])) not in moved]
            txt = f"✓ {len(r['verschoben'])} Dateien in den Papierkorb-Ordner verschoben"
            if r["fehler"]:
                txt += f", {r['fehler']} ließen sich nicht verschieben (siehe Details im Hauptfenster)"
            txt += ". Danach das iPhone synchronisieren." if use_it else "."
            self.show_check({"treffer": keep, "geprueft": len(keep), "abgebrochen": False})
            self.ck_status.configure(text=txt, foreground=ORANGE if r["fehler"] else GREEN)
            if self.app.cur == 3:
                self.app.refresh_runs()
        self.app.task(work, done)
