#!/usr/bin/env python3
"""Refresh the Futu portfolio Google Sheet.

This is the Python orchestrator for the portfolio workflow:

1. resolve the reconciliation period,
2. check Futu OpenD,
3. read the latest portfolio reconciliation,
4. export a Google Sheets batchUpdate payload,
5. optionally apply the payload to Google Sheets.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from dotenv_loader import load_dotenv


ROOT_DIR = Path(__file__).resolve().parents[1]
VENV_PYTHON = ROOT_DIR / ".venv" / "bin" / "python"
PYTHON = str(VENV_PYTHON) if VENV_PYTHON.exists() else sys.executable


class Tee:
    def __init__(self, *streams: Any) -> None:
        self.streams = streams

    def write(self, data: str) -> None:
        for stream in self.streams:
            stream.write(data)
            stream.flush()

    def flush(self) -> None:
        for stream in self.streams:
            stream.flush()


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def default_path(env_name: str, relative_path: str) -> Path:
    value = env(env_name)
    return Path(value).expanduser() if value else ROOT_DIR / relative_path


def snapshot_history_path() -> Path:
    value = env("FUTU_SNAPSHOT_HISTORY")
    if value:
        return Path(value).expanduser()

    legacy_value = env("FUTU_PORTFOLIO_HISTORY")
    if legacy_value:
        return Path(legacy_value).expanduser()

    path = ROOT_DIR / "work" / "snapshot-history.jsonl"
    legacy_path = ROOT_DIR / "work" / "portfolio-history.jsonl"
    if legacy_path.exists() and not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(legacy_path), str(path))
        log(f"Migrated legacy history file to snapshot history: {path}")
    return path


def parse_date(value: Any) -> date | None:
    if not value or value == "N/A":
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def collect_cashflow_dates(value: Any, dates: list[date]) -> None:
    if isinstance(value, list):
        for item in value:
            collect_cashflow_dates(item, dates)
        return

    if not isinstance(value, dict):
        return

    for key in ("clearing_date", "settlement_date", "create_time"):
        parsed = parse_date(value.get(key))
        if parsed:
            dates.append(parsed)
            break

    cashflows = value.get("cashflows")
    if isinstance(cashflows, dict):
        collect_cashflow_dates(cashflows.get("data", []), dates)
    elif isinstance(cashflows, list):
        collect_cashflow_dates(cashflows, dates)

    data = value.get("data")
    if isinstance(data, list):
        collect_cashflow_dates(data, dates)

    for key, nested in value.items():
        if str(key).lower().startswith("cashflow"):
            collect_cashflow_dates(nested, dates)


def cashflow_history_start_date(reconcile_json: Path) -> date | None:
    if not reconcile_json.exists():
        return None
    try:
        payload = json.loads(reconcile_json.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None

    dates: list[date] = []
    collect_cashflow_dates(payload, dates)
    return min(dates) if dates else None


def resolve_start_date(argv: list[str], reconcile_json: Path) -> tuple[str, str]:
    if argv:
        return argv[0], "cli"

    portfolio_start = env("FUTU_PORTFOLIO_START_DATE")
    if portfolio_start:
        return portfolio_start, "FUTU_PORTFOLIO_START_DATE"

    cashflow_start = cashflow_history_start_date(reconcile_json)
    if cashflow_start:
        return cashflow_start.isoformat(), "cashflow history"

    lookback_days = env("FUTU_PORTFOLIO_LOOKBACK_DAYS")
    if lookback_days:
        try:
            days = int(lookback_days)
        except ValueError as exc:
            raise SystemExit("FUTU_PORTFOLIO_LOOKBACK_DAYS must be an integer.") from exc
        return (date.today() - timedelta(days=days)).isoformat(), "FUTU_PORTFOLIO_LOOKBACK_DAYS"

    raise SystemExit(
        "No start date available. Set FUTU_PORTFOLIO_START_DATE or "
        "FUTU_PORTFOLIO_LOOKBACK_DAYS, pass a start date, or run once after "
        "cashflow history exists."
    )


def log(message: str) -> None:
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {message}", flush=True)


def run_stage(label: str, command: list[str]) -> None:
    started = time.monotonic()
    log(f"START {label}")
    status = subprocess.run(command, cwd=ROOT_DIR).returncode
    elapsed = int(time.monotonic() - started)
    if status == 0:
        log(f"DONE {label} ({elapsed}s)")
        return

    log(f"FAILED {label} ({elapsed}s, exit {status})")
    raise SystemExit(status)


def run_apply_stage(payload_path: Path) -> bool:
    started = time.monotonic()
    log("START apply Google Sheets batch update")
    result = subprocess.run(
        [PYTHON, str(ROOT_DIR / "scripts" / "apply-google-sheets-batch.py"), "--payload", str(payload_path)],
        cwd=ROOT_DIR,
        capture_output=True,
        text=True,
    )
    output = "\n".join(part for part in [result.stdout.strip(), result.stderr.strip()] if part)
    elapsed = int(time.monotonic() - started)

    if result.returncode == 0:
        log(f"DONE apply Google Sheets batch update ({elapsed}s): {output}")
        print(f"updated {spreadsheet_url(payload_path)}")
        return True

    if result.returncode == 2:
        log(f"SKIPPED apply Google Sheets batch update ({elapsed}s): missing auth")
        print(f"payload {payload_path}")
        print(f"open {spreadsheet_url(payload_path)}")
        if output:
            print(output, file=sys.stderr)
        return False

    log(f"FAILED apply Google Sheets batch update ({elapsed}s, exit {result.returncode})")
    if output:
        print(output, file=sys.stderr)
    raise SystemExit(result.returncode)


def load_payload(payload_path: Path) -> dict[str, Any]:
    try:
        return json.loads(payload_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def mark_snapshot_history_seeded(config_path: Path, payload_path: Path) -> None:
    payload = load_payload(payload_path)
    if payload.get("snapshot_history_mode") != "full":
        return

    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log(f"Could not mark Snapshot History as seeded: {exc}")
        return

    config["snapshot_history_seeded_at"] = datetime.now().isoformat(timespec="seconds")
    config_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    log(f"Marked Snapshot History as seeded in {config_path}")


def spreadsheet_url(payload_path: Path) -> str:
    payload = load_payload(payload_path)
    return str(payload.get("spreadsheet_url", ""))


def main() -> None:
    load_dotenv(env("FUTU_MCP_ENV_FILE") or None)

    reconcile_json = default_path("FUTU_RECONCILE_JSON", "work/reconcile-latest.json")
    snapshot_history_jsonl = snapshot_history_path()
    sheets_config = default_path("FUTU_PORTFOLIO_GOOGLE_SHEET_CONFIG", "work/portfolio-google-sheet.json")
    sheets_payload = default_path("FUTU_PORTFOLIO_GOOGLE_SHEETS_PAYLOAD", "work/portfolio-google-sheets-batch.json")
    sheets_export_mode = env("FUTU_PORTFOLIO_SHEETS_EXPORT_MODE", "latest")
    log_file = default_path("FUTU_PORTFOLIO_UPDATE_LOG", "work/update-portfolio-google-sheet.log")

    start_date, start_date_source = resolve_start_date(sys.argv[1:], reconcile_json)
    end_date = sys.argv[2] if len(sys.argv) > 2 else date.today().isoformat()

    log_file.parent.mkdir(parents=True, exist_ok=True)
    with log_file.open("a", encoding="utf-8") as file_stream:
        original_stdout = sys.stdout
        original_stderr = sys.stderr
        sys.stdout = Tee(original_stdout, file_stream)  # type: ignore[assignment]
        sys.stderr = Tee(original_stderr, file_stream)  # type: ignore[assignment]
        try:
            log("Portfolio Google Sheet update starting")
            log(f"Log file: {log_file}")
            log(
                f"Period: {start_date} to {end_date} ({start_date_source}); "
                f"mode={sheets_export_mode}; scan_cashflows={env('SCAN_CASHFLOWS', '0')}; "
                f"apply_google_sheets={env('APPLY_GOOGLE_SHEETS', '1')}"
            )
            if env("SCAN_CASHFLOWS", "0") == "1":
                log(
                    "Cashflow throttle: "
                    f"sleep={env('FUTU_CASHFLOW_SLEEP_SECONDS', '1.7')}s; "
                    f"pause_every={env('FUTU_CASHFLOW_PAUSE_EVERY', '0')}; "
                    f"pause={env('FUTU_CASHFLOW_PAUSE_SECONDS', '31')}s"
                )
                log(
                    "Cashflow start: "
                    f"mode={env('FUTU_CASHFLOW_START_MODE', 'period')}; "
                    f"buffer_days={env('FUTU_CASHFLOW_START_BUFFER_DAYS', '7')}"
                )
            log(f"Reconcile JSON: {reconcile_json}")
            log(f"Snapshot History JSONL: {snapshot_history_jsonl}")
            log(f"Sheets config: {sheets_config}")
            log(f"Sheets payload: {sheets_payload}")

            run_stage("check Futu OpenD", [str(ROOT_DIR / "scripts" / "check-opend.sh")])

            reconcile_args = [
                PYTHON,
                str(ROOT_DIR / "scripts" / "reconcile-portfolio.py"),
                "--start",
                start_date,
                "--end",
                end_date,
                "--output",
                str(reconcile_json),
            ]

            if env("SCAN_CASHFLOWS", "0") == "1":
                reconcile_args.extend(
                    [
                        "--scan-cashflows",
                        "--cashflow-sleep-seconds",
                        env("FUTU_CASHFLOW_SLEEP_SECONDS", "1.7"),
                        "--cashflow-pause-every",
                        env("FUTU_CASHFLOW_PAUSE_EVERY", "0"),
                        "--cashflow-pause-seconds",
                        env("FUTU_CASHFLOW_PAUSE_SECONDS", "31"),
                        "--cashflow-start-mode",
                        env("FUTU_CASHFLOW_START_MODE", "period"),
                        "--cashflow-start-buffer-days",
                        env("FUTU_CASHFLOW_START_BUFFER_DAYS", "7"),
                    ]
                )
            if env("FUTU_RECONCILE_VERBOSE", "1") == "1":
                reconcile_args.append("--verbose")

            run_stage("read Futu portfolio reconciliation", reconcile_args)

            run_stage(
                "export Google Sheets batch payload",
                [
                    PYTHON,
                    str(ROOT_DIR / "scripts" / "export-portfolio-google-sheets-batch.py"),
                    "--input",
                    str(reconcile_json),
                    "--history",
                    str(snapshot_history_jsonl),
                    "--config",
                    str(sheets_config),
                    "--output",
                    str(sheets_payload),
                    "--mode",
                    sheets_export_mode,
                    "--append-history",
                ],
            )

            if env("APPLY_GOOGLE_SHEETS", "1") == "1":
                if run_apply_stage(sheets_payload):
                    mark_snapshot_history_seeded(sheets_config, sheets_payload)
            else:
                log("SKIPPED apply Google Sheets batch update: APPLY_GOOGLE_SHEETS=0")
                print(f"payload {sheets_payload}")
                print(f"open {spreadsheet_url(sheets_payload)}")
                print("APPLY_GOOGLE_SHEETS=0; cloud write was not attempted.", file=sys.stderr)

            log("Portfolio Google Sheet update finished")
        finally:
            sys.stdout = original_stdout
            sys.stderr = original_stderr


if __name__ == "__main__":
    main()
