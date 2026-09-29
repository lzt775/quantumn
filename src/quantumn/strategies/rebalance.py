"""Choose decision days and their next-day execution dates."""

from __future__ import annotations

import pandas as pd


def _validate_calendar(calendar: pd.DatetimeIndex) -> None:
    if len(calendar) < 2:
        raise ValueError("at least two trading days are required")
    if not calendar.is_monotonic_increasing or calendar.has_duplicates:
        raise ValueError("calendar must contain unique, ascending trading days")


def monthly_decisions(calendar: pd.DatetimeIndex) -> dict[pd.Timestamp, pd.Timestamp]:
    """Decide on the first sample day and each later month-end close."""
    _validate_calendar(calendar)
    return {
        calendar[index]: calendar[index + 1]
        for index in range(len(calendar) - 1)
        if index == 0 or calendar[index].month != calendar[index + 1].month
    }


def decision_schedule(calendar: pd.DatetimeIndex, frequency: str) -> dict[pd.Timestamp, pd.Timestamp]:
    """Sample signals independently of formulas; execution always follows them."""
    _validate_calendar(calendar)
    if frequency == "monthly":
        return monthly_decisions(calendar)
    if frequency not in {"daily", "every_5"}:
        raise ValueError(f"unsupported decision frequency: {frequency}")
    step = 1 if frequency == "daily" else 5
    return {calendar[i]: calendar[i + 1] for i in range(0, len(calendar) - 1, step)}
