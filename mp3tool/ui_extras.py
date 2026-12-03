"""Fenster „Sicherung“ und „Aufräumen“."""
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import backup, cleanup
from .tools import save_settings
from .ui_common import BLUE, GREEN, ORANGE, fmt_size, open_folder, progress_row


def last_backup_age_days(s):
    ts = s.get("letzte_sicherung")
    if not ts:
        return None
    try:
        return (datetime.now() - datetime.fromisoformat(ts)).days
    except ValueError:
        return None


class BackupWindow(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("Sicherung – Kay's MusicTool")
        self.geometry("860x560")
        self.transient(app)
        s = app.s
        f = ttk.Frame(self, padding=16)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="🛡 Sicherung", style="H1.TLabel").pack(anchor="w")
        ttk.Label(f, wraplength=800, justify="left", text=(
            "Spiegelt deine Musik auf ein anderes Laufwerk, z. B. ein Netzlaufwerk oder eine externe Festplatte. "
            "Kopiert wird nur, was neu ist oder sich geändert hat – nach dem ersten Mal geht es schnell. "
            "In der Sicherung wird nie etwas gelöscht: Was es im Original nicht mehr gibt, wandert dort in einen "
            "Ordner „_Entfernt_…“.")).pack(anchor="w", pady=(4, 12))

        row = ttk.Frame(f)
        row.pack(fill="x")
        ttk.Label(row, text="Ziel:", font=("Segoe UI", 10, "bold")).pack(side="left")
        self.target = tk.StringVar(value=s.get("sicherung_ziel") or backup.default_target())
        ttk.Entry(row, textvariable=self.target, width=60).pack(side="left", padx=6, fill="x", expand=True)
        ttk.Button(row, text="Ändern …", command=self.pick).pack(side="left")
        ttk.Button(row, text="Öffnen", command=lambda: self.target.get() and open_folder(self.target.get())
                   ).pack(side="left", padx=4)

        box = ttk.LabelFrame(f, text=" Was wird gesichert? ", padding=10)
        box.pack(fill="x", pady=12)
        self.v_lib = tk.BooleanVar(value=s.get("sich_lib", True))
        self.v_rt = tk.BooleanVar(value=s.get("sich_rt", True))
        self.v_it = tk.BooleanVar(value=s.get("sich_it", True))
        self.v_orph = tk.BooleanVar(value=s.get("sich_orph", True))
        ttk.Checkbutton(box, text=f"Musik-Bibliothek  ({s['bibliothek']})", variable=self.v_lib).pack(anchor="w")
        ttk.Checkbutton(box, text=f"Klingeltöne  ({s['klingelton_ordner']})", variable=self.v_rt).pack(anchor="w")
        n_it = len(backup.itunes_files())
        ttk.Checkbutton(box, text=f"iTunes-Mediathek (Playlists, Wertungen …) – {n_it} Datei(en) gefunden",
                        variable=self.v_it).pack(anchor="w")
        ttk.Checkbutton(box, text="Dateien, die es im Original nicht mehr gibt, in der Sicherung beiseitelegen",
                        variable=self.v_orph).pack(anchor="w", pady=(6, 0))

        age = last_backup_age_days(s)
        last = s.get("letzte_sicherung")
        self.last_lbl = ttk.Label(f, font=("Segoe UI", 10, "bold"), foreground=GREEN if age is not None and age < 7
                                  else ORANGE, text=("Letzte Sicherung: " + datetime.fromisoformat(last).strftime(
                                      "%d.%m.%Y %H:%M") + f" (vor {age} Tagen)") if last else
                                  "Noch keine Sicherung gemacht.")
        self.last_lbl.pack(anchor="w")
        b = ttk.Frame(f)
        b.pack(anchor="w", pady=12)
        ttk.Button(b, text="🛡 Jetzt sichern", style="Big.TButton", command=self.run).pack(side="left")
        ttk.Button(b, text="Abbrechen", command=self.app.do_stop).pack(side="left", padx=8)
        progress_row(f, app).pack(fill="x", pady=(0, 6))
        self.status = ttk.Label(f, text="", style="Result.TLabel", wraplength=800, justify="left")
        self.status.pack(anchor="w")
        ttk.Label(f, foreground="#666", wraplength=800, justify="left", text=(
            "Tipp: Einmal pro Woche sichern. Das Programm erinnert dich beim Start, wenn die letzte Sicherung "
            "länger als 7 Tage her ist. iTunes sollte beim Sichern geschlossen sein.")).pack(anchor="w", pady=(10, 0))

    def pick(self):
        d = filedialog.askdirectory(parent=self, initialdir=self.target.get() or None)
        if d:
            self.target.set(d)

    def run(self):
        t = self.target.get().strip()
        if not t:
            messagebox.showinfo("Ziel fehlt", "Bitte ein Ziel wählen, z. B. einen Ordner auf einem Netzlaufwerk "
                                "oder einer externen Festplatte.", parent=self)
            return
        if Path(t).name == "iPhoneMusicTool-Sicherung":      # Zielordner bis 1.14.1 – auf neuen Namen umstellen
            new = Path(t).with_name("KaysMusicTool-Sicherung")
            try:
                if Path(t).is_dir() and not new.exists():
                    Path(t).rename(new)
                    self.app.log(f"Sicherungsordner umbenannt: {t} → {new}")
                if not Path(t).exists():
                    t = str(new)
                    self.target.set(t)
            except OSError as e:
                self.app.log(f"Sicherungsordner konnte nicht umbenannt werden ({e}) – es bleibt beim alten Namen.")
        tp, lib = Path(t), Path(self.app.s["bibliothek"])
        try:
            if tp.resolve().drive.lower() == lib.resolve().drive.lower() and \
                    not messagebox.askyesno("Gleiches Laufwerk",
                                            "Das Ziel liegt auf demselben Laufwerk wie die Musik. Fällt die Platte "
                                            "aus, ist beides weg. Trotzdem dorthin sichern?", parent=self):
                return
        except OSError:
            pass
        if backup.itunes_running() and self.v_it.get():
            if not messagebox.askyesno("iTunes ist geöffnet", "iTunes ist geöffnet – die Mediathek-Datei wird "
                                       "dann evtl. nicht sauber gesichert. Trotzdem fortfahren?", parent=self):
                return
        s = self.app.s
        s.update(sicherung_ziel=t, sich_lib=self.v_lib.get(), sich_rt=self.v_rt.get(), sich_it=self.v_it.get(),
                 sich_orph=self.v_orph.get())
        save_settings(s)
        sources = {}
        if self.v_lib.get():
            sources["MusikBibliothek"] = s["bibliothek"]
        if self.v_rt.get():
            sources["Klingeltöne"] = s["klingelton_ordner"]
        if self.v_it.get():
            files = [str(p) for p in backup.itunes_files()]
            if files:
                sources["iTunes-Mediathek"] = files
        orph = self.v_orph.get()

        def done(r):
            if r is None:
                return
            if not r["abgebrochen"]:
                s["letzte_sicherung"] = datetime.now().isoformat(timespec="minutes")
                save_settings(s)
                self.app.refresh_backup_hint()
            txt = (f"{'⚠ Abgebrochen' if r['abgebrochen'] else '✓ Sicherung fertig'}: {r['kopiert']} Dateien "
                   f"kopiert ({fmt_size(r['bytes'])})")
            if r["verschoben"]:
                txt += f", {r['verschoben']} beiseitegelegt"
            if r["fehler"]:
                txt += f", {r['fehler']} Fehler (siehe Details im Hauptfenster)"
            self.status.configure(text=txt + ".", foreground=ORANGE if r["fehler"] or r["abgebrochen"] else GREEN)
        self.status.configure(text="Sicherung läuft …", foreground=BLUE)
        self.app.task(lambda: backup.run_backup(sources, t, self.app.log, self.app.progress,
                                                lambda: self.app.stop_flag, orph), done)


