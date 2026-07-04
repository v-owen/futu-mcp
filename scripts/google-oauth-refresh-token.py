#!/usr/bin/env python3
"""Run one Google consent flow and save GOOGLE_OAUTH_REFRESH_TOKEN into .env."""

from __future__ import annotations

import json
import secrets
import sys
import threading
import argparse
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from dotenv_loader import load_dotenv
import os


ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = ROOT / ".env"
SCOPE = "https://www.googleapis.com/auth/spreadsheets"


class CallbackHandler(BaseHTTPRequestHandler):
    server: "CallbackServer"

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(parsed.query)
        self.server.authorization_code = params.get("code", [""])[0]
        self.server.error = params.get("error", [""])[0]
        self.server.received_state = params.get("state", [""])[0]
        body = b"Google authorization received. You can close this tab."
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        threading.Thread(target=self.server.shutdown, daemon=True).start()

    def log_message(self, _format: str, *_args) -> None:
        return


class CallbackServer(ThreadingHTTPServer):
    authorization_code = ""
    error = ""
    received_state = ""


def upsert_env_value(path: Path, key: str, value: str) -> None:
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    out: list[str] = []
    replaced = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith(f"{key}=") or stripped.startswith(f"export {key}="):
            out.append(f"{key}={value}")
            replaced = True
        else:
            out.append(line)
    if not replaced:
        if out and out[-1].strip():
            out.append("")
        out.append(f"{key}={value}")
    path.write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")
    path.chmod(0o600)


def exchange_code(client_id: str, client_secret: str, code: str, redirect_uri: str) -> dict:
    body = {
        "client_id": client_id,
        "code": code,
        "grant_type": "authorization_code",
        "redirect_uri": redirect_uri,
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
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Token exchange failed with HTTP {exc.code}: {detail}") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-open", action="store_true", help="Print the consent URL without opening a browser.")
    parser.add_argument(
        "--timeout-seconds",
        type=int,
        default=0,
        help="Stop waiting after this many seconds. The default 0 waits indefinitely.",
    )
    args = parser.parse_args()

    load_dotenv()
    client_id = os.environ.get("GOOGLE_OAUTH_CLIENT_ID", "").strip()
    client_secret = os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET", "").strip()
    if not client_id:
        print("GOOGLE_OAUTH_CLIENT_ID is missing in .env.", file=sys.stderr)
        return 2

    state = secrets.token_urlsafe(24)
    server = CallbackServer(("127.0.0.1", 0), CallbackHandler)
    redirect_uri = f"http://127.0.0.1:{server.server_port}/"
    auth_params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    }
    login_hint = os.environ.get("GOOGLE_OAUTH_LOGIN_HINT", "").strip()
    if login_hint:
        auth_params["login_hint"] = login_hint
    auth_url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(auth_params)

    print("Open this Google consent URL and approve Sheets access:", flush=True)
    print(auth_url, flush=True)
    print("Waiting for browser callback on localhost...", flush=True)
    if not args.no_open:
        try:
            subprocess.Popen(["open", auth_url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            threading.Thread(target=webbrowser.open, args=(auth_url,), daemon=True).start()

    timer = None
    if args.timeout_seconds > 0:
        timer = threading.Timer(args.timeout_seconds, server.shutdown)
        timer.daemon = True
        timer.start()

    try:
        server.serve_forever()
    finally:
        if timer:
            timer.cancel()
        server.server_close()

    if server.error:
        print(f"Google authorization returned error: {server.error}", file=sys.stderr)
        return 1
    if server.received_state != state:
        print("OAuth state mismatch; refusing to update .env.", file=sys.stderr)
        return 1
    if not server.authorization_code:
        if args.timeout_seconds > 0:
            print(f"No authorization code received within {args.timeout_seconds} seconds.", file=sys.stderr)
        else:
            print("No authorization code received.", file=sys.stderr)
        return 1

    payload = exchange_code(client_id, client_secret, server.authorization_code, redirect_uri)
    refresh_token = payload.get("refresh_token")
    if not refresh_token:
        print("Google did not return a refresh token. Try again and approve the consent prompt.", file=sys.stderr)
        return 1

    upsert_env_value(ENV_PATH, "GOOGLE_OAUTH_REFRESH_TOKEN", refresh_token)
    print("Saved GOOGLE_OAUTH_REFRESH_TOKEN to .env.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
