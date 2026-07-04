#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "${ROOT_DIR}/scripts/load-dotenv.sh"
load_dotenv

log() {
  printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"
}

if [[ "${APPLY_GOOGLE_SHEETS:-1}" != "1" ]]; then
  log "Google Sheets apply is disabled; skipping OAuth token check."
  exit 0
fi

if [[ -z "${GOOGLE_SHEETS_ACCESS_TOKEN_CMD:-}" ]]; then
  if [[ -n "${GOOGLE_SHEETS_ACCESS_TOKEN:-}" ]]; then
    log "Static GOOGLE_SHEETS_ACCESS_TOKEN is set; skipping refresh-token check."
    exit 0
  fi
  log "No Google Sheets token command or static access token is configured."
  exit 2
fi

log "Checking Google Sheets OAuth refresh token."
set +e
token_output="$(bash -lc "${GOOGLE_SHEETS_ACCESS_TOKEN_CMD}" 2>&1 >/dev/null)"
token_status=$?
set -e

if [[ "${token_status}" == "0" ]]; then
  log "Google Sheets OAuth refresh token is valid."
  exit 0
fi

log "Google Sheets OAuth refresh token check failed."
if [[ -n "${token_output}" ]]; then
  log "${token_output}"
fi

if [[ "${token_output}" != *"invalid_grant"* && "${token_output}" != *"Missing Google OAuth client_id or refresh_token"* ]]; then
  log "Token check failed for a non-consent reason; not opening OAuth re-consent."
  log "Fix the logged error, then rerun scripts/ensure-google-sheets-token.sh."
  exit "${token_status}"
fi

if [[ "${GOOGLE_OAUTH_REFRESH_ON_EXPIRE:-1}" != "1" ]]; then
  log "Automatic re-consent is disabled. Set GOOGLE_OAUTH_REFRESH_ON_EXPIRE=1 to enable it."
  exit "${token_status}"
fi

timeout_seconds="${GOOGLE_OAUTH_RECONSENT_TIMEOUT_SECONDS:-900}"
case "${timeout_seconds}" in
  ''|*[!0-9]*) timeout_seconds=900 ;;
esac

log "Starting Google OAuth re-consent flow. A browser window should open."
log "Approve Sheets access for ${GOOGLE_OAUTH_LOGIN_HINT:-the intended Google account} within ${timeout_seconds}s."

if "${ROOT_DIR}/.venv/bin/python" "${ROOT_DIR}/scripts/google-oauth-refresh-token.py" --timeout-seconds "${timeout_seconds}"; then
  log "Saved a new Google OAuth refresh token. Verifying it now."
  bash -lc "${GOOGLE_SHEETS_ACCESS_TOKEN_CMD}" >/dev/null
  log "New Google Sheets OAuth refresh token is valid."
  exit 0
fi

log "Google OAuth re-consent did not complete. Scheduled portfolio update cannot write to Google Sheets."
exit 1
