#!/usr/bin/env bash
# Creates deploy/mosquitto/passwd with the service account and the 8 bot accounts.
# Usage: SERVICE_PW=... BOT_PW=... ./make_passwd.sh
# Works with a native Mosquitto install (mosquitto_passwd on PATH) or through Docker.
set -euo pipefail
cd "$(dirname "$0")"
: "${SERVICE_PW:?set SERVICE_PW (same as MQTT_PASSWORD in backend/.env)}"
: "${BOT_PW:?set BOT_PW (same as BOT_PASSWORD in nodes/bots.env)}"
rm -f passwd && touch passwd
run() {
  if command -v mosquitto_passwd >/dev/null; then mosquitto_passwd "$@";
  else docker run --rm -v "$PWD:/w" -w /w eclipse-mosquitto:2.0.20 mosquitto_passwd "$@"; fi
}
run -b passwd fastapi-service "$SERVICE_PW"
for i in 03 04 05 06 07 08 09 10; do run -b passwd "NODE-$i" "$BOT_PW"; done
# Readable by the container's "mosquitto" user (a different UID from yours). Mosquitto 2.0.x only
# warns about this; the file holds salted hashes, and it stays out of Git (.gitignore).
chmod 644 passwd
echo "passwd created with fastapi-service + NODE-03..NODE-10"
