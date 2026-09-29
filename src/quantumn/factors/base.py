"""A factor describes its Qlib inputs without owning portfolio or backtest rules."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class FactorFeature:
    """One named expression requested from the data provider."""

    name: str
    expression: str


@dataclass(frozen=True)
class FactorSpec:
    name: str
    window: int
    score_expression: str
    history_expression: str
    history_field: str
    history_kind: Literal["positive_price", "complete_count"]
    history_min_count: int | None = None
    components: tuple[FactorFeature, ...] = ()
    version: str = "1"

    @property
    def required_history_days(self) -> int:
        """Nested rolling expressions can need more history than the score window."""
        return self.history_min_count if self.history_min_count is not None else self.window

    @property
    def query_features(self) -> tuple[FactorFeature, ...]:
        return (
            FactorFeature(self.history_field, self.history_expression),
            FactorFeature("score", self.score_expression),
            *self.components,
        )

    def valid_history(self, values: pd.Series) -> pd.Series:
        numeric = pd.to_numeric(values, errors="coerce")
        finite = pd.Series(np.isfinite(numeric), index=values.index)
        if self.history_kind == "positive_price":
            return finite & (numeric > 0)
        return finite & (numeric >= self.required_history_days)
