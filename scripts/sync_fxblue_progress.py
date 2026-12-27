#!/usr/bin/env python3
import csv
import html
import io
import json
import math
import re
import sys
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import Request, urlopen


ACCOUNT_URL = "https://www.fxblue.com/users/TraderProDXB4M"
CSV_URL = f"{ACCOUNT_URL}/csv"
ACCOUNT_INFO_URL = "https://www.fxblue.com/fxbluechart.aspx?c=ch_accountinfo&id=TraderProDXB4M"
START_BALANCE = Decimal("40")
TARGET_PROFIT = Decimal("4000000")
OUTPUT_PATH = Path("data/fxblue-progress.json")
CASH_TYPES = {"balance", "deposit", "withdrawal", "credit"}
DATE_COLUMNS = ("close time", "time", "open time")
NET_COLUMNS = ("profit", "commission", "swap", "taxes")


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        if data.strip():
            self.parts.append(data.strip())


def parse_amount(value):
    value = (value or "").strip().replace("\u00a0", "").replace(" ", "")
    if not value:
        return Decimal("0")
    negative = value.startswith("(") and value.endswith(")")
    value = value.strip("()")
    value = re.sub(r"[^0-9,.\-+]", "", value)
    if "," in value and "." in value:
        if value.rfind(",") > value.rfind("."):
            value = value.replace(".", "").replace(",", ".")
        else:
            value = value.replace(",", "")
    elif "," in value:
        left, right = value.rsplit(",", 1)
        value = left.replace(",", "") + ("." + right if len(right) <= 2 else right)
    try:
        amount = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid numeric value in FX Blue export: {value!r}") from exc
    return -amount if negative else amount


def parse_datetime(value):
    value = (value or "").strip()
    if not value:
        return None
    normalized = value.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        parsed = None
        for date_format in (
            "%d.%m.%Y %H:%M:%S",
            "%d.%m.%Y %H:%M",
            "%Y.%m.%d %H:%M:%S",
            "%Y.%m.%d %H:%M",
            "%d/%m/%Y %H:%M:%S",
            "%d/%m/%Y %H:%M",
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d %H:%M",
            "%d.%m.%Y",
            "%Y-%m-%d",
        ):
            try:
                parsed = datetime.strptime(value, date_format)
                break
            except ValueError:
                continue
        if parsed is None:
            raise ValueError(f"Unsupported date in FX Blue export: {value!r}")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def find_labeled_amount(text, labels):
    amount_pattern = r"(?P<amount>\(?[+-]?\s*(?:£|GBP)?\s*[\d,]+(?:\.\d+)?\)?)"
    for label in labels:
        pattern = re.compile(
            rf"\b{label}\b\s*[\"']?\s*(?:[:=]\s*|\s+)({amount_pattern})",
            re.IGNORECASE,
        )
        matches = list(pattern.finditer(text))
        if matches:
            return parse_amount(matches[-1].group("amount"))
    return None


def parse_fxblue_account_info(markup):
    extractor = TextExtractor()
    extractor.feed(markup)
    text = html.unescape(" ".join(extractor.parts + [markup]))
    balance = find_labeled_amount(text, (r"account\s+balance", r"balance"))
    equity = find_labeled_amount(text, (r"account\s+equity", r"equity"))
    floating = find_labeled_amount(
        text,
        (r"floating\s+(?:profit|p/?l)", r"unrealized\s+(?:profit|p/?l)", r"open\s+p/?l"),
    )
    closed = find_labeled_amount(text, (r"closed\s*profit",))
    if equity is None and balance is not None and floating is not None:
        equity = balance + floating
    if equity is None:
        indicators = {
            "balance": bool(re.search(r"\bbalance\b", text, re.IGNORECASE)),
            "equity": bool(re.search(r"\bequity\b", text, re.IGNORECASE)),
            "floating_pnl": bool(re.search(r"floating|unrealized|open\s+p/?l", text, re.IGNORECASE)),
        }
        raise ValueError(
            "FX Blue account-info widget did not expose a readable equity value "
            f"(indicators: {indicators})"
        )
    return {"balance": balance, "equity": equity, "closedProfit": closed}


