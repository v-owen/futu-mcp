#!/usr/bin/env python3
import argparse
import json
import os
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from futu import OpenSecTradeContext, SecurityFirm, TrdEnv, Currency

from dotenv_loader import load_dotenv

ACCOUNT_ID_ENV = "FUTU_ACCOUNT_ID"


def records(ret, data):
    if ret != 0:
        return {"ok": False, "error": str(data)}
    if hasattr(data, "to_dict"):
        return {"ok": True, "rows": len(data), "data": data.to_dict(orient="records")}
    return {"ok": True, "data": str(data)}


def daterange(start, end):
    current = start
    while current <= end:
        yield current
        current += timedelta(days=1)


def log(message, *, verbose=False):
    if verbose:
        print(f"[{datetime.now().isoformat(timespec='seconds')}] {message}", file=sys.stderr, flush=True)


def section_rows(section):
    if not isinstance(section, dict):
        return []
    data = section.get("data")
    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]
    return []


def parse_date_prefix(value):
    if not value or value == "N/A":
        return None
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def oldest_transaction_date(*sections):
    dates = []
    for section in sections:
        for row in section_rows(section):
            for key in ("create_time", "updated_time"):
                parsed = parse_date_prefix(row.get(key))
                if parsed:
                    dates.append(parsed)
    return min(dates) if dates else None


def resolve_acc_id(cli_acc_id):
    if cli_acc_id is not None:
        return cli_acc_id

    raw_acc_id = os.environ.get(ACCOUNT_ID_ENV, "").strip()
    if not raw_acc_id:
        raise ValueError(f"Missing account id. Set {ACCOUNT_ID_ENV} in .env or pass --acc-id.")
    try:
        return int(raw_acc_id)
    except ValueError as exc:
        raise ValueError(f"{ACCOUNT_ID_ENV} must be an integer account id.") from exc


