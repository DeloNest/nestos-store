#!/usr/bin/env bash
set -euo pipefail
# App-specific test: Uptime Kuma serves its UI and creates its DB config
# inside the persistent /app/data mount (${APP_DATA}/data on the host).
for _ in $(seq 1 30); do
  if curl -fsSL -o /dev/null --max-time 5 "${BASE_URL}/"; then
    break
  fi
  sleep 2
done
curl -fsSL -o /dev/null --max-time 5 "${BASE_URL}/"
test -f "${DATA_DIR}/data/db-config.json"
