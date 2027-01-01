#!/bin/sh
set -eu
# Basic post-install check: Jellyfin responds on port 8096.
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8096/health | grep -Eq '200'
