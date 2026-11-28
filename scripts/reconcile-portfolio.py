#!/usr/bin/env python3
import argparse
import json
import os
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from futu import OpenCryptoTradeContext, OpenSecTradeContext, SecurityFirm, TrdEnv, Currency

from dotenv_loader import load_dotenv

ACCOUNT_ID_ENV = "FUTU_ACCOUNT_ID"
ACCOUNT_IDS_ENV = "FUTU_ACCOUNT_IDS"


def records(ret, data):
    if ret != 0:
        return {"ok": False, "error": str(data)}
    if hasattr(data, "to_dict"):
        return {"ok": True, "rows": len(data), "data": data.to_dict(orient="records")}
    return {"ok": True, "data": str(data)}


def records_from_rows(rows):
    return {"ok": True, "rows": len(rows), "data": rows}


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


def safe_float(value, default=0.0):
    if value is None or value == "" or value == "N/A":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def futu_position_today_pl(section):
    return sum(safe_float(row.get("today_pl_val")) for row in section_rows(section))


def account_label(account):
    context = account.get("context", "sec")
    acc_type = account.get("acc_type", "")
    if context == "crypto":
        return f"Futu Crypto {acc_type}".strip()
    return f"Futu {acc_type}".strip()


def real_account_rows(section):
    return [
        row
        for row in section_rows(section)
        if str(row.get("trd_env", "")).upper() == "REAL" and str(row.get("acc_status", "")).upper() == "ACTIVE"
    ]


def order_ids_for_fee_query(*sections):
    ids = []
    seen = set()
    for section in sections:
        for row in section_rows(section):
            order_id = str(row.get("order_id") or "").strip()
            if not order_id or order_id in seen:
                continue
            status = str(row.get("order_status") or row.get("status") or "").upper()
            dealt_qty = safe_float(row.get("dealt_qty"))
            if "FILLED" in status or status == "OK" or dealt_qty > 0:
                ids.append(order_id)
                seen.add(order_id)
    return ids


def chunks(items, size):
    for index in range(0, len(items), size):
        yield items[index : index + size]


def wanted_account_ids(cli_acc_id):
    if cli_acc_id is not None:
        return {int(cli_acc_id)}

    raw_ids = os.environ.get(ACCOUNT_IDS_ENV, "").strip()
    if raw_ids:
        return {int(value.strip()) for value in raw_ids.split(",") if value.strip()}

    raw_id = os.environ.get(ACCOUNT_ID_ENV, "").strip()
    if raw_id and os.environ.get("FUTU_PORTFOLIO_ALL_ACCOUNTS", "1") == "0":
        return {int(raw_id)}

    return None


def open_trade_context(context_name):
    context_class = OpenCryptoTradeContext if context_name == "crypto" else OpenSecTradeContext
    try:
        return context_class(host="127.0.0.1", port=11111, security_firm=SecurityFirm.FUTUSECURITIES)
    except TypeError:
        return context_class(host="127.0.0.1", port=11111)


def add_account_metadata(section, account, context_name):
    rows = section_rows(section)
    for row in rows:
        row["account_id"] = account.get("acc_id")
        row["account_type"] = account.get("acc_type", "")
        row["account_context"] = context_name
        row["broker"] = "Futu"
        row["account_label"] = account_label({**account, "context": context_name})
    return section


def merge_sections(*sections):
    rows = []
    ok = True
    errors = []
    for section in sections:
        if not isinstance(section, dict):
            continue
        ok = ok and section.get("ok") is not False
        if section.get("error"):
            errors.append(str(section.get("error")))
        rows.extend(section_rows(section))
    out = records_from_rows(rows)
    out["ok"] = ok
    if errors:
        out["errors"] = errors
    return out


