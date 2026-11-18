"""Read explicit-symbol history while keeping signal-date membership point in time."""

from dataclasses import dataclass
import os
from pathlib import Path

import pandas as pd

from quantumn.data.calendar_windows import month_end_dates


@dataclass(frozen=True)
class QuoteHistory:
    calendar: pd.DatetimeIndex
    prices: pd.DataFrame
    candidates: pd.DataFrame
    decisions: pd.DatetimeIndex
    qlib_version: str
    last_data_date: pd.Timestamp
    universe_quotes: pd.DataFrame | None = None


def read_monthly_history(data_dir: Path, universe: str, start, end,
                         lookback_months: int, *, include_initial: bool = False) -> QuoteHistory:
    for directory in ("calendars", "features", "instruments"):
        if not (data_dir / directory).is_dir():
            raise FileNotFoundError(f"Qlib data is missing {directory}: {data_dir}")
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    import qlib
    from qlib.data import D

    qlib.init(provider_uri=str(data_dir), region="cn", kernels=1, logging_level="WARNING")
    full = pd.DatetimeIndex(D.calendar(freq="day"))
    if pd.Timestamp(end) > full[-1]:
        raise ValueError("requested quotes exceed the data calendar")
    decisions = month_end_dates(full, start, end)
    if include_initial:
        initial = full[(full >= pd.Timestamp(start)) & (full <= pd.Timestamp(end))][0]
        decisions = decisions.union(pd.DatetimeIndex([initial])).sort_values()
    if decisions.empty:
        raise ValueError("the requested period has no confirmed month-end trading dates")
    # Membership only selects each decision's candidates, never its older price history.
    candidates = D.features(D.instruments(universe), ["$open", "$close", "$volume"],
                            start_time=start, end_time=end, freq="day")
    candidates.columns = ["open", "close", "volume"]
    universe_quotes = candidates.copy()
    candidates = candidates.loc[candidates.index.get_level_values("datetime").isin(decisions)].sort_index()
    symbols = sorted(candidates.index.get_level_values("instrument").unique())
    if not symbols:
        raise ValueError("no historical universe members at decision dates")
    first_month = decisions[0].to_period("M") - (lookback_months - 1)
    first_position = int(full.searchsorted(first_month.start_time)) - 1
    if first_position < 0:
        raise ValueError("calendar does not cover the required prior close")
    history_calendar = full[(full >= full[first_position]) & (full <= pd.Timestamp(end))]
    names = ["open", "high", "low", "close", "volume", "factor", "adjclose", "change"]
    prices = D.features(symbols, [f"${n}" for n in names], start_time=history_calendar[0],
                        end_time=end, freq="day").astype(float)
    prices.columns = names
    return QuoteHistory(history_calendar, prices.sort_index(), candidates, decisions,
                        qlib.__version__, full[-1], universe_quotes)
