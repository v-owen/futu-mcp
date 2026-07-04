#!/bin/sh
set -eu

HOST="${FUTU_HOST:-127.0.0.1}"
PORT="${FUTU_PORT:-11111}"

echo "Checking Futu OpenD on ${HOST}:${PORT}"

if command -v lsof >/dev/null 2>&1; then
  lsof -nP -iTCP:"${PORT}" -sTCP:LISTEN || true
fi

if nc -z "${HOST}" "${PORT}" >/dev/null 2>&1; then
  echo "OK: OpenD is listening on ${HOST}:${PORT}"
  exit 0
fi

echo "NOT READY: OpenD is not listening on ${HOST}:${PORT}"
exit 1
