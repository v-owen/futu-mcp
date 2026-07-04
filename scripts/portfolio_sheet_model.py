#!/usr/bin/env python3
"""Portfolio table model for the native Google Sheets workflow."""

from __future__ import annotations

import json
import math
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

    period = raw.get("period", {}) if isinstance(raw.get("period"), dict) else {}
    generated_at = raw.get("generated_at") or datetime.now().isoformat(timespec="seconds")

    return {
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
        "positions": positions,
        "orders": orders,
        "history_orders": history_orders,
        "deals": deals,
        "cashflows": cashflows,
        "raw_cashflow_status": raw.get("cashflows", {}),
    }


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
        ["Futu Portfolio Asset Builder"],
        ["Goal: asset building through visible assets, cash drag, invested cost, and P/L movement."],
        [],
        ["Metric", "Value", "Unit", "Read"],
        ["As of", datetime_cell(as_of, f"='Snapshot History'!A{last}"), "", "Latest snapshot"],
        ["Total assets", money(current.get("total_assets_usd"), f"='Snapshot History'!D{last}"), "USD", "Portfolio size"],
        ["Cash", money(current.get("cash_usd"), f"='Snapshot History'!F{last}"), "USD", "Dry powder"],
        ["Market value", money(current.get("market_value_usd"), f"='Snapshot History'!G{last}"), "USD", "Invested exposure"],
        ["Current cost basis", money(current.get("cost_basis_usd"), f"='Snapshot History'!J{last}"), "USD", "Capital deployed"],
        ["Unrealized P/L", money(current.get("unrealized_pl_usd"), f"='Snapshot History'!K{last}"), "USD", "Open P/L"],
        ["Realized P/L", money(current.get("realized_pl_usd"), f"='Snapshot History'!L{last}"), "USD", "Booked P/L"],
        ["Cash % of assets", pct(cash_pct, f"='Snapshot History'!O{last}"), "%", "Cash drag"],
        ["Securities % of assets", pct(securities_pct, f"='Snapshot History'!P{last}"), "%", "Market exposure"],
        ["Pending orders", money(current.get("pending_order_usd"), f"='Snapshot History'!N{last}"), "USD", "Open/reserved"],
        [],
        ["Movement"],
        ["Latest change", "Value", "Unit", "Notes"],
        ["Total asset change", money(total_assets_change, f"='Snapshot History'!Q{last}"), "USD", "Prior snapshot"],
        ["Unrealized P/L change", money(unrealized_pl_change, f"='Snapshot History'!R{last}"), "USD", "Prior snapshot"],
        ["Snapshot count", number(history_len, f"=COUNTA('Snapshot History'!A2:A{last})"), "runs", "Auto-refresh runs"],
    ]


def history_rows(history: list[dict[str, Any]]) -> list[list[Any]]:
    header = [
        "Snapshot Time",
        "Period Start",
        "Period End",
        "Total Assets USD",
        "Total Assets HKD",
        "Cash USD",
        "Market Value USD",
        "Frozen Cash USD",
        "Available Withdrawal USD",
        "Cost Basis USD",
        "Unrealized P/L USD",
        "Realized P/L USD",
        "Today P/L USD",
        "Pending Order USD",
        "Cash %",
        "Securities %",
        "Delta Total Assets USD",
        "Delta Unrealized P/L USD",
        "Notes",
    ]
    out = [header]
    for idx, item in enumerate(history, start=2):
        prev = history[idx - 3] if idx > 2 else {}
        dt = parse_dt(item.get("generated_at"))
        start = parse_date(item.get("period_start"))
        end = parse_date(item.get("period_end"))
        total_assets = safe_float(item.get("total_assets_usd"))
        cash_pct = safe_float(item.get("cash_usd")) / total_assets if total_assets else 0
        securities_pct = safe_float(item.get("market_value_usd")) / total_assets if total_assets else 0
        total_assets_change = safe_float(item.get("total_assets_usd")) - safe_float(prev.get("total_assets_usd"))
        unrealized_pl_change = safe_float(item.get("unrealized_pl_usd")) - safe_float(prev.get("unrealized_pl_usd"))
        out.append(
            [
                datetime_cell(dt or item.get("generated_at")),
                date_cell(start or item.get("period_start")),
                date_cell(end or item.get("period_end")),
                money(item.get("total_assets_usd")),
                money(item.get("total_assets_hkd")),
                money(item.get("cash_usd")),
                money(item.get("market_value_usd")),
                money(item.get("frozen_cash_usd")),
                money(item.get("available_withdrawal_usd")),
                money(item.get("cost_basis_usd")),
                money(item.get("unrealized_pl_usd")),
                money(item.get("realized_pl_usd")),
                money(item.get("today_pl_usd")),
                money(item.get("pending_order_usd")),
                pct(cash_pct, f"=IF(D{idx}=0,0,F{idx}/D{idx})"),
                pct(securities_pct, f"=IF(D{idx}=0,0,G{idx}/D{idx})"),
                money(total_assets_change, "=0" if idx == 2 else f"=D{idx}-D{idx - 1}"),
                money(unrealized_pl_change, "=0" if idx == 2 else f"=K{idx}-K{idx - 1}"),
                "Latest" if idx == len(history) + 1 else "",
            ]
        )
    return out


