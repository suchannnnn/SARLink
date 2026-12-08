#!/bin/bash
# SARLink-Setup for macOS (Intel and Apple Silicon). Double-click in Finder.
# First time only: macOS may block it as "from an unidentified developer" -> right-click it -> Open -> Open.
HERE="$(cd "$(dirname "$0")" && pwd)"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"

find_py() {
  for c in python3.13 python3.12 python3.11 /opt/homebrew/bin/python3 /usr/local/bin/python3 python3; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; then
      echo "$c"; return 0
    fi
  done
  return 1
}

PY="$(find_py)"
if [ -z "$PY" ]; then
  echo "Python 3 is needed to run the installer."
  echo "(If macOS just offered to install the 'command line developer tools', click Install, wait, then run this again.)"
  if ! command -v brew >/dev/null 2>&1; then
    read -r -p "Install Homebrew (the macOS package manager) now? It asks for your Mac password. [Y/n] " ans
    if [ "${ans:-y}" != "n" ] && [ "${ans:-y}" != "N" ]; then
      /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
      export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
    fi
  fi
  if command -v brew >/dev/null 2>&1; then
    read -r -p "Install Python 3.12 with Homebrew now? [Y/n] " ans
    [ "${ans:-y}" != "n" ] && [ "${ans:-y}" != "N" ] && brew install python@3.12
  fi
  PY="$(find_py)" || { echo "Python 3 not found. Install it from https://www.python.org/downloads/ and run this again."; read -r -p "Press Enter to close" _; exit 1; }
fi

"$PY" "$HERE/installer/sarlink_setup.py" --no-pause "$@"
code=$?
read -r -p "Press Enter to close this window" _
exit $code
