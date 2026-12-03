"""Einheitliches Aussehen für alle Fenster: gut erkennbare 3D-Knöpfe, ruhige Flächen."""
from tkinter import ttk

BLUE = "#1F4E79"
BLUE_HOVER = "#2a6496"
BLUE_PRESS = "#173d61"
SIDE_BG = "#eaf1f8"
SIDE_HOVER = "#dbe7f3"
PAGE_BG = "#f6f8fb"
CARD_BORDER = "#c9d6e3"
CARD_SHADOW = "#aebfcf"
FONT = "Segoe UI"


def _rounded(root, st):
    """Abgerundete Knöpfe mit Schatten unten – als Grafik, weil ttk keine runden Ecken kennt."""
    import tkinter as tk
    from pathlib import Path
    d = Path(__file__).resolve().parent.parent / "assets" / "btn"
    if not (d / "light.png").exists():
        return False
    try:
        imgs = {n: tk.PhotoImage(master=root, file=str(d / f"{n}.png")) for n in
                ("light", "light_hover", "light_press", "light_dis", "blue", "blue_hover", "blue_press", "blue_dis")}
    except tk.TclError:
        return False
    root._btn_imgs = imgs        # Referenz halten
    for kind, r in (("light", 9), ("blue", 12)):
        st.element_create(f"Rnd{kind}.bg", "image", imgs[kind],
                          ("disabled", imgs[f"{kind}_dis"]), ("pressed", imgs[f"{kind}_press"]),
                          ("active", imgs[f"{kind}_hover"]), border=(r + 3, r + 2, r + 3, r + 3), sticky="nsew")
        st.layout(f"Rnd{kind}", [(f"Rnd{kind}.bg", {"sticky": "nsew", "children": [
            ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]})]})])
    return True


