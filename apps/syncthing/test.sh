#!/usr/bin/env bash
set -euo pipefail
# App-specific test: Syncthing serves its web UI and creates its config
# under the persistent /var/syncthing mount (${APP_DATA}/data on the host).
for _ in $(seq 1 60); do
  if curl -fsS -o /dev/null --max-time 5 "${BASE_URL}/"; then
    break
  fi
  sleep 2
done
curl -fsS -o /dev/null --max-time 5 "${BASE_URL}/"
test -f "${DATA_DIR}/data/config/config.xml"