def aggregate_numeric_rows(rows, currency):
    keys = [
        "power",
        "max_power_short",
        "net_cash_power",
        "total_assets",
        "securities_assets",
        "fund_assets",
        "bond_assets",
        "cash",
        "market_val",
        "long_mv",
        "short_mv",
        "pending_asset",
        "interest_charged_amount",
        "frozen_cash",
        "avl_withdrawal_cash",
        "max_withdrawal",
        "available_funds",
        "unrealized_pl",
        "realized_pl",
        "initial_margin",
        "margin_call_margin",
        "maintenance_margin",
        "hk_cash",
        "hk_avl_withdrawal_cash",
        "hkd_net_cash_power",
        "hkd_assets",
        "us_cash",
        "us_avl_withdrawal_cash",
        "usd_net_cash_power",
        "usd_assets",
        "cn_cash",
        "cn_avl_withdrawal_cash",
        "cnh_net_cash_power",
        "cnh_assets",
        "jp_cash",
        "jp_avl_withdrawal_cash",
        "jpy_net_cash_power",
        "jpy_assets",
        "sg_cash",
        "sg_avl_withdrawal_cash",
        "sgd_net_cash_power",
        "sgd_assets",
        "crypto_mv",
        "used_limit",
        "remaining_limit",
    ]
    aggregate = {"currency": currency}
    for key in keys:
        values = [safe_float(row.get(key)) for row in rows if row.get(key) not in (None, "", "N/A")]
        aggregate[key] = sum(values) if values else "N/A"
    return aggregate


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
    parser.add_argument("--output", default=str(Path.home() / "vscode/futu-mcp/work/reconcile-latest.json"))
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
        requested_account_ids = wanted_account_ids(args.acc_id)
    except ValueError as exc:
        parser.error(str(exc))

    start = datetime.strptime(args.start, "%Y-%m-%d").date()
    end = datetime.strptime(args.end, "%Y-%m-%d").date()

    out = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "account_id": args.acc_id or os.environ.get(ACCOUNT_ID_ENV, "").strip(),
        "period": {"start": args.start, "end": args.end},
    }

    contexts = []
    try:
        usd_account_rows = []
        hkd_account_rows = []
        all_accounts = []
        account_sections = []
        position_sections = []
        current_order_sections = []
        history_order_sections = []
        history_deal_sections = []
        fee_sections = []

        for context_name in ("sec", "crypto"):
            ctx = open_trade_context(context_name)
            contexts.append(ctx)
            log(f"query {context_name} account list", verbose=args.verbose)
            account_list = records(*ctx.get_acc_list())
            out[f"{context_name}_account_list"] = account_list
            for account in real_account_rows(account_list):
                acc_id = int(account["acc_id"])
                if requested_account_ids is not None and acc_id not in requested_account_ids:
                    continue

                account = {**account, "context": context_name, "account_label": account_label({**account, "context": context_name})}
                all_accounts.append(account)
                log(f"query {context_name} account {acc_id} {account.get('acc_type')}", verbose=args.verbose)

                usd_info = add_account_metadata(
                    records(*ctx.accinfo_query(trd_env=TrdEnv.REAL, acc_id=acc_id, currency=Currency.USD, refresh_cache=True)),
                    account,
                    context_name,
                )
                hkd_info = add_account_metadata(
                    records(*ctx.accinfo_query(trd_env=TrdEnv.REAL, acc_id=acc_id, currency=Currency.HKD, refresh_cache=True)),
                    account,
                    context_name,
                )
                usd_account_rows.extend(section_rows(usd_info))
                hkd_account_rows.extend(section_rows(hkd_info))
                account_sections.extend([usd_info, hkd_info])

                positions = add_account_metadata(
                    records(*ctx.position_list_query(trd_env=TrdEnv.REAL, acc_id=acc_id, currency=Currency.USD, refresh_cache=True)),
                    account,
                    context_name,
                )
                position_sections.append(positions)

                current_orders = add_account_metadata(
                    records(*ctx.order_list_query(trd_env=TrdEnv.REAL, acc_id=acc_id, refresh_cache=True)),
                    account,
                    context_name,
                )
                current_order_sections.append(current_orders)

                history_orders = add_account_metadata(
                    records(*ctx.history_order_list_query(trd_env=TrdEnv.REAL, acc_id=acc_id, start=args.start, end=args.end)),
                    account,
                    context_name,
                )
                history_order_sections.append(history_orders)

                history_deals = add_account_metadata(
                    records(*ctx.history_deal_list_query(trd_env=TrdEnv.REAL, acc_id=acc_id, start=args.start, end=args.end)),
                    account,
                    context_name,
                )
                history_deal_sections.append(history_deals)

                fee_order_ids = order_ids_for_fee_query(current_orders, history_orders, history_deals)
                fee_rows = []
                fee_errors = []
                if fee_order_ids:
                    log(f"query {context_name} order fees for {len(fee_order_ids)} orders in {acc_id}", verbose=args.verbose)
                    for order_id_chunk in chunks(fee_order_ids, 50):
                        ret, data = ctx.order_fee_query(order_id_list=order_id_chunk, trd_env=TrdEnv.REAL, acc_id=acc_id)
                        if ret == 0 and hasattr(data, "to_dict"):
                            fee_rows.extend(data.to_dict(orient="records"))
                        elif ret != 0:
                            fee_errors.append(str(data))
                fee_section = records_from_rows(fee_rows)
                fee_section["ok"] = not fee_errors
                fee_section["source"] = "Futu order_fee_query"
                if fee_errors:
                    fee_section["errors"] = fee_errors
                add_account_metadata(fee_section, account, context_name)
                fee_sections.append(fee_section)

        if not all_accounts:
            raise RuntimeError("No REAL active Futu accounts were selected.")

        out["account_id"] = ",".join(str(account.get("acc_id")) for account in all_accounts)
        out["accounts"] = records_from_rows(all_accounts)
        out["account_list"] = records_from_rows(all_accounts)
        out["account_usd"] = records_from_rows([aggregate_numeric_rows(usd_account_rows, "USD")])
        out["account_hkd"] = records_from_rows([aggregate_numeric_rows(hkd_account_rows, "HKD")])
        out["account_usd_details"] = records_from_rows(usd_account_rows)
        out["account_hkd_details"] = records_from_rows(hkd_account_rows)
        out["positions"] = merge_sections(*position_sections)
        out["futu_today_pl_usd"] = {
            "ok": bool(out["positions"].get("ok")),
            "value": futu_position_today_pl(out["positions"]),
            "currency": "USD",
            "source": "Futu position_list_query.today_pl_val across REAL securities and crypto accounts",
        }
        out["current_orders"] = merge_sections(*current_order_sections)
        out["history_orders"] = merge_sections(*history_order_sections)
        out["history_deals"] = merge_sections(*history_deal_sections)
        out["order_fees"] = merge_sections(*fee_sections)
        out["order_fees"]["source"] = "Futu order_fee_query across REAL securities and crypto accounts"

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
            for account in all_accounts:
                ctx = next(context for context in contexts if context.__class__ is (OpenCryptoTradeContext if account.get("context") == "crypto" else OpenSecTradeContext))
                for day in daterange(cashflow_start, end):
                    ret, data = ctx.get_acc_cash_flow(clearing_date=day.isoformat(), trd_env=TrdEnv.REAL, acc_id=int(account["acc_id"]))
                    request_count += 1
                    rows = 0
                    if ret == 0 and hasattr(data, "empty") and not data.empty:
                        rows = len(data)
                        account_flows = data.to_dict(orient="records")
                        for row in account_flows:
                            row["account_id"] = account.get("acc_id")
                            row["account_type"] = account.get("acc_type", "")
                            row["account_context"] = account.get("context", "")
                            row["broker"] = "Futu"
                        flows.extend(account_flows)
                    log(
                        f"cashflow {request_count} {account.get('acc_id')} {day.isoformat()} rows={rows} ret={ret}",
                        verbose=args.verbose,
                    )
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
        for context in contexts:
            context.close()

    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(out, ensure_ascii=False, indent=2, default=str))
    print(args.output)


if __name__ == "__main__":
    main()
