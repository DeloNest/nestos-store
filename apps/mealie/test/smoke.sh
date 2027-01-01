#!/bin/sh
set -eu
# Basic post-install check: Mealie answers on port 9925.
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:9925/ | grep -Eq '200'