def apply_live_equity(metrics, account_info):
    equity = Decimal(str(account_info["equity"]))
    balance = (
        Decimal(str(account_info["balance"]))
        if account_info["balance"] is not None
        else Decimal(str(metrics["currentBalance"]))
    )
    external_cashflow = Decimal(str(metrics["externalCashflow"]))
    closed = account_info.get("closedProfit")
    # None means the widget did not expose it; the page must not guess.
    metrics["closedProfit"] = None if closed is None else float(closed)
    net_pnl = equity - START_BALANCE - external_cashflow
    target_equity = START_BALANCE + external_cashflow + TARGET_PROFIT
    metrics["currentBalance"] = float(balance.quantize(Decimal("0.000001")))
    metrics["floatingPnl"] = float(
        (equity - balance).quantize(Decimal("0.000001"))
    )
    metrics["currentEquity"] = float(equity.quantize(Decimal("0.000001")))
    metrics["netPnl"] = float(net_pnl.quantize(Decimal("0.000001")))
    metrics["targetProfit"] = float(TARGET_PROFIT)
    metrics["gainNeeded"] = float(max(Decimal("0"), TARGET_PROFIT - net_pnl).quantize(Decimal("0.000001")))
    metrics["growthPercent"] = float(
        (net_pnl / START_BALANCE * Decimal("100")).quantize(Decimal("0.000001"))
    )
    metrics["neededPercent"] = (
        float(
            (max(Decimal("0"), (target_equity / equity - 1) * Decimal("100"))).quantize(Decimal("0.000001"))
        )
        if equity > 0
        else None
    )
    metrics["journeyProgressPercent"] = (
        min(
            100.0,
            max(
                0.0,
                (
                    math.asinh(float(net_pnl / START_BALANCE))
                    + math.asinh(float(TARGET_PROFIT / START_BALANCE))
                )
                / (2 * math.asinh(float(TARGET_PROFIT / START_BALANCE)))
                * 100,
            ),
        )
    )
    return metrics


