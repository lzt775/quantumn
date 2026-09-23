"""Pure functions for ranking signals and constructing target holdings."""

from __future__ import annotations

from dataclasses import dataclass
import math

import pandas as pd


@dataclass(frozen=True)
class TargetPortfolio:
    decision_date: pd.Timestamp
    effective_date: pd.Timestamp
    weights: dict[str, float]
    cash_weight: float


def ranked_equal_weights(scores: pd.Series, top_n: int) -> dict[str, float]:
    """Return stock weights normalized to sum to one, with stable ties."""
    if top_n < 1:
        raise ValueError("top_n must be positive")
    clean = []
    for symbol, score in scores.items():
        try:
            value = float(score)
        except (TypeError, ValueError):
            continue
        if math.isfinite(value):
            clean.append((str(symbol), value))
    if len(clean) < top_n:
        raise ValueError(f"need {top_n} valid scores, found {len(clean)}")
    selected = sorted(clean, key=lambda item: (-item[1], item[0]))[:top_n]
    return {symbol: 1.0 / top_n for symbol, _ in selected}


def make_target(
    decision_date: pd.Timestamp,
    effective_date: pd.Timestamp,
    scores: pd.Series,
    top_n: int,
    invested_fraction: float,
) -> TargetPortfolio:
    if effective_date <= decision_date:
        raise ValueError("execution must occur after the decision date")
    weights = ranked_equal_weights(scores, top_n)
    return TargetPortfolio(
        decision_date=decision_date,
        effective_date=effective_date,
        weights={symbol: weight * invested_fraction for symbol, weight in weights.items()},
        cash_weight=1.0 - invested_fraction,
    )
