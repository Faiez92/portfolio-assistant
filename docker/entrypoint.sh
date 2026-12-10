#!/bin/sh
# Build the vector index if it is missing or stale, then start the API.
set -eu
cd /app

if ! python -m app.rag.ingest --if-needed; then
    echo '{"level": "ERROR", "logger": "entrypoint", "msg": "Index build failed (is MISTRAL_API_KEY set?); exiting"}' >&2
    exit 1
fi

# Single worker: rate-limit counters live in process memory.
# --no-proxy-headers: client IPs are resolved by the app's TRUSTED_PROXIES setting only.
exec uvicorn app.main:app \
    --host 0.0.0.0 \
    --port 8000 \
    --workers 1 \
    --no-proxy-headers \
    --no-access-log
