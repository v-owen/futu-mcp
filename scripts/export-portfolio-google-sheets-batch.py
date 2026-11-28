#!/usr/bin/env python3
"""Emit Google Sheets batchUpdate requests for the Futu portfolio tracker.

This script is deliberately offline: it reads local reconciliation/history files
and writes JSON requests. A connector or authenticated Google Sheets API client
can then apply the requests to the configured native Google Sheet.
"""

from __future__ import annotations

import argparse
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

from portfolio_sheet_model import SHEET_SCHEMA_VERSION, SHEETS, SheetCell, append_snapshot, google_date_serial, history_rows, load_history, load_json, normalize, sheet_rows

ROOT = Path(__file__).resolve().parents[1]


def as_user_entered_value(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, bool):
        return {"boolValue": value}
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return {"numberValue": value}
    if isinstance(value, (datetime, date)):
        return {"numberValue": google_date_serial(value)}
    return {"stringValue": str(value)}


def cell_to_google(cell: Any) -> dict[str, Any]:
    if not isinstance(cell, SheetCell):
        cell = SheetCell(cell)

    data: dict[str, Any] = {}
    if cell.formula:
        formula = cell.formula if cell.formula.startswith("=") else f"={cell.formula}"
        data["userEnteredValue"] = {"formulaValue": formula}
    else:
        entered = as_user_entered_value(cell.value)
        if entered:
            data["userEnteredValue"] = entered

    if cell.number_format == "money":
        data["userEnteredFormat"] = {"numberFormat": {"type": "CURRENCY", "pattern": "$#,##0.00;[Red]($#,##0.00);-"}}
    elif cell.number_format == "percent":
        data["userEnteredFormat"] = {"numberFormat": {"type": "PERCENT", "pattern": "0.0%"}}
    elif cell.number_format == "number":
        data["userEnteredFormat"] = {"numberFormat": {"type": "NUMBER", "pattern": "#,##0"}}
    elif cell.number_format == "decimal":
        data["userEnteredFormat"] = {"numberFormat": {"type": "NUMBER", "pattern": "#,##0.00;[Red](#,##0.00);-"}}
    elif cell.number_format == "quantity":
        data["userEnteredFormat"] = {"numberFormat": {"type": "NUMBER", "pattern": "#,##0.0000"}}
    elif cell.number_format == "date":
        data["userEnteredFormat"] = {"numberFormat": {"type": "DATE", "pattern": "yyyy-mm-dd"}}
    elif cell.number_format == "datetime":
        data["userEnteredFormat"] = {"numberFormat": {"type": "DATE_TIME", "pattern": "yyyy-mm-dd hh:mm"}}

    return data


def request_for_sheet(sheet_name: str, sheet_id: int, rows: list[list[Any]]) -> list[dict[str, Any]]:
    row_count = max(len(rows), 1)
    col_count = max(max((len(row) for row in rows), default=1), 1)
    grid_range = {
        "sheetId": sheet_id,
        "startRowIndex": 0,
        "endRowIndex": max(row_count + 10, 50),
        "startColumnIndex": 0,
        "endColumnIndex": max(col_count + 2, 20),
    }
    exact_range = {
        "sheetId": sheet_id,
        "startRowIndex": 0,
        "endRowIndex": row_count,
        "startColumnIndex": 0,
        "endColumnIndex": col_count,
    }

    google_rows = []
    for row in rows:
        values = [cell_to_google(cell) for cell in row]
        google_rows.append({"values": values})

    requests: list[dict[str, Any]] = [
        {
            "updateSheetProperties": {
                "properties": {
                    "sheetId": sheet_id,
                    "gridProperties": {
                        "rowCount": max(row_count + 25, 100),
                        "columnCount": max(col_count + 3, 20),
                        "frozenRowCount": 1 if sheet_name != "Dashboard" else 0,
                    },
                },
                "fields": "gridProperties(rowCount,columnCount,frozenRowCount)",
            }
        },
        {
            "updateCells": {
                "range": grid_range,
                "rows": [],
                "fields": "userEnteredValue,userEnteredFormat.numberFormat",
            }
        },
        {
            "updateCells": {
                "range": exact_range,
                "rows": google_rows,
                "fields": "userEnteredValue,userEnteredFormat.numberFormat",
            }
        },
    ]

    if row_count >= 1:
        requests.append(
            {
                "repeatCell": {
                    "range": {
                        "sheetId": sheet_id,
                        "startRowIndex": 0,
                        "endRowIndex": 1,
                        "startColumnIndex": 0,
                        "endColumnIndex": col_count,
                    },
                    "cell": {
                        "userEnteredFormat": {
                            "backgroundColorStyle": {"rgbColor": {"red": 0.93, "green": 0.93, "blue": 0.93}},
                            "textFormat": {"bold": True},
                        }
                    },
                    "fields": "userEnteredFormat(backgroundColorStyle,textFormat)",
                }
            }
        )

    return requests


def sheet_id_and_alias(config: dict[str, Any], sheet_name: str) -> tuple[int, str | None]:
    sheet_ids = config["sheet_ids"]
    if sheet_name in sheet_ids:
        return int(sheet_ids[sheet_name]), None
    if sheet_name == "Fees" and "Cashflows" in sheet_ids:
        return int(sheet_ids["Cashflows"]), "Cashflows"
    raise KeyError(sheet_name)


