#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LABEL="${FUTU_PORTFOLIO_LAUNCHD_LABEL:-com.futu-portfolio-google-sheet}"
HOUR="${1:-${FUTU_PORTFOLIO_LAUNCHD_HOUR:-8}}"
MINUTE="${2:-${FUTU_PORTFOLIO_LAUNCHD_MINUTE:-0}}"
PLIST_DIR="${HOME}/Library/LaunchAgents"
PLIST_PATH="${PLIST_DIR}/${LABEL}.plist"
STDOUT_LOG="${ROOT_DIR}/work/portfolio-google-sheet-launchd.out.log"
STDERR_LOG="${ROOT_DIR}/work/portfolio-google-sheet-launchd.err.log"

case "${HOUR}" in
  ''|*[!0-9]*) echo "Hour must be an integer 0-23." >&2; exit 2 ;;
esac
case "${MINUTE}" in
  ''|*[!0-9]*) echo "Minute must be an integer 0-59." >&2; exit 2 ;;
esac
if (( HOUR < 0 || HOUR > 23 || MINUTE < 0 || MINUTE > 59 )); then
  echo "Time must be a 24-hour local time. Got ${HOUR}:${MINUTE}." >&2
  exit 2
fi

mkdir -p "${PLIST_DIR}" "${ROOT_DIR}/work"

if launchctl print "gui/$(id -u)/${LABEL}" >/dev/null 2>&1; then
  launchctl bootout "gui/$(id -u)" "${PLIST_PATH}" >/dev/null 2>&1 || true
fi

cat > "${PLIST_PATH}" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>${LABEL}</string>

  <key>ProgramArguments</key>
  <array>
    <string>${ROOT_DIR}/scripts/update-portfolio-google-sheet-scheduled.sh</string>
  </array>

  <key>WorkingDirectory</key>
  <string>${ROOT_DIR}</string>

  <key>StartCalendarInterval</key>
  <dict>
    <key>Hour</key>
    <integer>${HOUR}</integer>
    <key>Minute</key>
    <integer>${MINUTE}</integer>
  </dict>

  <key>StandardOutPath</key>
  <string>${STDOUT_LOG}</string>

  <key>StandardErrorPath</key>
  <string>${STDERR_LOG}</string>

  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key>
    <string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
  </dict>
</dict>
</plist>
PLIST

plutil -lint "${PLIST_PATH}" >/dev/null
launchctl bootstrap "gui/$(id -u)" "${PLIST_PATH}"
launchctl enable "gui/$(id -u)/${LABEL}"

echo "Installed ${LABEL}"
echo "Schedule: every day at $(printf '%02d:%02d' "${HOUR}" "${MINUTE}") local time"
echo "Plist: ${PLIST_PATH}"
echo "Updater log: ${ROOT_DIR}/work/update-portfolio-google-sheet.log"
echo "Launchd stdout: ${STDOUT_LOG}"
echo "Launchd stderr: ${STDERR_LOG}"
echo
echo "Check status:"
echo "  launchctl print gui/$(id -u)/${LABEL}"
echo
echo "Run once now:"
echo "  launchctl kickstart -k gui/$(id -u)/${LABEL}"
