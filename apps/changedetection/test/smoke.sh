#!/bin/sh
set -eu
# Basic post-install check: Changedetection.io answers on port 5000.
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:5000/ | grep -Eq '200'