def apply_theme(root):
    st = ttk.Style(root)
    st.theme_use("clam")
    rnd = _rounded(root, st)
    root.configure(bg=PAGE_BG)
    st.configure(".", font=(FONT, 10), background=PAGE_BG)
    st.configure("TFrame", background=PAGE_BG)
    st.configure("TLabel", background=PAGE_BG)
    st.configure("TCheckbutton", background=PAGE_BG)
    st.configure("TRadiobutton", background=PAGE_BG)
    st.configure("TLabelframe", background=PAGE_BG, bordercolor=CARD_BORDER)
    st.configure("TLabelframe.Label", background=PAGE_BG, foreground=BLUE, font=(FONT, 10, "bold"))
    st.map("TCheckbutton", background=[("active", PAGE_BG)])
    st.map("TRadiobutton", background=[("active", PAGE_BG)])

    # Normale Knöpfe: hell, mit Rahmen und dunklerer Unterkante (dezenter 3D-Effekt)
    st.configure("TButton", background="#fbfcfe", foreground=BLUE, bordercolor="#8fa7bf",
                 lightcolor="#ffffff", darkcolor="#9fb3c7", relief="raised", borderwidth=2,
                 padding=(12, 5), focuscolor=BLUE, font=(FONT, 10))
    st.map("TButton",
           background=[("pressed", "#d5e2ef"), ("active", "#e8f0f8"), ("disabled", "#f0f0f0")],
           lightcolor=[("pressed", "#9fb3c7")], darkcolor=[("pressed", "#ffffff")],
           relief=[("pressed", "sunken")], foreground=[("disabled", "#999999")])

    # Hauptknopf einer Seite: blau gefüllt
    st.configure("Big.TButton", background=BLUE, foreground="white", bordercolor="#163a5b",
                 lightcolor="#3d6e9c", darkcolor="#0d2740", font=(FONT, 11, "bold"), padding=(16, 7))
    st.map("Big.TButton",
           background=[("pressed", BLUE_PRESS), ("active", BLUE_HOVER), ("disabled", "#9fb3c7")],
           lightcolor=[("pressed", "#0d2740")], darkcolor=[("pressed", "#3d6e9c")],
           foreground=[("disabled", "#eeeeee")], relief=[("pressed", "sunken")])

    # Kartenknopf auf der Startseite: blau, alle gleich breit
    st.configure("Card.TButton", background=BLUE, foreground="white", bordercolor="#163a5b",
                 lightcolor="#3d6e9c", darkcolor="#0d2740", font=(FONT, 10, "bold"), padding=(10, 6),
                 width=20, anchor="center")
    st.map("Card.TButton", background=[("pressed", BLUE_PRESS), ("active", BLUE_HOVER)],
           lightcolor=[("pressed", "#0d2740")], darkcolor=[("pressed", "#3d6e9c")],
           relief=[("pressed", "sunken")])

    st.configure("Nav.TButton", font=(FONT, 12, "bold"), padding=(18, 7))
    st.configure("Chip.TButton", padding=(10, 4))
    if rnd:
        # gleiche Stile, aber mit runder Grafik; Hintergrund = Fläche dahinter
        for name, kind, pad in (("TButton", "light", (17, 5, 17, 6)), ("Chip.TButton", "light", (15, 4, 15, 5)),
                                ("Nav.TButton", "light", (23, 6, 23, 7)), ("Big.TButton", "blue", (21, 7, 21, 8)),
                                ("Card.TButton", "blue", (15, 5, 15, 6))):
            st.layout(name, st.layout(f"Rnd{kind}"))
            st.configure(name, padding=pad, background=PAGE_BG)
        st.configure("Card.TButton", background="white")
        st.map("TButton", background=[], relief=[], lightcolor=[], darkcolor=[])
        st.map("Big.TButton", background=[], relief=[], lightcolor=[], darkcolor=[])
        st.map("Card.TButton", background=[], relief=[], lightcolor=[], darkcolor=[])

    st.configure("Treeview", background="white", fieldbackground="white", rowheight=22,
                 bordercolor=CARD_BORDER)
    st.configure("Treeview.Heading", background=SIDE_BG, foreground=BLUE, font=(FONT, 10, "bold"),
                 relief="flat", bordercolor=CARD_BORDER)
    st.map("Treeview.Heading", background=[("active", SIDE_HOVER)])
    st.map("Treeview", background=[("selected", BLUE)], foreground=[("selected", "white")])
    st.configure("TNotebook", background=PAGE_BG, bordercolor=CARD_BORDER)
    st.configure("TNotebook.Tab", padding=(14, 6), font=(FONT, 10, "bold"), foreground=BLUE,
                 background=SIDE_BG)
    st.map("TNotebook.Tab", background=[("selected", "white")])
    st.configure("TEntry", fieldbackground="white", bordercolor="#8fa7bf")
    st.configure("TCombobox", fieldbackground="white", bordercolor="#8fa7bf")
    st.configure("Horizontal.TProgressbar", background="#1b9e4b", troughcolor="#e3e9f0",
                 bordercolor=CARD_BORDER, lightcolor="#4fc27a", darkcolor="#157a3a")

    for o in ("Vertical.TScrollbar", "Horizontal.TScrollbar"):
        st.configure(o, background="#c9d6e3", troughcolor="#f0f4f8", bordercolor="#c9d6e3",
                     lightcolor="#dde6ef", darkcolor="#b4c4d4", arrowcolor=BLUE, gripcount=0)
        st.map(o, background=[("active", "#9fb3c7")])

    # Schriften wie bisher
    st.configure("Head.TLabel", background=BLUE, foreground="white", font=(FONT, 18, "bold"))
    st.configure("Sub.TLabel", background=BLUE, foreground="#cfe3f5", font=(FONT, 10))
    st.configure("H1.TLabel", font=(FONT, 17, "bold"), foreground=BLUE)
    st.configure("Info.TLabel", font=(FONT, 10))
    st.configure("Result.TLabel", font=(FONT, 11, "bold"))
    st.configure("Card.TLabelframe", background=PAGE_BG, bordercolor=CARD_BORDER)
    st.configure("Card.TLabelframe.Label", background=PAGE_BG, font=("Arial", 12, "bold"), foreground=BLUE)
    return st
