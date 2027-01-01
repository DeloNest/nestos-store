#!/usr/bin/env bash
set -euo pipefail
# App-specific test: ntfy answers its health endpoint.
for _ in $(seq 1 60); do
  if curl -fsS -o /dev/null --max-time 5 "${BASE_URL}/v1/health"; then
    break
  fi
  sleep 2
done
curl -fsS --max-time 5 "${BASE_URL}/v1/health" | grep -q "healthy"
