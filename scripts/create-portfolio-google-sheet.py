#!/usr/bin/env python3
"""Create the native Google Sheet config used by the Futu portfolio workflow."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

from dotenv_loader import load_dotenv
from portfolio_sheet_model import SHEETS


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = ROOT / "work" / "portfolio-google-sheet.json"
DEFAULT_TITLE = "Futu Portfolio Asset Builder"


load_dotenv()


def token_from_command() -> str:
    command = os.environ.get("GOOGLE_SHEETS_ACCESS_TOKEN_CMD", "").strip()
    if not command:
        return ""
    try:
        result = subprocess.run(
            command,
            shell=True,
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as exc:
        print("GOOGLE_SHEETS_ACCESS_TOKEN_CMD failed.", file=sys.stderr)
        if exc.stderr:
            print(exc.stderr.strip(), file=sys.stderr)
        return ""
    return result.stdout.strip()


def access_token() -> str:
    return os.environ.get("GOOGLE_SHEETS_ACCESS_TOKEN", "").strip() or token_from_command()


def create_spreadsheet(token: str, title: str) -> dict[str, Any]:
    body = {
        "properties": {
            "title": title,
            "locale": "en_GB",
            "timeZone": "Asia/Hong_Kong",
        },
        "sheets": [
            {
                "properties": {
                    "title": sheet,
                    "gridProperties": {
                        "rowCount": 1000 if sheet == "Snapshot History" else 100,
                        "columnCount": 26 if sheet == "Snapshot History" else 20,
                    },
                }
            }
            for sheet in SHEETS
        ],
    }
    request = urllib.request.Request(
        "https://sheets.googleapis.com/v4/spreadsheets",
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Google Sheets create failed with HTTP {exc.code}: {detail}") from exc


def write_config(path: Path, spreadsheet: dict[str, Any]) -> None:
    sheet_ids = {
        sheet["properties"]["title"]: sheet["properties"]["sheetId"]
        for sheet in spreadsheet.get("sheets", [])
    }
    missing = [sheet for sheet in SHEETS if sheet not in sheet_ids]
    if missing:
        raise RuntimeError(f"Created spreadsheet is missing expected sheets: {', '.join(missing)}")

    if path.exists():
        backup = path.with_suffix(path.suffix + f".bak-{datetime.now().strftime('%Y%m%d-%H%M%S')}")
        shutil.copy2(path, backup)
        print(f"Backed up previous config to {backup}")

    config = {
        "title": spreadsheet["properties"]["title"],
        "spreadsheet_id": spreadsheet["spreadsheetId"],
        "spreadsheet_url": spreadsheet["spreadsheetUrl"],
        "sheet_ids": {sheet: int(sheet_ids[sheet]) for sheet in SHEETS},
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "source_of_truth": "work/portfolio-history.jsonl",
        "notes": (
            "Native Google Sheet created by scripts/create-portfolio-google-sheet.py. "
            "Local refresh writes directly when GOOGLE_SHEETS_ACCESS_TOKEN or "
            "GOOGLE_SHEETS_ACCESS_TOKEN_CMD is available."
        ),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    print(config["spreadsheet_url"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--title", default=DEFAULT_TITLE)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    args = parser.parse_args()

    token = access_token()
    if not token:
        print(
            "No Google Sheets access token was available. Complete the refresh-token "
            "flow first or set GOOGLE_SHEETS_ACCESS_TOKEN.",
            file=sys.stderr,
        )
        return 2

    spreadsheet = create_spreadsheet(token, args.title)
    write_config(args.config, spreadsheet)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
