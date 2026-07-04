#!/usr/bin/env python3
"""Subscribe all symbols in a Futu watchlist group and keep the connection open."""

from __future__ import annotations

import argparse
import atexit
import json
import os
import signal
import sys
import time
from datetime import datetime
from pathlib import Path

from futu import OpenQuoteContext, RET_OK, Session, SubType


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PID_FILE = ROOT / "work" / "watchlist-subscriptions.pid"


def parse_subtypes(names: list[str]) -> list[SubType]:
    subtypes: list[SubType] = []
    for name in names:
        key = name.upper()
        if not hasattr(SubType, key):
            raise ValueError(f"Unsupported subscription type: {name}")
        subtypes.append(getattr(SubType, key))
    return subtypes


def fetch_watchlist_symbols(ctx: OpenQuoteContext, group: str) -> list[dict[str, str]]:
    ret, data = ctx.get_user_security(group)
    if ret != RET_OK:
        raise RuntimeError(f"Failed to read watchlist group {group!r}: {data}")

    symbols_by_code: dict[str, dict[str, str]] = {}
    for row in data.to_dict("records"):
        code = row.get("code")
        if not code:
            continue
        symbols_by_code.setdefault(
            code,
            {
                "code": code,
                "name": row.get("name") or "",
                "market": row.get("market") or "",
            },
        )
    return [symbols_by_code[code] for code in sorted(symbols_by_code)]


def query_subscription_summary(ctx: OpenQuoteContext) -> dict:
    ret, data = ctx.query_subscription(is_all_conn=True)
    if ret != RET_OK:
        return {"error": str(data)}
    return data


def write_pid_file(pid_file: Path) -> None:
    pid_file.parent.mkdir(parents=True, exist_ok=True)
    pid_file.write_text(str(os.getpid()), encoding="utf-8")

    def cleanup() -> None:
        try:
            if pid_file.exists() and pid_file.read_text(encoding="utf-8").strip() == str(os.getpid()):
                pid_file.unlink()
        except OSError:
            pass

    atexit.register(cleanup)


def emit(payload: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False), flush=True)
        return

    status = payload.get("status", "info")
    print(f"[{payload.get('time')}] {status}", flush=True)
    if "message" in payload:
        print(payload["message"], flush=True)
    if "symbols" in payload:
        print("Symbols:", ", ".join(item["code"] for item in payload["symbols"]), flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=os.getenv("FUTU_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("FUTU_PORT", "11111")))
    parser.add_argument("--group", default="All", help="Futu watchlist group to subscribe, default: All")
    parser.add_argument("--types", nargs="+", default=["QUOTE"], help="Subscription types, default: QUOTE")
    parser.add_argument("--pid-file", type=Path, default=DEFAULT_PID_FILE)
    parser.add_argument("--heartbeat-seconds", type=int, default=300)
    parser.add_argument("--hold-seconds", type=int, default=0, help="Exit after N seconds; 0 means hold until stopped")
    parser.add_argument("--no-hold", action="store_true", help="Subscribe then exit; subscription ends when the process exits")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON lines")
    args = parser.parse_args()

    stopped = False

    def handle_signal(signum, _frame) -> None:
        nonlocal stopped
        stopped = True
        emit(
            {
                "time": datetime.now().isoformat(timespec="seconds"),
                "status": "stopping",
                "message": f"Received signal {signum}; closing Futu quote connection.",
            },
            args.json,
        )

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    subtypes = parse_subtypes(args.types)
    ctx = OpenQuoteContext(host=args.host, port=args.port)
    try:
        symbols = fetch_watchlist_symbols(ctx, args.group)
        codes = [item["code"] for item in symbols]
        if not codes:
            emit(
                {
                    "time": datetime.now().isoformat(timespec="seconds"),
                    "status": "empty",
                    "message": f"No symbols found in watchlist group {args.group!r}.",
                    "symbols": [],
                },
                args.json,
            )
            return 0

        ret, msg = ctx.subscribe(
            codes,
            subtypes,
            is_first_push=True,
            subscribe_push=False,
            session=Session.NONE,
        )
        if ret != RET_OK:
            emit(
                {
                    "time": datetime.now().isoformat(timespec="seconds"),
                    "status": "error",
                    "message": str(msg),
                    "symbols": symbols,
                },
                args.json,
            )
            return 1

        if not args.no_hold:
            write_pid_file(args.pid_file)

        emit(
            {
                "time": datetime.now().isoformat(timespec="seconds"),
                "status": "subscribed",
                "group": args.group,
                "types": [name.upper() for name in args.types],
                "count": len(codes),
                "pid": os.getpid(),
                "pid_file": str(args.pid_file),
                "symbols": symbols,
                "subscription": query_subscription_summary(ctx),
            },
            args.json,
        )

        if args.no_hold:
            emit(
                {
                    "time": datetime.now().isoformat(timespec="seconds"),
                    "status": "exiting",
                    "message": "Subscription will be released because --no-hold was used.",
                },
                args.json,
            )
            return 0

        started_at = time.monotonic()
        while not stopped:
            if args.hold_seconds and time.monotonic() - started_at >= args.hold_seconds:
                break
            time.sleep(max(1, args.heartbeat_seconds))
            if not stopped:
                emit(
                    {
                        "time": datetime.now().isoformat(timespec="seconds"),
                        "status": "alive",
                        "count": len(codes),
                        "subscription": query_subscription_summary(ctx),
                    },
                    args.json,
                )
        return 0
    finally:
        ctx.close()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(json.dumps({"status": "error", "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(1)
