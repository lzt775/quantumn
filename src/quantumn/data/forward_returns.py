"""Build outcome labels after a signal, separate from tradable factor inputs."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
import os
from pathlib import Path

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class EvaluationQuotes:
    calendar: pd.DatetimeIndex
    prices: pd.DataFrame
    qlib_version: str


def read_evaluation_quotes(
    data_dir: Path, symbols: Iterable[str], start: str, end: str,
) -> EvaluationQuotes:
    for directory in ("calendars", "features", "instruments"):
        if not (data_dir / directory).is_dir():
            raise FileNotFoundError(f"Qlib data is missing {directory}: {data_dir}")
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    import qlib
    from qlib.data import D

    qlib.init(provider_uri=str(data_dir), region="cn", kernels=1, logging_level="WARNING")
    calendar = pd.DatetimeIndex(D.calendar(start_time=start, end_time=end, freq="day"))
    # Future quotes are read for the signal-date symbols, even if an instrument
    # later leaves the universe. Future membership must not choose the sample.
    prices = D.features(sorted(set(symbols)), ["$open", "$close", "$volume"],
                        start_time=start, end_time=end, freq="day")
    prices.columns = ["open", "close", "volume"]
    return EvaluationQuotes(calendar, prices, qlib.__version__)


def build_forward_returns(
    scores: pd.Series, quotes: EvaluationQuotes, horizons: Iterable[int],
) -> pd.DataFrame:
    """Entry at next open, exit h trading days later at open; no forward fill.

    Missing/invalid open/close/volume quotes in the window exclude a label from
    statistics, never from the original signal or historical target portfolio.
    """
    horizons = tuple(sorted(set(horizons)))
    if not horizons or any(h < 1 or not isinstance(h, int) for h in horizons):
        raise ValueError("horizons must be positive integers")
    if scores.index.names != ["instrument", "datetime"] or not scores.index.is_unique:
        raise ValueError("scores must have a unique instrument/datetime index")
    if quotes.prices.index.names != ["instrument", "datetime"] or not quotes.prices.index.is_unique:
        raise ValueError("prices must have a unique instrument/datetime index")
    calendar = quotes.calendar
    if not calendar.is_unique or not calendar.is_monotonic_increasing:
        raise ValueError("calendar must be unique and increasing")
    columns = [
        "symbol", "decision_date", "horizon", "score", "entry_date", "exit_date",
        "forward_return", "label_status",
    ]
    if scores.empty:
        return pd.DataFrame(columns=columns)
    decision_dates = pd.DatetimeIndex(scores.index.get_level_values("datetime"))
    positions = calendar.get_indexer(decision_dates)
    if (positions < 0).any():
        raise ValueError(f"decision date is outside the evaluation calendar: {decision_dates[positions < 0][0]}")
    count = len(horizons)
    entries = np.repeat(positions + 1, count)
    exits = entries + np.tile(horizons, len(scores))
    available = exits < len(calendar)
    dates = calendar.to_numpy(dtype="datetime64[ns]")
    entry_dates = np.full(len(entries), np.datetime64("NaT"), dtype="datetime64[ns]")
    exit_dates = entry_dates.copy()
    entry_available = entries < len(calendar)
    entry_dates[entry_available] = dates[entries[entry_available]]
    exit_dates[available] = dates[exits[available]]
    symbols = scores.index.get_level_values("instrument").to_numpy()
    returns = np.full(len(entries), np.nan, dtype=float)
    status = np.full(len(entries), "insufficient_future_calendar", dtype=object)
    status[available] = "incomplete_future_quotes"
    # Prefix sums check complete holding paths in O(1) per label rather than
    # slicing a DataFrame millions of times. Finite/positive rules are unchanged.
    symbol_positions = pd.Series(np.arange(len(scores))).groupby(symbols, sort=False)
    quote_symbols = set(quotes.prices.index.get_level_values("instrument"))
    for symbol, rows in symbol_positions:
        if symbol not in quote_symbols:
            continue
        frame = quotes.prices.xs(symbol, level="instrument").reindex(calendar)
        values = frame[["open", "close", "volume"]].to_numpy(dtype=float)
        bad = (~np.isfinite(values) | (values <= 0)).any(axis=1)
        bad_count = np.r_[0, np.cumsum(bad)]
        slots = (rows.to_numpy()[:, None] * count + np.arange(count)).ravel()
        slots = slots[available[slots]]
        valid = bad_count[exits[slots] + 1] == bad_count[entries[slots]]
        slots = slots[valid]
        returns[slots] = values[exits[slots], 0] / values[entries[slots], 0] - 1
        status[slots] = "valid"
    return pd.DataFrame({
        "symbol": np.repeat(symbols, count),
        "decision_date": np.repeat(decision_dates.to_numpy(), count),
        "horizon": np.tile(horizons, len(scores)), "score": np.repeat(scores.to_numpy(), count),
        "entry_date": entry_dates, "exit_date": exit_dates,
        "forward_return": returns, "label_status": status,
    }, columns=columns)
