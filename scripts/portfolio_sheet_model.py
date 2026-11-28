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
    "Positions",
    "Deals",
    "Fees",
    "Sources",
    "Snapshot History",
]

SHEET_SCHEMA_VERSION = 8
DEFAULT_HSBC_MACE_QUOTE_URL = "https://www.hkgoldrate.com/en/rateinfo.php?b=1&c=7&s=1"
DEFAULT_HSBC_MACE_COST_HKD = 0.0
DEFAULT_HSBC_MACE_PURCHASE_DATE = ""
DEFAULT_IBKR_CASH_HKD = 0.0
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


def decimal(value: Any = None, formula: str | None = None) -> SheetCell:
    return SheetCell(value=value, formula=formula, number_format="decimal")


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


def futu_today_pl(raw: dict[str, Any], positions: list[dict[str, Any]]) -> tuple[float, str]:
    direct = raw.get("futu_today_pl_usd")
    if isinstance(direct, dict) and direct.get("ok") is not False:
        return safe_float(direct.get("value")), str(direct.get("source") or "Futu")
    if direct not in (None, "", "N/A"):
        return safe_float(direct), "Futu"
    return sum(safe_float(position.get("today_pl_val")) for position in positions), "Futu position rows"


def broker_name(row: dict[str, Any]) -> str:
    broker = str(row.get("broker") or "").strip()
    if broker:
        return broker
    if row.get("external"):
        return "External"
    return "Futu"


def broker_sort_key(name: Any) -> tuple[int, str]:
    text = str(name or "")
    order = {"Futu": 0, "IBKR": 1, "HSBC": 2, "External": 3}
    return order.get(text, 10), text


def position_cost_basis(row: dict[str, Any]) -> float:
    qty_value = safe_float(row.get("qty"))
    average_cost = safe_float(row.get("average_cost") or row.get("cost_price"))
    return safe_float(row.get("cost_basis"), qty_value * average_cost)


def position_open_pl(row: dict[str, Any]) -> float:
    return safe_float(row.get("unrealized_pl") or row.get("pl_val"))


