"""A factor describes its Qlib inputs without owning portfolio or backtest rules."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class FactorSpec:
    name: str
    window: int
    score_expression: str
    history_expression: str
    history_field: str
    history_kind: Literal["positive_price", "complete_count"]

    def valid_history(self, values: pd.Series) -> pd.Series:
        numeric = pd.to_numeric(values, errors="coerce")
        finite = pd.Series(np.isfinite(numeric), index=values.index)
        if self.history_kind == "positive_price":
            return finite & (numeric > 0)
        return finite & (numeric >= self.window)
