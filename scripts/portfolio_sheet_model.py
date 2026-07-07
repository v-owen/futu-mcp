#!/usr/bin/env python3
"""Portfolio table model for the native Google Sheets workflow."""

from __future__ import annotations

import json
import math
import os
import re
import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any


SHEETS = [
    "Dashboard",
    "Snapshot History",
    "Positions",
    "Deals",
    "Orders",
    "Cashflows",
    "Checks",
    "Sources",
]

DEFAULT_HSBC_MACE_QUOTE_URL = "https://www.hkgoldrate.com/en/rateinfo.php?b=1&c=7&s=1"
DEFAULT_HSBC_MACE_COST_HKD = 0.0
DEFAULT_HSBC_MACE_PURCHASE_DATE = "1970-01-01"
DEFAULT_HKD_PER_USD = 7.8


@dataclass
class SheetCell:
    value: Any = None
    formula: str | None = None
    number_format: str | None = None


def money(value: Any = None, formula: str | None = None) -> SheetCell:
    return SheetCell(value=value, formula=formula, number_format="money")


def pct(value: Any = None, formula: str | None = None) -> SheetCell:
    return SheetCell(value=value, formula=formula, number_format="percent")


def number(value: Any = None, formula: str | None = None) -> SheetCell:
    return SheetCell(value=value, formula=formula, number_format="number")


def qty(value: Any = None, formula: str | None = None) -> SheetCell:
    return SheetCell(value=value, formula=formula, number_format="quantity")


def date_cell(value: Any = None, formula: str | None = None) -> SheetCell:
    return SheetCell(value=value, formula=formula, number_format="date")


def datetime_cell(value: Any = None, formula: str | None = None) -> SheetCell:
    return SheetCell(value=value, formula=formula, number_format="datetime")


def safe_float(value: Any, default: float = 0.0) -> float:
    if value is None or value == "" or value == "N/A":
        return default
    try:
        number_value = float(value)
    except (TypeError, ValueError):
        return default
    if math.isnan(number_value) or math.isinf(number_value):
        return default
    return number_value


def env_float(name: str, default: float) -> float:
    value = os.environ.get(name, "").strip()
    if not value:
        return default
    return safe_float(value, default)


def parse_price(value: str) -> float:
    return float(value.replace(",", "").strip())


def fetch_text(url: str, timeout: int = 20) -> str:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "futu-portfolio-sheet/1.0",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read().decode("utf-8", errors="replace")
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", None)
        if not isinstance(reason, ssl.SSLCertVerificationError):
            raise

    context = ssl._create_unverified_context()
    with urllib.request.urlopen(request, timeout=timeout, context=context) as response:
        return response.read().decode("utf-8", errors="replace")


def parse_hsbc_mace_quote(html: str, source_url: str) -> dict[str, Any]:
    buys_match = re.search(r"Company Buys.*?current_price[^>]*>\s*([0-9,]+)", html, re.DOTALL | re.IGNORECASE)
    sells_match = re.search(r"Company Sells.*?current_price[^>]*>\s*([0-9,]+)", html, re.DOTALL | re.IGNORECASE)
    updated_match = re.search(r"Last Updated on\s*([^<]+)", html, re.IGNORECASE)
    if not buys_match:
        raise ValueError("Could not parse HSBC MACE bank-buy price.")

    return {
        "buy_hkd_per_mace": parse_price(buys_match.group(1)),
        "sell_hkd_per_mace": parse_price(sells_match.group(1)) if sells_match else 0.0,
        "updated_at": updated_match.group(1).strip() if updated_match else "",
        "source_url": source_url,
        "source": "HKGoldRate HSBC paper gold quote",
    }


