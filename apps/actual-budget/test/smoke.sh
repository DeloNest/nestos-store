#!/bin/sh
set -eu
# Basic post-install check: Actual Budget answers on port 5006.
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:5006/ | grep -Eq '200'
