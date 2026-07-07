#!/usr/bin/env python3
"""Print a Google OAuth access token using refresh credentials from .env."""

from __future__ import annotations

import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request

from dotenv_loader import load_dotenv


load_dotenv()


def ssl_context() -> ssl.SSLContext | None:
    try:
        import certifi
    except ImportError:
        return None
    return ssl.create_default_context(cafile=certifi.where())


def main() -> int:
    client_id = os.environ.get("GOOGLE_OAUTH_CLIENT_ID", "").strip()
    client_secret = os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET", "").strip()
    refresh_token = os.environ.get("GOOGLE_OAUTH_REFRESH_TOKEN", "").strip()

    if not client_id or not refresh_token:
        print(
            "Missing Google OAuth client_id or refresh_token. Put GOOGLE_OAUTH_CLIENT_ID "
            "and GOOGLE_OAUTH_REFRESH_TOKEN in .env.",
            file=sys.stderr,
        )
        return 2

    body = {
        "client_id": client_id,
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    }
    if client_secret:
        body["client_secret"] = client_secret

    request = urllib.request.Request(
        "https://oauth2.googleapis.com/token",
        data=urllib.parse.urlencode(body).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )

    try:
        with urllib.request.urlopen(request, timeout=30, context=ssl_context()) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        print(f"Google OAuth refresh failed with HTTP {exc.code}: {detail}", file=sys.stderr)
        return 1
    except urllib.error.URLError as exc:
        print(f"Google OAuth refresh failed before HTTP response: {exc}", file=sys.stderr)
        return 3

    access_token = payload.get("access_token")
    if not access_token:
        print("Google OAuth refresh did not return an access_token.", file=sys.stderr)
        return 1

    print(access_token)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
