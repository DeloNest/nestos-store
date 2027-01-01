#!/bin/sh
set -eu
# Basic post-install check: Open WebUI answers /health on port 8080.
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/health | grep -Eq '200'
