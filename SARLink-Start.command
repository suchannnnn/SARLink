#!/bin/bash
# SARLink-Start (macOS). Double-click in Finder. First time: right-click -> Open (unsigned script).
HERE="$(cd "$(dirname "$0")" && pwd)"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
. "$HERE/installer/launch_common.sh"
sarlink_launch "$HERE" start "$@"
