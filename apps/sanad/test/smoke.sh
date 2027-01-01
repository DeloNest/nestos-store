#!/bin/sh
set -eu
# Basic post-install check: Sanad answers /readyz on port 8000.
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000/readyz | grep -Eq '200'
