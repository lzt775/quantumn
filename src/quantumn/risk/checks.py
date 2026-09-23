"""Checks shared by research targets and future execution adapters."""

from __future__ import annotations

import math

from quantumn.portfolio.weights import TargetPortfolio


def validate_target(target: TargetPortfolio, max_single_weight: float, top_n: int) -> None:
    if len(target.weights) != top_n:
        raise ValueError("target has an unexpected number of stocks")
    values = [*target.weights.values(), target.cash_weight]
    if not all(math.isfinite(value) and value >= 0 for value in values):
        raise ValueError("target contains a negative or non-finite weight")
    if any(weight > max_single_weight + 1e-12 for weight in target.weights.values()):
        raise ValueError("target breaches the single-stock weight cap")
    if not math.isclose(sum(values), 1.0, rel_tol=0, abs_tol=1e-10):
        raise ValueError("stock and cash weights must sum to one")
