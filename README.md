# Kay's MusicTool – für iPhone

Deine Musik auf PC und iPhone – sicher, sauber, mit wenigen Klicks. Kostenlos für Windows.

Kay's MusicTool bringt deine gesamte Musik in eine saubere Bibliothek auf dem PC und von dort über iTunes aufs iPhone. Ein Assistent führt Schritt für Schritt durch alles. Nichts wird stillschweigend gelöscht, und die wichtigsten Schritte lassen sich mit einem Klick zurücknehmen.

## Download

**[Neueste Version herunterladen](../../releases/latest)**: die Datei `KaysMusicTool_Setup_<Version>.zip` laden, mit Rechtsklick → **Alle extrahieren** auspacken und die `.exe` starten.

Windows zeigt vermutlich „Der Computer wurde durch Windows geschützt“, weil das Setup nicht kostenpflichtig signiert ist. Klicke auf **„Weitere Informationen“** und dann auf **„Trotzdem ausführen“**.

Ausführliche Anleitung: [Handbuch (PDF)](Handbuch.pdf)

## Was das Programm kann

- **iPhone sichern:** Musik, Playlists und Klingeltöne vom iPhone auf den PC kopieren. Auf dem iPhone wird nichts verändert.
- **Musik zusammenführen:** Musik aus Ordnern, von Stick, Festplatte, CD oder aus Amazon-Downloads in einer Bibliothek sammeln, sortiert nach Interpret und Album.
- **Lücken füllen:** fehlende Interpreten und Titel per Audio-Fingerabdruck (AcoustID), Cover und Songtexte ergänzen.
- **Dubletten bereinigen:** doppelte Titel finden und die beste Fassung behalten. Die übrigen kommen in einen Papierkorb-Ordner und lassen sich zurückholen.
- **Interpreten vereinheitlichen:** unterschiedliche Schreibweisen wie „Billi Ocean“ / „Billy Ocean“ zusammenführen.
- **iTunes umstellen:** iTunes auf die bereinigte Bibliothek ausrichten, ohne Playlists zu verlieren.
- **Bibliothek prüfen:** Übersicht, defekte oder stumme Dateien finden, Playlists sichern und wiederherstellen.
- **Klingel- und Hinweistöne** aus jedem Titel erstellen, mit Vorschlägen für Refrain und Loop.
- **Sichern und aufräumen:** die Bibliothek auf ein anderes Laufwerk spiegeln.

## Voraussetzungen

- Windows 10 oder 11, 64 Bit (getestet mit Windows 11)
- iTunes für Windows
- Internet bei der ersten Installation (Python 3.12 und ffmpeg werden bei Bedarf über winget installiert)

Nur gekaufte bzw. eigene Musikdateien werden unterstützt. Streaming-Titel (z. B. Amazon Prime/Unlimited, Apple Music) sind kopiergeschützt.

## Selbst bauen

Das Setup wird unter Linux mit NSIS gebaut: `installer/build_installer.sh` (braucht `makensis`, `pip` und `uv`). Das fertige Setup landet in `dist/`.

## Lizenz und Hinweise

Freie Software unter der [GNU General Public License Version 3](LICENSE) oder später. © 2026 Kay Krause.
Eingebaute Bausteine anderer Autoren und ihre Lizenzen: siehe `installer/lizenzen` bzw. nach der Installation den Ordner `lizenzen`.

iPhone, iTunes und Apple sind Marken der Apple Inc. Amazon Music ist eine Marke von Amazon.com, Inc. oder ihren verbundenen Unternehmen. Dieses Programm ist kein Produkt von Apple oder Amazon und wird von ihnen weder unterstützt noch geprüft. Songtexte (LRCLIB) nur für den privaten Gebrauch, AcoustID nur für nichtkommerzielle Nutzung kostenlos.
