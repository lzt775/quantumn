"""Reusable Qlib expressions for input validity and complete rolling history."""

from __future__ import annotations


def positive_finite_expression(field: str) -> str:
    """Qlib has no IsFinite operator; self-division excludes zero and infinity."""
    return f"(({field}>0)&(({field}/{field})==1))"


def valid_price_volume_expression() -> str:
    """Return-based signals need positive, finite close prices and volume."""
    return f"({positive_finite_expression('$close')}&{positive_finite_expression('$volume')})"


def valid_ohlcv_expression() -> str:
    """Daily OHLCV must be finite, positive, and inside a consistent price range."""
    fields = ("$open", "$high", "$low", "$close", "$volume")
    valid_fields = "&".join(positive_finite_expression(field) for field in fields)
    geometry = "($high>=Greater($open,$close))&($low<=Less($open,$close))&($high>=$low)"
    return f"({valid_fields}&{geometry})"


def complete_history_expression(validity: str, window: int) -> str:
    """Count valid observations, including invalid/missing days as zero."""
    if window < 1:
        raise ValueError("history window must be positive")
    return f"Sum(If({validity},1,0),{window})"
