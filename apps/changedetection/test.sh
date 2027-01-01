#!/usr/bin/env bash
set -euo pipefail
# App-specific test: Changedetection.io serves its web UI and creates its
# datastore files under ${APP_DATA}/datastore.
for _ in $(seq 1 90); do
  if curl -fsS -o /dev/null --max-time 5 "${BASE_URL}/"; then
    break
  fi
  sleep 2
done
curl -fsS -o /dev/null --max-time 5 "${BASE_URL}/"
test -f "${DATA_DIR}/datastore/changedetection.json"
