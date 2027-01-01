#!/bin/sh
set -eu
# Basic post-install check: Vaultwarden answers /alive on port 80.
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:80/alive | grep -Eq '200'
