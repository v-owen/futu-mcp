#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

export FUTU_PORTFOLIO_SHEETS_EXPORT_MODE="${FUTU_PORTFOLIO_SHEETS_EXPORT_MODE:-latest}"
export FUTU_PORTFOLIO_LOOKBACK_DAYS="${FUTU_PORTFOLIO_LOOKBACK_DAYS:-90}"
export SCAN_CASHFLOWS="${SCAN_CASHFLOWS:-1}"

if [[ "${GOOGLE_SHEETS_ENSURE_TOKEN:-1}" == "1" ]]; then
  "${ROOT_DIR}/scripts/ensure-google-sheets-token.sh"
fi

exec "${ROOT_DIR}/scripts/update-portfolio-google-sheet.sh"