class CleanupWindow(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("Aufräumen – Kay's MusicTool")
        self.geometry("900x560")
        self.transient(app)
        f = ttk.Frame(self, padding=16)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="🧹 Aufräumen", style="H1.TLabel").pack(anchor="w")
        ttk.Label(f, wraplength=840, justify="left", text=(
            "Zeigt, was nicht mehr gebraucht wird und Platz belegt. Empfohlenes ist schon angehakt. "
            "Entfernt wird erst nach deiner Bestätigung – und endgültig (nicht über den Papierkorb), damit der "
            "Platz sofort frei ist. Tipp: vorher eine Sicherung machen.")).pack(anchor="w", pady=(4, 10))
        self.box = ttk.Frame(f)
        self.box.pack(fill="both", expand=True)
        self.sum_lbl = ttk.Label(f, font=("Segoe UI", 11, "bold"))
        self.sum_lbl.pack(anchor="w", pady=(8, 0))
        b = ttk.Frame(f)
        b.pack(anchor="w", pady=10)
        ttk.Button(b, text="🧹 Ausgewählte entfernen", style="Big.TButton", command=self.run).pack(side="left")
        ttk.Button(b, text="Neu prüfen", command=self.rescan).pack(side="left", padx=8)
        progress_row(f, app).pack(fill="x", pady=(0, 6))
        self.status = ttk.Label(f, text="", style="Result.TLabel", wraplength=840)
        self.status.pack(anchor="w")
        self.items, self.vars = [], []
        self.rescan()

    def rescan(self):
        for w in self.box.winfo_children():
            w.destroy()
        ttk.Label(self.box, text="Prüfe …").pack(anchor="w")
        s = self.app.s
        lib, music, rt = Path(s["bibliothek"]), Path.home() / "Music", Path(s["klingelton_ordner"])
        self.app.task(lambda: cleanup.scan(lib, music, rt), self.show, quiet=True)

    def show(self, items):
        for w in self.box.winfo_children():
            w.destroy()
        self.items, self.vars = items, []
        if not items:
            ttk.Label(self.box, text="✓ Alles aufgeräumt – nichts zu tun.", foreground=GREEN,
                      font=("Segoe UI", 11, "bold")).pack(anchor="w")
        for it in items:
            v = tk.BooleanVar(value=it["empfohlen"])
            self.vars.append(v)
            fr = ttk.Frame(self.box)
            fr.pack(fill="x", pady=4)
            size = f"{fmt_size(it['bytes'])}, {it['dateien']} Dateien" if it["dateien"] else ""
            ttk.Checkbutton(fr, text=f"{it['titel']}" + (f"  –  {size}" if size else ""), variable=v,
                            command=self.update_sum).pack(anchor="w")
            ttk.Label(fr, text=it["info"], foreground="#666", wraplength=800).pack(anchor="w", padx=(24, 0))
            if it["key"] != "empty":
                ttk.Button(fr, text="Ansehen", command=lambda p=it["pfade"][0]: open_folder(p)).pack(anchor="w",
                                                                                                padx=(24, 0))
        self.update_sum()

    def update_sum(self):
        b = sum(it["bytes"] for it, v in zip(self.items, self.vars) if v.get())
        self.sum_lbl.configure(text=f"Frei werden: {fmt_size(b)}" if b else "")

    def run(self):
        sel = [it for it, v in zip(self.items, self.vars) if v.get()]
        if not sel:
            return
        b = sum(it["bytes"] for it in sel)
        names = "\n".join(f"• {it['titel']}" for it in sel)
        if not messagebox.askyesno("Endgültig entfernen?", f"Folgendes wird endgültig gelöscht ({fmt_size(b)}):\n\n"
                                   f"{names}\n\nDas lässt sich nicht rückgängig machen. Fortfahren?", parent=self):
            return

        def done(r):
            if r["fehler"]:
                self.status.configure(foreground=ORANGE, text=(
                    f"⚠ {fmt_size(r['bytes'])} freigegeben, aber {r['fehler']} Dateien ließen sich nicht löschen. "
                    "Bitte iTunes, Explorer-Fenster mit diesem Ordner und andere Programme schließen und erneut "
                    "versuchen. Beispiele unter „Details anzeigen“ im Hauptfenster."))
            else:
                self.status.configure(text=f"✓ {fmt_size(r['bytes'])} freigegeben.", foreground=GREEN)
            self.rescan()
        self.app.task(lambda: cleanup.remove(sel, self.app.log), done)


