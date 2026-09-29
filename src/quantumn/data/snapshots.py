"""Save factor inputs at decision dates for reproducible debugging."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

import pandas as pd

from quantumn.data.health import valid_candidate_mask
from quantumn.factors.base import FactorSpec


def write_factor_snapshot(
    output_dir: Path, features: pd.DataFrame, decision_dates: Iterable[pd.Timestamp], factor: FactorSpec,
) -> Path | None:
    if not factor.components:
        return None
    dates = features.index.get_level_values("datetime")
    snapshot = features.loc[dates.isin(list(decision_dates))].copy()
    # Invalid rows are retained so a missing input can be traced after exclusion.
    snapshot["valid_candidate"] = valid_candidate_mask(snapshot, factor)
    path = output_dir / "factor_values.csv"
    snapshot.to_csv(path, index_label=["symbol", "asof_date"], encoding="utf-8-sig")
    return path
