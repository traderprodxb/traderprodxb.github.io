#!/usr/bin/env python3
"""Snapshot the public FX Blue account-info widget.

FX Blue's CSV history needs a login, so deposits and withdrawals are derived:
net deposited = balance - closed profit. A change in that figure is a new
deposit or withdrawal. Both between two runs are seen only as their net.
"""
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

ACCOUNT_URL = "https://www.fxblue.com/users/TraderProDXB4M"
INFO_URL = "https://www.fxblue.com/fxbluechart.aspx?c=ch_accountinfo&id=TraderProDXB4M"
OUTPUT_PATH = Path("data/fxblue-progress.json")
# Totals from the logged-in history export of 30 Dec 2026.
BASE_DEPOSITS, BASE_WITHDRAWALS = 1702.75, 402.67
# Open-trade commissions move balance - closed profit by pennies.
MIN_CASHFLOW = 1.0


def parse_chart_data(markup):
    match = re.search(r"document\.ChartData\s*=\s*(\{.*?\})\s*;", markup, re.S)
    if not match:
        raise ValueError("FX Blue widget has no ChartData")
    data = json.loads(match[1])
    for key in ("balance", "equity", "floatingPL", "closedPL"):
        if not isinstance(data.get(key), (int, float)):
            raise ValueError(f"FX Blue ChartData is missing {key}")
    if data.get("currency") != "GBP":
        raise ValueError("unexpected account currency")
    return data


def snapshot(data, previous, now):
    deposits = previous.get("totalDeposits") or BASE_DEPOSITS
    withdrawals = previous.get("totalWithdrawals") or BASE_WITHDRAWALS
    change = data["balance"] - data["closedPL"] - (deposits - withdrawals)
    if change >= MIN_CASHFLOW:
        deposits += change
    elif change <= -MIN_CASHFLOW:
        withdrawals -= change
    return {
        "accountUrl": ACCOUNT_URL,
        "currency": "GBP",
        "currentBalance": data["balance"],
        "currentEquity": data["equity"],
        "floatingPnl": data["floatingPL"],
        "closedProfit": data["closedPL"],
        "totalDeposits": round(deposits, 2),
        "totalWithdrawals": round(withdrawals, 2),
        "syncedAt": now.isoformat(),
    }


def main():
    try:
        request = Request(INFO_URL, headers={"User-Agent": "TraderProDXB-FXBlueSync/1.0"})
        with urlopen(request, timeout=30) as response:
            data = parse_chart_data(response.read().decode("utf-8-sig"))
        previous = json.loads(OUTPUT_PATH.read_text()) if OUTPUT_PATH.exists() else {}
        result = snapshot(data, previous, datetime.now(timezone.utc))
        OUTPUT_PATH.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError) as exc:
        print(f"FX Blue sync failed: {exc}", file=sys.stderr)
        return 1
    print(f"Updated {OUTPUT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
