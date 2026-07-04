#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONFIG="${FUTU_PORTFOLIO_GOOGLE_SHEET_CONFIG:-${ROOT_DIR}/work/portfolio-google-sheet.json}"

if [[ ! -f "${CONFIG}" ]]; then
  echo "Missing Google Sheet config: ${CONFIG}" >&2
  exit 1
fi

url="$("${ROOT_DIR}/.venv/bin/python" - <<PY
import json
from pathlib import Path

config = json.loads(Path("${CONFIG}").read_text())
print(config["spreadsheet_url"])
PY
)"

open "${url}"
echo "${url}"