def positions_rows(snapshot: dict[str, Any]) -> list[list[Any]]:
    out = [["Code", "Name", "Qty", "Average Cost", "Last Price", "Market Value", "Cost Basis", "Unrealized P/L", "P/L %", "Today P/L", "Allocation %", "Currency"]]
    total_assets = snapshot["total_assets_usd"]
    for row in snapshot["positions"]:
        qty_value = safe_float(row.get("qty"))
        avg_cost = safe_float(row.get("average_cost") or row.get("cost_price"))
        market_val = safe_float(row.get("market_val"))
        out.append(
            [
                row.get("code", ""),
                row.get("stock_name", ""),
                qty(qty_value),
                money(avg_cost),
                money(safe_float(row.get("nominal_price"))),
                money(market_val),
                money(qty_value * avg_cost),
                money(safe_float(row.get("unrealized_pl") or row.get("pl_val"))),
                pct(safe_float(row.get("pl_ratio")) / 100),
                money(safe_float(row.get("today_pl_val"))),
                pct((market_val / total_assets) if total_assets else 0),
                row.get("currency", ""),
            ]
        )
    return out


def deals_rows(snapshot: dict[str, Any]) -> list[list[Any]]:
    out = [["Create Time", "Code", "Name", "Side", "Qty", "Price", "Gross Amount", "Order ID", "Status"]]
    for row in snapshot["deals"]:
        dt = parse_dt(row.get("create_time"))
        qty_value = safe_float(row.get("qty"))
        price = safe_float(row.get("price"))
        side = str(row.get("trd_side", "")).upper()
        gross = qty_value * price * (-1 if side == "BUY" else 1)
        out.append([datetime_cell(dt or row.get("create_time")), row.get("code", ""), row.get("stock_name", ""), side, qty(qty_value), money(price), money(gross), row.get("order_id", ""), row.get("status", "")])
    return out


def orders_rows(snapshot: dict[str, Any]) -> list[list[Any]]:
    out = [["Create Time", "Code", "Name", "Side", "Status", "Amount", "Price", "Dealt Qty", "Avg Price", "Order ID", "Message"]]
    current_order_ids = {order.get("order_id") for order in snapshot["orders"]}
    all_orders = snapshot["orders"] + [row for row in snapshot["history_orders"] if row.get("order_id") not in current_order_ids]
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
    if not cashflows:
        status = snapshot.get("raw_cashflow_status", {})
        note = status.get("note", "No cashflows were included in this reconciliation run.") if isinstance(status, dict) else ""
        return [
            ["Cashflow scan not included"],
            [note],
            [],
            ["Run with SCAN_CASHFLOWS=1 scripts/update-portfolio-google-sheet.py to include Futu cashflow rows."],
        ]
    keys = sorted({key for row in cashflows for key in row.keys()})
    return [keys] + [[row.get(key, "") for key in keys] for row in cashflows]


def checks_rows(snapshot: dict[str, Any]) -> list[list[Any]]:
    total = snapshot["total_assets_usd"]
    cash = snapshot["cash_usd"]
    market = snapshot["market_value_usd"]
    position_market = sum(safe_float(row.get("market_val")) for row in snapshot["positions"])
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
    return [
        ["Sources and Automation"],
        [],
        ["Item", "Value"],
        ["Input reconciliation JSON", str(input_path)],
        ["Snapshot history", str(history_path)],
        ["Google Sheet", spreadsheet_url],
        ["Account ID", str(snapshot["account_id"])],
        ["Generated at", snapshot["generated_at"]],
        ["Automation command", "scripts/update-portfolio-google-sheet.py"],
        ["Cashflow detail", "Only populated when reconciliation is run with --scan-cashflows / SCAN_CASHFLOWS=1."],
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
