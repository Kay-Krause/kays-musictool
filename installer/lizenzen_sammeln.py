"""Sammelt Lizenzangaben und -texte aller eingepackten Pakete (build/wheels) nach build/lizenzen."""
import email
import glob
import shutil
import zipfile
from pathlib import Path

out = Path("build/lizenzen")
shutil.rmtree(out, ignore_errors=True)
(out / "pakete").mkdir(parents=True)
shutil.copy("installer/lizenzen/COPYING.txt", out / "COPYING.txt")
(out / "Lizenz_und_Hinweise.txt").write_text(      # mit BOM, damit Setup und Editor Umlaute richtig zeigen
    "\ufeff" + Path("installer/lizenzen/Lizenz_und_Hinweise.txt").read_text(encoding="utf-8"), encoding="utf-8")
rows, missing = [], []
for w in sorted(glob.glob("build/wheels/*.whl"), key=str.lower):
    z = zipfile.ZipFile(w)
    meta = next(n for n in z.namelist() if n.endswith(".dist-info/METADATA"))
    m = email.message_from_bytes(z.read(meta))
    lic = (m.get("License-Expression") or "").strip()
    if not lic:
        cls = [c.split("::")[-1].strip() for c in m.get_all("Classifier") or [] if c.startswith("License")]
        first = ((m.get("License") or "").strip().splitlines() or [""])[0][:60]
        lic = "; ".join(cls) or first
    files = [n for n in z.namelist() if ".dist-info/" in n and any(k in n.upper().rsplit("/", 1)[-1]
             for k in ("LICEN", "COPYING", "NOTICE", "AUTHORS"))]
    text = "\n\n".join(f"===== {n.rsplit('/', 1)[-1]} =====\n" + z.read(n).decode("utf-8", "replace") for n in files)
    if text:
        (out / "pakete" / f"{m['Name']}.txt").write_text(text, encoding="utf-8")
    else:
        missing.append(m["Name"])
        (out / "pakete" / f"{m['Name']}.txt").write_text(
            f"{m['Name']} {m['Version']}: Lizenz laut Paketangaben „{lic}“; das Paket enthält keinen eigenen "
            "Lizenztext.\n", encoding="utf-8")
    url = m.get("Home-page") or next((u.split(",", 1)[1].strip() for u in m.get_all("Project-URL") or []), "")
    rows.append((m["Name"], m["Version"], lic or "siehe Paket", url))
rows.append(("fpcalc (Chromaprint)", "-", "MIT und LGPL-2.1 (Chromaprint), FFmpeg-Bibliotheken (LGPL)",
             "https://acoustid.org/chromaprint"))
w = max(len(r[0]) for r in rows)
lines = ["Kay's MusicTool – eingebaute Bausteine anderer Autoren", "",
         "Alle Bausteine sind freie Software. Lizenztexte: Ordner „pakete“. Quellcode: jeweils unter der",
         "angegebenen Adresse bzw. auf pypi.org.", ""]
lines += [f"{n:<{w}}  {v:<12} {l}" + (f"\n{'':<{w}}  {'':<12} {u}" if u else "") for n, v, l, u in rows]
(out / "Drittanbieter.txt").write_text("﻿" + "\n".join(lines) + "\n", encoding="utf-8")
print(len(rows), "Bausteine;", "ohne Lizenzdatei:", missing)
