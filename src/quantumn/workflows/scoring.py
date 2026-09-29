"""Prepare and save signals without requiring a portfolio backtest."""

from dataclasses import asdict
import json
from pathlib import Path

import pandas as pd

from quantumn.config import ResearchConfig
from quantumn.data.health import inspect_market_data
from quantumn.data.qlib_provider import QlibMarketData
from quantumn.data.snapshots import write_factor_snapshot
from quantumn.data.scored_market import ScoredMarket
from quantumn.factors.factory import make_factor
from quantumn.strategies.rebalance import decision_schedule


def prepare(config: ResearchConfig, frequency: str = "daily") -> ScoredMarket:
    factor = make_factor(config.factor_name, config.lookback_days)
    market = QlibMarketData(config, factor)
    calendar = market.calendar()
    dates = list(decision_schedule(calendar, frequency))
    features = market.universe_features()
    return ScoredMarket(config, factor, calendar, features, market.benchmark_prices(),
                        market.decision_scores(dates, features), market.qlib_version,
                        market.last_data_date, frequency)


def restrict_candidates(data: ScoredMarket, candidate_index: pd.MultiIndex | None):
    """Filter only signal-date membership; never choose candidates by outcomes."""
    if candidate_index is None:
        return data.scores, data.features
    if candidate_index.names != ["instrument", "datetime"] or not candidate_index.is_unique:
        raise ValueError("candidate keys must be unique instrument/datetime pairs")
    scores = data.scores.loc[data.scores.index.isin(candidate_index)]
    features = data.features.copy()
    features["native_score"] = features["score"]
    features.loc[~features.index.isin(candidate_index), "score"] = float("nan")
    return scores, features


def save(data: ScoredMarket, output_dir: Path, candidate_index: pd.MultiIndex | None = None) -> dict:
    scores, features = restrict_candidates(data, candidate_index)
    decisions = decision_schedule(data.calendar, data.score_frequency)
    health = inspect_market_data(data.calendar, decisions, features, data.benchmark,
                                top_n=data.config.top_n, factor=data.factor,
                                benchmark_symbol=data.config.benchmark)
    output_dir.mkdir(parents=True, exist_ok=False)
    health.write(output_dir)
    if health.has_errors:
        raise ValueError(f"signal data health failed: {output_dir / 'data_health.md'}")
    for filename, signal in (("scores.csv", scores), ("native_scores.csv", data.scores)):
        signal.rename("score").reset_index().rename(
            columns={"instrument": "symbol", "datetime": "asof_date"}
        ).to_csv(output_dir / filename, index=False)
    write_factor_snapshot(output_dir, features, decisions, data.factor)
    summary = {"kind": "signals_only", "config": data.config.to_manifest(),
               "metadata": {"factor_spec": asdict(data.factor), "qlib_version": data.qlib_version,
                            "last_data_date": str(data.last_data_date.date()),
                            "score_frequency": data.score_frequency,
                            "candidate_policy": "signal-date intersection" if candidate_index is not None else "native"},
               "decision_count": len(decisions), "score_count": len(scores), "data_health": health.summary()}
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary
