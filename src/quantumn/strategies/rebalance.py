"""Choose decision days and their next-day execution dates."""

from __future__ import annotations

import pandas as pd


def monthly_decisions(calendar: pd.DatetimeIndex) -> dict[pd.Timestamp, pd.Timestamp]:
    """Decide on the first sample day and each later month-end close."""
    if len(calendar) < 2:
        raise ValueError("at least two trading days are required")
    if not calendar.is_monotonic_increasing or calendar.has_duplicates:
        raise ValueError("calendar must contain unique, ascending trading days")
    return {
        calendar[index]: calendar[index + 1]
        for index in range(len(calendar) - 1)
        if index == 0 or calendar[index].month != calendar[index + 1].month
    }