def parse_fxblue_csv(csv_text, now=None):
    lines = csv_text.lstrip("\ufeff").splitlines()
    header_index = None
    delimiter = ","
    for index, line in enumerate(lines):
        for candidate in (",", ";", "\t"):
            try:
                cells = next(csv.reader([line], delimiter=candidate))
            except csv.Error:
                continue
            normalized = {cell.strip().lower() for cell in cells}
            if "type" in normalized and "profit" in normalized:
                header_index = index
                delimiter = candidate
                break
        if header_index is not None:
            break
    if header_index is None:
        raise ValueError("FX Blue CSV has no recognizable Type and Profit columns")

    reader = csv.DictReader(io.StringIO("\n".join(lines[header_index:])), delimiter=delimiter)
    rows = []
    for source_row in reader:
        row = {
            (key or "").strip().lower(): (value or "").strip()
            for key, value in source_row.items()
            if key is not None
        }
        if not any(row.values()):
            continue
        rows.append(row)
    if not rows:
        raise ValueError("FX Blue CSV contains no account history rows")

    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    parsed_rows = []
    for row in rows:
        row_type = row.get("type", "").strip().lower()
        close_time = parse_datetime(row.get("close time", "")) if row.get("close time") else None
        event_time = next(
            (parse_datetime(row.get(column, "")) for column in DATE_COLUMNS if row.get(column)),
            None,
        )
        amount = parse_amount(row.get("profit", ""))
        charges = sum((parse_amount(row.get(column, "")) for column in NET_COLUMNS[1:]), Decimal("0"))
        net = amount + charges
        if row_type == "deposit":
            net = abs(net)
        elif row_type == "withdrawal":
            net = -abs(net)
        parsed_rows.append(
            {
                "type": row_type,
                "time": event_time,
                "net": net,
                "cashflow": row_type in CASH_TYPES,
                "closed_trade": not row_type in CASH_TYPES
                and (close_time is not None or bool(row.get("time"))),
                "balance": parse_amount(row.get("balance", "")) if row.get("balance") else None,
            }
        )

    first_starting_deposit = False
    cashflow_total = Decimal("0")
    trading_total = Decimal("0")
    total_deposits = Decimal("0")
    total_withdrawals = Decimal("0")
    realized_gains = Decimal("0")
    realized_losses = Decimal("0")
    for row in parsed_rows:
        if row["cashflow"]:
            if row["type"] == "deposit":
                total_deposits += row["net"]
            elif row["type"] == "withdrawal":
                total_withdrawals -= row["net"]
            if (
                not first_starting_deposit
                and row["type"] == "deposit"
                and row["net"] == START_BALANCE
            ):
                first_starting_deposit = True
                continue
            cashflow_total += row["net"]
        elif row["closed_trade"]:
            trading_total += row["net"]
            if row["net"] > 0:
                realized_gains += row["net"]
            elif row["net"] < 0:
                realized_losses -= row["net"]

    balance_rows = [
        row for row in parsed_rows if row["balance"] is not None and row["time"] is not None
    ]
    if balance_rows:
        latest_row = max(balance_rows, key=lambda row: row["time"])
        current_balance = latest_row["balance"]
    else:
        current_balance = START_BALANCE + trading_total + cashflow_total

    today_rows = [
        row
        for row in parsed_rows
        if row["time"] is not None and row["time"].date() == now.date()
    ]
    daily_trading_net = sum(
        (row["net"] for row in today_rows if row["closed_trade"]), Decimal("0")
    )
    daily_cashflow = sum(
        (row["net"] for row in today_rows if row["cashflow"]), Decimal("0")
    )
    start_of_day_balance = current_balance - daily_trading_net - daily_cashflow
    daily_percent = (
        daily_trading_net / start_of_day_balance * Decimal("100")
        if start_of_day_balance > 0
        else None
    )
    growth_percent = trading_total / START_BALANCE * Decimal("100")
    target_equity = START_BALANCE + cashflow_total + TARGET_PROFIT
    needed_percent = (
        max(Decimal("0"), (target_equity / current_balance - 1) * Decimal("100"))
        if current_balance > 0
        else None
    )
    journey_progress_percent = (
        min(
            Decimal("100"),
            max(Decimal("0"), (Decimal(str(math.asinh(float(trading_total / START_BALANCE))))
            + Decimal(str(math.asinh(float(TARGET_PROFIT / START_BALANCE)))))
            / (Decimal("2") * Decimal(str(math.asinh(float(TARGET_PROFIT / START_BALANCE)))))
            * Decimal("100")),
        )
    )
    trade_times = [
        row["time"]
        for row in parsed_rows
        if row["closed_trade"] and row["time"] is not None
    ]

    def as_number(value):
        return float(value.quantize(Decimal("0.000001")))

    return {
        "accountUrl": ACCOUNT_URL,
        "currency": "GBP",
        "startBalance": as_number(START_BALANCE),
        "targetProfit": as_number(TARGET_PROFIT),
        "currentBalance": as_number(current_balance),
        "currentEquity": as_number(current_balance),
        "netPnl": as_number(trading_total),
        "gainNeeded": as_number(max(Decimal("0"), TARGET_PROFIT - trading_total)),
        "externalCashflow": as_number(cashflow_total),
        "totalDeposits": as_number(total_deposits),
        "totalWithdrawals": as_number(total_withdrawals),
        "realizedGains": as_number(realized_gains),
        "realizedLosses": as_number(realized_losses),
        "dailyNet": as_number(daily_trading_net),
        "dailyPercent": as_number(daily_percent) if daily_percent is not None else None,
        "growthPercent": as_number(growth_percent),
        "neededPercent": as_number(needed_percent) if needed_percent is not None else None,
        "journeyProgressPercent": as_number(journey_progress_percent),
        "lastTradeAt": max(trade_times).isoformat() if trade_times else None,
        "syncedAt": now.isoformat(),
        "dayBasis": "UTC",
    }


def fetch_csv():
    request = Request(
        CSV_URL,
        headers={"User-Agent": "TraderProDXB-FXBlueSync/1.0", "Accept": "text/csv"},
    )
    with urlopen(request, timeout=30) as response:
        if response.status != 200:
            raise RuntimeError(f"FX Blue CSV request failed with HTTP {response.status}")
        return response.read().decode("utf-8-sig")


def fetch_account_info():
    request = Request(
        ACCOUNT_INFO_URL,
        headers={"User-Agent": "TraderProDXB-FXBlueSync/1.0", "Accept": "text/html"},
    )
    with urlopen(request, timeout=30) as response:
        if response.status != 200:
            raise RuntimeError(
                f"FX Blue account-info request failed with HTTP {response.status}"
            )
        return response.read().decode("utf-8-sig")


def main():
    try:
        metrics = parse_fxblue_csv(fetch_csv())
        metrics = apply_live_equity(metrics, parse_fxblue_account_info(fetch_account_info()))
        OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        OUTPUT_PATH.write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    except (OSError, RuntimeError, UnicodeError, ValueError) as exc:
        print(f"FX Blue sync failed: {exc}", file=sys.stderr)
        return 1
    print(f"Updated FX Blue metrics at {OUTPUT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
