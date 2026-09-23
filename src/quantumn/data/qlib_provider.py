"""Local Qlib data adapter with coverage checks."""

from __future__ import annotations

import os
from pathlib import Path

import pandas as pd

from quantumn.config import ResearchConfig
from quantumn.factors.momentum import momentum_expression


class QlibMarketData:
    def __init__(self, config: ResearchConfig):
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

    def decision_scores(self, decision_dates: list[pd.Timestamp]) -> pd.Series:
        fields = [momentum_expression(self.config.lookback_days), "$close", "$volume"]
        frame = self._data.features(
            self._data.instruments(self.config.universe),
            fields,
            start_time=self.config.start.isoformat(),
            end_time=self.config.end.isoformat(),
            freq="day",
        )
        frame.columns = ["score", "close", "volume"]
        frame = frame.loc[frame.index.get_level_values("datetime").isin(decision_dates)]
        frame = frame.loc[(frame["close"] > 0) & (frame["volume"] > 0)]
        scores = frame["score"].replace([float("inf"), float("-inf")], float("nan")).dropna()
        scores.name = "score"
        return scores.sort_index()

    def check_benchmark(self) -> None:
        benchmark = self._data.features(
            [self.config.benchmark],
            ["$close"],
            start_time=self.config.start.isoformat(),
            end_time=self.config.end.isoformat(),
            freq="day",
        )
        if benchmark.empty or benchmark.iloc[:, 0].dropna().empty:
            raise ValueError(f"benchmark {self.config.benchmark} is missing from the data")
