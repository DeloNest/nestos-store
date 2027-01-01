#!/usr/bin/env bash
set -euo pipefail
# App-specific test: Ruwaq serves its web UI on port 3000 and creates its data
# directory under the persistent /data mount (${APP_DATA}/data on the host).
for _ in $(seq 1 60); do
  if curl -fsS -o /dev/null --max-time 5 "${BASE_URL}/"; then
    break
  fi
  sleep 2
done
curl -fsS -o /dev/null --max-time 5 "${BASE_URL}/"
test -d "${DATA_DIR}/data"
