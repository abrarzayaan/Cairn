#!/bin/sh
set -eu

if [ "${RUN_MIGRATIONS:-0}" = "1" ]; then
    echo "Running database migrations..."
    python backend/manage.py migrate --noinput
fi

WORKERS="${WEB_CONCURRENCY:-1}"
PORT_NUM="${PORT:-8000}"

exec gunicorn config.asgi:application \
    -k uvicorn.workers.UvicornWorker \
    -w "$WORKERS" \
    -b "0.0.0.0:${PORT_NUM}" \
    --forwarded-allow-ips "${FORWARDED_ALLOW_IPS:-*}" \
    --timeout "${GUNICORN_TIMEOUT:-60}" \
    --graceful-timeout "${GUNICORN_GRACEFUL_TIMEOUT:-30}" \
    --access-logfile - \
    --error-logfile -
