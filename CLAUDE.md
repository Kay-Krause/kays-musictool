# CLAUDE.md – Kay's MusicTool

Windows-App (Python 3.12 + tkinter) von Kay Krause: Musik vom iPhone sichern, in einer Bibliothek sammeln, Tags/Cover/Songtexte ergänzen, Dubletten bereinigen, iTunes umstellen, Klingeltöne erstellen. Freie Software (GPL-3.0-or-later). Sprache in Code-Kommentaren, Oberfläche und Antworten: **Deutsch**, Ansprache „du“.

## Arbeitsregeln
- Öffentliches Repository: **keine persönlichen Daten** (E-Mail, Pfade wie C:\Users\…, Laufwerksnamen) in Code, Standardwerten oder Texten. Commit-Mail: `Kay-Krause@users.noreply.github.com`.
- Ideen, die während einer Fehlerbehebung kommen („Idee: …“), nur notieren (Ideenliste im claude.ai-Projekt) und erst nach bestätigter Fehlerbehebung umsetzen.
- Nichts stillschweigend löschen: Aussortiertes in `_Dubletten_Papierkorb/<datum>[_suffix]` mit bericht.csv; vor iTunes-Änderungen `backup_itunes_library(log, lib)` (sichert .itl + Playlists).
- iTunes-Playlists **nie leeren** (iTunes-COM verweigert nach dem ersten Löschen weitere Zugriffe) – nur Einträge löschen/anhängen, siehe `playlists.repair_after_moves`.
- Vor dem Schreiben in Musikdateien `tools.make_writable(path)` (Schreibschutz von CD/Stick/Download).
- Nur fundierte Aussagen; Fakten zu Fremdprodukten vorher recherchieren.

## Aufbau (mp3tool/)
| Datei | Zweck |
|---|---|
| `app.py` | Hauptfenster: Seitenleiste, Startseite, Assistent (Schritte 1–5), Einstellungen |
| `ui_theme.py` | Design (ttk „clam“, runde Knöpfe aus `assets/btn/*.png`) |
| `ui_common.py` | Farben, Fortschrittszeile, open_folder/open_file/open_url |
| `iphone.py` | iPhone auslesen (pymobiledevice3: lockdown, afc, usbmux) |
| `library.py` | Bibliothek, Zielpfade, Zuordnungsketten (IMPORT/DEDUPE/RENAME_MAP) |
| `addmusic.py`, `ui_addmusic.py` | „Neue Musik hinzufügen“ mit Dubletten-Prüfung |
| `tagger.py` | Titel ergänzen (AcoustID, Cover Art Archive, LRCLIB) |
| `dedupe.py` | Dubletten finden/bereinigen/rückgängig |
| `artists.py` | Interpreten vereinheitlichen (+ Ausnahmen `interpreten_verschieden.json`) |
| `itunes.py` | iTunes-COM (pywin32): umstellen, relocate, Playlists, Sicherung |
| `playlists.py`, `ui_playlists.py` | Playlists als .m3u8 sichern/wiederherstellen |
| `libcheck.py`, `ui_library.py` | Übersicht + „Dateien prüfen“ (ffmpeg) |
| `ringtone.py`, `ringtone_ui.py` | Klingel-/Hinweistöne (.m4r) |
| `backup.py`, `cleanup.py`, `ui_extras.py` | Sicherung, Aufräumen, Interpreten-Fenster |
| `tools.py` | Einstellungen (%APPDATA%\KaysMusicTool), find_exe, ACOUSTID_APP_KEY |

## Version erhöhen
`mp3tool/__init__.py` (`__version__`), Byline im Handbuch (Docs-Artefakt) und ggf. Hinweise in README.

## Bauen und testen
- Setup bauen (Linux): `installer/build_installer.sh` → `dist/KaysMusicTool_Setup_<Version>.exe` (braucht makensis, pip, uv). Abhängigkeiten werden mit `uv pip compile --python-platform x86_64-pc-windows-msvc` aufgelöst (sonst fehlt pywin32); `symbolicator-server` bewusst ausgelassen.
- Für den Nutzer als **Zip** ausliefern (.exe ist im Chat nicht herunterladbar).
- GUI-Test: `xvfb-run -s "-screen 0 1280x900x24" python3.12 skript.py` mit Bildschirmfoto (`import -window root`).
- Handbuch: Docs-Artefakt „Kay's MusicTool – Handbuch“ als PDF exportieren → `installer/Handbuch.pdf` und `Handbuch.pdf`.

## Veröffentlichen
GitHub-Release mit Tag `v<Version>`; Asset `KaysMusicTool_Setup_<Version>.zip`. Download-Link: https://github.com/Kay-Krause/kays-musictool/releases/latest
