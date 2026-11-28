#!/bin/sh
set -eu

ROOT="$HOME/vscode/futu-mcp"
export FUTU_HOST="${FUTU_HOST:-127.0.0.1}"
export FUTU_PORT="${FUTU_PORT:-11111}"
export FUTU_ENABLE_TRADING="${FUTU_ENABLE_TRADING:-0}"
export FUTU_ENABLE_POSITIONS="${FUTU_ENABLE_POSITIONS:-1}"
export FUTU_TRADE_ENV="${FUTU_TRADE_ENV:-SIMULATE}"
export FUTU_DEBUG_MODE="${FUTU_DEBUG_MODE:-0}"

LOG_DIR="${FUTU_MCP_LOG_DIR:-${HOME}/logs}"
LAUNCH_LOG="${LOG_DIR}/futu_mcp_launcher.log"
mkdir -p "${LOG_DIR}"

{
  printf '\n[%s] starting futu MCP readonly launcher\n' "$(date '+%Y-%m-%d %H:%M:%S %Z')"
  printf 'cwd=%s\n' "$(pwd)"
  printf 'root=%s\n' "${ROOT}"
  printf 'host=%s\n' "${FUTU_HOST}"
  printf 'port=%s\n' "${FUTU_PORT}"
  printf 'trading=%s\n' "${FUTU_ENABLE_TRADING}"
  printf 'positions=%s\n' "${FUTU_ENABLE_POSITIONS}"
  printf 'trade_env=%s\n' "${FUTU_TRADE_ENV}"
  if command -v lsof >/dev/null 2>&1; then
    lsof -nP -iTCP:"${FUTU_PORT}" -sTCP:LISTEN 2>&1 || true
  fi
} >>"${LAUNCH_LOG}" 2>&1

set +e
"${ROOT}/.venv/bin/futu-mcp-server" --host "${FUTU_HOST}" --port "${FUTU_PORT}" 2>>"${LAUNCH_LOG}"
status=$?
set -e

{
  printf '[%s] futu MCP readonly launcher exited status=%s\n' "$(date '+%Y-%m-%d %H:%M:%S %Z')" "${status}"
} >>"${LAUNCH_LOG}" 2>&1

exit "${status}"
