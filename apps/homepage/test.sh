#!/usr/bin/env bash
set -euo pipefail
# App-specific test: Homepage serves its dashboard and writes config files
# into the persistent /app/config mount (${APP_DATA}/config on the host).
for _ in $(seq 1 60); do
  if curl -fsS -o /dev/null --max-time 5 "${BASE_URL}/"; then
    break
  fi
  sleep 2
done
curl -fsS -o /dev/null --max-time 5 "${BASE_URL}/"
test -f "${DATA_DIR}/config/settings.yaml"
