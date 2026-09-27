"""Local Qlib data adapter with coverage checks."""

from __future__ import annotations

import os
from pathlib import Path

import pandas as pd

from quantumn.config import ResearchConfig
from quantumn.data.health import valid_candidate_mask
from quantumn.factors.base import FactorSpec


class QlibMarketData:
    def __init__(self, config: ResearchConfig, factor: FactorSpec):
        for directory in ("calendars", "features", "instruments"):
            if not (config.data_dir / directory).is_dir():
                raise FileNotFoundError(f"Qlib data is missing {directory}: {config.data_dir}")
        os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
        import qlib
        from qlib.data import D

        qlib.init(provider_uri=str(config.data_dir), region="cn", kernels=1, logging_level="WARNING")
        self._data = D
        self.qlib_version = qlib.__version__
        self.config = config
        self.factor = factor
        full_calendar = pd.DatetimeIndex(D.calendar(freq="day"))
        self.last_data_date = full_calendar[-1]
        if pd.Timestamp(config.end) > self.last_data_date:
            raise ValueError(f"requested end {config.end} exceeds the last data date {self.last_data_date.date()}")

    def calendar(self) -> pd.DatetimeIndex:
        dates = self._data.calendar(
            start_time=self.config.start.isoformat(),
            end_time=self.config.end.isoformat(),
            freq="day",
        )
        calendar = pd.DatetimeIndex(dates)
        if len(calendar) < 2:
            raise ValueError("the requested period has fewer than two trading days")
        return calendar

    def universe_features(self) -> pd.DataFrame:
        fields = [
            "$open", "$close", "$volume",
            self.factor.history_expression, self.factor.score_expression,
        ]
        frame = self._data.features(
            self._data.instruments(self.config.universe),
            fields,
            start_time=self.config.start.isoformat(),
            end_time=self.config.end.isoformat(),
            freq="day",
        )
        frame.columns = ["open", "close", "volume", self.factor.history_field, "score"]
        return frame

    def decision_scores(self, decision_dates: list[pd.Timestamp], frame: pd.DataFrame) -> pd.Series:
        frame = frame.loc[frame.index.get_level_values("datetime").isin(decision_dates)]
        scores = frame.loc[valid_candidate_mask(frame, self.factor), "score"]
        scores.name = "score"
        return scores.sort_index()

    def benchmark_prices(self) -> pd.Series:
        frame = self._data.features(
            [self.config.benchmark],
            ["$close"],
            start_time=self.config.start.isoformat(),
            end_time=self.config.end.isoformat(),
            freq="day",
        )
        if frame.empty:
            return pd.Series(dtype=float, name="close")
        return frame.iloc[:, 0].droplevel("instrument").rename("close")
