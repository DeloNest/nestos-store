#!/usr/bin/env bash
set -euo pipefail
# App-specific test: Open WebUI answers its health check and creates its
# database in the persistent /app/backend/data mount (${APP_DATA}/data on the host).
for _ in $(seq 1 90); do
  if curl -fsS -o /dev/null --max-time 5 "${BASE_URL}/health"; then
    break
  fi
  sleep 2
done
curl -fsS -o /dev/null --max-time 5 "${BASE_URL}/health"
test -f "${DATA_DIR}/data/webui.db"
