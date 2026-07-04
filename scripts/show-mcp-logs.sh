#!/bin/sh
set -eu

LINES="${1:-120}"
LOG_DIR="${FUTU_MCP_LOG_DIR:-${HOME}/logs}"

for log in \
  "${LOG_DIR}/futu_mcp_launcher.log" \
  "${LOG_DIR}/futu_mcp_server.log" \
  "${LOG_DIR}/futu_connection.log"
do
  if [ -f "${log}" ]; then
    printf '\n==> %s <==\n' "${log}"
    tail -n "${LINES}" "${log}"
  else
    printf '\n==> %s missing <==\n' "${log}"
  fi
done
