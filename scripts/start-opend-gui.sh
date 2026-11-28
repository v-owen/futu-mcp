#!/bin/sh
set -eu

ROOT="$HOME/vscode/futu-mcp"
APP_DIR="${ROOT}/opend/Futu_OpenD_10.8.6808_Mac/Futu_OpenD_10.8.6808_Mac"
APP="${APP_DIR}/FutuOpenD.app"

if [ ! -d "${APP}" ]; then
  echo "FutuOpenD.app not found at ${APP}" >&2
  exit 1
fi

cd "${APP_DIR}"
./fixrun.sh "${APP_DIR}" >/dev/null 2>&1 || true
xattr -cr "${APP}" >/dev/null 2>&1 || true

open "${APP}"
echo "Launched FutuOpenD.app. Complete login in the macOS GUI, then run scripts/check-opend.sh."