class ArtistWindow(tk.Toplevel):
    """Interpreten mit unterschiedlicher Schreibweise vereinheitlichen."""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("Interpreten vereinheitlichen – Kay's MusicTool")
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{min(1000, sw - 60)}x{min(680, sh - 120)}+40+30")
        self.transient(app)
        self.clusters = []
        f = ttk.Frame(self, padding=16)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="👤 Interpreten vereinheitlichen", style="H1.TLabel").pack(anchor="w")
        ttk.Label(f, wraplength=940, justify="left", text=(
            "Findet Interpreten mit unterschiedlicher Schreibweise (z. B. „Billi Ocean“ / „Billy Ocean“, "
            "„ACDC“ / „AC/DC“, „Ocean, Billy“). Vorgeschlagen wird die häufigste Schreibweise. "
            "Sichere Treffer sind angehakt, unsichere nicht – Doppelklick auf eine Zeile ändert den Haken, "
            "„Ziel ändern“ die Schreibweise. Sind es in Wahrheit verschiedene Interpreten (z. B. Sade / Slade), "
            "„Gehören nicht zusammen …“ – die App merkt sich das und schlägt sie nicht mehr vor. Danach werden die "
            "Dateien angepasst, neu einsortiert und – wenn Schritt 5 schon gelaufen ist – iTunes mit umgestellt.")
                  ).pack(anchor="w", pady=(4, 10))
        cols = ("an", "ziel", "varianten")
        self.tree = ttk.Treeview(f, columns=cols, show="headings", height=14)
        for c, t, w in zip(cols, ("", "Wird zu", "Gefundene Schreibweisen (Anzahl Titel)"), (36, 260, 620)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, stretch=c == "varianten")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", self.toggle)
        self.tree.tag_configure("unsicher", foreground="#8a5a00")
        b = ttk.Frame(f)
        b.pack(anchor="w", pady=10)
        ttk.Button(b, text="🔍 Suchen", style="Big.TButton", command=self.search).pack(side="left")
        ttk.Button(b, text="Ziel ändern …", command=self.change_target).pack(side="left", padx=(10, 0))
        ttk.Button(b, text="Gehören nicht zusammen …", command=self.split).pack(side="left", padx=10)
        ttk.Button(b, text="✔ Ausgewählte vereinheitlichen", style="Big.TButton", command=self.run).pack(side="left")
        progress_row(f, app).pack(fill="x", pady=(0, 6))
        srow = ttk.Frame(f)
        srow.pack(fill="x")
        self.reset_btn = ttk.Button(srow, text="", style="Chip.TButton", command=self.reset_different)
        self.status = ttk.Label(srow, text="", style="Result.TLabel", wraplength=640, justify="left")
        self.status.pack(side="left", anchor="w")
        self.search()

    def search(self):
        from .artists import find_clusters
        self.tree.delete(*self.tree.get_children())
        self.status.configure(text="Suche …", foreground=BLUE)
        lib = Path(self.app.s["bibliothek"])
        self.app.task(lambda: find_clusters(lib, self.app.log, self.app.progress), self.show)

    def _refresh_reset(self):
        from .artists import load_different
        n = len(load_different(Path(self.app.s["bibliothek"])))
        if n:
            self.reset_btn.configure(text=f"Gemerkte Ausnahmen ({n}) löschen")
            self.reset_btn.pack(side="right")
        else:
            self.reset_btn.pack_forget()

    def reset_different(self):
        from .artists import clear_different
        if messagebox.askyesno("Ausnahmen löschen?", "Alle gemerkten „gehören nicht zusammen“ vergessen? "
                               "Danach werden diese Interpreten wieder vorgeschlagen.", parent=self):
            clear_different(Path(self.app.s["bibliothek"]))
            self.search()

    def split(self):
        from .artists import add_different
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Zeile wählen", "Bitte zuerst eine Zeile anklicken.", parent=self)
            return
        i = int(sel[0])
        c = self.clusters[i]
        d = tk.Toplevel(self)
        d.title("Gehören nicht zusammen")
        d.transient(self)
        d.geometry(f"+{self.winfo_rootx() + 150}+{self.winfo_rooty() + 160}")
        d.grab_set()
        fr = ttk.Frame(d, padding=16)
        fr.pack(fill="both", expand=True)
        ttk.Label(fr, wraplength=440, justify="left", text=(
            "Hake an, welche Schreibweisen derselbe Interpret sind. Alles ohne Haken ist ein anderer Interpret "
            "– die App merkt sich das und schlägt diese Kombination nicht mehr vor.")).pack(anchor="w", pady=(0, 8))
        vs = []
        for name, k in c["varianten"]:
            v = tk.BooleanVar(value=name == c["ziel"])
            ttk.Checkbutton(fr, text=f"{name}  ({k} Titel)", variable=v).pack(anchor="w", pady=2)
            vs.append((name, k, v))

        def ok():
            keep = [(n, k) for n, k, v in vs if v.get()]
            drop = [(n, k) for n, k, v in vs if not v.get()]
            if not drop:
                d.destroy()
                return
            pairs = [(a, b) for a, _ in drop for b, _ in keep]
            if not keep:          # gar nichts angehakt: alle untereinander verschieden
                pairs = [(a, b) for j, (a, _) in enumerate(drop) for b, _ in drop[j + 1:]]
            add_different(Path(self.app.s["bibliothek"]), pairs)
            d.destroy()
            if len(keep) >= 2:
                c["varianten"] = keep
                if c["ziel"] not in [n for n, _ in keep]:
                    c["ziel"] = max(keep, key=lambda x: x[1])[0]
                c["sicher"], c["gleichstand"] = True, False
                self._insert(i, c, checked=True)
            else:
                self.tree.delete(str(i))
            self._refresh_reset()
        bb = ttk.Frame(fr)
        bb.pack(anchor="e", pady=(12, 0))
        ttk.Button(bb, text="Abbrechen", command=d.destroy).pack(side="right")
        ttk.Button(bb, text="Übernehmen", style="Big.TButton", command=ok).pack(side="right", padx=10)

    def show(self, clusters):
        self._refresh_reset()
        self.clusters = clusters
        self.tree.delete(*self.tree.get_children())
        for i, c in enumerate(clusters):
            self._insert(i, c)
        n_sure = sum(1 for c in clusters if c["sicher"] and not c.get("gleichstand"))
        self.status.configure(foreground=GREEN if clusters else BLUE, text=(
            f"{len(clusters)} Interpreten mit mehreren Schreibweisen – {n_sure} sicher (angehakt), "
            f"{len(clusters) - n_sure} zum Prüfen (braun)." if clusters else "✓ Keine unterschiedlichen "
            "Schreibweisen gefunden."))

    def _insert(self, i, c, checked=None):
        if checked is None:
            checked = c["sicher"] and not c.get("gleichstand")
        var = " · ".join(f"{n} ({k})" for n, k in c["varianten"])
        vals = ("☑" if checked else "☐", c["ziel"], var)
        tags = () if c["sicher"] and not c.get("gleichstand") else ("unsicher",)
        if self.tree.exists(str(i)):
            self.tree.item(str(i), values=vals, tags=tags)
        else:
            self.tree.insert("", "end", iid=str(i), values=vals, tags=tags)

    def toggle(self, _e=None):
        for iid in self.tree.selection():
            v = list(self.tree.item(iid, "values"))
            v[0] = "☐" if v[0] == "☑" else "☑"
            self.tree.item(iid, values=v)

    def change_target(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Zeile wählen", "Bitte zuerst eine Zeile anklicken.", parent=self)
            return
        i = int(sel[0])
        c = self.clusters[i]
        d = tk.Toplevel(self)
        d.title("Ziel-Schreibweise")
        d.transient(self)
        ttk.Label(d, text="Alle Schreibweisen ändern in:", padding=(12, 12, 12, 4)).pack(anchor="w")
        var = tk.StringVar(value=c["ziel"])
        cb = ttk.Combobox(d, textvariable=var, values=[n for n, _ in c["varianten"]], width=40)
        cb.pack(padx=12, fill="x")
        ttk.Label(d, text="(aus der Liste wählen oder selbst eintippen)", foreground="#666",
                  padding=(12, 2)).pack(anchor="w")

        def ok():
            name = var.get().strip()
            if name:
                c["ziel"] = name
                c["sicher"], c["gleichstand"] = True, False
                self._insert(i, c, checked=True)
            d.destroy()
        ttk.Button(d, text="Übernehmen", command=ok).pack(pady=10)
        cb.focus_set()

    def run(self):
        from .artists import apply
        sel = [self.clusters[int(i)] for i in self.tree.get_children() if self.tree.item(i, "values")[0] == "☑"]
        if not sel:
            messagebox.showinfo("Nichts ausgewählt", "Bitte mindestens eine Zeile anhaken.", parent=self)
            return
        n = sum(k for c in sel for name, k in c["varianten"] if name != c["ziel"])
        if not messagebox.askyesno("Vereinheitlichen?", f"{len(sel)} Interpreten vereinheitlichen – rund {n} "
                                   "Titel werden angepasst und neu einsortiert. Fortfahren?", parent=self):
            return
        lib = Path(self.app.s["bibliothek"])
        use_it = self.app.done("itunes") and __import__("sys").platform.startswith("win")

        def work():
            it = snap = None
            if use_it:
                from .itunes import ITunes, backup_itunes_library
                try:
                    backup_itunes_library(self.app.log, lib)
                    it = ITunes(self.app.log)
                    self.app.log("iTunes-Einträge werden vorgemerkt …")
                    snap = it.snapshot(self.app.progress)
                except Exception as e:
                    self.app.log(f"iTunes nicht erreichbar ({e}) – nur die Dateien werden angepasst.")
                    it = None
            r = apply(lib, sel, self.app.log, self.app.progress)
            if it is not None and r["dateien"]:
                try:
                    it.relocate(snap, r["moves"], self.app.progress)
                    it.fix_dead(self.app.progress)
                except Exception as e:
                    self.app.log(f"iTunes konnte nicht vollständig angepasst werden ({e}) – in Schritt 5 "
                                 "„Leere Einträge (!) bereinigen“ ausführen.")
            return r

        def done(r):
            self.status.configure(foreground=GREEN, text=(
                f"✓ {r['dateien']} Titel angepasst" + (" und iTunes umgestellt" if use_it else "") +
                ". Tipp: Jetzt Schritt 4 „Dubletten suchen“ – bisher verschieden geschriebene Titel werden "
                "jetzt als Dubletten erkannt. Danach das iPhone synchronisieren."))
            self.search()
        self.app.task(work, done)