def main():
    load_dotenv()
    parser = argparse.ArgumentParser(description="Read-only Futu portfolio reconciliation snapshot.")
    parser.add_argument("--acc-id", type=int, default=None, help=f"Futu account id. Defaults to ${ACCOUNT_ID_ENV}.")
    parser.add_argument("--start", default="2026-01-01")
    parser.add_argument("--end", default=date.today().isoformat())
    parser.add_argument("--output", default="~/vscode/futu-mcp/work/reconcile-latest.json")
    parser.add_argument("--scan-cashflows", action="store_true", help="Slowly scan each clearing date for cashflows.")
    parser.add_argument("--cashflow-sleep-seconds", type=float, default=1.7, help="Seconds to sleep between cashflow requests.")
    parser.add_argument("--cashflow-pause-every", type=int, default=0, help="Optional extra pause after every N cashflow requests. 0 disables it.")
    parser.add_argument("--cashflow-pause-seconds", type=float, default=31.0, help="Seconds for the optional extra cashflow pause.")
    parser.add_argument(
        "--cashflow-start-mode",
        choices=("period", "oldest_transaction"),
        default="period",
        help="Cashflow scan start strategy. 'oldest_transaction' starts from the earliest order/deal date minus a buffer.",
    )
    parser.add_argument("--cashflow-start-buffer-days", type=int, default=7, help="Days before oldest transaction to begin cashflow scanning.")
    parser.add_argument("--verbose", action="store_true", help="Log read-only Futu query progress to stderr.")
    args = parser.parse_args()

    try:
        args.acc_id = resolve_acc_id(args.acc_id)
    except ValueError as exc:
        parser.error(str(exc))

    start = datetime.strptime(args.start, "%Y-%m-%d").date()
    end = datetime.strptime(args.end, "%Y-%m-%d").date()

    ctx = OpenSecTradeContext(
        host="127.0.0.1",
        port=11111,
        security_firm=SecurityFirm.FUTUSECURITIES,
    )
    out = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "account_id": args.acc_id,
        "period": {"start": args.start, "end": args.end},
    }

    try:
        log("query account list", verbose=args.verbose)
        out["account_list"] = records(*ctx.get_acc_list())
        log("query HKD account info", verbose=args.verbose)
        out["account_hkd"] = records(*ctx.accinfo_query(trd_env=TrdEnv.REAL, acc_id=args.acc_id, currency=Currency.HKD, refresh_cache=True))
        log("query USD account info", verbose=args.verbose)
        out["account_usd"] = records(*ctx.accinfo_query(trd_env=TrdEnv.REAL, acc_id=args.acc_id, currency=Currency.USD, refresh_cache=True))
        log("query positions", verbose=args.verbose)
        out["positions"] = records(*ctx.position_list_query(trd_env=TrdEnv.REAL, acc_id=args.acc_id, currency=Currency.USD, refresh_cache=True))
        log("query current orders", verbose=args.verbose)
        out["current_orders"] = records(*ctx.order_list_query(trd_env=TrdEnv.REAL, acc_id=args.acc_id, refresh_cache=True))
        log(f"query history orders {args.start} to {args.end}", verbose=args.verbose)
        out["history_orders"] = records(*ctx.history_order_list_query(trd_env=TrdEnv.REAL, acc_id=args.acc_id, start=args.start, end=args.end))
        log(f"query history deals {args.start} to {args.end}", verbose=args.verbose)
        out["history_deals"] = records(*ctx.history_deal_list_query(trd_env=TrdEnv.REAL, acc_id=args.acc_id, start=args.start, end=args.end))

        if args.scan_cashflows:
            flows = []
            request_count = 0
            cashflow_start = start
            cashflow_start_reason = "period start"
            if args.cashflow_start_mode == "oldest_transaction":
                oldest = oldest_transaction_date(out["history_orders"], out["history_deals"])
                if oldest:
                    cashflow_start = max(start, oldest - timedelta(days=max(0, args.cashflow_start_buffer_days)))
                    cashflow_start_reason = (
                        f"oldest transaction {oldest.isoformat()} "
                        f"minus {max(0, args.cashflow_start_buffer_days)}d buffer"
                    )
                else:
                    cashflow_start_reason = "no transaction dates found; using period start"

            total_days = (end - cashflow_start).days + 1
            log(
                "scan cashflows "
                f"{cashflow_start.isoformat()} to {args.end} ({total_days} clearing-date requests, "
                f"start_mode={args.cashflow_start_mode}, reason={cashflow_start_reason}, "
                f"sleep={args.cashflow_sleep_seconds}s, pause_every={args.cashflow_pause_every}, "
                f"pause={args.cashflow_pause_seconds}s)",
                verbose=args.verbose,
            )
            for day in daterange(cashflow_start, end):
                ret, data = ctx.get_acc_cash_flow(clearing_date=day.isoformat(), trd_env=TrdEnv.REAL, acc_id=args.acc_id)
                request_count += 1
                rows = 0
                if ret == 0 and hasattr(data, "empty") and not data.empty:
                    rows = len(data)
                    flows.extend(data.to_dict(orient="records"))
                log(
                    f"cashflow {request_count}/{total_days} {day.isoformat()} rows={rows} ret={ret}",
                    verbose=args.verbose,
                )
                if request_count >= total_days:
                    continue
                if args.cashflow_pause_every > 0 and request_count % args.cashflow_pause_every == 0:
                    log(f"cashflow rate-limit pause: sleeping {args.cashflow_pause_seconds}s", verbose=args.verbose)
                    time.sleep(args.cashflow_pause_seconds)
                elif args.cashflow_sleep_seconds > 0:
                    time.sleep(args.cashflow_sleep_seconds)
            out["cashflows"] = {
                "ok": True,
                "rows": len(flows),
                "scan_period": {"start": cashflow_start.isoformat(), "end": args.end},
                "scan_start_reason": cashflow_start_reason,
                "data": flows,
            }
            log(f"cashflow scan complete rows={len(flows)}", verbose=args.verbose)
        else:
            out["cashflows"] = {
                "ok": None,
                "note": "Use --scan-cashflows to scan clearing dates slowly under Futu's 20 requests / 30 seconds limit.",
            }
    finally:
        ctx.close()

    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(out, ensure_ascii=False, indent=2, default=str))
    print(args.output)


if __name__ == "__main__":
    main()
