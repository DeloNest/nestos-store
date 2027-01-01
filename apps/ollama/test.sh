#!/usr/bin/env bash
set -euo pipefail
# App-specific test: Ollama answers its API and lists zero or more models.
for _ in $(seq 1 60); do
  if curl -fsS -o /dev/null --max-time 5 "${BASE_URL}/"; then
    break
  fi
  sleep 2
done
curl -fsS -o /dev/null --max-time 5 "${BASE_URL}/"
curl -fsS --max-time 5 "${BASE_URL}/api/tags" | grep -q "models"
