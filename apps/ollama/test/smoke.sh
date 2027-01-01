#!/bin/sh
set -eu
# Basic post-install check: Ollama answers on port 11434.
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:11434/ | grep -Eq '200'
