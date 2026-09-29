"""Immutable prepared research inputs shared by workflows and audits."""

from dataclasses import dataclass

import pandas as pd

from quantumn.config import ResearchConfig
from quantumn.factors.base import FactorSpec


@dataclass(frozen=True)
class ScoredMarket:
    config: ResearchConfig
    factor: FactorSpec
    calendar: pd.DatetimeIndex
    features: pd.DataFrame
    benchmark: pd.Series
    scores: pd.Series
    qlib_version: str
    last_data_date: pd.Timestamp
    score_frequency: str
