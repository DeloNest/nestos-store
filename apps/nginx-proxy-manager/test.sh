#!/usr/bin/env bash
set -euo pipefail
# App-specific test: Nginx Proxy Manager serves its admin UI and creates its
# database in the persistent /data mount (${APP_DATA}/data on the host).
for _ in $(seq 1 90); do
  if curl -fsS -o /dev/null --max-time 5 "${BASE_URL}/"; then
    break
  fi
  sleep 2
done
curl -fsS -o /dev/null --max-time 5 "${BASE_URL}/"
test -f "${DATA_DIR}/data/database.sqlite"
