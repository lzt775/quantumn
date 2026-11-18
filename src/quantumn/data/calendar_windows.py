"""Trading dates for complete calendar-month windows, independent of factors."""

from dataclasses import dataclass

import numpy as np
import pandas as pd


def validate_calendar(calendar: pd.DatetimeIndex) -> None:
    if len(calendar) < 2 or calendar.has_duplicates or not calendar.is_monotonic_increasing:
        raise ValueError("calendar must contain at least two unique ascending trading dates")


def month_end_dates(calendar: pd.DatetimeIndex, start, end) -> pd.DatetimeIndex:
    """A next-month trading date confirms the end; don't invent partial month ends."""
    validate_calendar(calendar)
    months = calendar.to_period("M")
    dates = calendar[:-1][months[:-1] != months[1:]]
    return dates[(dates >= pd.Timestamp(start)) & (dates <= pd.Timestamp(end))]


@dataclass(frozen=True)
class MonthWindow:
    start: pd.Timestamp
    end: pd.Timestamp
    first_position: int
    stop_position: int
    complete_calendar: bool

    @property
    def trading_days(self) -> int:
        return self.stop_position - self.first_position


def calendar_month_window(calendar: pd.DatetimeIndex, decision, lookback_months: int,
                          skip_months: int = 1) -> MonthWindow:
    """At decision month M include M-(lookback-1) through M-skip, inclusive."""
    if not isinstance(lookback_months, int) or not isinstance(skip_months, int):
        raise ValueError("month windows must be integers")
    if lookback_months < 2 or not 1 <= skip_months < lookback_months:
        raise ValueError("require lookback_months >= 2 and 1 <= skip_months < lookback_months")
    month = pd.Timestamp(decision).to_period("M")
    first_month, last_month = month - (lookback_months - 1), month - skip_months
    first = int(calendar.searchsorted(first_month.start_time, side="left"))
    stop = int(calendar.searchsorted(last_month.end_time, side="right"))
    complete = (first > 0 and stop > first and stop < len(calendar)
                and calendar[first].to_period("M") == first_month
                and calendar[stop - 1].to_period("M") == last_month
                and calendar[stop].to_period("M") > last_month)
    return MonthWindow(first_month.start_time, last_month.end_time, first, stop, bool(complete))


def prefix_window_sum(values: np.ndarray, first: np.ndarray, stop: np.ndarray) -> np.ndarray:
    """O(1) interval sums after one O(T) prefix pass; missingness is checked separately."""
    prefix = np.r_[0., np.cumsum(np.where(np.isfinite(values), values, 0.), dtype=np.float64)]
    return prefix[stop] - prefix[first]
