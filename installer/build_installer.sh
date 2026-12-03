#!/bin/sh
# Baut dist/KaysMusicTool_Setup_<Version>.exe (Linux, braucht makensis und pip).
set -e
cd "$(dirname "$0")/.."
VER=$(python3 -c "import re;print(re.search(r'\"(.+)\"', open('mp3tool/__init__.py').read()).group(1))")
mkdir -p build/wheels dist
# Abhängigkeiten für WINDOWS auflösen (pip download würde Windows-only-Pakete wie pywin32 überspringen)
rm -rf build/wheels && mkdir -p build/wheels
uv pip compile requirements.txt --python-platform x86_64-pc-windows-msvc --python-version 3.12 -o build/req_win.txt -q
# symbolicator-server: ohne erkennbare Lizenz, von der App nicht benutzt (nur Absturzberichte) -> nicht einpacken
grep -v -i "^symbolicator-server==" build/req_win.txt > build/req_win.tmp && mv build/req_win.tmp build/req_win.txt
pip download --no-deps --only-binary=:all: --platform win_amd64 --python-version 3.12 --implementation cp \
    -d build/wheels -r build/req_win.txt -q
python3 installer/lizenzen_sammeln.py
cd installer && makensis -V2 -DVERSION="$VER" KaysMusicTool.nsi
ls -la ../dist
