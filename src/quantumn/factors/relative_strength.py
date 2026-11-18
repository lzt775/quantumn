"""Market-adjusted trend and risk components; no outcomes or portfolio rules."""
from dataclasses import dataclass

import numpy as np
import pandas as pd

from quantumn.data.return_components import split_price_returns
from quantumn.data.calendar_windows import validate_calendar


@dataclass(frozen=True)
class RelativeStrengthParameters:
    formation_days: int = 126
    skip_days: int = 20
    volatility_days: int = 20
    jump_days: int = 5
    extreme_return: float = .50

    def __post_init__(self):
        if (type(self.formation_days) is not int or self.formation_days < 20
                or type(self.skip_days) is not int or self.skip_days < 0
                or not 1 <= self.jump_days < self.formation_days or self.volatility_days < 2
                or not 0 < self.extreme_return < 1):
            raise ValueError("invalid relative strength parameters")


@dataclass(frozen=True)
class RelativeStrengthResult:
    values: pd.DataFrame
    scores: pd.DataFrame
    coverage: pd.DataFrame


def calculate_relative_strength(prices: pd.DataFrame, calendar: pd.DatetimeIndex,
                                candidates: pd.DataFrame, benchmark_close: pd.Series,
                                parameters: RelativeStrengthParameters = RelativeStrengthParameters()) -> RelativeStrengthResult:
    """Estimate beta in past formation window; retain alpha in adjusted returns.

    Subtracting an in-window fitted intercept would force mean residuals to zero.
    Thus a = stock_return - beta * market_return, explicitly retaining alpha.
    This is a single-market proxy, not a replication of an FF3/FF5 residual model.
    """
    validate_calendar(calendar)
    for frame in (prices, candidates):
        if frame.index.names != ["instrument", "datetime"] or not frame.index.is_unique:
            raise ValueError("unique instrument/datetime keys are required")
    market_close = benchmark_close.reindex(calendar).to_numpy(dtype=float)
    prior = np.r_[np.nan, market_close[:-1]]
    with np.errstate(divide="ignore", invalid="ignore"):
        market_return = market_close / prior - 1
    market_valid = np.isfinite(market_return) & (market_close > 0) & (prior > 0)
    rows = []
    for symbol, selected in candidates.groupby(level="instrument", sort=True):
        bars = prices.xs(symbol).reindex(calendar)
        parts = split_price_returns(bars)
        for key in selected.index:
            position = calendar.get_indexer([key[1]])[0]
            if position < 0:
                raise ValueError("decision is outside calendar")
            stop = position - parameters.skip_days + 1
            first = stop - parameters.formation_days
            in_range = first >= 1 and stop > first
            count = int(parts.complete[first:stop].sum()) if in_range else 0
            extreme = int((np.abs(parts.close_return[first:stop]) > parameters.extreme_return).sum()) if in_range else 0
            valid = (in_range and count == parameters.formation_days and not extreme
                     and market_valid[first:stop].all() and parts.quote_valid[position])
            row = {"instrument": symbol, "datetime": key[1], "formation_start": calendar[first] if in_range else pd.NaT,
                   "formation_end": calendar[stop-1] if in_range else pd.NaT, "formation_count": count,
                   "extreme_return_days": extreme, "valid_formation": bool(valid),
                   "beta": np.nan, "alpha_mean": np.nan, "residual_volatility": np.nan,
                   "jump_share": np.nan, "market_adjusted_strength": np.nan, "smooth_strength": np.nan,
                   "stable_strength": np.nan, "price_trend": np.nan, "low_residual_risk": np.nan,
                   "low_volatility": np.nan}
            if valid:
                r = parts.close_return[first:stop]
                m = market_return[first:stop]
                m_center = m - m.mean()
                market_var = np.dot(m_center, m_center)
                if market_var > 1e-12:
                    beta = float(np.dot(r-r.mean(), m_center) / market_var)
                    adjusted = r - beta * m
                    volatility = float(np.std(adjusted, ddof=1))
                    absolute = float(np.abs(adjusted).sum())
                    if volatility > 1e-8 and absolute > 1e-12:
                        strength = float(adjusted.sum() / (np.sqrt(len(r)) * volatility))
                        jumps = float(np.partition(np.abs(adjusted), -parameters.jump_days)[-parameters.jump_days:].sum() / absolute)
                        row.update(beta=beta, alpha_mean=float(adjusted.mean()), residual_volatility=volatility,
                                   jump_share=jumps, market_adjusted_strength=strength,
                                   smooth_strength=strength * (1-jumps),
                                   price_trend=float(np.expm1(np.log1p(r).sum())),
                                   low_residual_risk=-volatility)
            begin = position - parameters.volatility_days + 1
            if begin >= 1 and parts.close_return_valid[begin:position+1].all() and parts.quote_valid[position]:
                row["low_volatility"] = -float(np.std(parts.close_return[begin:position+1], ddof=1))
            rows.append(row)
    values = pd.DataFrame(rows).set_index(["instrument", "datetime"]).sort_index()
    # Rank composites use only available historical inputs at each decision.
    native = values[["market_adjusted_strength", "low_residual_risk"]].dropna()
    ranks = native.groupby(level="datetime").rank(method="average", pct=True)
    values.loc[ranks.index, "stable_strength"] = .5 * (ranks.market_adjusted_strength + ranks.low_residual_risk)
    names = ("market_adjusted_strength", "smooth_strength", "stable_strength", "price_trend", "low_volatility", "low_residual_risk")
    scores = values[list(names)].dropna()
    coverage = values.groupby(level="datetime").agg(candidates=("valid_formation", "size"),
        complete_formation=("valid_formation", "sum"), extreme_flagged=("extreme_return_days", lambda x: int(x.gt(0).sum())))
    coverage["shared_scores"] = scores.groupby(level="datetime").size()
    return RelativeStrengthResult(values, scores, coverage)
