#!/usr/bin/env bash
set -euo pipefail
# App-specific test: Actual Budget serves its web UI.
for _ in $(seq 1 60); do
  if curl -fsS -o /dev/null --max-time 5 "${BASE_URL}/"; then
    break
  fi
  sleep 2
done
curl -fsS -o /dev/null --max-time 5 "${BASE_URL}/"
curl -fsS --max-time 5 "${BASE_URL}/" | grep -qi "<html"
