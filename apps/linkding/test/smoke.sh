#!/bin/sh
set -eu
# Basic post-install check: Linkding answers /health on port 9090.
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:9090/health | grep -Eq '200'