def all_security_rows(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    return [*snapshot.get("positions", []), *snapshot.get("external_assets", [])]


def all_order_rows(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    current_order_ids = {order.get("order_id") for order in snapshot.get("orders", [])}
    history_orders = [row for row in snapshot.get("history_orders", []) if row.get("order_id") not in current_order_ids]
    return [*snapshot.get("orders", []), *history_orders]


def position_daily_pl(row: dict[str, Any]) -> float | None:
    if row.get("today_pl_val") in (None, "", "N/A"):
        return None
    return safe_float(row.get("today_pl_val"))


def previous_price_from_daily_pl(row: dict[str, Any]) -> float | None:
    qty_value = safe_float(row.get("qty"))
    today_price = safe_float(row.get("nominal_price"))
    daily_pl = position_daily_pl(row)
    if not qty_value or daily_pl is None:
        return None
    if str(row.get("position_side", "")).upper() == "SHORT":
        return today_price + (daily_pl / qty_value)
    return today_price - (daily_pl / qty_value)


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
    fees = section_rows(raw.get("order_fees", {}))

    cost_basis = sum(
        safe_float(position.get("qty")) * safe_float(position.get("average_cost") or position.get("cost_price"))
        for position in positions
    )
    position_market_value = sum(safe_float(position.get("market_val")) for position in positions)
    unrealized_pl = sum(safe_float(position.get("unrealized_pl") or position.get("pl_val")) for position in positions)
    realized_pl = sum(safe_float(position.get("realized_pl")) for position in positions)
    today_pl, today_pl_source = futu_today_pl(raw, positions)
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
        "futu_cash_usd": safe_float(account_usd.get("cash")),
        "market_value_usd": max(safe_float(account_usd.get("market_val")), position_market_value),
        "frozen_cash_usd": safe_float(account_usd.get("frozen_cash")),
        "available_withdrawal_usd": safe_float(account_usd.get("avl_withdrawal_cash")),
        "cost_basis_usd": cost_basis,
        "unrealized_pl_usd": unrealized_pl,
        "realized_pl_usd": realized_pl,
        "today_pl_usd": today_pl,
        "today_pl_source": today_pl_source,
        "pending_order_usd": pending_order_amount,
        "hkd_per_usd": hkd_per_usd,
        "external_market_value_usd": 0.0,
        "external_market_value_hkd": 0.0,
        "external_cash_usd": 0.0,
        "external_cash_hkd": 0.0,
        "external_cash": [],
        "external_assets": [],
        "external_deals": [],
        "external_cashflows": [],
        "positions": positions,
        "orders": orders,
        "history_orders": history_orders,
        "deals": deals,
        "fees": fees,
        "cashflows": cashflows,
        "raw_cashflow_status": raw.get("cashflows", {}),
        "raw_fee_status": raw.get("order_fees", {}),
    }
    add_hsbc_mace_holding(snapshot)
    add_ibkr_cash(snapshot)
    return snapshot


def add_ibkr_cash(snapshot: dict[str, Any]) -> None:
    cash_hkd = env_float("FUTU_PORTFOLIO_IBKR_CASH_HKD", DEFAULT_IBKR_CASH_HKD)
    if cash_hkd <= 0:
        return

    hkd_per_usd = safe_float(snapshot.get("hkd_per_usd"), DEFAULT_HKD_PER_USD)
    cash_usd = cash_hkd / hkd_per_usd if hkd_per_usd else 0.0
    row = {
        "broker": "IBKR",
        "asset": "Cash",
        "currency": "HKD",
        "amount_hkd": cash_hkd,
        "amount_usd": cash_usd,
        "source": "Manual external IBKR cash balance",
        "source_env": "FUTU_PORTFOLIO_IBKR_CASH_HKD",
        "external": True,
    }
    snapshot["external_cash"] = [*snapshot.get("external_cash", []), row]
    snapshot["external_cash_usd"] = safe_float(snapshot.get("external_cash_usd")) + cash_usd
    snapshot["external_cash_hkd"] = safe_float(snapshot.get("external_cash_hkd")) + cash_hkd
    snapshot["cash_usd"] = safe_float(snapshot.get("cash_usd")) + cash_usd
    snapshot["total_assets_usd"] = safe_float(snapshot.get("total_assets_usd")) + cash_usd
    snapshot["total_assets_hkd"] = safe_float(snapshot.get("total_assets_hkd")) + cash_hkd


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
        "broker": "HSBC",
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
            "broker": "HSBC",
            "source": "HSBC Wayfoong Statement Gold",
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
            "broker": "HSBC",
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
            "today_pl_source",
            "pending_order_usd",
            "external_market_value_usd",
            "external_market_value_hkd",
            "external_cash_usd",
            "external_cash_hkd",
            "hkd_per_usd",
        ]
    }
    history = sorted(by_time.values(), key=lambda row: str(row.get("generated_at", "")))
    save_history(history_path, history)
    return history