def hsbc_mace_quote() -> dict[str, Any]:
    override = os.environ.get("FUTU_PORTFOLIO_HSBC_MACE_PRICE_HKD", "").strip()
    if override:
        return {
            "buy_hkd_per_mace": safe_float(override),
            "sell_hkd_per_mace": safe_float(os.environ.get("FUTU_PORTFOLIO_HSBC_MACE_SELL_PRICE_HKD")),
            "updated_at": os.environ.get("FUTU_PORTFOLIO_HSBC_MACE_PRICE_AS_OF", ""),
            "source_url": "FUTU_PORTFOLIO_HSBC_MACE_PRICE_HKD",
            "source": "Manual HSBC MACE price override",
        }

    url = os.environ.get("FUTU_PORTFOLIO_HSBC_MACE_QUOTE_URL", DEFAULT_HSBC_MACE_QUOTE_URL)
    try:
        return parse_hsbc_mace_quote(fetch_text(url), url)
    except Exception:
        fallback = os.environ.get("FUTU_PORTFOLIO_HSBC_MACE_FALLBACK_PRICE_HKD", "").strip()
        if fallback:
            return {
                "buy_hkd_per_mace": safe_float(fallback),
                "sell_hkd_per_mace": safe_float(os.environ.get("FUTU_PORTFOLIO_HSBC_MACE_FALLBACK_SELL_PRICE_HKD")),
                "updated_at": os.environ.get("FUTU_PORTFOLIO_HSBC_MACE_FALLBACK_AS_OF", ""),
                "source_url": "FUTU_PORTFOLIO_HSBC_MACE_FALLBACK_PRICE_HKD",
                "source": "Fallback HSBC MACE price",
            }
        raise


def inferred_hkd_per_usd(account_hkd: dict[str, Any], account_usd: dict[str, Any]) -> float:
    total_hkd = safe_float(account_hkd.get("total_assets"))
    total_usd = safe_float(account_usd.get("total_assets"))
    if total_hkd > 0 and total_usd > 0:
        return total_hkd / total_usd
    return env_float("FUTU_PORTFOLIO_HKD_PER_USD", DEFAULT_HKD_PER_USD)


def section_rows(section: dict[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(section, dict):
        return []
    data = section.get("data")
    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]
    return []


def first_row(section: dict[str, Any]) -> dict[str, Any]:
    rows = section_rows(section)
    return rows[0] if rows else {}


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text())


def load_history(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def save_history(path: Path, history: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(row, sort_keys=True) for row in history) + "\n")


def parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    text = str(value).replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        try:
            return datetime.strptime(str(value)[:19], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None


def parse_date(value: Any) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def google_date_serial(value: datetime | date) -> float:
    base = datetime(1899, 12, 30)
    if isinstance(value, date) and not isinstance(value, datetime):
        value = datetime(value.year, value.month, value.day)
    delta = value.replace(tzinfo=None) - base
    return delta.days + (delta.seconds + delta.microseconds / 1_000_000) / 86400


def normalize(raw: dict[str, Any]) -> dict[str, Any]:
    account_usd = first_row(raw.get("account_usd", {}))
    account_hkd = first_row(raw.get("account_hkd", {}))
    positions = section_rows(raw.get("positions", {}))
    orders = section_rows(raw.get("current_orders", {}))
    history_orders = section_rows(raw.get("history_orders", {}))
    deals = section_rows(raw.get("history_deals", {}))
    cashflows = section_rows(raw.get("cashflows", {}))

    cost_basis = sum(
        safe_float(position.get("qty")) * safe_float(position.get("average_cost") or position.get("cost_price"))
        for position in positions
    )
    unrealized_pl = sum(safe_float(position.get("unrealized_pl") or position.get("pl_val")) for position in positions)
    realized_pl = sum(safe_float(position.get("realized_pl")) for position in positions)
    today_pl = sum(safe_float(position.get("today_pl_val")) for position in positions)
    pending_order_amount = sum(
        safe_float(order.get("amount"))
        for order in orders
        if str(order.get("order_status", "")).upper() not in {"FILLED_ALL", "CANCELLED_ALL", "FAILED", "DISABLED"}
    )
    hkd_per_usd = inferred_hkd_per_usd(account_hkd, account_usd)

    period = raw.get("period", {}) if isinstance(raw.get("period"), dict) else {}
    generated_at = raw.get("generated_at") or datetime.now().isoformat(timespec="seconds")

    snapshot = {
        "generated_at": generated_at,
        "period_start": period.get("start", ""),
        "period_end": period.get("end", ""),
        "account_id": raw.get("account_id", ""),
        "total_assets_usd": safe_float(account_usd.get("total_assets")),
        "total_assets_hkd": safe_float(account_hkd.get("total_assets")),
        "cash_usd": safe_float(account_usd.get("cash")),
        "market_value_usd": safe_float(account_usd.get("market_val")),
        "frozen_cash_usd": safe_float(account_usd.get("frozen_cash")),
        "available_withdrawal_usd": safe_float(account_usd.get("avl_withdrawal_cash")),
        "cost_basis_usd": cost_basis,
        "unrealized_pl_usd": unrealized_pl,
        "realized_pl_usd": realized_pl,
        "today_pl_usd": today_pl,
        "pending_order_usd": pending_order_amount,
        "hkd_per_usd": hkd_per_usd,
        "external_market_value_usd": 0.0,
        "external_market_value_hkd": 0.0,
        "external_assets": [],
        "external_deals": [],
        "external_orders": [],
        "external_cashflows": [],
        "positions": positions,
        "orders": orders,
        "history_orders": history_orders,
        "deals": deals,
        "cashflows": cashflows,
        "raw_cashflow_status": raw.get("cashflows", {}),
    }
    add_hsbc_mace_holding(snapshot)
    return snapshot


def add_hsbc_mace_holding(snapshot: dict[str, Any]) -> None:
    quantity = env_float("FUTU_PORTFOLIO_HSBC_MACE_QTY", 0.0)
    if quantity <= 0:
        return

    quote = hsbc_mace_quote()
    price_hkd = safe_float(quote.get("buy_hkd_per_mace"))
    if price_hkd <= 0:
        raise ValueError("HSBC MACE price must be positive.")

    market_value_hkd = quantity * price_hkd
    cost_hkd_per_mace = env_float("FUTU_PORTFOLIO_HSBC_MACE_COST_HKD", DEFAULT_HSBC_MACE_COST_HKD)
    cost_basis_hkd = quantity * cost_hkd_per_mace
    unrealized_pl_hkd = market_value_hkd - cost_basis_hkd
    hkd_per_usd = safe_float(snapshot.get("hkd_per_usd"), DEFAULT_HKD_PER_USD)
    market_value_usd = market_value_hkd / hkd_per_usd if hkd_per_usd else 0.0
    cost_basis_usd = cost_basis_hkd / hkd_per_usd if hkd_per_usd else 0.0
    unrealized_pl_usd = unrealized_pl_hkd / hkd_per_usd if hkd_per_usd else 0.0
    asset = {
        "code": "HSBC.MACE",
        "stock_name": "HSBC Wayfoong Statement Gold",
        "qty": quantity,
        "average_cost": cost_hkd_per_mace,
        "cost_price": cost_hkd_per_mace,
        "nominal_price": price_hkd,
        "price_currency": "HKD",
        "market_val": market_value_usd,
        "market_val_hkd": market_value_hkd,
        "cost_basis": cost_basis_usd,
        "cost_basis_hkd": cost_basis_hkd,
        "unrealized_pl": unrealized_pl_usd,
        "unrealized_pl_hkd": unrealized_pl_hkd,
        "pl_ratio": ((price_hkd / cost_hkd_per_mace) - 1) * 100 if cost_hkd_per_mace else 0.0,
        "currency": "USD",
        "source": quote.get("source", ""),
        "source_url": quote.get("source_url", ""),
        "quote_updated_at": quote.get("updated_at", ""),
        "sell_hkd_per_mace": quote.get("sell_hkd_per_mace", 0.0),
        "external": True,
    }
    snapshot["external_assets"] = [*snapshot.get("external_assets", []), asset]
    snapshot["external_market_value_usd"] = safe_float(snapshot.get("external_market_value_usd")) + market_value_usd
    snapshot["external_market_value_hkd"] = safe_float(snapshot.get("external_market_value_hkd")) + market_value_hkd
    snapshot["total_assets_usd"] = safe_float(snapshot.get("total_assets_usd")) + market_value_usd
    snapshot["total_assets_hkd"] = safe_float(snapshot.get("total_assets_hkd")) + market_value_hkd
    snapshot["market_value_usd"] = safe_float(snapshot.get("market_value_usd")) + market_value_usd
    snapshot["cost_basis_usd"] = safe_float(snapshot.get("cost_basis_usd")) + cost_basis_usd
    snapshot["unrealized_pl_usd"] = safe_float(snapshot.get("unrealized_pl_usd")) + unrealized_pl_usd

    purchase_date = os.environ.get("FUTU_PORTFOLIO_HSBC_MACE_PURCHASE_DATE", DEFAULT_HSBC_MACE_PURCHASE_DATE)
    purchase_time = f"{purchase_date} 00:00:00"
    order_id = f"HSBC-MACE-{purchase_date.replace('-', '')}"
    snapshot["external_deals"] = [
        *snapshot.get("external_deals", []),
        {
            "create_time": purchase_time,
            "code": asset["code"],
            "stock_name": asset["stock_name"],
            "trd_side": "BUY",
            "qty": quantity,
            "price": cost_hkd_per_mace,
            "currency": "HKD",
            "gross_amount": -cost_basis_hkd,
            "order_id": order_id,
            "status": "FILLED_ALL",
            "source": "HSBC Wayfoong Statement Gold",
        },
    ]
    snapshot["external_orders"] = [
        *snapshot.get("external_orders", []),
        {
            "create_time": purchase_time,
            "code": asset["code"],
            "stock_name": asset["stock_name"],
            "trd_side": "BUY",
            "order_status": "FILLED_ALL",
            "amount": cost_basis_hkd,
            "currency": "HKD",
            "price": cost_hkd_per_mace,
            "dealt_qty": quantity,
            "dealt_avg_price": cost_hkd_per_mace,
            "order_id": order_id,
            "last_err_msg": "External HSBC purchase",
        },
    ]
    snapshot["external_cashflows"] = [
        *snapshot.get("external_cashflows", []),
        {
            "date": purchase_date,
            "type": "BUY",
            "asset": asset["stock_name"],
            "amount": -cost_basis_hkd,
            "currency": "HKD",
            "source": "HSBC Wayfoong Statement Gold",
            "notes": f"Bought {quantity:g} mace at HKD {cost_hkd_per_mace:,.2f}",
        },
    ]


def append_snapshot(history_path: Path, snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    history = load_history(history_path)
    by_time = {row.get("generated_at"): row for row in history}
    by_time[snapshot["generated_at"]] = {
        key: snapshot[key]
        for key in [
            "generated_at",
            "period_start",
            "period_end",
            "account_id",
            "total_assets_usd",
            "total_assets_hkd",
            "cash_usd",
            "market_value_usd",
            "frozen_cash_usd",
            "available_withdrawal_usd",
            "cost_basis_usd",
            "unrealized_pl_usd",
            "realized_pl_usd",
            "today_pl_usd",
            "pending_order_usd",
            "external_market_value_usd",
            "external_market_value_hkd",
            "hkd_per_usd",
        ]
    }
    history = sorted(by_time.values(), key=lambda row: str(row.get("generated_at", "")))
    save_history(history_path, history)
    return history


def dashboard_rows(history: list[dict[str, Any]]) -> list[list[Any]]:
    history_len = len(history)
    last = history_len + 1
    current = history[-1]
    previous = history[-2] if history_len > 1 else {}
    as_of = parse_dt(current.get("generated_at")) or current.get("generated_at")
    total_assets_change = safe_float(current.get("total_assets_usd")) - safe_float(previous.get("total_assets_usd"))
    unrealized_pl_change = safe_float(current.get("unrealized_pl_usd")) - safe_float(previous.get("unrealized_pl_usd"))
    total_assets = safe_float(current.get("total_assets_usd"))
    cash_pct = safe_float(current.get("cash_usd")) / total_assets if total_assets else 0
    securities_pct = safe_float(current.get("market_value_usd")) / total_assets if total_assets else 0

    return [
        ["Metric", "Value"],
        ["As of", datetime_cell(as_of, f"='Snapshot History'!A{last}")],
        ["Total assets", money(current.get("total_assets_usd"), f"='Snapshot History'!B{last}")],
        ["Cash", money(current.get("cash_usd"), f"='Snapshot History'!C{last}")],
        ["Invested value", money(current.get("market_value_usd"), f"='Snapshot History'!D{last}")],
        ["HSBC MACE", money(current.get("external_market_value_usd"), f"='Snapshot History'!E{last}")],
        ["Open P/L", money(current.get("unrealized_pl_usd"), f"='Snapshot History'!G{last}")],
        ["Today P/L", money(current.get("today_pl_usd"), f"='Snapshot History'!H{last}")],
        ["Cash %", pct(cash_pct, f"='Snapshot History'!J{last}")],
        ["Invested %", pct(securities_pct, f"='Snapshot History'!K{last}")],
        ["Pending orders", money(current.get("pending_order_usd"), f"='Snapshot History'!I{last}")],
        ["Delta assets", money(total_assets_change, f"='Snapshot History'!L{last}")],
        ["Delta open P/L", money(unrealized_pl_change, f"='Snapshot History'!M{last}")],
        ["Snapshot count", number(history_len, f"=COUNTA('Snapshot History'!A2:A{last})")],
    ]


def history_rows(history: list[dict[str, Any]]) -> list[list[Any]]:
    header = [
        "Snapshot Time",
        "Total Assets USD",
        "Cash USD",
        "Market Value USD",
        "HSBC MACE USD",
        "Cost Basis USD",
        "Unrealized P/L USD",
        "Today P/L USD",
        "Pending Order USD",
        "Cash %",
        "Invested %",
        "Delta Total Assets USD",
        "Delta Unrealized P/L USD",
        "Notes",
    ]
    out = [header]
    for idx, item in enumerate(history, start=2):
        prev = history[idx - 3] if idx > 2 else {}
        dt = parse_dt(item.get("generated_at"))
        total_assets = safe_float(item.get("total_assets_usd"))
        cash_pct = safe_float(item.get("cash_usd")) / total_assets if total_assets else 0
        securities_pct = safe_float(item.get("market_value_usd")) / total_assets if total_assets else 0
        total_assets_change = safe_float(item.get("total_assets_usd")) - safe_float(prev.get("total_assets_usd"))
        unrealized_pl_change = safe_float(item.get("unrealized_pl_usd")) - safe_float(prev.get("unrealized_pl_usd"))
        out.append(
            [
                datetime_cell(dt or item.get("generated_at")),
                money(item.get("total_assets_usd")),
                money(item.get("cash_usd")),
                money(item.get("market_value_usd")),
                money(safe_float(item.get("external_market_value_usd"))),
                money(item.get("cost_basis_usd")),
                money(item.get("unrealized_pl_usd")),
                money(item.get("today_pl_usd")),
                money(item.get("pending_order_usd")),
                pct(cash_pct, f"=IF(B{idx}=0,0,C{idx}/B{idx})"),
                pct(securities_pct, f"=IF(B{idx}=0,0,D{idx}/B{idx})"),
                money(total_assets_change, "=0" if idx == 2 else f"=B{idx}-B{idx - 1}"),
                money(unrealized_pl_change, "=0" if idx == 2 else f"=G{idx}-G{idx - 1}"),
                "Latest" if idx == len(history) + 1 else "",
            ]
        )
    return out


def positions_rows(snapshot: dict[str, Any]) -> list[list[Any]]:
    out = [["Asset", "Qty", "Price", "CCY", "Value USD", "Allocation", "P/L USD", "Source"]]
    total_assets = snapshot["total_assets_usd"]
    for row in [*snapshot["positions"], *snapshot.get("external_assets", [])]:
        qty_value = safe_float(row.get("qty"))
        market_val = safe_float(row.get("market_val"))
        code = row.get("code", "")
        name = row.get("stock_name", "")
        out.append(
            [
                f"{code} {name}".strip(),
                qty(qty_value),
                money(safe_float(row.get("nominal_price"))),
                row.get("price_currency") or row.get("currency", ""),
                money(market_val),
                pct((market_val / total_assets) if total_assets else 0),
                money(safe_float(row.get("unrealized_pl") or row.get("pl_val"))),
                row.get("source", "Futu"),
            ]
        )
    return out


def deals_rows(snapshot: dict[str, Any]) -> list[list[Any]]:
    out = [["Create Time", "Code", "Name", "Side", "Qty", "Price", "Gross Amount", "Currency", "Order ID", "Status"]]
    for row in [*snapshot["deals"], *snapshot.get("external_deals", [])]:
        dt = parse_dt(row.get("create_time"))
        qty_value = safe_float(row.get("qty"))
        price = safe_float(row.get("price"))
        side = str(row.get("trd_side", "")).upper()
        gross = safe_float(row.get("gross_amount"), qty_value * price * (-1 if side == "BUY" else 1))
        out.append(
            [
                datetime_cell(dt or row.get("create_time")),
                row.get("code", ""),
                row.get("stock_name", ""),
                side,
                qty(qty_value),
                money(price),
                money(gross),
                row.get("currency", "USD"),
                row.get("order_id", ""),
                row.get("status", ""),
            ]
        )
    return out


def orders_rows(snapshot: dict[str, Any]) -> list[list[Any]]:
    out = [["Create Time", "Code", "Name", "Side", "Status", "Amount", "Currency", "Price", "Dealt Qty", "Avg Price", "Order ID", "Message"]]
    current_order_ids = {order.get("order_id") for order in snapshot["orders"]}
    all_orders = snapshot["orders"] + [row for row in snapshot["history_orders"] if row.get("order_id") not in current_order_ids]
    all_orders += snapshot.get("external_orders", [])
    for row in all_orders:
        dt = parse_dt(row.get("create_time"))
        out.append(
            [
                datetime_cell(dt or row.get("create_time")),
                row.get("code", ""),
                row.get("stock_name", ""),
                row.get("trd_side", ""),
                row.get("order_status", ""),
                money(safe_float(row.get("amount"))),
                row.get("currency", "USD"),
                money(safe_float(row.get("price"))),
                qty(safe_float(row.get("dealt_qty"))),
                money(safe_float(row.get("dealt_avg_price"))),
                row.get("order_id", ""),
                str(row.get("last_err_msg", "")).replace("\n", " "),
            ]
        )
    return out


def cashflow_rows(snapshot: dict[str, Any]) -> list[list[Any]]:
    cashflows = snapshot["cashflows"]
    external_cashflows = snapshot.get("external_cashflows", [])
    if not cashflows and not external_cashflows:
        status = snapshot.get("raw_cashflow_status", {})
        note = status.get("note", "No cashflows were included in this reconciliation run.") if isinstance(status, dict) else ""
        return [
            ["Cashflow scan not included"],
            [note],
            [],
            ["Run with SCAN_CASHFLOWS=1 scripts/update-portfolio-google-sheet.py to include Futu cashflow rows."],
        ]

    entries: list[list[Any]] = []
    for row in cashflows:
        flow_date = parse_date(row.get("clearing_date") or row.get("settlement_date") or row.get("create_time"))
        amount = safe_float(row.get("cashflow_amount") or row.get("cash_flow_amount") or row.get("amount") or row.get("net_amount"))
        entries.append(
            [
                date_cell(flow_date or row.get("clearing_date") or row.get("settlement_date") or row.get("create_time", "")),
                row.get("cashflow_type") or row.get("cash_flow_type") or row.get("type") or row.get("cashflow_direction") or row.get("direction") or "",
                row.get("stock_name") or row.get("code") or "",
                money(amount),
                row.get("currency", ""),
                "Futu",
                row.get("cashflow_remark") or row.get("remark") or row.get("notes") or "",
            ]
        )
    for row in external_cashflows:
        entries.append(
            [
                date_cell(parse_date(row.get("date")) or row.get("date", "")),
                row.get("type", ""),
                row.get("asset", ""),
                money(safe_float(row.get("amount"))),
                row.get("currency", ""),
                row.get("source", ""),
                row.get("notes", ""),
            ]
        )
    entries.sort(key=lambda row: str(row[0].value if isinstance(row[0], SheetCell) else row[0]))
    return [["Date", "Type", "Asset", "Amount", "Currency", "Source", "Notes"]] + entries


def checks_rows(snapshot: dict[str, Any]) -> list[list[Any]]:
    total = snapshot["total_assets_usd"]
    cash = snapshot["cash_usd"]
    market = snapshot["market_value_usd"]
    position_market = sum(safe_float(row.get("market_val")) for row in snapshot["positions"])
    position_market += sum(safe_float(row.get("market_val")) for row in snapshot.get("external_assets", []))
    diff_components = total - cash - market
    diff_positions = market - position_market
    return [
        ["Check", "Actual", "Expected", "Tolerance", "Status", "Notes"],
        ["Snapshot present", number(1 if snapshot["generated_at"] else 0), number(1), number(0), "OK" if snapshot["generated_at"] else "CHECK", "Generated timestamp exists"],
        ["Assets = cash + market value", number(diff_components), number(0), number(0.05), "OK" if abs(diff_components) <= 0.05 else "CHECK", "Uses USD account row"],
        ["Positions tie to market value", number(diff_positions), number(0), number(0.05), "OK" if abs(diff_positions) <= 0.05 else "CHECK", "Sum of position market values"],
        ["Read-only source", number(1), number(1), number(0), "OK", "Generated from reconciliation query; no trading tools used"],
    ]


def sources_rows(input_path: Path, history_path: Path, spreadsheet_url: str, snapshot: dict[str, Any]) -> list[list[Any]]:
    mace = first_row({"data": snapshot.get("external_assets", [])})
    return [
        ["Item", "Value"],
        ["Input reconciliation JSON", str(input_path)],
        ["Snapshot history", str(history_path)],
        ["Google Sheet", spreadsheet_url],
        ["Account ID", str(snapshot["account_id"])],
        ["Generated at", snapshot["generated_at"]],
        ["HKD per USD", snapshot.get("hkd_per_usd", "")],
        ["HSBC MACE qty", mace.get("qty", "")],
        ["HSBC MACE cost HKD", mace.get("average_cost", "")],
        ["HSBC MACE purchase date", os.environ.get("FUTU_PORTFOLIO_HSBC_MACE_PURCHASE_DATE", DEFAULT_HSBC_MACE_PURCHASE_DATE)],
        ["HSBC MACE bank-buy HKD", mace.get("nominal_price", "")],
        ["HSBC MACE quote time", mace.get("quote_updated_at", "")],
        ["HSBC MACE source", mace.get("source_url", "")],
        ["Automation command", "scripts/update-portfolio-google-sheet.py"],
        ["Safety", "Read-only workflow. Trading tools are not enabled or called."],
    ]


def sheet_rows(snapshot: dict[str, Any], history: list[dict[str, Any]], input_path: Path, history_path: Path, spreadsheet_url: str) -> dict[str, list[list[Any]]]:
    return {
        "Dashboard": dashboard_rows(history),
        "Snapshot History": history_rows(history),
        "Positions": positions_rows(snapshot),
        "Deals": deals_rows(snapshot),
        "Orders": orders_rows(snapshot),
        "Cashflows": cashflow_rows(snapshot),
        "Checks": checks_rows(snapshot),
        "Sources": sources_rows(input_path, history_path, spreadsheet_url, snapshot),
    }
