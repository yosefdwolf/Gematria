#!/bin/sh
# One image, two services. SERVICE picks which one this container runs.
set -e
case "$SERVICE" in
  api) python -m gematria.load
       exec uvicorn api.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers ;;
  mcp) exec uvicorn mcp_server.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers ;;
  *) echo "Set SERVICE to api or mcp." >&2; exit 1 ;;
esac
