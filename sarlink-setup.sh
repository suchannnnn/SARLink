#!/usr/bin/env bash
# SARLink-Setup for Linux (Ubuntu/Debian/Fedora). Double-click ("Run as a Program") or: ./sarlink-setup.sh
# All options are passed through, e.g.  ./sarlink-setup.sh --role dev   or   --dry-run   or   --help
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Double-clicked in a desktop file manager (no terminal)? Reopen inside a terminal so prompts are
# visible. Never done for unattended runs (--yes) or when there is no desktop session.
case " $* " in *" --yes "*|*" -y "*) SARLINK_NO_RELAUNCH=1 ;; esac
if [ ! -t 0 ] && [ -z "${SARLINK_IN_TERMINAL:-}" ] && [ -z "${SARLINK_NO_RELAUNCH:-}" ] \
   && { [ -n "${DISPLAY:-}" ] || [ -n "${WAYLAND_DISPLAY:-}" ]; }; then
  for t in x-terminal-emulator gnome-terminal konsole xfce4-terminal xterm; do
    if command -v "$t" >/dev/null 2>&1; then
      if [ "$t" = gnome-terminal ]; then
        exec env SARLINK_IN_TERMINAL=1 "$t" -- bash "$HERE/sarlink-setup.sh" "$@"
      fi
      exec env SARLINK_IN_TERMINAL=1 "$t" -e bash "$HERE/sarlink-setup.sh" "$@"
    fi
  done
fi

find_py() {
  for c in python3.13 python3.12 python3.11 python3.10 python3.9 python3.8 python3; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' 2>/dev/null; then
      echo "$c"; return 0
    fi
  done
  return 1
}

PY="$(find_py)"
if [ -z "$PY" ]; then
  echo "Python 3 is needed to run the installer, and it was not found."
  read -r -p "Install it now with your package manager (needs your password)? [Y/n] " ans
  case "${ans:-y}" in
    [Yy]*)
      if command -v apt-get >/dev/null 2>&1; then sudo apt-get update && sudo apt-get install -y python3 python3-venv
      elif command -v dnf >/dev/null 2>&1; then sudo dnf install -y python3
      else echo "No apt or dnf found. Install Python 3.11+ from your distribution, then run this again."; fi ;;
  esac
  PY="$(find_py)" || { echo "Python 3 still not found. Install it and run ./sarlink-setup.sh again."; read -r -p "Press Enter to close" _; exit 1; }
fi

"$PY" "$HERE/installer/sarlink_setup.py" --no-pause "$@"
code=$?
if [ -n "${SARLINK_IN_TERMINAL:-}" ]; then read -r -p "Press Enter to close this window" _; fi
exit $code
