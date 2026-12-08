#!/usr/bin/env bash
# SARLink-Start (Linux). Double-click ("Run as a Program") or: ./SARLink-Start.sh   (--help for options)
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Double-clicked in a desktop file manager (no terminal)? Reopen inside a terminal so prompts are
# visible. Never done for unattended runs (--yes) or when there is no desktop session.
case " $* " in *" --yes "*|*" -y "*) SARLINK_NO_RELAUNCH=1 ;; esac
if [ ! -t 0 ] && [ -z "${SARLINK_IN_TERMINAL:-}" ] && [ -z "${SARLINK_NO_RELAUNCH:-}" ] \
   && { [ -n "${DISPLAY:-}" ] || [ -n "${WAYLAND_DISPLAY:-}" ]; }; then
  for t in x-terminal-emulator gnome-terminal konsole xfce4-terminal xterm; do
    if command -v "$t" >/dev/null 2>&1; then
      if [ "$t" = gnome-terminal ]; then
        exec env SARLINK_IN_TERMINAL=1 "$t" -- bash "$HERE/SARLink-Start.sh" "$@"
      fi
      exec env SARLINK_IN_TERMINAL=1 "$t" -e bash "$HERE/SARLink-Start.sh" "$@"
    fi
  done
fi
. "$HERE/installer/launch_common.sh"
extra=""; [ -z "${SARLINK_IN_TERMINAL:-}" ] && extra="--no-pause"
sarlink_launch "$HERE" start $extra "$@"
