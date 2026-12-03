"""Fenster „Neue Musik hinzufügen“ (Alltag-Modus)."""
import shutil
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import addmusic, dedupe
from .tools import IS_WIN, acoustid_app_key, save_settings
from .ui_common import BLUE, GREEN, ORANGE, fmt_size, progress_row
from .ui_library import play, show_in_folder

ORDER = [addmusic.BESSER, addmusic.NEU, addmusic.DOPPELT, addmusic.VORHANDEN, addmusic.UEBERNOMMEN]


class AddMusicWindow(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.items = []
        self.title("Neue Musik hinzufügen – Kay's MusicTool")
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{min(1100, sw - 60)}x{min(760, sh - 110)}+40+20")
        self.transient(app)
        s = app.s
        f = ttk.Frame(self, padding=(16, 12))
        f.pack(fill="both", expand=True)

        # unten zuerst packen, damit Knöpfe und Fortschritt bei kleinen Bildschirmen sichtbar bleiben
        bottom = ttk.Frame(f)
        bottom.pack(side="bottom", fill="x")
        opt = ttk.LabelFrame(bottom, text=" ③ Übernehmen ", padding=10)
        opt.pack(fill="x", pady=(8, 0))
        self.v_tags = tk.BooleanVar(value=s.get("neu_ergaenzen", True))
        ttk.Checkbutton(opt, variable=self.v_tags, text="Cover, Songtexte und fehlende Namen ergänzen "
                        "(nur für die neuen Titel, braucht Internet)").pack(anchor="w")
        self.v_it = tk.BooleanVar(value=IS_WIN and s.get("neu_itunes", True))
        cb = ttk.Checkbutton(opt, variable=self.v_it, text="In iTunes aufnehmen – bessere Versionen ersetzen die "
                             "alten auch in deinen Playlists")
        cb.pack(anchor="w")
        if not IS_WIN:
            cb.state(["disabled"])
        row = ttk.Frame(opt)
        row.pack(fill="x", pady=(8, 0))
        ttk.Button(row, text="✔ Angehakte übernehmen", style="Big.TButton", command=self.run).pack(side="left")
        ttk.Button(row, text="Abbrechen", command=self.app.do_stop).pack(side="left", padx=8)
        self.sum_lbl = ttk.Label(row, text="", font=("Segoe UI", 10, "bold"))
        self.sum_lbl.pack(side="left", padx=12)
        progress_row(bottom, app).pack(fill="x", pady=(8, 0))
        self.status = ttk.Label(bottom, text="", style="Result.TLabel", wraplength=1040, justify="left")
        self.status.pack(anchor="w", pady=(6, 0))

        ttk.Label(f, text="➕ Neue Musik hinzufügen", style="H1.TLabel").pack(anchor="w")
        ttk.Label(f, wraplength=1040, justify="left", text=(
            "Für neue Musik vom Stick, von einer externen Festplatte oder neue Amazon-Käufe – alles in einem "
            "Durchgang. Vor dem Kopieren wird geprüft, was du schon hast: Neues und bessere Versionen sind "
            "angehakt, schon Vorhandenes nicht. Die Originale bleiben unverändert.")).pack(anchor="w", pady=(4, 8))

        src = ttk.LabelFrame(f, text=" ① Woher kommt die Musik? ", padding=10)
        src.pack(fill="x")
        r1 = ttk.Frame(src)
        r1.pack(fill="x")
        self.src_var = tk.StringVar(value=s.get("neu_letzte_quelle", ""))
        ttk.Entry(r1, textvariable=self.src_var).pack(side="left", fill="x", expand=True)
        ttk.Button(r1, text="Ordner / Stick wählen …", command=self.pick).pack(side="left", padx=(6, 0))
        amazon = Path(s.get("amazon_ordner", ""))
        if s.get("amazon_ordner") and amazon.is_dir():
            ttk.Button(r1, text="Amazon-Downloads", command=lambda: self.src_var.set(str(amazon))
                       ).pack(side="left", padx=(6, 0))
        ttk.Button(r1, text="💿 Audio-CD …", command=self.app.do_cd).pack(side="left", padx=(6, 0))
        r2 = ttk.Frame(src)
        r2.pack(fill="x", pady=(8, 0))
        ttk.Button(r2, text="🔍 ② Prüfen, was neu ist", style="Big.TButton", command=self.analyze).pack(side="left")
        self.v_fp = tk.BooleanVar(value=True)
        ttk.Checkbutton(r2, variable=self.v_fp, text="Audio-Fingerabdruck verwenden (genauer)"
                        ).pack(side="left", padx=12)

        tf = ttk.Frame(f)
        tf.pack(fill="both", expand=True, pady=(10, 0))
        cols = ("an", "status", "titel", "neu", "alt")
        self.tree = ttk.Treeview(tf, columns=cols, show="headings", height=10)
        for c, t, w in zip(cols, ("", "Ergebnis", "Interpret – Titel", "Neue Datei", "In der Bibliothek"),
                           (36, 330, 300, 150, 150)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, stretch=c in ("status", "titel"))
        sb = ttk.Scrollbar(tf, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.tag_configure("grau", foreground="#777")
        self.tree.tag_configure("besser", foreground=GREEN)
        self.tree.bind("<Double-1>", self.toggle)
        r3 = ttk.Frame(f)
        r3.pack(fill="x", pady=(6, 0))
        ttk.Label(r3, foreground="#666", text="Doppelklick ändert den Haken.").pack(side="left")
        ttk.Button(r3, text="Im Ordner zeigen", command=self._reveal).pack(side="right")
        ttk.Button(r3, text="▶ Anhören", command=self._play).pack(side="right", padx=6)

    # ---------- Quelle ----------
    def pick(self):
        d = filedialog.askdirectory(parent=self, initialdir=self.src_var.get() or None)
        if d:
            self.src_var.set(d)

    def analyze(self):
        if not self.app.guard():
            return
        src = Path(self.src_var.get().strip())
        if not str(src).strip() or not src.is_dir():
            messagebox.showinfo("Quelle wählen", "Bitte zuerst einen Ordner, Stick oder eine Festplatte wählen.",
                                parent=self)
            return
        self.app.s["neu_letzte_quelle"] = str(src)
        save_settings(self.app.s)
        lib = Path(self.app.s["bibliothek"])
        fp = self.v_fp.get()
        self.tree.delete(*self.tree.get_children())
        self.status.configure(text="Prüfe …", foreground=BLUE)
        self.app.task(lambda: addmusic.analyze(src, lib, self.app.log, self.app.progress,
                                               lambda: self.app.stop_flag, fp), self.show)

    def show(self, items):
        if items is None or not self.winfo_exists():
            return
        items.sort(key=lambda it: (ORDER.index(it["status"]),
                                   (it["info"].artist or "").casefold(), it["info"].title.casefold()))
        self.items = items
        self.tree.delete(*self.tree.get_children())
        for i, it in enumerate(items):
            t, m = it["info"], it["match"]
            tag = "besser" if it["status"] == addmusic.BESSER else (
                "" if it["status"] == addmusic.NEU else "grau")
            self.tree.insert("", "end", iid=str(i), tags=(tag,), values=(
                "☑" if it["sel"] else "☐", addmusic.LABEL[it["status"]],
                addmusic.display(t), dedupe.describe(t),
                dedupe.describe(m) if m is not None else ""))
        self.update_sum()
        if not items:
            self.status.configure(text="In der Quelle wurde keine Musik gefunden.", foreground=ORANGE)
            return
        n = {k: sum(1 for it in items if it["status"] == k) for k in ORDER}
        self.status.configure(foreground=GREEN if (n["neu"] or n["besser"]) else BLUE, text=(
            f"{len(items)} Titel geprüft: {n['neu']} neu, {n['besser']} in besserer Qualität, "
            f"{n['vorhanden'] + n['übernommen']} schon vorhanden"
            + (f", {n['doppelt']} mehrfach in der Quelle" if n["doppelt"] else "") + "."
            + ("" if (n["neu"] or n["besser"]) else " Es gibt nichts zu übernehmen.")))

    def toggle(self, _e=None):
        for iid in self.tree.selection():
            it = self.items[int(iid)]
            it["sel"] = not it["sel"]
            v = list(self.tree.item(iid, "values"))
            v[0] = "☑" if it["sel"] else "☐"
            self.tree.item(iid, values=v)
        self.update_sum()

    def update_sum(self):
        sel = [it for it in self.items if it["sel"]]
        b = sum(it["info"].size for it in sel)
        self.sum_lbl.configure(text=f"{len(sel)} Titel ausgewählt ({fmt_size(b)})" if sel else "")

    def _sel(self):
        s = self.tree.selection()
        if not s:
            messagebox.showinfo("Zeile wählen", "Bitte zuerst eine Zeile anklicken.", parent=self)
            return None
        return self.items[int(s[0])]

    def _play(self):
        it = self._sel()
        if it:
            play(it["info"].path)

    def _reveal(self):
        it = self._sel()
        if it:
            show_in_folder(it["info"].path)

    # ---------- Übernehmen ----------
    def run(self):
        sel = [it for it in self.items if it["sel"]]
        if not sel:
            messagebox.showinfo("Nichts ausgewählt", "Erst „Prüfen, was neu ist“ ausführen und Titel anhaken.",
                                parent=self)
            return
        s = self.app.s
        lib = Path(s["bibliothek"])
        need = sum(it["info"].size for it in sel)
        probe = lib if lib.exists() else lib.parent
        free = shutil.disk_usage(str(probe)).free
        if need > free * 0.95:
            messagebox.showwarning("Zu wenig Speicherplatz", f"Gebraucht werden {fmt_size(need)}, frei sind nur "
                                   f"{fmt_size(free)}.", parent=self)
            return
        n_b = sum(1 for it in sel if it["status"] == addmusic.BESSER)
        use_it = self.v_it.get() and IS_WIN
        msg = f"{len(sel)} Titel ({fmt_size(need)}) in die Bibliothek übernehmen?"
        if n_b:
            msg += (f"\n\n{n_b} davon ersetzen eine schlechtere Version. Die alte Datei kommt in den "
                    "Papierkorb-Ordner (zurückholen: Schritt 4 → „Rückgängig“).")
        if use_it:
            msg += "\n\niTunes wird dabei geöffnet und vorher gesichert – bitte währenddessen nichts anklicken."
        if not messagebox.askyesno("Übernehmen?", msg, parent=self):
            return
        s.update(neu_ergaenzen=self.v_tags.get(), neu_itunes=self.v_it.get())
        save_settings(s)
        opts = {"tags": self.v_tags.get(), "itunes": use_it, "tag_opts": {
            "names": True, "covers": True, "lyrics": True,
            "acoustid_key": acoustid_app_key(s), "acoustid_user_key": s.get("acoustid_user_key", ""),
            "kontakt_email": s.get("kontakt_email", "")}}
        self.status.configure(text="Übernehme …", foreground=BLUE)

        def done(r):
            if not r or not self.winfo_exists():
                return
            if not r["neu"] and not r["ersetzt"]:
                txt = (f"✗ Nichts übernommen – {r['fehler']} Fehler. Ursache steht in den Details im "
                       "Hauptfenster. Bibliothek und iTunes sind unverändert.")
                self.status.configure(text=txt, foreground=ORANGE)
                self.app.log(txt)
                return
            txt = f"✓ {r['neu']} neue Titel übernommen"
            if r["ersetzt"]:
                txt += f", {r['ersetzt']} durch bessere Versionen ersetzt"
            if use_it:
                txt += " und in iTunes aufgenommen" if r["itunes"] else " – iTunes konnte nicht angepasst werden " \
                                                                         "(siehe Details), bitte Schritt 5 ausführen"
            if r["fehler"]:
                txt += f". {r['fehler']} Fehler (siehe Details im Hauptfenster)"
            txt += ". Jetzt das iPhone synchronisieren." if use_it and r["itunes"] else "."
            self.status.configure(text=txt, foreground=ORANGE if r["fehler"] else GREEN)
            self.app.log(txt)
            self.tree.delete(*self.tree.get_children())
            self.items = []
            self.update_sum()
        self.app.task(lambda: addmusic.apply(lib, self.items, opts, self.app.log, self.app.progress,
                                             lambda: self.app.stop_flag), done)
