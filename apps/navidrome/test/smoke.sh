#!/bin/sh
set -eu
# Basic post-install check: Navidrome answers /ping on port 4533.
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:4533/ping | grep -Eq '200'
