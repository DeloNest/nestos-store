#!/bin/sh
set -eu
# Basic post-install check: Immich responds on port 2283.
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:2283/api/server/ping | grep -Eq '200'