def broker_dashboard_rows(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    total_assets = safe_float(snapshot.get("total_assets_usd"))
    fees_by_broker = fee_totals_by_broker(snapshot)
    brokers: dict[str, dict[str, Any]] = {}
    for row in all_security_rows(snapshot):
        broker = broker_name(row)
        item = brokers.setdefault(
            broker,
            {
                "broker": broker,
                "market_value": 0.0,
                "cash": 0.0,
                "cost_basis": 0.0,
                "open_pl": 0.0,
                "daily_pl": None,
                "fees": 0.0,
                "note": "",
            },
        )
        item["market_value"] += safe_float(row.get("market_val"))
        item["cost_basis"] += position_cost_basis(row)
        item["open_pl"] += position_open_pl(row)
        daily_pl = position_daily_pl(row)
        if daily_pl is not None:
            item["daily_pl"] = safe_float(item.get("daily_pl")) + daily_pl
        if row.get("external") and item["daily_pl"] is None:
            item["note"] = "Daily P/L not tracked by external quote"

    futu = brokers.setdefault(
        "Futu",
        {
            "broker": "Futu",
            "market_value": 0.0,
            "cash": 0.0,
            "cost_basis": 0.0,
            "open_pl": 0.0,
            "daily_pl": 0.0,
            "fees": 0.0,
            "note": "Cash held at Futu",
        },
    )
    futu["cash"] = safe_float(snapshot.get("futu_cash_usd"), safe_float(snapshot.get("cash_usd")) - safe_float(snapshot.get("external_cash_usd")))

    for cash in snapshot.get("external_cash", []):
        broker = broker_name(cash)
        item = brokers.setdefault(
            broker,
            {
                "broker": broker,
                "market_value": 0.0,
                "cash": 0.0,
                "cost_basis": 0.0,
                "open_pl": 0.0,
                "daily_pl": None,
                "fees": 0.0,
                "note": "",
            },
        )
        item["cash"] += safe_float(cash.get("amount_usd"))
        item["note"] = f"External cash balance in {cash.get('currency', '')}".strip()

    for broker, fee_total in fees_by_broker.items():
        item = brokers.setdefault(
            broker,
            {
                "broker": broker,
                "market_value": 0.0,
                "cash": 0.0,
                "cost_basis": 0.0,
                "open_pl": 0.0,
                "daily_pl": None,
                "fees": 0.0,
                "note": "",
            },
        )
        item["fees"] = fee_total

    rows = sorted(
        brokers.values(),
        key=lambda item: (broker_sort_key(item.get("broker")), -(safe_float(item.get("market_value")) + safe_float(item.get("cash")))),
    )
    for row in rows:
        row["asset_pct"] = (safe_float(row.get("market_value")) + safe_float(row.get("cash"))) / total_assets if total_assets else 0.0
    return rows


def pnl_check_rows(snapshot: dict[str, Any]) -> list[list[Any]]:
    rows: list[list[Any]] = [
        [],
        ["P/L check"],
        ["Broker", "Code", "Qty", "Buy price", "Yesterday price", "Today price", "Price CCY", "P/L since open", "P/L daily", "Check"],
    ]
    securities = sorted(
        all_security_rows(snapshot),
        key=lambda row: (broker_sort_key(broker_name(row)), -safe_float(row.get("market_val")), str(row.get("code", ""))),
    )
    for row in securities:
        broker = broker_name(row)
        qty_value = safe_float(row.get("qty"))
        buy_price = safe_float(row.get("average_cost") or row.get("cost_price"))
        yesterday_price = previous_price_from_daily_pl(row)
        today_price = safe_float(row.get("nominal_price"))
        daily_pl = position_daily_pl(row)
        if daily_pl is None:
            note = "No Futu daily P/L; open P/L uses latest mark"
        elif str(row.get("position_side", "")).upper() == "SHORT":
            note = "Daily P/L from Futu; yesterday = today + daily/qty"
        else:
            note = "Daily P/L from Futu; yesterday = today - daily/qty"
        rows.append(
            [
                broker,
                row.get("code", ""),
                qty(qty_value),
                decimal(buy_price),
                decimal(yesterday_price) if yesterday_price is not None else "",
                decimal(today_price),
                row.get("price_currency") or row.get("currency", ""),
                money(position_open_pl(row)),
                money(daily_pl) if daily_pl is not None else "",
                note,
            ]
        )
    return rows


def dashboard_rows(snapshot: dict[str, Any], history: list[dict[str, Any]]) -> list[list[Any]]:
    history_len = len(history)
    last = history_len + 1
    current = history[-1]
    as_of = parse_dt(current.get("generated_at")) or current.get("generated_at")
    total_fees = sum(fee_totals_by_broker(snapshot).values())
    rows: list[list[Any]] = [
        ["Broker", "Securities invested", "Available cash", "% assets", "P/L since open", "P/L daily", "Total fees", "Notes"],
        [
            "Total",
            money(current.get("market_value_usd"), f"='Snapshot History'!D{last}"),
            money(current.get("cash_usd"), f"='Snapshot History'!C{last}"),
            pct(1),
            money(current.get("unrealized_pl_usd"), f"='Snapshot History'!F{last}"),
            money(current.get("today_pl_usd"), f"='Snapshot History'!G{last}"),
            money(total_fees),
            f"As of {as_of}",
        ],
    ]

    for broker in broker_dashboard_rows(snapshot):
        daily_pl = broker.get("daily_pl")
        rows.append(
            [
                broker["broker"],
                money(broker["market_value"]),
                money(broker["cash"]),
                pct(broker["asset_pct"]),
                money(broker["open_pl"]),
                money(daily_pl) if daily_pl is not None else "",
                money(broker["fees"]),
                broker.get("note", ""),
            ]
        )

    rows.extend(pnl_check_rows(snapshot))
    return rows


def history_rows(history: list[dict[str, Any]]) -> list[list[Any]]:
    header = [
        "Snapshot Time",
        "Total Assets USD",
        "Cash USD",
        "Securities Value USD",
        "Cost Basis USD",
        "Open P/L USD",
        "Today P/L USD (Futu)",
        "Pending Order Value USD",
        "Cash %",
        "Invested %",
        "Notes",
    ]
    out = [header]
    for idx, item in enumerate(history, start=2):
        dt = parse_dt(item.get("generated_at"))
        total_assets = safe_float(item.get("total_assets_usd"))
        cash_pct = safe_float(item.get("cash_usd")) / total_assets if total_assets else 0
        securities_pct = safe_float(item.get("market_value_usd")) / total_assets if total_assets else 0
        out.append(
            [
                datetime_cell(dt or item.get("generated_at")),
                money(item.get("total_assets_usd")),
                money(item.get("cash_usd")),
                money(item.get("market_value_usd")),
                money(item.get("cost_basis_usd")),
                money(item.get("unrealized_pl_usd")),
                money(item.get("today_pl_usd")),
                money(item.get("pending_order_usd")),
                pct(cash_pct, f"=IF(B{idx}=0,0,C{idx}/B{idx})"),
                pct(securities_pct, f"=IF(B{idx}=0,0,D{idx}/B{idx})"),
                "Latest" if idx == len(history) + 1 else "",
            ]
        )
    return out


def positions_rows(snapshot: dict[str, Any]) -> list[list[Any]]:
    out = [["Broker", "Code", "Name", "Qty", "Avg Cost", "Last/Bank Price", "Price CCY", "Value USD", "Cost Basis USD", "Open P/L USD", "P/L %", "Allocation"]]
    total_assets = snapshot["total_assets_usd"]
    rows = sorted(
        all_security_rows(snapshot),
        key=lambda item: (broker_sort_key(broker_name(item)), -safe_float(item.get("market_val")), str(item.get("code", ""))),
    )
    for row in rows:
        qty_value = safe_float(row.get("qty"))
        market_val = safe_float(row.get("market_val"))
        average_cost = safe_float(row.get("average_cost") or row.get("cost_price"))
        cost_basis = position_cost_basis(row)
        open_pl = position_open_pl(row)
        code = row.get("code", "")
        name = row.get("stock_name", "")
        out.append(
            [
                broker_name(row),
                code,
                name,
                qty(qty_value),
                decimal(average_cost),
                decimal(safe_float(row.get("nominal_price"))),
                row.get("price_currency") or row.get("currency", ""),
                money(market_val),
                money(cost_basis),
                money(open_pl),
                pct((open_pl / cost_basis) if cost_basis else 0),
                pct((market_val / total_assets) if total_assets else 0),
            ]
        )
    return out


def deals_rows(snapshot: dict[str, Any]) -> list[list[Any]]:
    out = [["Date/Time", "Broker", "Code", "Name", "Side", "Qty", "Price", "Trade CCY", "Gross Amount", "Order ID", "Status"]]
    for row in [*snapshot["deals"], *snapshot.get("external_deals", [])]:
        dt = parse_dt(row.get("create_time"))
        qty_value = safe_float(row.get("qty"))
        price = safe_float(row.get("price"))
        side = str(row.get("trd_side", "")).upper()
        gross = safe_float(row.get("gross_amount"), qty_value * price * (-1 if side == "BUY" else 1))
        out.append(
            [
                datetime_cell(dt or row.get("create_time")),
                broker_name(row),
                row.get("code", ""),
                row.get("stock_name", ""),
                side,
                qty(qty_value),
                decimal(price),
                row.get("currency", "USD"),
                decimal(gross),
                row.get("order_id", ""),
                row.get("status", ""),
            ]
        )
    return out


def fee_details_text(value: Any) -> str:
    if isinstance(value, list):
        parts = []
        for item in value:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                parts.append(f"{item[0]}: {item[1]}")
            elif isinstance(item, dict):
                title = item.get("title") or item.get("name") or item.get("type") or "Fee"
                amount = item.get("value") or item.get("amount") or ""
                parts.append(f"{title}: {amount}")
            else:
                parts.append(str(item))
        return "; ".join(parts)
    if value in (None, "", "N/A"):
        return ""
    return str(value)


def fee_amount_usd(snapshot: dict[str, Any], fee: dict[str, Any], order: dict[str, Any]) -> float:
    amount = safe_float(fee.get("fee_amount"))
    currency = str(order.get("currency") or "USD").upper()
    if currency == "HKD":
        hkd_per_usd = safe_float(snapshot.get("hkd_per_usd"), DEFAULT_HKD_PER_USD)
        return amount / hkd_per_usd if hkd_per_usd else 0.0
    return amount


def fee_totals_by_broker(snapshot: dict[str, Any]) -> dict[str, float]:
    orders_by_id = {str(row.get("order_id")): row for row in all_order_rows(snapshot) if row.get("order_id")}
    totals: dict[str, float] = {}
    for fee in snapshot.get("fees", []):
        order = orders_by_id.get(str(fee.get("order_id") or ""), {})
        broker = broker_name(order)
        totals[broker] = totals.get(broker, 0.0) + fee_amount_usd(snapshot, fee, order)
    return totals


def fees_rows(snapshot: dict[str, Any]) -> list[list[Any]]:
    out = [["Date/Time", "Broker", "Order ID", "Code", "Name", "Side", "Status", "Trade Value", "Trade CCY", "Fee Amount", "Fee CCY", "Fee Details"]]
    orders_by_id = {str(row.get("order_id")): row for row in all_order_rows(snapshot) if row.get("order_id")}
    deal_times_by_order: dict[str, Any] = {}
    for deal in snapshot.get("deals", []):
        order_id = str(deal.get("order_id") or "")
        if order_id and order_id not in deal_times_by_order:
            deal_times_by_order[order_id] = deal.get("create_time")

    for row in snapshot.get("fees", []):
        order_id = str(row.get("order_id") or "").strip()
        order = orders_by_id.get(order_id, {})
        trade_value = safe_float(order.get("amount"), safe_float(order.get("dealt_qty")) * safe_float(order.get("dealt_avg_price") or order.get("price")))
        fee_amount = safe_float(row.get("fee_amount"))
        dt = parse_dt(order.get("updated_time") or order.get("create_time") or deal_times_by_order.get(order_id))
        out.append(
            [
                datetime_cell(dt or order.get("updated_time") or order.get("create_time") or deal_times_by_order.get(order_id, "")),
                broker_name(order),
                order_id,
                order.get("code", ""),
                order.get("stock_name", ""),
                order.get("trd_side", ""),
                order.get("order_status", ""),
                decimal(trade_value),
                order.get("currency", ""),
                decimal(fee_amount),
                order.get("currency", ""),
                fee_details_text(row.get("fee_details")),
            ]
        )

    if len(out) == 1:
        status = snapshot.get("raw_fee_status", {})
        note = status.get("note", "No order fee rows were returned for this reconciliation period.") if isinstance(status, dict) else ""
        out.append(["", "Futu", "", "", "", "", "", decimal(0), "", decimal(0), "", note])

    return out


def sources_rows(input_path: Path, history_path: Path, spreadsheet_url: str, snapshot: dict[str, Any]) -> list[list[Any]]:
    mace = first_row({"data": snapshot.get("external_assets", [])})
    ibkr_cash = first_row({"data": [row for row in snapshot.get("external_cash", []) if broker_name(row) == "IBKR"]})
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
        ["IBKR cash HKD", ibkr_cash.get("amount_hkd", "")],
        ["IBKR cash USD", ibkr_cash.get("amount_usd", "")],
        ["IBKR cash source", ibkr_cash.get("source_env", "")],
        ["Today P/L source", snapshot.get("today_pl_source", "")],
        ["Fees source", snapshot.get("raw_fee_status", {}).get("source", "Futu order_fee_query") if isinstance(snapshot.get("raw_fee_status"), dict) else ""],
        ["Cashflows", "Disabled for Google Sheet workflow; use Fees tab from Futu order_fee_query."],
        ["Automation command", "scripts/update-portfolio-google-sheet.py"],
        ["Safety", "Read-only workflow. Trading tools are not enabled or called."],
    ]


def sheet_rows(snapshot: dict[str, Any], history: list[dict[str, Any]], input_path: Path, history_path: Path, spreadsheet_url: str) -> dict[str, list[list[Any]]]:
    return {
        "Dashboard": dashboard_rows(snapshot, history),
        "Snapshot History": history_rows(history),
        "Positions": positions_rows(snapshot),
        "Deals": deals_rows(snapshot),
        "Fees": fees_rows(snapshot),
        "Sources": sources_rows(input_path, history_path, spreadsheet_url, snapshot),
    }
