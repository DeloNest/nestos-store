#!/bin/sh
set -eu
# Basic post-install check: Uptime Kuma serves its dashboard on port 3001.
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3001/ | grep -Eq '200|302'
