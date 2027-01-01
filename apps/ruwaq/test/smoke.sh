#!/bin/sh
set -eu
# Basic post-install check: Ruwaq serves its UI on port 3000.
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3000/ | grep -Eq '200'
