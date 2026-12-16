"""Trading sessions supported by the frozen ETF account simulator."""
import csv
from pathlib import Path
from quantumn.data.etf_sessions import market_cache

ARCHIVE_DIR = Path("01a0d206-1797-72e3-a158-b2dea8197a7e/etf_core_cash_20261118")
SNAPSHOT_DIR = Path("etf_rebuilt/2026-11-20")
DEFAULT_CUTOFF = "2026-09-16"
DEFAULT_END = "2026-11-17"


def account_sessions(outputs):
    archive = outputs / ARCHIVE_DIR
    if (archive / "frequency/frequency.py").is_file():
        ledger = archive / "allocation_signals/trend_zone/accounts.csv"
        with ledger.open(encoding="utf-8-sig", newline="") as stream:
            days = {r["date"] for r in csv.DictReader(stream) if r["scenario"] == "daily_binary_0.00"}
            return sorted(days.union(market_cache(outputs)["sessions"]))
    snapshot = outputs / SNAPSHOT_DIR
    if not (snapshot / "sources.json").is_file():
        return []
    from quantumn.strategies.etf_forward_v1 import CODES
    calendars = []
    for code in CODES:
        with (snapshot / f"{code}.csv").open(encoding="utf-8-sig", newline="") as stream:
            calendars.append({r["date"] for r in csv.DictReader(stream) if r["date"] >= "2025-05-16"})
    return sorted(set.intersection(*calendars))


def validate_window(sessions, cutoff, end):
    if cutoff not in sessions or end not in sessions or cutoff >= end:
        raise ValueError("请选择账本覆盖的两个交易日，开发截止须早于检验截止")
