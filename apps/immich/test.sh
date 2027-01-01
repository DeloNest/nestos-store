#!/usr/bin/env bash
set -euo pipefail
# App-specific test: Immich answers /api/server/ping and validates its
# persistent data and postgres directories under ${APP_DATA}.
for _ in $(seq 1 60); do
  if curl -fsS -o /dev/null --max-time 5 "${BASE_URL}/api/server/ping"; then
    break
  fi
  sleep 2
done
body="$(curl -fsS --max-time 5 "${BASE_URL}/api/server/ping")"
echo "${body}" | grep -q '"pong"'
test -d "${DATA_DIR}/upload"
test -d "${DATA_DIR}/db"
