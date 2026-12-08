# Shared by SARLink-Start/Stop .sh and .command: pick a Python and run the launcher.
# Usage: . launch_common.sh <start|stop|status> [options]
sarlink_launch() {
  local here="$1"; shift
  local py=""
  for c in "$here/backend/.venv/bin/python" "$here/nodes/.venv/bin/python"; do
    [ -x "$c" ] && { py="$c"; break; }
  done
  if [ -z "$py" ]; then
    for c in python3.13 python3.12 python3.11 python3; do command -v "$c" >/dev/null 2>&1 && { py="$c"; break; }; done
  fi
  if [ -z "$py" ]; then echo "SARLink is not set up yet. Run the SARLink-Setup file first."; return 1; fi
  "$py" "$here/installer/sarlink_launcher.py" "$@"
}
