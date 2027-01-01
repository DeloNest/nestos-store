#!/bin/sh
set -eu
# Basic post-install check: Syncthing answers on port 8384.
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8384/ | grep -Eq '200'
