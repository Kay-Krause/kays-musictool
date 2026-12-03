"""Kay's MusicTool (für iPhone) – Assistent mit Schritten (Weiter/Zurück)."""
import json
import queue
import shutil
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import dedupe
from .library import import_folder, undo_renames
from .tools import IS_WIN, acoustid_app_key, find_exe, iter_audio, load_settings, save_settings
from .ui_common import BLUE, GREEN, ORANGE, fmt_size, open_folder, open_url

STATUS_FILE = ".assistent_status.json"
STEPS = [
    ("iphone", "iPhone sichern"),
    ("import", "Musik übernehmen"),
    ("tags", "Titel ergänzen"),
    ("dupes", "Dubletten bereinigen"),
    ("itunes", "iTunes & iPhone"),
]
OPTIONAL = {"tags"}


def fmt_dur(sec):
    sec = int(sec)
    h, m, s = sec // 3600, sec % 3600 // 60, sec % 60
    return f"{h}:{m:02d}:{s:02d} h" if h else f"{m}:{s:02d} min"


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        from . import __version__
        self.title(f"Kay's MusicTool {__version__}")
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{min(1180, sw - 40)}x{min(800, sh - 90)}+{max(0, (sw - min(1180, sw - 40)) // 2)}+10")
        self.minsize(900, 560)
        self.s = load_settings()
        self.q = queue.Queue()
        self.busy = False
        self.stop_flag = False
        self.groups = []
        self.cur = 0
        self.assist = True
        self.assets = Path(__file__).resolve().parent.parent / "assets"
        self.cur_lib = Path(self.s["bibliothek"])
        self.status = self.load_status()
        self._styles()
        self._icon()
        self._header()
        self._body()
        self.after(100, self.poll)
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        if all(self.done(k) or k in OPTIONAL for k, _t in STEPS):
            self.show_start()
        else:
            self.show(self.first_open_step())
        self.after(600, self.check_library)
        self.after(800, self.backup_reminder)
        if not find_exe("ffmpeg"):
            self.log("Hinweis: ffmpeg fehlt – Klingeltöne gehen erst nach setup.bat.")

    # ================= Aufbau =================
    def _styles(self):
        from .ui_theme import apply_theme
        apply_theme(self)

    def _icon(self):
        try:
            if IS_WIN:
                self.iconbitmap(default=str(self.assets / "icon.ico"))
            else:
                self._icon_img = tk.PhotoImage(file=str(self.assets / "icon.png"))
                self.iconphoto(True, self._icon_img)
        except tk.TclError:
            pass

    def _header(self):
        head = tk.Frame(self, bg=BLUE)
        head.pack(fill="x")
        left = tk.Frame(head, bg=BLUE)
        left.pack(side="left", padx=16, pady=10)
        ttk.Label(left, text="Kay's MusicTool", style="Head.TLabel").pack(anchor="w")
        ttk.Label(left, text="für iPhone  ·  Deine Musik auf PC und Handy – sicher, sauber, mit wenigen Klicks",
                  style="Sub.TLabel").pack(anchor="w")
        right = tk.Frame(head, bg=BLUE)
        right.pack(side="right", padx=16, pady=(8, 6))
        logo = self.assets / "logo.png"
        if logo.exists():
            try:
                self._logo = tk.PhotoImage(file=str(logo))
                tk.Label(right, image=self._logo, bg=BLUE, bd=0).pack(anchor="w")
            except tk.TclError:
                pass
        tk.Label(right, text="© Kay Krause", bg=BLUE, fg="white",
                 font=("Segoe UI", 8, "italic")).pack(anchor="w", pady=(4, 0))

    def _body(self):
        from .ui_theme import PAGE_BG, SIDE_BG
        body = tk.Frame(self, bg=PAGE_BG)
        body.pack(fill="both", expand=True)
        # Seitenleiste: scrollt, falls der Bildschirm zu niedrig ist
        outer = tk.Frame(body, bg=SIDE_BG, width=255)
        outer.pack(side="left", fill="y")
        outer.pack_propagate(False)
        cv = tk.Canvas(outer, bg=SIDE_BG, highlightthickness=0, bd=0)
        cv.pack(side="left", fill="both", expand=True)
        side = tk.Frame(cv, bg=SIDE_BG)
        win = cv.create_window(0, 0, window=side, anchor="nw")
        sb = ttk.Scrollbar(outer, orient="vertical", command=cv.yview)
        cv.configure(yscrollcommand=sb.set)

        def relayout(_e=None):
            cv.itemconfigure(win, width=cv.winfo_width())
            need = side.winfo_reqheight()
            cv.configure(scrollregion=(0, 0, 0, need))
            if need > cv.winfo_height() + 1:
                if not sb.winfo_ismapped():
                    sb.pack(side="right", fill="y", before=cv)
            else:
                if sb.winfo_ismapped():
                    sb.pack_forget()
                cv.yview_moveto(0)
        side.bind("<Configure>", relayout)
        cv.bind("<Configure>", relayout)

        def wheel(e):
            if not sb.winfo_ismapped():
                return
            w_ = self.winfo_containing(e.x_root, e.y_root)
            while w_ is not None and w_ is not outer:
                w_ = w_.master
            if w_ is outer:
                cv.yview_scroll(-1 if (getattr(e, "delta", 0) > 0 or getattr(e, "num", 0) == 4) else 1, "units")
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.bind_all(seq, wheel, add="+")
        self.nav_items = {}
        self._nav_sel = None

        def group(title):
            tk.Label(side, text=title, bg=SIDE_BG, fg="#5f7a94", font=("Segoe UI", 9, "bold"),
                     anchor="w").pack(fill="x", padx=16, pady=(8, 0))

        self._nav(side, "start", "⌂   Start", self.show_start, big=True)
        group("ALLTAG")
        self._nav(side, "neu", "＋   Neue Musik hinzufügen", self.open_add_music)
        self._nav(side, "ton", "♪   Klingeltöne", self.open_ringtones)
        group("PFLEGEN")
        self._nav(side, "uebersicht", "▤   Übersicht", lambda: self.open_library(0))
        self._nav(side, "pruefen", "⌕   Dateien prüfen", lambda: self.open_library(1))
        self._nav(side, "dupes", "⧉   Dubletten", lambda: self.show(3, assist=False))
        self._nav(side, "tags", "✎   Titel ergänzen", lambda: self.show(2, assist=False))
        self._nav(side, "artists", "☺   Interpreten", self.open_artists)
        self._nav(side, "playlists", "≡   Playlists", self.open_playlists)
        self._nav(side, "itunes", "⇄   iTunes & iPhone", lambda: self.show(4, assist=False))
        group("SICHERN")
        self._nav(side, "backup", "⛨   Sicherung", self.open_backup)
        self._nav(side, "cleanup", "♲   Aufräumen", self.open_cleanup)
        group("EINRICHTUNG")
        self._nav(side, "assist", "①   Einrichtungs-Assistent", lambda: self.show(self.first_open_step()))
        self.assist_box = tk.Frame(side, bg=SIDE_BG)
        self.assist_box.pack(fill="x")
        self.step_btns = []
        for i, (_k, title) in enumerate(STEPS):
            b = tk.Label(self.assist_box, text="", bg=SIDE_BG, anchor="w", cursor="hand2",
                         font=("Segoe UI", 10), padx=34, pady=1)
            b.pack(fill="x")
            b.bind("<Button-1>", lambda e, i=i: self.show(i))
            self.step_btns.append(b)
        self._nav(side, "settings", "⚙   Einstellungen", self.open_settings)
        from .tools import APP_DIR
        manual = APP_DIR / "Handbuch.pdf"
        if manual.exists():
            from .ui_common import open_file
            self._nav(side, "manual", "?   Handbuch", lambda: open_file(manual))

        main = tk.Frame(body, bg=PAGE_BG, padx=20, pady=14)
        main.pack(side="left", fill="both", expand=True)
        # unten zuerst packen, damit Fortschritt und Protokoll nie abgeschnitten werden
        bottom = ttk.Frame(main)
        bottom.pack(side="bottom", fill="x")
        self.logbox = tk.Text(bottom, height=8, state="disabled", font=("Consolas", 9), wrap="word",
                              relief="solid", bd=1)
        self.log_visible = False
        det = ttk.Frame(bottom)
        det.pack(side="bottom", fill="x")
        self.det_btn = ttk.Button(det, text="Details anzeigen ▾", command=self.toggle_log)
        self.det_btn.pack(anchor="w", pady=(4, 0))
        pbrow = ttk.Frame(bottom)
        pbrow.pack(side="bottom", fill="x", pady=(10, 0))
        self.pb = ttk.Progressbar(pbrow, mode="determinate")
        self.pb.pack(side="left", fill="x", expand=True)
        self.pb_lbl = ttk.Label(pbrow, text="", width=30, anchor="e", font=("Segoe UI", 10, "bold"))
        self.pb_lbl.pack(side="right", padx=(10, 0))
        self.t_start = None
        self.pb_pct = 0
        self.pb_views = []          # zusätzliche Fortschrittsanzeigen in Unterfenstern
        self.nav_bar = ttk.Frame(bottom)
        self.back_btn = ttk.Button(self.nav_bar, text="◀ Zurück", style="Nav.TButton",
                                   command=lambda: self.show(self.cur - 1))
        self.back_btn.pack(side="left")
        self.next_btn = ttk.Button(self.nav_bar, text="Weiter ▶", style="Nav.TButton", command=self.next_step)
        self.next_btn.pack(side="right")

        self.page = ttk.Frame(main)
        self.page.pack(fill="both", expand=True)
        self.start_page = self.page_start()
        self.pages = [self.page_iphone(), self.page_import(), self.page_tags(),
                      self.page_dupes(), self.page_itunes()]

    def _nav(self, parent, key, text, cmd, big=False):
        from .ui_theme import BLUE as B, SIDE_BG, SIDE_HOVER
        row = tk.Frame(parent, bg=SIDE_BG, cursor="hand2")
        row.pack(fill="x")
        bar = tk.Frame(row, bg=SIDE_BG, width=4)
        bar.pack(side="left", fill="y")
        lbl = tk.Label(row, text=text, bg=SIDE_BG, fg=B, anchor="w", cursor="hand2",
                       font=("Segoe UI", 12 if big else 11, "bold" if big else "normal"), padx=12, pady=3)
        lbl.pack(side="left", fill="x", expand=True)

        def enter(_e):
            if self._nav_sel != key:
                lbl.configure(bg=SIDE_HOVER)
                row.configure(bg=SIDE_HOVER)

        def leave(_e):
            if self._nav_sel != key:
                lbl.configure(bg=SIDE_BG)
                row.configure(bg=SIDE_BG)
        for w in (row, lbl):
            w.bind("<Button-1>", lambda e: cmd())
            w.bind("<Enter>", enter)
            w.bind("<Leave>", leave)
        self.nav_items[key] = (row, bar, lbl)

    def select_nav(self, key):
        from .ui_theme import BLUE as B, SIDE_BG
        self._nav_sel = key
        for k, (row, bar, lbl) in self.nav_items.items():
            on = k == key
            row.configure(bg="white" if on else SIDE_BG)
            lbl.configure(bg="white" if on else SIDE_BG,
                          font=("Segoe UI", 12 if k == "start" else 11, "bold" if on or k == "start" else "normal"))
            bar.configure(bg=B if on else SIDE_BG)

    # ================= Startseite =================
    def page_start(self):
        from .ui_theme import BLUE as B, CARD_BORDER, CARD_SHADOW
        f = ttk.Frame(self.page)
        ttk.Label(f, text="Was möchtest du tun?", style="H1.TLabel").pack(anchor="w", pady=(0, 12))
        grid = ttk.Frame(f)
        grid.pack(fill="x")
        cards = [
            ("＋  Neue Musik hinzufügen", "Vom Stick, von der Festplatte oder aus Downloads – "
             "mit Prüfung, was du schon hast.", "Neue Musik", self.open_add_music),
            ("⇄  Aufs iPhone bringen", "iTunes mit deiner Bibliothek abgleichen, danach das iPhone "
             "synchronisieren.", "iTunes abgleichen", lambda: self.show(4, assist=False)),
            ("♪  Klingelton erstellen", "Klingel- und Hinweistöne aus deinen Titeln – mit Vorschlägen für "
             "Refrain und Loop.", "Klingeltöne", self.open_ringtones),
            ("▤  Bibliothek pflegen", "Übersicht, defekte Dateien, Dubletten und fehlende Cover oder "
             "Songtexte.", "Übersicht", lambda: self.open_library(0)),
        ]
        for i, (title, text, btn, cmd) in enumerate(cards):
            shadow = tk.Frame(grid, bg=CARD_SHADOW)
            shadow.grid(row=i // 2, column=i % 2, sticky="nsew", padx=(0 if i % 2 == 0 else 8, 0), pady=(0, 10))
            card = tk.Frame(shadow, bg="white", highlightthickness=1, highlightbackground=CARD_BORDER,
                            padx=16, pady=12)
            card.pack(fill="both", expand=True, pady=(0, 3))
            tk.Label(card, text=title, bg="white", fg=B, font=("Segoe UI", 13, "bold"),
                     anchor="w").pack(fill="x")
            desc = tk.Label(card, text=text, bg="white", fg="#555", font=("Segoe UI", 10), anchor="nw",
                            justify="left", wraplength=360, height=2)
            desc.pack(fill="x", pady=(4, 10))
            desc.bind("<Configure>", lambda e: e.widget.configure(wraplength=max(200, e.width - 4)))
            ttk.Button(card, text=btn, style="Card.TButton", command=cmd).pack(anchor="w")
        grid.columnconfigure(0, weight=1, uniform="c")
        grid.columnconfigure(1, weight=1, uniform="c")
        stat = ttk.Frame(f)
        stat.pack(fill="x", pady=(6, 0))
        self.stat_lbls = {}
        for i, (k, t) in enumerate((("titel", "Bibliothek"), ("sicherung", "Letzte Sicherung"),
                                    ("playlists", "Playlists gesichert"))):
            box = tk.Frame(stat, bg="#eaf1f8", padx=12, pady=8)
            box.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 8, 0))
            stat.columnconfigure(i, weight=1, uniform="s")
            tk.Label(box, text=t, bg="#eaf1f8", fg="#5f7a94", font=("Segoe UI", 9), anchor="w").pack(fill="x")
            lbl = tk.Label(box, text="…", bg="#eaf1f8", fg=B, font=("Segoe UI", 13, "bold"), anchor="w")
            lbl.pack(fill="x")
            self.stat_lbls[k] = lbl
        return f

    def refresh_start(self):
        from datetime import datetime
        from .ui_extras import last_backup_age_days
        age = last_backup_age_days(self.s)
        self.stat_lbls["sicherung"].configure(
            text="noch keine ⚠" if age is None else ("heute" if age < 1 else f"vor {int(age)} Tagen"
                                                      + (" ⚠" if age >= 7 else "")),
            fg=ORANGE if age is None or age >= 7 else BLUE)
        from .playlists import BACKUP_DIR
        d = Path(self.s["bibliothek"]) / BACKUP_DIR
        try:
            last = max((x for x in d.iterdir() if x.is_dir()), key=lambda x: x.name)
            dt = datetime.strptime(last.name[:17], "%Y-%m-%d_%H%M%S")
            txt = dt.strftime("heute %H:%M") if dt.date() == datetime.now().date() else dt.strftime("%d.%m.%Y")
        except (OSError, ValueError):
            txt = "noch nie"
        self.stat_lbls["playlists"].configure(text=txt)
        lib = Path(self.s["bibliothek"])

        def count():
            n = sum(1 for _ in iter_audio(lib)) if lib.is_dir() else 0
            self.q.put(("call", lambda: self.stat_lbls["titel"].configure(
                text=f"{n:,} Titel".replace(",", "."))))
        threading.Thread(target=count, daemon=True).start()

    def show_start(self):
        for p in self.pages:
            p.pack_forget()
        self.start_page.pack(fill="both", expand=True)
        self.nav_bar.pack_forget()
        self.cur = -1
        self.select_nav("start")
        self.assist_box.pack_forget()
        self.refresh_start()

    # ================= Hilfen =================
    @property
    def lib(self):
        if threading.current_thread() is not threading.main_thread():
            return self.cur_lib
        return Path(self.s["bibliothek"])

    def load_status(self):
        try:
            return json.loads((Path(self.s["bibliothek"]) / STATUS_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def save_status(self):
        try:
            Path(self.s["bibliothek"]).mkdir(parents=True, exist_ok=True)
            (Path(self.s["bibliothek"]) / STATUS_FILE).write_text(
                json.dumps(self.status, indent=1, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    def mark(self, key, summary, done=True):
        self.status[key] = {"done": done, "summary": summary}
        self.save_status()
        self.refresh_steps()
        self.result_lbls[key].configure(text=("✓ " if done else "⚠ ") + summary,
                                        foreground=GREEN if done else ORANGE)

    def done(self, key):
        return self.status.get(key, {}).get("done", False)

    def locked(self, i):
        return STEPS[i][0] == "itunes" and not self.done("iphone")

    def first_open_step(self):
        for i, (k, _t) in enumerate(STEPS):
            if not self.done(k):
                return i
        return len(STEPS) - 1

    def refresh_steps(self):
        from .ui_theme import SIDE_BG
        for i, (k, t) in enumerate(STEPS):
            if self.locked(i):
                icon, fg = "🔒", "#888"
            elif self.done(k):
                icon, fg = "✓", GREEN
            elif i == self.cur and self.assist:
                icon, fg = "●", BLUE
            else:
                icon, fg = "○", "#333"
            extra = " (optional)" if k in OPTIONAL else ""
            on = self.assist and i == self.cur
            self.step_btns[i].configure(text=f"{icon}  {i + 1}. {t}{extra}", fg=fg, bg="white" if on else SIDE_BG,
                                        font=("Segoe UI", 10, "bold" if on else "normal"))

    def show(self, i, assist=True):
        if i < 0 or i >= len(STEPS):
            return
        if assist and self.locked(i):
            messagebox.showinfo("Noch gesperrt", "Bitte zuerst Schritt 1 „iPhone sichern“ erledigen "
                                "(oder dort „nicht nötig“ wählen). Sonst könnte iTunes beim Synchronisieren "
                                "Musik auf dem iPhone ersetzen, die noch nirgends gesichert ist.")
            return
        self.start_page.pack_forget()
        for p in self.pages:
            p.pack_forget()
        self.cur = i
        self.assist = assist
        self.pages[i].pack(fill="both", expand=True)
        for j, lbl in enumerate(self.page_titles):
            num, title = j + 1, STEPS[j][1] if j != 2 else "Titel ergänzen (optional)"
            lbl.configure(text=f"Schritt {num}: {title}" if assist else title.replace(" (optional)", ""))
        if hasattr(self, "skip_tags_btn"):
            if assist:
                self.skip_tags_btn.pack(side="left", before=self.skip_tags_btn.master.winfo_children()[-1])
            else:
                self.skip_tags_btn.pack_forget()
        if assist:
            self.assist_box.pack(fill="x", after=self.nav_items["assist"][0])
            self.nav_bar.pack(side="top", fill="x", pady=(8, 0), before=self.pb.master)
            self.back_btn.state(["disabled"] if i == 0 else ["!disabled"])
            self.next_btn.configure(text="Fertig ✓" if i == len(STEPS) - 1 else "Weiter ▶")
            self.select_nav("assist")
        else:
            self.assist_box.pack_forget()
            self.nav_bar.pack_forget()
            self.select_nav({2: "tags", 3: "dupes", 4: "itunes"}.get(i, "assist"))
        self.refresh_steps()
        if STEPS[i][0] == "iphone":
            self.poll_device()
        if STEPS[i][0] == "import":
            self.scan_sources()
        if STEPS[i][0] == "dupes":
            self.refresh_runs()

    def next_step(self):
        k = STEPS[self.cur][0]
        if self.cur == len(STEPS) - 1:
            messagebox.showinfo("Fertig", "Alle Schritte sind durch. Für den Alltag findest du alles "
                                "links in der Leiste – viel Spaß mit deiner Musik!")
            self.show_start()
            return
        if not self.done(k) and k not in OPTIONAL:
            if not messagebox.askyesno("Schritt noch offen", "Dieser Schritt ist noch nicht erledigt. Trotzdem weiter?"):
                return
        self.show(self.cur + 1)

    def toggle_log(self):
        self.log_visible = not self.log_visible
        if self.log_visible:
            self.logbox.pack(side="bottom", fill="x", pady=(4, 0))
            self.det_btn.configure(text="Details ausblenden ▴")
        else:
            self.logbox.pack_forget()
            self.det_btn.configure(text="Details anzeigen ▾")

    def log(self, msg):
        self.q.put(("log", msg))

    def progress(self, i, n):
        self.q.put(("pb", (i, n)))

    def poll(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "log":
                    self.logbox.configure(state="normal")
                    self.logbox.insert("end", val + "\n")
                    self.logbox.see("end")
                    self.logbox.configure(state="disabled")
                elif kind == "pb":
                    i, n = val
                    self.pb.configure(maximum=max(1, n), value=i)
                    self.pb_pct = max(0, min(100, int(100 * i / max(1, n))))
                    self._views(value=(i, max(1, n)))
                elif kind == "call":
                    val()
        except queue.Empty:
            pass
        if self.busy and self.t_start is not None:
            txt = f"{self.pb_pct} %   ·   verstrichen {fmt_dur(time.monotonic() - self.t_start)}"
            self.pb_lbl.configure(text=txt)
            self._views(text=txt)
        self.after(100, self.poll)

    def task(self, fn, done=None, quiet=False):
        if self.busy:
            if not quiet:
                messagebox.showinfo("Bitte warten", "Es läuft noch eine Aufgabe.")
            return
        self.busy = True
        self.stop_flag = False
        self.cur_lib = Path(self.s["bibliothek"])
        self.log(f"— Start: Bibliothek = {self.cur_lib}")
        self.pb.configure(value=0)
        self.pb_pct = 0
        self._views(value=(0, 1), text="startet …")
        self.t_start = time.monotonic()

        def runner():
            try:
                res = fn()
                if done:
                    self.q.put(("call", lambda: done(res)))
            except Exception as e:
                import traceback
                msg = str(e)
                self.log(f"Fehler: {msg}")
                tb = traceback.extract_tb(e.__traceback__)
                where = " → ".join(f"{Path(fr.filename).name}:{fr.lineno} {fr.name}" for fr in tb[-4:])
                self.log(f"   Stelle: {where}")
                self.q.put(("call", lambda: messagebox.showerror(
                    "Fehler", f"{msg}\n\nMehr dazu unter „Details anzeigen“.")))
            finally:
                took = fmt_dur(time.monotonic() - self.t_start)
                self.busy = False
                self.q.put(("call", lambda: (self.pb.configure(value=self.pb["maximum"]),
                                             self.pb_lbl.configure(text=f"fertig nach {took}"),
                                             self._views(value=(1, 1), text=f"fertig nach {took}"))))
        threading.Thread(target=runner, daemon=True).start()

    def _views(self, value=None, text=None):
        """Fortschritt an alle offenen Unterfenster weitergeben."""
        alive = []
        for v in self.pb_views:
            try:
                if not v.winfo_exists():
                    continue
                if value is not None:
                    v.bar.configure(maximum=value[1], value=value[0])
                if text is not None:
                    v.lbl.configure(text=text)
                alive.append(v)
            except tk.TclError:
                pass
        self.pb_views = alive

    def do_stop(self):
        self.stop_flag = True

    def _page(self, num, title, text):
        f = ttk.Frame(self.page)
        lbl = ttk.Label(f, text=f"Schritt {num}: {title}", style="H1.TLabel")
        lbl.pack(anchor="w")
        if not hasattr(self, "page_titles"):
            self.page_titles = []
        self.page_titles.append(lbl)
        ttk.Label(f, text=text, style="Info.TLabel", wraplength=820, justify="left").pack(anchor="w", pady=(6, 12))
        return f

    def _result(self, f, key):
        if not hasattr(self, "result_lbls"):
            self.result_lbls = {}
        st = self.status.get(key)
        lbl = ttk.Label(f, text="", style="Result.TLabel", wraplength=820, justify="left")
        if st:
            lbl.configure(text=("✓ " if st.get("done") else "⚠ ") + st.get("summary", ""),
                          foreground=GREEN if st.get("done") else ORANGE)
        lbl.pack(anchor="w", pady=(12, 0), side="bottom")
        self.result_lbls[key] = lbl

    def on_close(self):
        self.destroy()

    # ================= Sicherheitsprüfung Bibliothek =================
    def lib_unsafe(self, path=None):
        """Die Bibliothek muss ein eigener Ordner sein – nicht der ganze Musik- oder Benutzerordner."""
        p = Path(path or self.s["bibliothek"])
        try:
            p = p.resolve()
        except OSError:
            return False
        home = Path.home().resolve()
        bad = {home, (home / "Music").resolve(), (home / "Musik").resolve(), Path(p.anchor)}
        return p in bad

    def check_library(self):
        if not self.lib_unsafe():
            return
        target = Path.home() / "Music" / "MusikBibliothek"
        if not messagebox.askyesno(
                "Bibliothek umstellen",
                f"Als Bibliothek ist dein ganzer Ordner\n{self.s['bibliothek']}\neingetragen. Dadurch bearbeitet "
                f"das Programm deine Original-Dateien direkt und sortiert sie um.\n\n"
                f"Empfohlen (ein Klick):\n1. Alle Verschiebungen aus „Titel ergänzen“ rückgängig machen – deine "
                f"Dateien kommen an ihren alten Platz zurück (ergänzte Cover/Songtexte bleiben drin).\n"
                f"2. Danach einen eigenen Ordner als Bibliothek verwenden:\n{target}\n\nJetzt so umstellen?"):
            return
        old = Path(self.s["bibliothek"])

        def done(_r):
            self.s["bibliothek"] = str(target)
            save_settings(self.s)
            self.status = self.load_status()
            self._scanned = False
            self.refresh_steps()
            for k, lbl in self.result_lbls.items():
                lbl.configure(text="")
            messagebox.showinfo("Umgestellt", f"Fertig. Die Bibliothek ist jetzt\n{target}\n\nWeiter mit Schritt 2 "
                                "„Musik übernehmen“: Dort deine Ordner (MP3, Discofox, iTunes) übernehmen – "
                                "die Originale bleiben dabei unverändert.")
            self.show(1)
        self.task(lambda: undo_renames(old, self.log), done)

    def backup_reminder(self):
        if self.refresh_backup_hint() and self.status.get("import", {}).get("done"):
            age = self.s.get("letzte_sicherung")
            self.log("Hinweis: " + ("Noch keine Sicherung gemacht" if not age else "Letzte Sicherung ist über 7 Tage "
                     "her") + " – links „Sicherung“.")
            if messagebox.askyesno("Sicherung", ("Du hast noch keine Sicherung deiner Musik gemacht." if not age else
                                                "Deine letzte Sicherung ist über eine Woche her.")
                                   + "\n\nJetzt die Sicherung öffnen?"):
                self.open_backup()

    def guard(self):
        """Vor Schritten, die Dateien ändern: unsichere Bibliothek abfangen."""
        if self.lib_unsafe():
            self.check_library()
            return False
        return True

    # ================= Schritt 1: iPhone =================
    def page_iphone(self):
        f = self._page(1, "iPhone sichern",
                       "Kopiert alle Musik, Playlists und Klingeltöne, die per iTunes aufs iPhone kamen, auf den PC. "
                       "Auf dem iPhone wird nichts verändert.\n\n"
                       "Bitte iTunes dafür GESCHLOSSEN lassen – sonst startet es beim Anstecken womöglich eine "
                       "Synchronisierung. Einmalig zur Sicherheit in iTunes: Bearbeiten → Einstellungen → Geräte → "
                       "„Automatische Synchronisierung … verhindern“ anhaken, iTunes wieder schließen.\n\n"
                       "iPhone per USB-Kabel anschließen, entsperren und „Diesem Computer vertrauen“ bestätigen.")
        self.dev_lbl = tk.Label(f, text="iPhone-Status wird geprüft …", font=("Segoe UI", 12, "bold"),
                                fg="#555", anchor="w")
        self.dev_lbl.pack(anchor="w", pady=(0, 10))
        row = ttk.Frame(f)
        row.pack(anchor="w")
        ttk.Button(row, text="iPhone-Musik sichern", style="Big.TButton", command=self.do_iphone).pack(side="left")
        ttk.Button(row, text="Abbrechen", command=self.do_stop).pack(side="left", padx=8)
        ttk.Button(f, text="Dieser Schritt ist nicht nötig (auf dem iPhone ist keine Musik, die sonst fehlt)",
                   command=lambda: self.mark("iphone", "Übersprungen – keine Sicherung nötig.")).pack(anchor="w", pady=14)
        self._result(f, "iphone")
        return f

    def poll_device(self):
        if STEPS[self.cur][0] != "iphone" or not self.winfo_exists():
            return
        if not self.busy and not getattr(self, "_dev_checking", False):
            self._dev_checking = True

            def check():
                from .iphone import device_status
                ok, txt = device_status()
                self.q.put(("call", lambda: self._dev_show(ok, txt)))
            threading.Thread(target=check, daemon=True).start()
        self.after(4000, self.poll_device)

    def _dev_show(self, ok, txt):
        self._dev_checking = False
        self.dev_lbl.configure(text=("📱 " if ok else "⚠ ") + txt, fg=GREEN if ok else ORANGE)

    def do_iphone(self):
        if not self.guard():
            return
        from .iphone import backup_iphone

        def done(r):
            r = r or {}
            if "fehlermeldung" in r:
                self.mark("iphone", r["fehlermeldung"], done=False)
            elif r.get("abgebrochen"):
                self.mark("iphone", "Abgebrochen – beim nächsten Start geht es an der Stelle weiter.", done=False)
            else:
                txt = (f"{r['neu'] + r['vorhanden']} Titel gesichert ({r['neu']} neu), "
                       f"{r['playlists']} Playlists und {r.get('toene', 0)} neue Klingeltöne übernommen.")
                if r["fehler"]:
                    txt += f" {r['fehler']} Dateien konnten nicht gelesen werden (siehe Details)."
                self.mark("iphone", txt, done=True)
        rt_dir = self.s["klingelton_ordner"]
        self.task(lambda: backup_iphone(self.lib, self.log, self.progress, lambda: self.stop_flag, rt_dir), done)

    # ================= Schritt 2: Übernehmen =================
    def page_import(self):
        f = self._page(2, "Musik übernehmen",
                       "Sammelt deine Musik von allen Orten in einer Bibliothek – inklusive Unterordnern. "
                       "Die Dateien werden kopiert, die Originale bleiben unverändert. Gefundene Musikordner sind "
                       "unten schon vorgeschlagen; weitere fügst du mit „Ordner hinzufügen“ dazu. "
                       "Doppelte Titel sind kein Problem – die räumt Schritt 4 auf. Später für neue Musik "
                       "einfach links „➕ Neue Musik hinzufügen“ nehmen.\n"
                       "Amazon-Käufe vorher in der Amazon-Music-App für PC herunterladen (Bibliothek → Musik → "
                       "Gekauft → Download). Prime-/Unlimited-Titel sind kopiergeschützt und gehen nicht. "
                       "iTunes muss für diesen Schritt nicht geöffnet sein.")
        cols = ("an", "ordner", "titel", "groesse", "neu")
        self.src_tree = ttk.Treeview(f, columns=cols, show="headings", height=7)
        for c, t, w in zip(cols, ("", "Ordner", "Musikdateien", "Größe", "Neu zu kopieren"), (36, 500, 100, 90, 120)):
            self.src_tree.heading(c, text=t)
            self.src_tree.column(c, width=w, stretch=c == "ordner")
        self.src_tree.pack(fill="x")
        self.src_tree.bind("<Double-1>", self._toggle_src)
        self.src_tree.bind("<space>", self._toggle_src)
        ttk.Label(f, text="Doppelklick auf eine Zeile setzt oder entfernt den Haken.", foreground="#555").pack(anchor="w")
        row = ttk.Frame(f)
        row.pack(anchor="w", pady=10)
        ttk.Button(row, text="Ausgewählte übernehmen", style="Big.TButton", command=self.do_import).pack(side="left")
        ttk.Button(row, text="Ordner hinzufügen …", command=self.add_source).pack(side="left", padx=8)
        ttk.Button(row, text="💿 Audio-CD einlesen …", command=self.do_cd).pack(side="left")
        self.space_lbl = ttk.Label(f, text="")
        self.space_lbl.pack(anchor="w")
        self._result(f, "import")
        return f

    def do_cd(self):
        if not IS_WIN:
            messagebox.showinfo("Nur Windows", "Diese Funktion gibt es nur unter Windows.")
            return
        if not self.guard():
            return
        if not messagebox.askyesno("Audio-CD einlesen", (
                "So geht’s:\n1. CD ins Laufwerk legen.\n2. iTunes zeigt die CD an und holt die Titelnamen aus "
                "dem Internet. Fragt iTunes „CD importieren?“, bitte „Nein“ wählen – das Einlesen übernimmt das "
                "Programm.\n3. Dann hier auf „Ja“.\n\nDie Titel werden als MP3 in die Bibliothek gelegt und in "
                "iTunes aufgenommen. Die Qualität (Bitrate) stellst du in iTunes ein: Bearbeiten → Einstellungen → "
                "Allgemein → Importeinstellungen → MP3-Codierer, z. B. „Benutzerdefiniert … 256 kbit/s“.\n\n"
                "CD jetzt einlesen?")):
            return

        def work():
            from .itunes import import_cd
            return import_cd(self.lib, self.log, self.progress)

        def done(r):
            if r:
                messagebox.showinfo("CD eingelesen", f"„{r['album']}“: {r['titel']} Titel sind jetzt in deiner "
                                    "Bibliothek und in iTunes.\nDie CD kann raus.")
        self.task(work, done)

    def candidate_sources(self):
        music = Path.home() / "Music"
        lib = Path(self.s["bibliothek"]).resolve()
        cands = []
        if music.is_dir():
            for d in sorted(music.iterdir()):
                if not d.is_dir() or d.name.startswith((".", "_")) or d.resolve() == lib:
                    continue
                if d.name.lower() == "itunes":
                    m = d / "iTunes Media" / "Music"
                    if m.is_dir():
                        cands.append(m)
                    continue
                cands.append(d)
        for extra in self.s.get("quellordner", []):
            if Path(extra).is_dir() and Path(extra) not in cands:
                cands.append(Path(extra))
        return cands

    def scan_sources(self, force=False):
        if getattr(self, "_scanned", False) and not force:
            return
        self._scanned = True
        self.src_tree.delete(*self.src_tree.get_children())
        self._src_sizes = {}
        paths = self.candidate_sources()
        for c in paths:
            self.src_tree.insert("", "end", iid=str(c), values=("☑", str(c), "zähle …", "", ""))
        self._count_sources(paths)

    def _add_src_row(self, path):
        iid = str(path)
        if self.src_tree.exists(iid):
            return
        self.src_tree.insert("", "end", iid=iid, values=("☑", iid, "zähle …", "", ""))
        self._count_sources([path])

    def _count_sources(self, paths):
        """Zählt im Hintergrund (ein einziger Thread): Dateien, Größe und was davon wirklich neu zu kopieren ist."""
        from .library import IMPORT_MAP, load_chain, load_map, resolve_path
        libp = Path(self.s["bibliothek"])
        imap = load_map(libp, IMPORT_MAP)
        chain = load_chain(libp)
        if not hasattr(self, "_src_sizes"):
            self._src_sizes = {}

        def count():
            for path in paths:
                iid = str(path)
                n = size = new = 0
                for p in iter_audio(Path(path)):
                    n += 1
                    try:
                        sz = p.stat().st_size
                    except OSError:
                        continue
                    size += sz
                    tgt = imap.get(str(p))
                    if not (tgt and resolve_path(libp, tgt, chain)):
                        new += sz
                self._src_sizes[iid] = new

                def upd(iid=iid, n=n, size=size, new=new):
                    if self.src_tree.exists(iid):
                        self.src_tree.item(iid, values=(self.src_tree.item(iid, "values")[0], iid, n,
                                                        fmt_size(size), fmt_size(new) if new else "–"))
                self.q.put(("call", upd))
        threading.Thread(target=count, daemon=True).start()

    def _toggle_src(self, _e):
        for iid in self.src_tree.selection():
            v = list(self.src_tree.item(iid, "values"))
            v[0] = "☐" if v[0] == "☑" else "☑"
            self.src_tree.item(iid, values=v)

    def add_source(self):
        d = filedialog.askdirectory(initialdir=str(Path.home() / "Music"))
        if d:
            lst = self.s.setdefault("quellordner", [])
            if d not in lst:
                lst.append(d)
                save_settings(self.s)
            self._add_src_row(Path(d))

    def do_import(self):
        if not self.guard():
            return
        sel = [iid for iid in self.src_tree.get_children() if self.src_tree.item(iid, "values")[0] == "☑"]
        if not sel:
            messagebox.showinfo("Nichts ausgewählt", "Bitte mindestens einen Ordner anhaken.")
            return
        need = sum(self._src_sizes.get(i, 0) for i in sel)
        lib = Path(self.s["bibliothek"])
        probe = lib if lib.exists() else lib.parent
        while not probe.exists() and probe != probe.parent:
            probe = probe.parent
        free = shutil.disk_usage(str(probe)).free
        self.space_lbl.configure(text=f"Neu zu kopieren: {fmt_size(need)}, frei: {fmt_size(free)}")
        if need > free * 0.95:
            messagebox.showwarning("Zu wenig Speicherplatz",
                                   f"Für die Kopie werden {fmt_size(need)} gebraucht, frei sind nur "
                                   f"{fmt_size(free)}. Bitte Platz schaffen oder weniger Ordner wählen.")
            return

        def work():
            total = 0
            for i, src in enumerate(sel, 1):
                self.log(f"[{i}/{len(sel)}] {src}")
                total += import_folder(Path(src), self.lib, self.log, self.progress) or 0
            return total

        def done(n):
            self.mark("import", f"{len(sel)} Ordner übernommen, {n} Titel neu in der Bibliothek.")
            self.scan_sources(force=True)
        self.task(work, done)

    # ================= Schritt 3: Titel ergänzen =================
    def page_tags(self):
        f = self._page(3, "Titel ergänzen (optional)",
                       "Ergänzt fehlende Angaben, ohne Vorhandenes zu überschreiben: Interpret und Titel bei "
                       "unbenannten Songs (per Audio-Fingerabdruck erkannt, sonst aus dem Dateinamen), Cover-Bilder "
                       "und Songtexte. Die Songs werden danach automatisch richtig einsortiert.\n"
                       "Für die Erkennung per Fingerabdruck brauchst du einmalig einen kostenlosen Schlüssel von "
                       "AcoustID (siehe Einstellungen). Songtexte stammen aus der freien Datenbank LRCLIB und sind "
                       "nur für den privaten Gebrauch. Braucht eine Internetverbindung; iTunes darf geschlossen sein.")
        self.t_names = tk.BooleanVar(value=True)
        self.t_covers = tk.BooleanVar(value=True)
        self.t_lyrics = tk.BooleanVar(value=True)
        for var, txt in ((self.t_names, "Fehlende Interpreten und Titel ergänzen"),
                         (self.t_covers, "Fehlende Cover ergänzen (braucht AcoustID-Schlüssel)"),
                         (self.t_lyrics, "Songtexte ergänzen")):
            ttk.Checkbutton(f, text=txt, variable=var).pack(anchor="w", pady=2)
        self.key_lbl = ttk.Label(f, text="")
        self.key_lbl.pack(anchor="w", pady=(6, 0))
        self._key_hint()
        row = ttk.Frame(f)
        row.pack(anchor="w", pady=10)
        ttk.Button(row, text="Titel ergänzen", style="Big.TButton", command=self.do_tags).pack(side="left")
        ttk.Button(row, text="Abbrechen", command=self.do_stop).pack(side="left", padx=8)
        self.skip_tags_btn = ttk.Button(row, text="Überspringen", command=lambda: (
            self.mark("tags", "Übersprungen."), self.show(self.cur + 1)))
        self.skip_tags_btn.pack(side="left")
        ttk.Button(row, text="Umsortierung rückgängig …", command=self.do_undo_renames).pack(side="left", padx=(24, 0))
        row2 = ttk.Frame(f)
        row2.pack(anchor="w", pady=(4, 0))
        ttk.Button(row2, text="👤 Interpreten vereinheitlichen …", command=self.open_artists).pack(side="left")
        ttk.Label(row2, text="  z. B. „Billi Ocean“ und „Billy Ocean“ zusammenführen", foreground="#555"
                  ).pack(side="left")
        self._result(f, "tags")
        return f

    def do_undo_renames(self):
        if not messagebox.askyesno("Rückgängig?", "Alle Dateien, die „Titel ergänzen“ umbenannt oder in andere "
                                   "Ordner verschoben hat, an ihren alten Platz zurücklegen?\n"
                                   "Ergänzte Cover und Songtexte bleiben in den Dateien."):
            return
        self.task(lambda: undo_renames(self.lib, self.log),
                  lambda r: messagebox.showinfo("Rückgängig", f"{r[0]} Dateien zurückgelegt."
                                                + (f"\n{r[1]} ließen sich nicht zurücklegen (siehe Details)."
                                                   if r[1] else "")))

    def _key_hint(self):
        if not acoustid_app_key(self.s):
            self.key_lbl.configure(text="Kein AcoustID-Anwendungsschlüssel – nur Dateinamen und Songtexte werden "
                                        "genutzt (⚙ Einstellungen).", foreground=ORANGE)
        elif not (self.s.get("acoustid_user_key") or "").strip():
            self.key_lbl.configure(text="AcoustID bereit ✓  ·  Dein persönlicher Benutzerschlüssel fehlt noch – ab "
                                        "1.1.2027 nötig (⚙ Einstellungen → „Schlüssel holen …“).",
                                   foreground=ORANGE)
        else:
            self.key_lbl.configure(text="AcoustID bereit ✓ (mit deinem Benutzerschlüssel)", foreground=GREEN)

    def do_tags(self):
        if not self.guard():
            return
        from .tagger import enrich
        opts = {"names": self.t_names.get(), "covers": self.t_covers.get(), "lyrics": self.t_lyrics.get(),
                "acoustid_key": acoustid_app_key(self.s),
                "acoustid_user_key": self.s.get("acoustid_user_key", ""),
                "kontakt_email": self.s.get("kontakt_email", "")}

        def done(st):
            self.mark("tags", f"{st['namen']}× Interpret/Titel, {st['cover']} Cover und {st['texte']} Songtexte "
                              f"ergänzt; {st['nicht_gefunden']} Songs nicht erkannt.")
        use_it = IS_WIN and self.done("itunes")

        def work():
            from .library import RENAME_MAP, load_map
            it = snap = None
            if use_it:
                from .itunes import ITunes, backup_itunes_library
                try:
                    backup_itunes_library(self.log, self.lib)
                    it = ITunes(self.log)
                    self.log("iTunes-Einträge werden vorgemerkt …")
                    snap = it.snapshot(self.progress)
                except Exception as e:
                    self.log(f"iTunes nicht erreichbar ({e}) – nur die Dateien werden ergänzt.")
                    it = None
            before = load_map(self.lib, RENAME_MAP)
            st = enrich(self.lib, opts, self.log, self.progress, lambda: self.stop_flag)
            if it is not None:
                moves = {a: b for a, b in load_map(self.lib, RENAME_MAP).items() if before.get(a) != b}
                if moves:
                    try:
                        it.relocate(snap, moves, self.progress)
                        it.fix_dead(self.progress)
                    except Exception as e:
                        self.log(f"iTunes konnte nicht vollständig angepasst werden ({e}) – in Schritt 5 "
                                 "„Leere Einträge (!) bereinigen“ ausführen.")
            return st
        self.task(work, done)

    # ================= Schritt 4: Dubletten =================
    def page_dupes(self):
        f = self._page(4, "Dubletten bereinigen",
                       "Findet Titel, die mehrfach vorhanden sind, und behält jeweils die beste Version "
                       "(verlustfrei > höhere Bitrate > höhere Abtastrate > mit Cover). Schlechtere Kopien werden "
                       "nicht gelöscht, sondern nur in den Ordner „_Dubletten_Papierkorb“ verschoben – und lassen "
                       "sich unten mit einem Klick zurückholen. Doppelklick auf eine Zeile nimmt sie aus, ▸ klappt die einzelnen Dateien auf. "
                       "iTunes muss nicht geöffnet sein.")
        self.fp_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(f, text="Audio-Fingerabdruck verwenden (genauer, etwas langsamer)",
                        variable=self.fp_var).pack(anchor="w")
        self.loose_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(f, text="Auch mögliche Dubletten zeigen (z. B. mit „Remix“, „Radio Edit“, bis 10 s Unterschied) "
                                "– braun, nicht angehakt",
                        variable=self.loose_var).pack(anchor="w")
        self.dupe_it_var = tk.BooleanVar(value=IS_WIN)
        ttk.Checkbutton(f, text="iTunes gleich mit anpassen (Playlists auf die behaltene Version umstellen) – "
                                "nur nötig, wenn Schritt 5 schon gelaufen ist", variable=self.dupe_it_var
                        ).pack(anchor="w")
        cols = ("an", "titel", "behalten", "weg")
        self.tree = ttk.Treeview(f, columns=cols, show="tree headings", height=8)
        self.tree.column("#0", width=28, stretch=False)
        for c, t, w in zip(cols, ("", "Interpret – Titel", "Behalten", "Wird verschoben"), (36, 320, 200, 280)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, stretch=c != "an")
        self.tree.tag_configure("moeglich", foreground="#8a5a00")
        self.tree.tag_configure("datei", foreground="#555")
        self.tree.pack(fill="both", expand=True, pady=6)
        self.tree.bind("<Double-1>", self.toggle_group)
        prow = ttk.Frame(f)
        prow.pack(fill="x", pady=(0, 6))
        ttk.Button(prow, text="Keine anhaken", style="Chip.TButton",
                   command=lambda: self.set_groups(None)).pack(side="right")
        ttk.Button(prow, text="Alle sicheren anhaken", style="Chip.TButton",
                   command=lambda: self.set_groups("sicher")).pack(side="right", padx=6)
        ttk.Button(prow, text="▶ Anhören", style="Chip.TButton", command=self.dupe_play).pack(side="left")
        ttk.Button(prow, text="Diese Version behalten", style="Chip.TButton",
                   command=self.dupe_keep_this).pack(side="left", padx=6)
        ttk.Button(prow, text="Im Ordner zeigen", style="Chip.TButton", command=self.dupe_reveal).pack(side="left")
        row = ttk.Frame(f)
        row.pack(anchor="w")
        ttk.Button(row, text="Dubletten suchen", style="Big.TButton", command=self.do_find).pack(side="left")
        ttk.Button(row, text="Ausgewählte bereinigen", style="Big.TButton", command=self.do_clean).pack(side="left", padx=8)
        undo = ttk.LabelFrame(f, text=" Rückgängig machen ", padding=8)
        undo.pack(fill="x", pady=(10, 0))
        self.run_var = tk.StringVar()
        self.run_cb = ttk.Combobox(undo, textvariable=self.run_var, state="readonly", width=48)
        self.run_cb.pack(side="left")
        ttk.Button(undo, text="Dateien zurückholen", command=self.do_restore).pack(side="left", padx=8)
        ttk.Button(undo, text="Papierkorb-Ordner öffnen",
                   command=lambda: open_folder(Path(self.s["bibliothek"]) / dedupe.TRASH)).pack(side="left")
        self._result(f, "dupes")
        return f

    def refresh_runs(self):
        lib = Path(self.s["bibliothek"])
        self._runs = [(d, n, lib) for d, n in dedupe.list_runs(lib)]
        # Bereinigungen aus der Zeit, als der ganze Musik-Ordner als Bibliothek eingetragen war
        old = Path.home() / "Music"
        if old.resolve() != lib.resolve():
            self._runs += [(d, n, old) for d, n in dedupe.list_runs(old)]
        art = {"Dateien_pruefen": " (Dateien prüfen)", "macOS-Begleitdateien": " (macOS-Begleitdateien)",
               "Neue_Musik": " (ersetzt durch bessere Version)"}
        labels = [f"Bereinigung vom {d.name[:10]} {d.name[11:13]}:{d.name[13:15]} Uhr{art.get(d.name[18:], '')}"
                  f" – {n} Dateien"
                  + ("  (alt, in deinen Original-Ordnern)" if base != lib else "")
                  for d, n, base in self._runs]
        self.run_cb.configure(values=labels or ["(noch keine Bereinigung)"])
        self.run_var.set(labels[0] if labels else "(noch keine Bereinigung)")

    def do_restore(self):
        if not getattr(self, "_runs", None):
            return
        i = self.run_cb.current()
        d, n, base = self._runs[max(0, i)]
        if not messagebox.askyesno("Zurückholen?", f"{n} Dateien wieder an ihren alten Platz legen?\n({base})"):
            return
        self.task(lambda: dedupe.restore(base, d, self.log),
                  lambda k: (self.refresh_runs(), self.mark("dupes", f"{k} Dateien zurückgeholt – "
                                                                     "bei Bedarf erneut bereinigen.", done=False)))

    def do_find(self):
        if not self.guard():
            return
        self.tree.delete(*self.tree.get_children())
        fp, loose = self.fp_var.get(), self.loose_var.get()
        self.task(lambda: dedupe.find_duplicates(self.lib, self.log, self.progress, fp, loose=loose),
                  self.show_groups)

    def show_groups(self, groups):
        self.groups = groups
        for g in groups:
            g["an"] = not g.get("moeglich")
        self._fill_groups()
        if not groups:
            self.mark("dupes", "Keine Dubletten gefunden – alles sauber.")
        else:
            n_m = sum(1 for g in groups if g.get("moeglich"))
            if n_m:
                self.log(f"{len(groups) - n_m} sichere Dubletten (angehakt), {n_m} mögliche (braun, nicht angehakt "
                         "– aufklappen, anhören, bei Bedarf per Doppelklick anhaken).")

    def _fill_groups(self):
        lib = Path(self.s["bibliothek"])
        open_ = {i for i in self.tree.get_children() if self.tree.item(i, "open")}
        self.tree.delete(*self.tree.get_children())

        def rel(t):
            try:
                return str(t.path.relative_to(lib))
            except ValueError:
                return str(t.path)
        for i, g in enumerate(self.groups):
            k = g["keep"]
            tag = ("moeglich",) if g.get("moeglich") else ()
            pre = "möglich: " if g.get("moeglich") else ""
            iid = str(i)
            self.tree.insert("", "end", iid=iid, open=iid in open_, tags=tag, values=(
                "☑" if g["an"] else "☐", f"{pre}{k.artist or '?'} – {k.title}", dedupe.describe(k),
                " | ".join(dedupe.describe(d) for d in g["drop"]) + f"  ({len(g['drop'])}×)"))
            self.tree.insert(iid, "end", iid=f"{i}:k", tags=("datei",),
                             values=("", f"✔ behalten: {rel(k)}", f"{int(k.duration // 60)}:{int(k.duration % 60):02d} min", ""))
            for j, d in enumerate(g["drop"]):
                self.tree.insert(iid, "end", iid=f"{i}:{j}", tags=("datei",),
                                 values=("", f"✖ weg: {rel(d)}", "",
                                         f"{dedupe.describe(d)}, {int(d.duration // 60)}:{int(d.duration % 60):02d} min"))

    def set_groups(self, mode):
        for g in self.groups:
            g["an"] = mode == "sicher" and not g.get("moeglich")
        self._fill_groups()

    def toggle_group(self, _e):
        for iid in self.tree.selection():
            if ":" in iid:
                continue
            g = self.groups[int(iid)]
            g["an"] = not g["an"]
            v = list(self.tree.item(iid, "values"))
            v[0] = "☑" if g["an"] else "☐"
            self.tree.item(iid, values=v)

    def _dupe_sel(self):
        sel = self.tree.selection()
        if not sel or not self.groups:
            messagebox.showinfo("Zeile wählen", "Bitte zuerst eine Zeile anklicken (aufklappen mit ▸ zeigt die "
                                "einzelnen Dateien).")
            return None, None
        iid = sel[0]
        if ":" not in iid:
            g = self.groups[int(iid)]
            return g, g["keep"]
        gi, j = iid.split(":")
        g = self.groups[int(gi)]
        return g, (g["keep"] if j == "k" else g["drop"][int(j)])

    def dupe_play(self):
        _g, t = self._dupe_sel()
        if t is not None:
            from .ui_library import play
            play(t.path)

    def dupe_reveal(self):
        _g, t = self._dupe_sel()
        if t is not None:
            from .ui_library import show_in_folder
            show_in_folder(t.path)

    def dupe_keep_this(self):
        g, t = self._dupe_sel()
        if t is None or t is g["keep"]:
            return
        g["drop"] = [g["keep"]] + [d for d in g["drop"] if d is not t]
        g["keep"] = t
        g["an"] = True
        self._fill_groups()
        self.tree.selection_set(str(self.groups.index(g)))

    def do_clean(self):
        sel = [g for g in self.groups if g.get("an")]
        if not sel:
            messagebox.showinfo("Nichts ausgewählt", "Erst „Dubletten suchen“ ausführen.")
            return
        n = sum(len(g["drop"]) for g in sel)
        if not messagebox.askyesno("Bereinigen?", f"{n} schlechtere Kopien in den Papierkorb-Ordner verschieben?"):
            return

        def done(_r):
            self.tree.delete(*self.tree.get_children())
            self.refresh_runs()
            self.mark("dupes", f"{n} doppelte Kopien aussortiert, jeweils die beste Version behalten.")
        use_it = IS_WIN and self.dupe_it_var.get() and self.done("itunes")

        def work():
            it = snap = pl_dir = None
            lib = self.lib
            if use_it:
                from .itunes import ITunes, backup_itunes_library
                from .playlists import backup_playlists
                try:
                    backup_itunes_library(self.log)
                    pl_dir, _ = backup_playlists(lib, self.log, auto=True)
                    it = ITunes(self.log)
                    self.log("iTunes-Einträge werden vorgemerkt …")
                    snap = it.snapshot(self.progress)
                except Exception as e:
                    it = None
                    self.log(f"iTunes nicht erreichbar ({e}) – nur die Dateien werden bereinigt. "
                             "Danach in Schritt 5 „Playlists sichern / wiederherstellen“ nutzen.")
            res = dedupe.execute(lib, sel, self.log)
            if it is not None:
                from .playlists import repair_after_moves
                mapping = {str(d.path): str(g["keep"].path) for g in sel for d in g["drop"]}
                try:
                    repair_after_moves(lib, it, snap, pl_dir, mapping, self.log, self.progress)
                except Exception as e:
                    self.log(f"iTunes konnte nicht angepasst werden ({e}) – Playlists in Schritt 5 über "
                             "„Playlists sichern / wiederherstellen“ aus der Sicherung von eben zurückholen.")
            return res
        self.task(work, done)

    # ================= Schritt 5: iTunes =================
    def page_itunes(self):
        f = self._page(5, "iTunes & iPhone",
                       "Stellt iTunes auf die bereinigte Bibliothek um: Alle Titel werden aufgenommen, deine "
                       "Playlists bleiben in ihrer Reihenfolge erhalten und zeigen danach auf die neuen Dateien, "
                       "die Playlists vom iPhone werden angelegt. Alte iTunes-Einträge werden entfernt – die alten "
                       "Dateien selbst bleiben. Vorher wird die iTunes-Mediathek automatisch gesichert.\n\n"
                       "Das Programm öffnet iTunes selbst; bitte währenddessen in iTunes nichts anklicken. "
                       "Einmalig vorher in iTunes: Bearbeiten → Einstellungen → Erweitert → Haken bei „Dateien beim "
                       "Hinzufügen … in den iTunes Media-Ordner kopieren“ entfernen.")
        row = ttk.Frame(f)
        row.pack(fill="x", pady=(0, 10))
        ttk.Label(row, text="Diese Playlists löschen (mit Komma trennen):").pack(side="left")
        self.excl_var = tk.StringVar(value=self.s.get("playlists_loeschen", "Sammelordner"))
        ttk.Entry(row, textvariable=self.excl_var, width=40).pack(side="left", padx=6)
        brow = ttk.Frame(f)
        brow.pack(anchor="w", pady=(6, 4))
        ttk.Button(brow, text="iTunes auf die Bibliothek umstellen", style="Big.TButton",
                   command=self.do_itunes).pack(side="left")
        ttk.Button(brow, text="Leere Einträge (!) bereinigen", command=self.do_fix_dead).pack(side="left", padx=12)
        ttk.Button(brow, text="Doppelte Titel in Playlists entfernen", command=self.do_dedupe_pl).pack(side="left")
        brow2 = ttk.Frame(f)
        brow2.pack(anchor="w", pady=(0, 10))
        ttk.Button(brow2, text="🎶 Playlists sichern / wiederherstellen", command=self.open_playlists).pack(
            side="left")
        ttk.Button(brow2, text="🔄 Geänderte Titel neu einlesen (gegen wiederholtes Kopieren)",
                   command=self.do_refresh_changed).pack(side="left", padx=12)
        ttk.Label(f, style="Info.TLabel", wraplength=820, justify="left", text=(
            "Zum Schluss aufs iPhone: iPhone anschließen → in iTunes auf das iPhone-Symbol → Musik → "
            "„Musik synchronisieren“ → „Gesamte Mediathek“ oder gewünschte Playlists → Anwenden. Fragt iTunes nach "
            "„Löschen und synchronisieren“, ist das jetzt in Ordnung, weil Schritt 1 alles gesichert hat.")
        ).pack(anchor="w", pady=(14, 0))
        self._result(f, "itunes")
        return f

    def do_refresh_changed(self):
        if not IS_WIN:
            messagebox.showinfo("Nur Windows", "Diese Funktion gibt es nur unter Windows.")
            return

        def work():
            from .itunes import ITunes
            return ITunes(self.log).refresh_changed(self.progress, only_count=True)

        def counted(r):
            if not r:
                return
            if not r["geaendert"]:
                self.mark("itunes", f"Alle {r['geprueft']} Titel sind in iTunes auf dem Stand der Dateien.")
                return
            ex = "\n".join("• " + x for x in r["beispiele"])
            if not messagebox.askyesno("Geänderte Titel", (
                    f"{r['geaendert']} Titel wurden außerhalb von iTunes geändert (z. B. Cover oder Songtext "
                    f"ergänzt), iTunes kennt aber noch den alten Stand:\n\n{ex}\n\n"
                    "iTunes diese Titel jetzt neu aus den Dateien lesen lassen? Dabei ändert sich nichts an "
                    "den Dateien und nichts an den Playlists. Danach zweimal synchronisieren: Das erste Mal "
                    "kopiert iTunes die Titel noch einmal, das zweite Mal sollte es schnell gehen.")):
                return

            def work2():
                from .itunes import ITunes, backup_itunes_library
                backup_itunes_library(self.log)
                return ITunes(self.log).refresh_changed(self.progress)
            self.task(work2, lambda r2: r2 and self.mark(
                "itunes", f"{r2['aktualisiert']} Titel neu eingelesen. Jetzt zweimal synchronisieren."))
        self.task(work, counted)

    def do_dedupe_pl(self):
        if not IS_WIN:
            messagebox.showinfo("Nur Windows", "Diese Funktion gibt es nur unter Windows.")
            return
        if not messagebox.askyesno("Doppelte Titel in Playlists", (
                "In allen Playlists bleibt jeder Titel nur einmal stehen (an seiner ersten Position). Entfernt "
                "wird nur aus den Playlists – die Titel bleiben in der Mediathek. Vorher wird die "
                "iTunes-Mediathek gesichert.\n\nJetzt starten?")):
            return

        def work():
            from .itunes import ITunes, backup_itunes_library
            backup_itunes_library(self.log, self.lib)
            return ITunes(self.log).dedupe_playlists(self.progress)

        def done(r):
            if r:
                self.mark("itunes", f"{r['titel']} doppelte Titel aus {r['playlists']} Playlists entfernt. "
                                    "Jetzt das iPhone synchronisieren.")
        self.task(work, done)

    def do_fix_dead(self):
        if not IS_WIN:
            messagebox.showinfo("Nur Windows", "Diese Funktion gibt es nur unter Windows.")
            return
        if not messagebox.askyesno("Leere Einträge bereinigen", (
                "iTunes-Einträge, deren Datei fehlt (Ausrufezeichen „!“), werden in deinen Playlists durch die "
                "gleiche Aufnahme ersetzt und dann aus iTunes entfernt. Für Einträge ohne passende Datei "
                "fragt das Programm danach nach. Vorher wird die iTunes-Mediathek gesichert.\n\nJetzt starten?")):
            return

        def work():
            from .itunes import ITunes, backup_itunes_library
            backup_itunes_library(self.log, self.lib)
            return ITunes(self.log).fix_dead(self.progress)

        def done(r):
            if not r:
                return
            self.mark("itunes", f"{r['ersetzt']} leere iTunes-Einträge ersetzt und entfernt"
                      + (f", {r['ohne_ersatz']} ohne passende Datei." if r["ohne_ersatz"]
                         else ". Jetzt das iPhone synchronisieren."))
            if r["ohne_ersatz"]:
                lst = "\n".join("• " + x for x in r["liste"][:15]) + ("\n…" if len(r["liste"]) > 15 else "")
                if messagebox.askyesno("Einträge ohne Datei", (
                        f"Für {r['ohne_ersatz']} Einträge gibt es keine Datei mehr:\n\n{lst}\n\n"
                        "Diese Einträge ganz aus iTunes (und damit aus den Playlists) entfernen? Dann meldet "
                        "iTunes sie beim Synchronisieren nicht mehr als „nicht gefunden“.\n\n"
                        "Tipp: Wurden die Dateien von „Dateien prüfen“ aussortiert und du willst sie doch "
                        "behalten, erst in Schritt 4 zurückholen.")):
                    def work2():
                        from .itunes import ITunes
                        return ITunes(self.log).remove_dead(self.progress)
                    self.task(work2, lambda k: self.mark(
                        "itunes", f"{k} Einträge ohne Datei aus iTunes entfernt. Jetzt das iPhone synchronisieren."))
        self.task(work, done)

    def do_itunes(self):
        if not IS_WIN:
            messagebox.showinfo("Nur Windows", "Diese Funktion gibt es nur unter Windows.")
            return
        from .itunes import itunes_library_files
        excl = [x for x in self.excl_var.get().split(",") if x.strip()]
        self.s["playlists_loeschen"] = self.excl_var.get()
        save_settings(self.s)
        msg = "iTunes jetzt auf die Bibliothek umstellen?"
        if excl:
            msg += "\n\nDiese Playlists werden gelöscht: " + ", ".join(x.strip() for x in excl)
        if not itunes_library_files():
            msg += ("\n\nAchtung: Die iTunes-Mediathek-Datei wurde unter Musik\\iTunes nicht gefunden "
                    "und kann daher NICHT automatisch gesichert werden.")
        if not messagebox.askyesno("iTunes umstellen?", msg):
            return

        def work():
            from .itunes import ITunes, backup_itunes_library
            try:
                backup_itunes_library(self.log, self.lib)
            except OSError as e:
                raise RuntimeError(f"Sicherung der iTunes-Mediathek fehlgeschlagen ({e}) – nichts geändert.")
            return ITunes(self.log).migrate(self.lib, excl, self.progress)

        def done(r):
            if r:
                self.mark("itunes", f"iTunes umgestellt: {r['umgestellt']} Playlists angepasst, {r['angelegt']} vom "
                                    f"iPhone angelegt, {r['geloescht']} gelöscht. Jetzt das iPhone synchronisieren.")
        self.task(work, done)

    # ================= Fenster =================
    def open_artists(self):
        if not self.guard():
            return
        from .ui_extras import ArtistWindow
        ArtistWindow(self)

    def open_playlists(self):
        if not self.guard():
            return
        from .ui_playlists import PlaylistWindow
        w = getattr(self, "_pl_win", None)
        if w is not None and w.winfo_exists():
            w.lift()
        else:
            self._pl_win = PlaylistWindow(self)

    def open_add_music(self):
        if not self.guard():
            return
        from .ui_addmusic import AddMusicWindow
        w = getattr(self, "_add_win", None)
        if w is not None and w.winfo_exists():
            w.lift()
        else:
            self._add_win = AddMusicWindow(self)

    def open_library(self, tab=0):
        if not self.guard():
            return
        from .ui_library import LibraryWindow
        w = getattr(self, "_lib_win", None)
        if w is not None and w.winfo_exists():
            w.select(tab)
        else:
            self._lib_win = LibraryWindow(self, tab)

    def open_backup(self):
        from .ui_extras import BackupWindow
        BackupWindow(self)

    def open_cleanup(self):
        from .ui_extras import CleanupWindow
        CleanupWindow(self)

    def refresh_backup_hint(self):
        from .ui_extras import last_backup_age_days
        age = last_backup_age_days(self.s)
        overdue = age is None or age >= 7
        row, bar, lbl = self.nav_items["backup"]
        lbl.configure(text="⛨   Sicherung  ⚠" if overdue else "⛨   Sicherung", fg=ORANGE if overdue else BLUE)
        return overdue

    def open_ringtones(self):
        from .ringtone_ui import RingtoneWindow
        if getattr(self, "_rt_win", None) and self._rt_win.winfo_exists():
            self._rt_win.lift()
        else:
            self._rt_win = RingtoneWindow(self)

    def open_settings(self):
        w = tk.Toplevel(self)
        w.title("Einstellungen – Kay's MusicTool")
        w.geometry("880x540")
        w.transient(self)
        f = ttk.Frame(w, padding=16)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="Einstellungen", style="H1.TLabel").grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 10))
        vars_ = {}
        from .tools import ACOUSTID_APP_KEY
        rows = [("bibliothek", "Musik-Bibliothek (Zielordner):", "dir"),
                ("klingelton_ordner", "Ordner für Klingeltöne:", "dir")]
        if not ACOUSTID_APP_KEY:
            rows.append(("acoustid_key", "AcoustID-Anwendungsschlüssel:", None))
        rows += [("acoustid_user_key", "Dein AcoustID-Benutzerschlüssel:", "key"),
                 ("kontakt_email", "Kontakt-E-Mail für Online-Dienste:", None)]
        for r, (k, label, kind) in enumerate(rows, 1):
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=4)
            v = tk.StringVar(value=self.s.get(k, ""))
            vars_[k] = v
            ttk.Entry(f, textvariable=v, width=60).grid(row=r, column=1, sticky="ew", padx=6)
            if kind == "dir":
                ttk.Button(f, text="Ändern …", command=lambda v=v: v.set(
                    filedialog.askdirectory(parent=w, initialdir=v.get()) or v.get())).grid(row=r, column=2, sticky="ew")
            elif kind == "key":
                ttk.Button(f, text="Schlüssel holen …", command=lambda: open_url("https://acoustid.org/api-key")
                           ).grid(row=r, column=2, sticky="ew")
        n = len(rows) + 1
        ttk.Label(f, wraplength=760, justify="left", foreground="#444", text=(
            "AcoustID erkennt Titel ohne Namen am Klang (kostenlos für private Nutzung). Dafür braucht jeder "
            "Nutzer einen eigenen Benutzerschlüssel: „Schlüssel holen …“ öffnet acoustid.org – dort anmelden "
            "(z. B. mit einem MusicBrainz-Konto), den angezeigten Schlüssel kopieren und oben einfügen. "
            "Ab 1.1.2027 ist er Pflicht; ohne Schlüssel funktioniert alles andere weiter. "
            + ("" if ACOUSTID_APP_KEY else "Den Anwendungsschlüssel bekommst du unter „Register your application“. ")
            + "Die Kontakt-E-Mail wird an LRCLIB (Songtexte) mitgeschickt – damit sind mehr Abfragen erlaubt.")
        ).grid(row=n, column=0, columnspan=3, sticky="w", pady=(12, 4))
        n += 1
        f.columnconfigure(1, weight=1)

        def save():
            if self.lib_unsafe(vars_["bibliothek"].get().strip()):
                messagebox.showwarning("Bitte eigenen Ordner wählen",
                                       "Die Bibliothek muss ein eigener Ordner sein, z. B.\n"
                                       f"{Path.home() / 'Music' / 'MusikBibliothek'}\n\nNicht der ganze Musik- oder "
                                       "Benutzerordner – sonst werden deine Originale verändert.", parent=w)
                return
            lib_changed = vars_["bibliothek"].get() != self.s["bibliothek"]
            for k, v in vars_.items():
                self.s[k] = v.get().strip()
            save_settings(self.s)
            if lib_changed:
                self.status = self.load_status()
                self._scanned = False
                self.refresh_steps()
            self._key_hint()
            w.destroy()
        ttk.Button(f, text="Speichern", style="Big.TButton", command=save).grid(row=n, column=2, sticky="e", pady=16)
        from . import __version__
        from .tools import APP_DIR
        info = ttk.Frame(f)
        info.grid(row=n + 1, column=0, columnspan=3, sticky="ew", pady=(8, 0))
        ttk.Label(info, foreground="#555", text=(
            f"Kay's MusicTool {__version__} – für iPhone  ·  © 2026 Kay Krause  ·  Freie Software unter der "
            "GNU GPL Version 3")).pack(side="left")
        lic = APP_DIR / "lizenzen"
        if lic.is_dir():
            ttk.Button(info, text="Lizenzen und Hinweise …", style="Chip.TButton",
                       command=lambda: open_folder(lic)).pack(side="right")


def _single_instance():
    """Verhindert, dass das Programm zweimal gleichzeitig läuft (Windows)."""
    if not IS_WIN:
        return True
    import ctypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    _single_instance.handle = k.CreateMutexW(None, False, "Local\\KaysMusicTool_KayKrause")
    return ctypes.get_last_error() != 183   # 183 = ERROR_ALREADY_EXISTS


def main():
    if not _single_instance():
        r = tk.Tk()
        r.withdraw()
        messagebox.showinfo("Kay's MusicTool", "Kay's MusicTool ist bereits geöffnet.\n"
                            "Bitte das vorhandene Fenster in der Taskleiste verwenden.")
        r.destroy()
        return
    App().mainloop()


if __name__ == "__main__":
    main()
