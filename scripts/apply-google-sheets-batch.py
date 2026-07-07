#!/usr/bin/env python3
"""Apply a generated Google Sheets batchUpdate payload.

Authentication is intentionally explicit. Provide an OAuth access token with the
spreadsheets scope in GOOGLE_SHEETS_ACCESS_TOKEN.
"""

from __future__ import annotations

import argparse
import json
import os
import ssl
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

from dotenv_loader import load_dotenv


load_dotenv()


def ssl_context() -> ssl.SSLContext | None:
    try:
        import certifi
    except ImportError:
        return None
    return ssl.create_default_context(cafile=certifi.where())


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


def get_access_token() -> str:
    return (
        os.environ.get("GOOGLE_SHEETS_ACCESS_TOKEN", "").strip()
        or token_from_command()
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Apply Google Sheets batchUpdate JSON.")
    parser.add_argument("--payload", default="work/portfolio-google-sheets-batch.json")
    args = parser.parse_args()

    token = get_access_token()
    if not token:
        print(
            "No Google Sheets access token was available. Put GOOGLE_SHEETS_ACCESS_TOKEN "
            "or GOOGLE_SHEETS_ACCESS_TOKEN_CMD in .env.",
            file=sys.stderr,
        )
        sys.exit(2)

    payload = json.loads(Path(args.payload).read_text())
    spreadsheet_id = payload["spreadsheet_id"]
    body = json.dumps({"requests": payload["requests"]}).encode("utf-8")
    url = f"https://sheets.googleapis.com/v4/spreadsheets/{spreadsheet_id}:batchUpdate"

    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
    )

    try:
        with urllib.request.urlopen(request, timeout=60, context=ssl_context()) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        print(f"Google Sheets batchUpdate failed with HTTP {exc.code}: {detail}", file=sys.stderr)
        sys.exit(1)

    print(json.dumps({"spreadsheetId": result.get("spreadsheetId", spreadsheet_id), "replies": len(result.get("replies", []))}))


if __name__ == "__main__":
    main()
