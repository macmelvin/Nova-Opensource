#!/bin/sh
# Start NOVA. Starts a local-only Ollama first if one is not already running.
set -eu
umask 077  # logs and saved data are readable by you only
cd "$(dirname "$0")"

OLLAMA_BIN="$(command -v ollama || echo /Applications/Ollama.app/Contents/Resources/ollama)"
STARTED=""
if ! curl -sf -m 2 http://127.0.0.1:11434/api/version >/dev/null; then
  [ -x "$OLLAMA_BIN" ] || { echo "Ollama is not installed: https://ollama.com/download"; exit 1; }
  mkdir -p logs
  OLLAMA_HOST=127.0.0.1:11434 OLLAMA_NO_CLOUD=1 "$OLLAMA_BIN" serve >logs/ollama.log 2>&1 &
  STARTED=$!
  curl -sf --retry 15 --retry-connrefused --retry-delay 1 http://127.0.0.1:11434/api/version >/dev/null \
    || { echo "Ollama did not start; see logs/ollama.log"; kill "$STARTED"; exit 1; }
fi
# Stop only the Ollama this script started.
trap '[ -z "$STARTED" ] || kill "$STARTED" 2>/dev/null || true' EXIT
trap 'exit 0' INT TERM

/usr/bin/env python3 -m nova.server
