#!/usr/bin/env bash
set -euo pipefail
# App-specific test: Vaultwarden answers /alive and creates its database in
# the persistent /data mount (${APP_DATA}/data on the host).
for _ in $(seq 1 60); do
  if curl -fsS -o /dev/null --max-time 5 "${BASE_URL}/alive"; then
    break
  fi
  sleep 2
done
curl -fsS -o /dev/null --max-time 5 "${BASE_URL}/alive"
test -f "${DATA_DIR}/data/db.sqlite3"
