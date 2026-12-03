# Wird vom Installationsprogramm aufgerufen: Python 3.12 + ffmpeg sicherstellen, Arbeitsumgebung bauen,
# alte Einstellungen uebernehmen. Exit-Codes: 0 ok, 2 Python fehlt, 3 Programm laeuft noch, 4 Bibliotheken.
param([string]$InstDir, [string]$OldDir = "")
$ErrorActionPreference = "Continue"
$ProgressPreference = "SilentlyContinue"
function Say($t) { Write-Output $t }
$rt = Join-Path $InstDir "runtime"

# --- laeuft das Programm noch? ---
$roots = @($rt)
if ($OldDir) { $roots += (Join-Path $OldDir "runtime") }
$running = Get-Process -Name pythonw, python -ErrorAction SilentlyContinue |
    Where-Object { $p = $_.Path; $p -and ($roots | Where-Object { $p.StartsWith($_, [StringComparison]::OrdinalIgnoreCase) }) }
if ($running) { Say "Das Programm laeuft noch."; exit 3 }

# --- Python 3.12 finden ---
function Test-Py($exe) {
    if (-not $exe -or -not (Test-Path $exe)) { return $false }
    $v = & $exe -c "import sys, tkinter; print('%d.%d' % sys.version_info[:2])" 2>$null
    return ($LASTEXITCODE -eq 0 -and $v -eq "3.12")
}
function Find-Py {
    $c = @()
    try { $c += (& py -3.12 -c "import sys; print(sys.executable)" 2>$null) } catch {}
    foreach ($root in "HKCU:", "HKLM:") {
        $k = "$root\Software\Python\PythonCore\3.12\InstallPath"
        try { $c += (Get-ItemProperty $k -ErrorAction Stop).ExecutablePath } catch {}
    }
    $c += Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"
    $c += Join-Path $env:ProgramFiles "Python312\python.exe"
    foreach ($p in $c) { if (Test-Py $p) { return $p } }
    return $null
}
$py = Find-Py
if (-not $py) {
    Say "Python 3.12 wird installiert (einmalig, braucht Internet) ..."
    winget install -e --id Python.Python.3.12 --scope machine --silent --accept-source-agreements --accept-package-agreements
    $py = Find-Py
}
if (-not $py) { Say "FEHLER: Python 3.12 konnte nicht installiert werden."; exit 2 }
Say "Python: $py"

# --- ffmpeg (fuer Klingeltoene und Dateipruefung) ---
$ff = Get-Command ffmpeg -ErrorAction SilentlyContinue
if (-not $ff -and -not (Test-Path (Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Links\ffmpeg.exe"))) {
    Say "ffmpeg wird installiert (einmalig, braucht Internet) ..."
    winget install -e --id Gyan.FFmpeg --silent --accept-source-agreements --accept-package-agreements
    if ($LASTEXITCODE -ne 0) { Say "Hinweis: ffmpeg konnte nicht installiert werden - Klingeltoene gehen dann nicht." }
}

# --- Arbeitsumgebung ---
$rpy = Join-Path $rt "Scripts\python.exe"
if (Test-Path $rpy) {
    $v = & $rpy -c "import sys, tkinter; print('%d.%d' % sys.version_info[:2])" 2>$null
    if ($LASTEXITCODE -ne 0 -or $v -ne "3.12") { Say "Arbeitsumgebung wird neu angelegt ..."; Remove-Item -Recurse -Force $rt }
}
if (-not (Test-Path $rpy)) {
    Say "Arbeitsumgebung wird angelegt ..."
    & $py -m venv $rt
    if (-not (Test-Path $rpy)) { Say "FEHLER: Arbeitsumgebung konnte nicht angelegt werden."; exit 4 }
}
Say "Bibliotheken werden eingerichtet (ohne Internet) ..."
& $rpy -m pip install --no-index --find-links (Join-Path $InstDir "install\wheels") --upgrade `
    -r (Join-Path $InstDir "install\requirements.txt") --no-deps --disable-pip-version-check --no-warn-script-location -q
if ($LASTEXITCODE -ne 0) { Say "FEHLER beim Einrichten der Bibliotheken."; exit 4 }
& $rpy -c "import mutagen, numpy, win32com.client, pymobiledevice3, tkinter" 2>&1 | ForEach-Object { Say $_ }
if ($LASTEXITCODE -ne 0) { Say "FEHLER: Bibliotheken lassen sich nicht laden."; exit 4 }
& $rpy -m compileall -q (Join-Path $InstDir "mp3tool") | Out-Null

# --- alte Version (entpackter Ordner mit setup.bat) uebernehmen ---
$cfgDir = Join-Path $env:APPDATA "KaysMusicTool"
$cfg = Join-Path $cfgDir "einstellungen.json"
$desk = [Environment]::GetFolderPath("Desktop")
$sh = New-Object -ComObject WScript.Shell
foreach ($name in "iPhone Music Tool.lnk", "MusikWerkzeug.lnk") {
    $lnk = Join-Path $desk $name
    if (-not (Test-Path $lnk)) { continue }
    $old = $sh.CreateShortcut($lnk).WorkingDirectory
    if ($old -and ($old.TrimEnd("\") -ne $InstDir.TrimEnd("\"))) {
        $oldCfg = Join-Path $old "einstellungen.json"
        if ((Test-Path $oldCfg) -and -not (Test-Path $cfg)) {
            New-Item -ItemType Directory -Force $cfgDir | Out-Null
            Copy-Item $oldCfg $cfg
            Say "Einstellungen der alten Version uebernommen aus: $old"
        }
        Remove-Item $lnk -Force
        Say "Alte Desktop-Verknuepfung entfernt (alter Ordner: $old)"
        Set-Content -Path (Join-Path $InstDir "install\alter_ordner.txt") -Value $old -Encoding UTF8
    }
}
Say "Fertig."
exit 0
