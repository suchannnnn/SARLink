#!/usr/bin/env bash
# Build SARLink-Setup.exe on LINUX using Wine (how the shipped exe was built).
# PyInstaller cannot cross-compile, so this runs the Windows PyInstaller inside Wine with a
# Windows CPython taken from conda-forge (via micromamba). Prefer build_windows.bat on a real
# Windows PC or the GitHub Actions workflow when you can.
#   Needs: wine (apt install wine64), curl, python3 + pip (to download wheels)
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK="${WORK:-$ROOT/installer/build/wine}"
export WINEDEBUG=-all WINEPREFIX="$WORK/prefix"
mkdir -p "$WORK/wheels" && cd "$WORK"

# 1) micromamba (resolves a win-64 Python environment without Windows)
if [ ! -x mm/bin/micromamba ]; then
  F=$(curl -fsSL https://conda.anaconda.org/conda-forge/linux-64/current_repodata.json | python3 -c \
     'import json,sys; d=json.load(sys.stdin); p={**d.get("packages",{}),**d.get("packages.conda",{})}; print(sorted((v["version"],k) for k,v in p.items() if v["name"]=="micromamba" and k.endswith(".tar.bz2"))[-1][1])')
  curl -fsSL -o mm.tar.bz2 "https://conda.anaconda.org/conda-forge/linux-64/$F"
  mkdir -p mm && tar -xjf mm.tar.bz2 -C mm
fi
# 2) Windows CPython 3.12
[ -f winpy/python.exe ] || mm/bin/micromamba create -y -q -r ./mmroot -p ./winpy --platform win-64 \
  -c conda-forge --override-channels python=3.12
# 3) Windows wheels for pip + PyInstaller, installed offline (pip wheel bootstraps itself)
python3 -m pip download -q --only-binary=:all: --platform win_amd64 --python-version 3.12 -d wheels \
  -r "$ROOT/installer/requirements-build.txt"
python3 -m pip download -q --only-binary=:all: --platform win_amd64 --python-version 3.12 --no-deps -d wheels \
  pefile pywin32-ctypes pip
PIPWHL=$(ls wheels/pip-*.whl | head -1)
wine winpy/python.exe "$PIPWHL/pip" install -q --no-index --find-links wheels pyinstaller </dev/null
# 4) Build
cd "$ROOT"
WINEPATH="$(winepath -w "$WORK/winpy/Library/bin");$(winepath -w "$WORK/winpy/DLLs")" \
wine "$WORK/winpy/python.exe" -m PyInstaller --noconfirm --clean --onefile --console --name SARLink-Setup \
  --paths installer --distpath . --workpath installer/build --specpath installer/build \
  --version-file ../windows/version_info.txt installer/sarlink_setup.py </dev/null
wine SARLink-Setup.exe --version </dev/null
echo "Built $ROOT/SARLink-Setup.exe"