def rename_sheet_request(sheet_id: int, title: str) -> dict[str, Any]:
    return {
        "updateSheetProperties": {
            "properties": {
                "sheetId": sheet_id,
                "title": title,
            },
            "fields": "title",
        }
    }


def reorder_sheet_request(sheet_id: int, index: int) -> dict[str, Any]:
    return {
        "updateSheetProperties": {
            "properties": {
                "sheetId": sheet_id,
                "index": index,
            },
            "fields": "index",
        }
    }


def request_for_latest_history_row(sheet_id: int, history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = history_rows(history)
    if len(rows) <= 2:
        return request_for_sheet("Snapshot History", sheet_id, rows)

    col_count = len(rows[0])
    notes_column_index = col_count - 1
    latest_row_index = len(history)
    previous_row_index = latest_row_index - 1
    latest_row = {"values": [cell_to_google(cell) for cell in rows[-1]]}

    requests: list[dict[str, Any]] = [
        {
            "updateSheetProperties": {
                "properties": {
                    "sheetId": sheet_id,
                    "gridProperties": {
                        "rowCount": max(len(history) + 25, 100),
                        "columnCount": max(col_count + 3, 20),
                        "frozenRowCount": 1,
                    },
                },
                "fields": "gridProperties(rowCount,columnCount,frozenRowCount)",
            }
        },
        {
            "updateCells": {
                "range": {
                    "sheetId": sheet_id,
                    "startRowIndex": previous_row_index,
                    "endRowIndex": previous_row_index + 1,
                    "startColumnIndex": notes_column_index,
                    "endColumnIndex": notes_column_index + 1,
                },
                "rows": [{"values": [{"userEnteredValue": {"stringValue": ""}}]}],
                "fields": "userEnteredValue",
            }
        },
        {
            "updateCells": {
                "range": {
                    "sheetId": sheet_id,
                    "startRowIndex": latest_row_index,
                    "endRowIndex": latest_row_index + 1,
                    "startColumnIndex": 0,
                    "endColumnIndex": col_count,
                },
                "rows": [latest_row],
                "fields": "userEnteredValue,userEnteredFormat.numberFormat",
            }
        },
    ]
    return requests


def build_payload(input_path: Path, history_path: Path, config_path: Path, append_history: bool, mode: str) -> dict[str, Any]:
    config = json.loads(config_path.read_text())
    snapshot = normalize(load_json(input_path))
    history = append_snapshot(history_path, snapshot) if append_history else load_history(history_path)
    if not history:
        history = [snapshot]

    snapshot_history_mode = mode
    if mode == "latest" and len(history) > 1 and not config.get("snapshot_history_seeded_at"):
        snapshot_history_mode = "full"
    if mode == "latest" and config.get("portfolio_sheet_schema_version") != SHEET_SCHEMA_VERSION:
        snapshot_history_mode = "full"

    rows_by_sheet = sheet_rows(snapshot, history, input_path, history_path, config["spreadsheet_url"])

    requests: list[dict[str, Any]] = []
    sheet_id_aliases: dict[str, str] = {}
    for sheet_index, sheet_name in enumerate(SHEETS):
        sheet_id, old_name = sheet_id_and_alias(config, sheet_name)
        if old_name:
            sheet_id_aliases[sheet_name] = old_name
            requests.append(rename_sheet_request(sheet_id, sheet_name))
        requests.append(reorder_sheet_request(sheet_id, sheet_index))
        if snapshot_history_mode == "latest" and sheet_name == "Snapshot History":
            requests.extend(request_for_latest_history_row(sheet_id, history))
        else:
            requests.extend(request_for_sheet(sheet_name, sheet_id, rows_by_sheet[sheet_name]))

    return {
        "spreadsheet_id": config["spreadsheet_id"],
        "spreadsheet_url": config["spreadsheet_url"],
        "mode": mode,
        "snapshot_history_mode": snapshot_history_mode,
        "sheet_schema_version": SHEET_SCHEMA_VERSION,
        "sheet_id_aliases": sheet_id_aliases,
        "requests": requests,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Export Google Sheets batchUpdate JSON for the Futu portfolio tracker.")
    parser.add_argument("--input", default="work/reconcile-latest.json")
    parser.add_argument("--snapshot-history", "--history", dest="history", default="work/snapshot-history.jsonl")
    parser.add_argument("--config", default="work/portfolio-google-sheet.json")
    parser.add_argument("--output", default="work/portfolio-google-sheets-batch.json")
    parser.add_argument("--append-history", action="store_true", help="Append the input snapshot to the local history before creating the payload.")
    parser.add_argument("--mode", choices=["full", "latest"], default="full", help="full rewrites every tab; latest updates current tabs plus the newest history row.")
    args = parser.parse_args()

    payload = build_payload(Path(args.input), Path(args.history), Path(args.config), args.append_history, args.mode)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, indent=2, default=str))
    print(output)


if __name__ == "__main__":
    main()
