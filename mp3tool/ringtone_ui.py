"""Fenster „Klingelton erstellen“ – Start/Ende setzen, Zoom, Vorschläge, Klang, Speichern."""
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import numpy as np

from . import ringtone
from .library import read_info
from .tools import safe_name, unique_path
from .ui_common import BLUE, fmt_t, open_folder, parse_t, progress_row

GREEN = "#1b7f3b"      # Start
ORANGE = "#d9480f"     # Ende
RED = "#e00000"        # Abspielposition
GREY = "#a9bccf"
SEL_BG = "#d6e6f5"
MIN_LEN = 3.0
TONE_MAX = 29.5      # Hinweistöne (Nachrichten, Mail …) müssen kürzer als 30 s sein, sonst bietet das iPhone sie
                     # nur als Klingelton an
TONE_MIN = 1.0
TONE_DEFAULT = 5.0


class RingtoneWindow(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("Klingelton erstellen – Kay's MusicTool")
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{min(1140, sw - 40)}x{min(820, sh - 90)}+{max(0, (sw - min(1140, sw - 40)) // 2)}+10")
        self.minsize(900, 560)
        self.player = ringtone.Player()
        self.env = None              # feine Wellenform (100 Punkte/s)
        self.length = 0.0            # Songlänge in s
        self.view = [0.0, 1.0]       # sichtbarer Ausschnitt in s
        self.play = None             # {t0, origin, length, loop}
        self.drag = None             # "start" | "end" | None
        self.analysis = None
        self.start = tk.DoubleVar(value=0.0)
        self.end = tk.DoubleVar(value=30.0)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self._build()
        self.bind("<KeyPress-s>", lambda e: self.set_here("start"))
        self.bind("<KeyPress-e>", lambda e: self.set_here("end"))
        self.bind("<space>", lambda e: self.toggle_play())
        self.after(40, self._tick)

    # ================= Aufbau =================
    def _build(self):
        st = ttk.Style(self)
        st.configure("Card.TLabelframe.Label", font=("Arial", 12, "bold"), foreground=BLUE)
        st.configure("Chip.TButton", padding=(10, 4))
        outer = ttk.Frame(self, padding=(16, 12))
        outer.pack(fill="both", expand=True)

        top = ttk.Frame(outer)
        top.pack(fill="x")
        ttk.Label(top, text="Klingelton erstellen", style="H1.TLabel").pack(side="left")
        ttk.Button(top, text="📱 Klingeltöne vom iPhone holen", command=self.from_iphone).pack(side="right")
        ttk.Button(top, text="📂 Klingelton-Ordner", command=lambda: open_folder(self.app.s["klingelton_ordner"])
                   ).pack(side="right", padx=6)
        ttk.Button(top, text="🏠", width=3, command=lambda: self.pick(home=True)).pack(side="right")
        ttk.Button(top, text="🎵 Titel wählen …", style="Big.TButton", command=self.pick).pack(side="right", padx=(6, 2))
        self.title_lbl = ttk.Label(outer, text="Noch kein Titel gewählt – oben rechts „Titel wählen“ "
                                   "(öffnet den zuletzt benutzten Ordner; 🏠 = ab Bibliothek).",
                                   font=("Segoe UI", 11), foreground="#444")
        self.title_lbl.pack(anchor="w", pady=(4, 2))
        kind = ttk.Frame(outer)
        kind.pack(anchor="w", pady=(0, 8))
        self.kind = tk.StringVar(value="klingel")
        ttk.Label(kind, text="Art:", font=("Arial", 10, "bold")).pack(side="left")
        ttk.Radiobutton(kind, text="Klingelton für Anrufe (bis 40 s)", variable=self.kind, value="klingel",
                        command=self.kind_changed).pack(side="left", padx=(8, 0))
        ttk.Radiobutton(kind, text="Hinweiston für Nachrichten, Mail, Kalender … (kurz, unter 30 s)",
                        variable=self.kind, value="hinweis", command=self.kind_changed).pack(side="left", padx=(14, 0))

        # ---------- ① Bereich ----------
        area = ttk.LabelFrame(outer, text=" ① Bereich wählen ", style="Card.TLabelframe", padding=10)
        self._area = area   # wird nach den unteren Bereichen gepackt (füllt den Rest)
        self.ov = tk.Canvas(area, height=34, bg="#eef3f8", highlightthickness=0, cursor="hand2")
        self.ov.pack(fill="x")
        self.ov.bind("<Button-1>", self.ov_click)
        self.ov.bind("<B1-Motion>", self.ov_click)
        self.cv = tk.Canvas(area, height=110, bg="#f7fafd", highlightthickness=1, highlightbackground="#c8d6e5")
        self._cv_slot = True
        self.cv.bind("<Configure>", lambda e: self.redraw())
        self.cv.bind("<ButtonPress-1>", self.cv_press)
        self.cv.bind("<B1-Motion>", self.cv_motion)
        self.cv.bind("<ButtonRelease-1>", lambda e: setattr(self, "drag", None))
        self.cv.bind("<Motion>", self.cv_hover)
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.cv.bind(seq, self.cv_wheel)
        self.sb = ttk.Scrollbar(area, orient="horizontal", command=self.sb_cmd)

        zr = ttk.Frame(area)
        ttk.Label(zr, text="Zoom:").pack(side="left")
        ttk.Button(zr, text="－", width=3, command=lambda: self.zoom(2.0)).pack(side="left", padx=(4, 0))
        ttk.Button(zr, text="＋", width=3, command=lambda: self.zoom(0.5)).pack(side="left", padx=2)
        ttk.Button(zr, text="Auf Auswahl", command=self.zoom_sel).pack(side="left", padx=2)
        ttk.Button(zr, text="Ganzer Song", command=self.zoom_all).pack(side="left", padx=2)
        ttk.Label(zr, foreground="#666", text="   Mausrad = zoomen · Umschalt + Mausrad = verschieben · "
                  "Marker ziehen oder in die Wellenform klicken").pack(side="left")

        pos = ttk.Frame(area)
        self.ent = {}
        for key, label, color in (("start", "Start", GREEN), ("end", "Ende", ORANGE)):
            tk.Label(pos, text="■", fg=color, font=("Segoe UI", 12)).pack(side="left")
            ttk.Label(pos, text=f"{label}:", font=("Segoe UI", 10, "bold")).pack(side="left")
            ttk.Button(pos, text="◀", width=2, command=lambda k=key: self.nudge(k, -0.1)).pack(side="left", padx=(4, 0))
            e = ttk.Entry(pos, width=8, justify="center")
            e.pack(side="left", padx=2)
            e.bind("<Return>", lambda ev, k=key: self.entry(k))
            e.bind("<FocusOut>", lambda ev, k=key: self.entry(k))
            self.ent[key] = e
            ttk.Button(pos, text="▶", width=2, command=lambda k=key: self.nudge(k, 0.1)).pack(side="left", padx=(0, 18))
        self.len_lbl = ttk.Label(pos, text="", font=("Segoe UI", 10, "bold"))
        self.len_lbl.pack(side="left")

        tr = ttk.Frame(area)
        ttk.Button(tr, text="▶ Ab Start anhören", command=self.listen_original).pack(side="left")
        ttk.Button(tr, text="■ Stopp", command=self.stop).pack(side="left", padx=4)
        ttk.Button(tr, text="⏺ Start hier  (S)", command=lambda: self.set_here("start")).pack(side="left", padx=(16, 2))
        ttk.Button(tr, text="⏺ Ende hier  (E)", command=lambda: self.set_here("end")).pack(side="left", padx=2)
        ttk.Label(tr, text="  Leertaste = Abspielen/Stopp", foreground="#666").pack(side="left")
        ttk.Button(tr, text="🔁 Als Klingelton vorhören", command=lambda: self.preview(True)).pack(side="right")
        ttk.Button(tr, text="▶ Auswahl vorhören", command=lambda: self.preview(False)).pack(side="right", padx=4)

        tr.pack(side="bottom", fill="x", pady=(8, 0))
        pos.pack(side="bottom", fill="x", pady=(6, 0))
        zr.pack(side="bottom", fill="x", pady=(6, 0))
        self.sb.pack(side="bottom", fill="x")
        self.cv.pack(fill="both", expand=True, pady=(6, 0))

        # ---------- ② Vorschläge + ③ Klang ----------
        mid = ttk.Frame(outer)
        snd = ttk.LabelFrame(mid, text=" ③ Klang ", style="Card.TLabelframe", padding=10)
        snd.pack(side="right", fill="both", padx=(10, 0))
        self.loop_on, self.norm_on = tk.BooleanVar(value=False), tk.BooleanVar(value=True)
        self.fi_on, self.fo_on = tk.BooleanVar(value=True), tk.BooleanVar(value=True)
        self.fi_s, self.fo_s, self.xf_s = tk.DoubleVar(value=1.0), tk.DoubleVar(value=2.0), tk.DoubleVar(value=0.5)
        g = ttk.Frame(snd)
        g.pack(fill="x")
        ttk.Checkbutton(g, text="Loop – nahtlose Wiederholung", variable=self.loop_on,
                        command=self.loop_toggle).grid(row=0, column=0, sticky="w")
        ttk.Label(g, text="Überblendung").grid(row=0, column=1, padx=(10, 2))
        self.sp_xf = ttk.Spinbox(g, from_=0.1, to=4, increment=0.1, width=5, textvariable=self.xf_s)
        self.sp_xf.grid(row=0, column=2)
        ttk.Label(g, text="s").grid(row=0, column=3)
        self.cb_fi = ttk.Checkbutton(g, text="Einblenden", variable=self.fi_on)
        self.cb_fi.grid(row=1, column=0, sticky="w", pady=(4, 0))
        self.sp_fi = ttk.Spinbox(g, from_=0.2, to=5, increment=0.2, width=5, textvariable=self.fi_s)
        self.sp_fi.grid(row=1, column=2, pady=(4, 0))
        ttk.Label(g, text="s").grid(row=1, column=3)
        self.cb_fo = ttk.Checkbutton(g, text="Ausblenden", variable=self.fo_on)
        self.cb_fo.grid(row=2, column=0, sticky="w")
        self.sp_fo = ttk.Spinbox(g, from_=0.2, to=8, increment=0.2, width=5, textvariable=self.fo_s)
        self.sp_fo.grid(row=2, column=2)
        ttk.Label(g, text="s").grid(row=2, column=3)
        ttk.Checkbutton(g, text="Lautstärke angleichen", variable=self.norm_on).grid(row=3, column=0, sticky="w",
                                                                                      pady=(4, 0))
        self.loop_toggle()
        sug = ttk.LabelFrame(mid, text=" ② Vorschläge ", style="Card.TLabelframe", padding=10)
        sug.pack(side="left", fill="both", expand=True)
        row = ttk.Frame(sug)
        row.pack(fill="x")
        ttk.Button(row, text="🎯 Refrain finden", command=self.suggest_chorus).pack(side="left")
        ttk.Button(row, text="🔁 Loop-Bereiche finden", command=self.suggest_loops).pack(side="left", padx=6)
        self.tempo_lbl = ttk.Label(row, text="", foreground="#555")
        self.tempo_lbl.pack(side="left", padx=8)
        self.sug_box = ttk.Frame(sug)
        self.sug_box.pack(fill="x", pady=(8, 0))
        ttk.Label(self.sug_box, foreground="#666", wraplength=430, justify="left",
                  text="„Loop-Bereiche finden“ sucht Abschnitte über ganze Takte, deren Ende klanglich in den "
                       "Anfang übergeht.").pack(anchor="w")


        # ---------- ④ Speichern ----------
        bot = ttk.LabelFrame(outer, text=" ④ Speichern & aufs iPhone ", style="Card.TLabelframe", padding=8)
        ttk.Button(bot, text="💾 Speichern", style="Big.TButton", command=self.save).pack(side="left")
        ttk.Label(bot, wraplength=760, justify="left", foreground="#444", text=(
            "Aufs iPhone: .m4r im Klingelton-Ordner markieren, Strg + C → in iTunes unter dem iPhone „Töne“ → Strg + V.")
        ).pack(side="left", padx=14)
        self.status = ttk.Label(outer, text="", style="Result.TLabel", wraplength=1080)
        # unten beginnend packen: Fortschritt, Status, ④, ②/③ – ① bekommt den restlichen Platz
        progress_row(outer, self.app).pack(side="bottom", fill="x", pady=(4, 0))
        self.status.pack(side="bottom", anchor="w", pady=(6, 0))
        bot.pack(side="bottom", fill="x", pady=(8, 0))
        mid.pack(side="bottom", fill="x", pady=(8, 0))
        self._area.pack(fill="both", expand=True)
        self.update_fields()

    # ================= Hilfen =================
    def max_len(self):
        return TONE_MAX if self.kind.get() == "hinweis" else ringtone.MAX_LEN

    def min_len(self):
        return TONE_MIN if self.kind.get() == "hinweis" else MIN_LEN

    def kind_changed(self):
        """Umschalten Klingelton/Hinweiston: passende Länge und Blenden vorschlagen."""
        hint = self.kind.get() == "hinweis"
        want = TONE_DEFAULT if hint else 30.0
        if hint:
            self.loop_on.set(False)
            self.loop_toggle()
            self.fi_on.set(False)        # Hinweistöne sollen sofort hörbar sein
            self.fo_on.set(True)
            self.fo_s.set(1.0)
        else:
            self.fi_on.set(True)
            self.fo_s.set(2.0)
        if self.length:
            self.set_range(end=self.start.get() + want, keep="start")
            self.zoom_sel()
        self.update_fields()
        self.status.configure(text=(
            "Hinweiston: kurz (meist 2–8 s), sofort hörbar, am Ende ausblenden. Länge mit Start/Ende "
            "einstellen – höchstens 29,5 s." if hint else "Klingelton: bis 39,9 s, gern als Loop."))

    def sel_len(self):
        return self.end.get() - self.start.get()

    def x_of(self, t):
        v0, v1 = self.view
        return (t - v0) / max(1e-6, v1 - v0) * self.cv.winfo_width()

    def t_of(self, x):
        v0, v1 = self.view
        return v0 + x / max(1, self.cv.winfo_width()) * (v1 - v0)

    def set_range(self, start=None, end=None, keep="start"):
        """Setzt Start/Ende mit Grenzen (min. 3 s, max. 39,9 s, innerhalb des Songs)."""
        s = self.start.get() if start is None else start
        e = self.end.get() if end is None else end
        L = self.length or 1e9
        s, e = max(0.0, min(s, L)), max(0.0, min(e, L))
        mx, mn = self.max_len(), self.min_len()
        if e - s > mx:
            if keep == "start":
                e = s + mx
            else:
                s = e - mx
        if e - s < mn:
            if keep == "start":
                e = min(L, s + mn)
                s = e - mn
            else:
                s = max(0.0, e - mn)
                e = s + mn
        self.start.set(round(s, 2))
        self.end.set(round(e, 2))
        self.update_fields()
        self.redraw()

    def update_fields(self):
        for k, var in (("start", self.start), ("end", self.end)):
            e = self.ent[k]
            if self.focus_get() is not e:
                e.delete(0, "end")
                e.insert(0, fmt_t(var.get()))
        L = self.sel_len()
        warn = f"  ⚠ max. {self.max_len():.1f} s".replace(".", ",") if L > self.max_len() else ""
        self.len_lbl.configure(text=f"Länge: {L:.1f} s{warn}".replace(".", ","),
                               foreground=ORANGE if warn else BLUE)

    def entry(self, key):
        try:
            v = parse_t(self.ent[key].get())
        except ValueError:
            self.update_fields()
            return
        self.set_range(**{key: v}, keep=key)

    def nudge(self, key, d):
        var = self.start if key == "start" else self.end
        self.set_range(**{key: var.get() + d}, keep=key)

    def loop_toggle(self):
        loop = self.loop_on.get()
        for w in (self.cb_fi, self.cb_fo, self.sp_fi, self.sp_fo):
            w.configure(state="disabled" if loop else "normal")
        self.sp_xf.configure(state="normal" if loop else "disabled")

    def need_file(self):
        if self.env is None:
            messagebox.showinfo("Kein Titel", "Bitte zuerst oben rechts einen Titel wählen.", parent=self)
            return False
        return True

    # ================= Titel laden =================
    def pick(self, home=False):
        """Titel wählen: startet im zuletzt benutzten Ordner; 🏠 startet in der Bibliothek."""
        last = self.app.s.get("klingelton_letzter_ordner", "")
        start_dir = str(self.app.lib) if home or not last or not Path(last).is_dir() else last
        p = filedialog.askopenfilename(
            parent=self, initialdir=start_dir,
            title="Titel wählen" + ("  (ab Bibliothek)" if home else ""),
            filetypes=[("Musik", "*.mp3 *.m4a *.aac *.wav *.aif *.aiff *.flac"), ("Alle Dateien", "*.*")])
        if not p:
            return
        from .tools import save_settings
        self.app.s["klingelton_letzter_ordner"] = str(Path(p).parent)
        save_settings(self.app.s)
        self.stop()
        self.file = p
        self.analysis = None
        ti = read_info(Path(p))
        self.title_lbl.configure(text=f"Titel: {ti.artist + ' – ' if ti.artist else ''}{ti.title}")
        self.clear_suggestions()

        def done(res):
            self.env, self.length = res
            self.title_lbl.configure(text=self.title_lbl.cget("text") + f"   ({fmt_t(self.length)})")
            want = TONE_DEFAULT if self.kind.get() == "hinweis" else 30.0
            start = min(30.0, max(0.0, self.length - want))
            self.start.set(start)
            self.end.set(min(self.length, start + want))
            self.zoom_all()
            self.status.configure(text="Tipp: „🎯 Refrain finden“ oder „🔁 Loop-Bereiche finden“ machen einen Vorschlag.")
        self.app.task(lambda: ringtone.fine_envelope(p), done)

    # ================= Zeichnen =================
    def redraw(self):
        self.draw_main()
        self.draw_overview()
        v0, v1 = self.view
        if self.length:
            self.sb.set(v0 / self.length, v1 / self.length)

    def _env_cols(self, t0, t1, w):
        """Spitzenwerte je Bildschirmspalte für den Zeitraum t0..t1."""
        env = self.env
        i0 = max(0, int(t0 * ringtone.ENV_RATE))
        i1 = min(len(env), max(i0 + 1, int(np.ceil(t1 * ringtone.ENV_RATE))))
        seg = env[i0:i1]
        if len(seg) == 0 or w <= 0:
            return np.zeros(max(1, w))
        if len(seg) >= w:
            edges = np.linspace(0, len(seg), w + 1).astype(int)
            edges = np.minimum(edges, len(seg) - 1)
            return np.maximum.reduceat(seg, edges[:-1])
        return np.interp(np.linspace(0, len(seg) - 1, w), np.arange(len(seg)), seg)

    def draw_main(self):
        c = self.cv
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if self.env is None or w < 10:
            c.create_text(w // 2, h // 2, text="Titel wählen, um die Wellenform zu sehen", fill="#7a8fa6",
                          font=("Segoe UI", 11))
            return
        v0, v1 = self.view
        ruler = 18
        mid = ruler + (h - ruler) / 2
        amp = (h - ruler) / 2 - 6
        m = float(self.env.max()) or 1.0
        cols = self._env_cols(v0, v1, w) / m * amp
        xs0, xs1 = self.x_of(self.start.get()), self.x_of(self.end.get())
        c.create_rectangle(xs0, ruler, xs1, h, fill=SEL_BG, outline="")
        top = [(x, mid - v) for x, v in enumerate(cols)]
        bot = [(x, mid + v) for x, v in reversed(list(enumerate(cols)))]
        c.create_polygon(*[p for pt in top + bot for p in pt], fill=GREY, outline="")
        a, b = max(0, int(xs0)), min(w, int(xs1) + 1)
        if b - a > 1:
            seg = cols[a:b]
            top = [(a + i, mid - v) for i, v in enumerate(seg)]
            bot = [(a + i, mid + v) for i, v in reversed(list(enumerate(seg)))]
            c.create_polygon(*[p for pt in top + bot for p in pt], fill=BLUE, outline="")
        # Zeitleiste
        c.create_rectangle(0, 0, w, ruler, fill="#eef3f8", outline="")
        span = v1 - v0
        step = next((s for s in (0.1, 0.25, 0.5, 1, 2, 5, 10, 15, 30, 60, 120) if span / s <= 12), 300)
        t = np.ceil(v0 / step) * step
        while t <= v1:
            x = self.x_of(t)
            c.create_line(x, ruler - 5, x, ruler, fill="#7a8fa6")
            lab = fmt_t(t) if step < 1 else fmt_t(t).split(".")[0]
            c.create_text(x + 2, 2, anchor="nw", text=lab, fill="#55697f", font=("Segoe UI", 8))
            t += step
        # Takte (wenn analysiert und weit genug hineingezoomt)
        if self.analysis and span < 40:
            for bt in self.analysis.get("downbeats", []):
                if v0 <= bt <= v1:
                    x = self.x_of(bt)
                    c.create_line(x, ruler, x, ruler + 8, fill="#8aa4bf")
        # Marker
        for key, x, color in (("start", xs0, GREEN), ("end", xs1, ORANGE)):
            if -10 <= x <= w + 10:
                c.create_line(x, ruler, x, h, fill=color, width=3)
                tri = (x - 7, ruler, x + 7, ruler, x, ruler + 10)
                c.create_polygon(*tri, fill=color, outline="")
                c.create_text(x + (6 if key == "start" else -6), h - 4, anchor="se" if key == "end" else "sw",
                              text="Start" if key == "start" else "Ende", fill=color, font=("Segoe UI", 9, "bold"))
        self._draw_playhead()

    def draw_overview(self):
        c = self.ov
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if self.env is None or w < 10:
            return
        L = self.length
        cols = self._env_cols(0, L, w)
        m = float(cols.max()) or 1.0
        s0, s1 = self.start.get() / L * w, self.end.get() / L * w
        c.create_rectangle(s0, 0, s1, h, fill="#c9dcf0", outline="")
        for x in range(0, w, 2):
            v = cols[x] / m * (h / 2 - 3)
            c.create_line(x, h / 2 - v, x, h / 2 + v, fill=BLUE if s0 <= x <= s1 else GREY)
        v0, v1 = self.view
        c.create_rectangle(v0 / L * w, 1, v1 / L * w, h - 1, outline="#1F4E79", width=2)
        c.create_line(s0, 0, s0, h, fill=GREEN, width=2)
        c.create_line(s1, 0, s1, h, fill=ORANGE, width=2)

    def _draw_playhead(self):
        self.cv.delete("play")
        self.ov.delete("play")
        pos = self.position()
        if pos is None or not self.length:
            return
        x = self.x_of(pos)
        self.cv.create_line(x, 0, x, self.cv.winfo_height(), fill=RED, width=2, tags="play")
        xo = pos / self.length * self.ov.winfo_width()
        self.ov.create_line(xo, 0, xo, self.ov.winfo_height(), fill=RED, width=2, tags="play")

    # ================= Zoom & Verschieben =================
    def set_view(self, v0, v1):
        L = self.length or 1.0
        span = max(0.5, min(L, v1 - v0))
        v0 = max(0.0, min(v0, L - span))
        self.view = [v0, v0 + span]
        self.redraw()

    def zoom(self, factor, center=None):
        v0, v1 = self.view
        c = (v0 + v1) / 2 if center is None else center
        span = (v1 - v0) * factor
        frac = 0.5 if center is None else (c - v0) / max(1e-6, v1 - v0)
        self.set_view(c - span * frac, c - span * frac + span)

    def zoom_sel(self):
        pad = max(0.5, self.sel_len() * 0.08)
        self.set_view(self.start.get() - pad, self.end.get() + pad)

    def zoom_all(self):
        self.set_view(0.0, self.length or 1.0)

    def sb_cmd(self, *args):
        if not self.length:
            return
        v0, v1 = self.view
        span = v1 - v0
        if args[0] == "moveto":
            self.set_view(float(args[1]) * self.length, float(args[1]) * self.length + span)
        elif args[0] == "scroll":
            d = int(args[1]) * (span * (0.9 if args[2] == "pages" else 0.1))
            self.set_view(v0 + d, v1 + d)

    def cv_wheel(self, e):
        if self.env is None:
            return
        up = (getattr(e, "delta", 0) > 0) or e.num == 4
        if e.state & 0x0001:                     # Umschalt: verschieben
            span = self.view[1] - self.view[0]
            d = -span * 0.15 if up else span * 0.15
            self.set_view(self.view[0] + d, self.view[1] + d)
        else:
            self.zoom(0.8 if up else 1.25, center=self.t_of(e.x))

    def ov_click(self, e):
        if self.env is None:
            return
        t = e.x / max(1, self.ov.winfo_width()) * self.length
        span = self.view[1] - self.view[0]
        self.set_view(t - span / 2, t + span / 2)

    # ================= Maus auf der Wellenform =================
    def _near(self, x):
        ds = abs(x - self.x_of(self.start.get()))
        de = abs(x - self.x_of(self.end.get()))
        if min(ds, de) <= 9:
            return "start" if ds <= de else "end"
        return None

    def cv_hover(self, e):
        self.cv.configure(cursor="sb_h_double_arrow" if self.env is not None and self._near(e.x) else "")

    def cv_press(self, e):
        if self.env is None:
            return
        self.focus_set()
        key = self._near(e.x)
        if key is None:                          # Klick daneben: nächstgelegenen Marker dorthin
            t = self.t_of(e.x)
            key = "start" if abs(t - self.start.get()) <= abs(t - self.end.get()) else "end"
        self.drag = key
        self.cv_motion(e)

    def cv_motion(self, e):
        if not self.drag:
            return
        t = self.t_of(max(0, min(e.x, self.cv.winfo_width())))
        if self.analysis and (e.state & 0x0004) == 0:       # an Taktschläge einrasten (Strg = frei)
            beats = self.analysis["beats"]
            i = int(np.argmin(np.abs(beats - t)))
            if abs(self.x_of(beats[i]) - e.x) <= 6:
                t = float(beats[i])
        self.set_range(**{self.drag: t}, keep=self.drag)

    # ================= Abspielen =================
    def _start_play(self, audio, origin, loop):
        self.player.play(audio, loop=loop)
        self.play = {"t0": time.monotonic(), "origin": origin, "length": len(audio) / ringtone.SR, "loop": loop}

    def stop(self):
        self.player.stop()
        self.play = None
        self._draw_playhead()

    def toggle_play(self):
        if self.play:
            self.stop()
        else:
            self.listen_original()

    def position(self):
        if not self.play:
            return None
        el = time.monotonic() - self.play["t0"]
        if self.play["loop"]:
            el %= max(0.1, self.play["length"])
        elif el > self.play["length"]:
            self.play = None
            return None
        return self.play["origin"] + el

    def _tick(self):
        if not self.winfo_exists():
            return
        pos = self.position()
        if pos is not None:
            v0, v1 = self.view
            if not (v0 <= pos <= v1) and (v1 - v0) < self.length - 0.01:      # Ansicht folgt dem Abspielen
                span = v1 - v0
                self.set_view(pos - span * 0.1, pos + span * 0.9)
            else:
                self._draw_playhead()
        elif self.cv.find_withtag("play"):
            self._draw_playhead()
        self.after(40, self._tick)

    def listen_original(self):
        if not self.need_file():
            return
        start = self.start.get()
        p = self.file
        self.app.task(lambda: ringtone.decode(p, start, 90), lambda a: self._start_play(a, start, False))

    def set_here(self, key):
        if isinstance(self.focus_get(), (ttk.Entry, ttk.Spinbox)):
            return
        pos = self.position()
        if pos is None:
            self.status.configure(text="Erst „▶ Ab Start anhören“ (oder Leertaste) – dann bei der richtigen Stelle "
                                       "S für Start oder E für Ende drücken.")
            return
        if key == "start":
            self.stop()
        self.set_range(**{key: pos}, keep=key)
        self.status.configure(text=f"{'Start' if key == 'start' else 'Ende'} auf {fmt_t(pos)} gesetzt.")

    def params(self):
        loop = self.loop_on.get()
        start = self.start.get()
        length = min(self.sel_len(), self.max_len())
        need = length + (float(self.xf_s.get()) if loop else 0)
        if self.length and start + need > self.length:
            start = max(0.0, self.length - need)
        return dict(path=self.file, start=start, length=length,
                    fade_in=0 if loop or not self.fi_on.get() else float(self.fi_s.get()),
                    fade_out=0 if loop or not self.fo_on.get() else float(self.fo_s.get()),
                    loop=loop, xfade=float(self.xf_s.get()), norm=self.norm_on.get())

    def preview(self, repeat):
        if not self.need_file():
            return
        prm = self.params()
        self.app.task(lambda: ringtone.build(**prm), lambda a: self._start_play(a, prm["start"], repeat))

    # ================= Vorschläge =================
    def clear_suggestions(self):
        for w in self.sug_box.winfo_children():
            w.destroy()
        self.tempo_lbl.configure(text="")

    def suggest_chorus(self):
        if not self.need_file():
            return
        length = min(max(self.sel_len(), self.min_len()), self.max_len())
        p = self.file

        def done(s):
            self.set_range(start=s, end=s + length)
            self.zoom_sel()
            self.status.configure(text=f"Vorschlag Refrain: ab {fmt_t(s)} (lauteste Passage – oft der Refrain). "
                                       "Mit „▶ Auswahl vorhören“ prüfen.")
        self.app.task(lambda: ringtone.suggest_start(p, length), done)

    def suggest_loops(self):
        if not self.need_file():
            return
        target = min(max(self.sel_len(), 10.0), self.max_len())
        p = self.file
        cached = self.analysis

        def work():
            an = cached or ringtone.analyze(p)
            return an, ringtone.suggest_loops(an, target)

        def done(res):
            an, sugs = res
            self.analysis = an
            self.clear_suggestions()
            if an:
                self.tempo_lbl.configure(text=f"Tempo ca. {an['tempo']:.0f} BPM")
            if not sugs:
                ttk.Label(self.sug_box, text="Kein passender Loop gefunden – Bereich bitte von Hand wählen.",
                          foreground=ORANGE).pack(anchor="w")
                return
            for i, sg in enumerate(sugs, 1):
                txt = (f"{i}.  {fmt_t(sg['start'])} – {fmt_t(sg['end'])}   ·   {sg['takte']} Takte   ·   "
                       f"Übergang {sg['uebergang']} %")
                ttk.Button(self.sug_box, text=txt, style="Chip.TButton",
                           command=lambda s=sg: self.apply_loop(s)).pack(anchor="w", pady=2)
            ttk.Label(self.sug_box, foreground="#666", wraplength=430, justify="left",
                      text="Klick übernimmt den Bereich und schaltet „Loop“ ein.").pack(anchor="w", pady=(2, 0))
            self.redraw()
        self.app.task(work, done)

    def apply_loop(self, sg):
        self.set_range(start=sg["start"], end=sg["end"])
        self.loop_on.set(True)
        self.xf_s.set(0.3)
        self.loop_toggle()
        self.zoom_sel()
        self.status.configure(text=f"Loop {fmt_t(sg['start'])} – {fmt_t(sg['end'])} übernommen. "
                                   "Mit „🔁 Als Klingelton vorhören“ den Übergang prüfen.")

    # ================= Speichern / iPhone =================
    def save(self):
        if not self.need_file():
            return
        ti = read_info(Path(self.file))
        hint = self.kind.get() == "hinweis"
        name = safe_name(f"{ti.artist + ' - ' if ti.artist else ''}{ti.title}" + (" (Hinweiston)" if hint else ""))
        dst = unique_path(Path(self.app.s["klingelton_ordner"]) / f"{name}.m4r")
        prm = self.params()

        def done(out):
            self.status.configure(text=f"✓ Gespeichert: {out}" + (
                "  –  Auf dem iPhone auswählen: Einstellungen → Töne & Haptik → z. B. „Nachrichtenton“."
                if hint else ""))
        self.app.task(lambda: ringtone.write_m4r(ringtone.build(**prm), dst), done)

    def from_iphone(self):
        from .iphone import backup_ringtones
        dest = self.app.s["klingelton_ordner"]

        def done(n):
            if n is None:
                self.status.configure(text="⚠ iPhone nicht erreichbar – angeschlossen und entsperrt? (siehe Details)")
            else:
                self.status.configure(text=f"✓ {n} Klingeltöne vom iPhone gesichert – siehe „📂 Klingelton-Ordner“.")
        self.app.task(lambda: backup_ringtones(dest, self.app.log), done)

    def close(self):
        self.stop()
        self.destroy()
