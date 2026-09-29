"""Period summaries and paired time-block uncertainty for fixed hypotheses."""

from dataclasses import replace

import numpy as np
import pandas as pd

from quantumn.factors.evaluation import FactorEvaluation, summarize_evaluation


def period_masks(daily: pd.DataFrame) -> dict[str, pd.Series]:
    """A yearly label must enter AND exit within that year."""
    masks = {"all": pd.Series(True, index=daily.index)}
    for year in sorted(daily["decision_date"].dt.year.unique()):
        masks[str(year)] = daily["entry_date"].dt.year.eq(year) & daily["exit_date"].dt.year.eq(year)
    return masks


def summarize_periods(result: FactorEvaluation, split: pd.Timestamp) -> pd.DataFrame:
    overall = summarize_evaluation(result, split)
    tables = [overall]
    for period, mask in period_masks(result.by_date).items():
        if period == "all" or not mask.any():
            continue
        daily = result.by_date.loc[mask]
        keys = daily[["decision_date", "horizon"]]
        subset = replace(result, by_date=daily,
                         groups=result.groups.merge(keys, on=["decision_date", "horizon"]))
        table = summarize_evaluation(subset, split).query("period == 'all'").copy()
        table["period"] = period
        tables.append(table)
    return pd.concat(tables, ignore_index=True)


def block_mean_interval(values, block: int = 20, trials: int = 2000, seed: int = 20260929):
    """Moving contiguous blocks preserve serial dependence within each block.

    Return a percentile interval for the mean, not an investment guarantee or
    a correction for all previously researched ideas. Dates carry equal weight.
    """
    values = np.asarray(values, dtype=float)
    values = values[np.isfinite(values)]
    if block < 1 or trials < 100:
        raise ValueError("block must be positive and trials >= 100")
    if len(values) < 2 * block:
        return float(np.mean(values)) if len(values) else np.nan, np.nan, np.nan
    rng = np.random.default_rng(seed)
    blocks = int(np.ceil(len(values) / block))
    means = []
    for _ in range(trials):
        starts = rng.integers(0, len(values) - block + 1, blocks)
        sampled = values[(starts[:, None] + np.arange(block)).ravel()[:len(values)]]
        means.append(sampled.mean())
    low, high = np.quantile(means, [.025, .975])
    return float(values.mean()), float(low), float(high)


def paired_increment(new: FactorEvaluation, control: FactorEvaluation, horizon: int,
                     block: int, trials: int, seed: int,
                     split: pd.Timestamp = pd.Timestamp("2024-01-01")) -> pd.DataFrame:
    left = new.by_date.query("horizon == @horizon").set_index("decision_date")
    right = control.by_date.query("horizon == @horizon").set_index("decision_date")
    daily = left.reset_index()
    masks = period_masks(daily)
    masks["research"] = daily["exit_date"] < split
    masks["evaluation"] = daily["entry_date"] >= split
    rows = []
    for period, mask in masks.items():
        dates = pd.DatetimeIndex(daily.loc[mask, "decision_date"])
        for metric in ("rank_ic", "high_minus_low"):
            difference = left[metric].reindex(dates) - right[metric].reindex(dates)
            values = difference.dropna()
            mean, low, high = block_mean_interval(values, block, trials, seed)
            rows.append({"period": period, "horizon": horizon, "metric": metric,
                         "paired_dates": len(values), "mean_difference": mean,
                         "ci_low": low, "ci_high": high})
    return pd.DataFrame(rows)
