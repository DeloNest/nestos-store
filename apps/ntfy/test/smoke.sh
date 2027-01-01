#!/bin/sh
set -eu
# Basic post-install check: ntfy answers /v1/health on port 80.
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:80/v1/health | grep -Eq '200'
