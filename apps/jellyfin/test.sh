#!/usr/bin/env bash
set -euo pipefail
# App-specific test: Jellyfin /health answers and its persistent config
# directory (${APP_DATA}/config -> /config) receives configuration files.
for _ in $(seq 1 30); do
  if curl -fsS -o /dev/null --max-time 5 "${BASE_URL}/health"; then
    break
  fi
  sleep 2
done
curl -fsS -o /dev/null --max-time 5 "${BASE_URL}/health"
test -d "${DATA_DIR}/config"
find "${DATA_DIR}/config" -type f -print -quit | grep -q .
