#!/bin/sh
set -eu
# Basic post-install check: Nginx Proxy Manager admin answers on port 81.
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:81/ | grep -Eq '200'
