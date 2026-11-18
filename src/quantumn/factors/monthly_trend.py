"""Calendar-month return trends; prices, portfolio and evaluation remain separate."""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from quantumn.data.calendar_windows import calendar_month_window, prefix_window_sum, validate_calendar
from quantumn.data.return_components import split_price_returns


@dataclass(frozen=True)
class MonthlyTrendParameters:
    lookback_months: int = 12
    skip_months: int = 1
    volatility_days: int = 20

    def __post_init__(self):
        if (not isinstance(self.lookback_months, int) or not isinstance(self.skip_months, int)
                or self.lookback_months < 2 or not 1 <= self.skip_months < self.lookback_months):
            raise ValueError("invalid calendar-month trend window")
        if not isinstance(self.volatility_days, int) or self.volatility_days < 2:
            raise ValueError("volatility_days must be an integer >= 2")


@dataclass(frozen=True)
class MonthlyTrendResult:
    values: pd.DataFrame
    scores: dict[str, pd.Series]
    coverage: pd.DataFrame


def calculate_monthly_trends(prices: pd.DataFrame, calendar: pd.DatetimeIndex,
                              candidates: pd.DataFrame,
                              parameters: MonthlyTrendParameters = MonthlyTrendParameters()) -> MonthlyTrendResult:
    """One shared price pass, exact month boundaries, complete pairs, no future inputs."""
    validate_calendar(calendar)
    for frame in (prices, candidates):
        if frame.index.names != ["instrument", "datetime"] or not frame.index.is_unique:
            raise ValueError("unique instrument/datetime rows are required")
    dates = pd.DatetimeIndex(candidates.index.get_level_values("datetime").unique()).sort_values()
    windows = {d: calendar_month_window(calendar, d, parameters.lookback_months, parameters.skip_months)
               for d in dates}
    rows = []
    for symbol, candidate_rows in candidates.groupby(level="instrument", sort=True):
        bars = prices.xs(symbol, level="instrument").reindex(calendar)
        parts = split_price_returns(bars)
        positions = calendar.get_indexer(candidate_rows.index.get_level_values("datetime"))
        if (positions < 0).any():
            raise ValueError("a decision is outside the quote calendar")
        symbol_dates = pd.DatetimeIndex(candidate_rows.index.get_level_values("datetime"))
        bounds = [windows[d] for d in symbol_dates]
        first = np.array([b.first_position for b in bounds], dtype=int)
        stop = np.array([b.stop_position for b in bounds], dtype=int)
        complete_counts = prefix_window_sum(parts.complete.astype(float), first, stop).astype(int)
        sums = {name: prefix_window_sum(values, first, stop) for name, values in (
            ("overnight", parts.overnight_log), ("intraday", parts.intraday_log), ("total", parts.total_log))}
        for i, (key, current) in enumerate(zip(candidate_rows.index, positions)):
            b = bounds[i]
            history_valid = b.complete_calendar and complete_counts[i] == b.trading_days
            valid = history_valid and parts.quote_valid[current]
            row = {"instrument": symbol, "datetime": key[1], "history_start": calendar[first[i]],
                   "history_end": calendar[stop[i] - 1] if stop[i] > first[i] else pd.NaT,
                   "required_days": b.trading_days, "valid_history_days": complete_counts[i],
                   "history_complete": bool(history_valid), "decision_quote_valid": bool(parts.quote_valid[current]),
                   "valid": bool(valid)}
            for name, values in sums.items():
                row[f"{name}_log_return"] = values[i] if valid else np.nan
                row[f"{name}_score"] = np.expm1(values[i]) / (
                    parameters.lookback_months - parameters.skip_months) if valid else np.nan
            row["weakness_risk"] = -row["overnight_score"]
            begin = current - parameters.volatility_days + 1
            volatility_valid = (begin >= 1 and parts.close_return_valid[begin:current + 1].all()
                                and parts.quote_valid[current])
            row["low_volatility_score"] = -float(np.std(
                parts.close_return[begin:current + 1], ddof=1)) if volatility_valid else np.nan
            rows.append(row)
    values = pd.DataFrame(rows).set_index(["instrument", "datetime"]).sort_index()
    names = ("overnight", "intraday", "total", "low_volatility")
    scores = {name: values[f"{name}_score"].dropna().rename("score") for name in names}
    coverage = values.groupby(level="datetime").agg(
        candidates=("valid", "size"), valid_trend=("valid", "sum"), required_days=("required_days", "first"))
    for name in names:
        coverage[f"valid_{name}"] = values[f"{name}_score"].groupby(level="datetime").count()
    return MonthlyTrendResult(values, scores, coverage)
