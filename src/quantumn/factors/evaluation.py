"""Cross-sectional diagnostics, independent of factor formulas and backtests."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class FactorEvaluation:
    observations: pd.DataFrame
    by_date: pd.DataFrame
    groups: pd.DataFrame
    group_count: int


def evaluate_factor(labels: pd.DataFrame, group_count: int = 5, min_pairs: int = 20) -> FactorEvaluation:
    if group_count < 2 or min_pairs < 2:
        raise ValueError("group_count and min_pairs must be >= 2")
    if labels.duplicated(["symbol", "decision_date", "horizon"]).any():
        raise ValueError("duplicate symbol/date/horizon observations")
    observations = labels.reset_index(drop=True).copy()
    observations["score"] = pd.to_numeric(observations["score"], errors="coerce")
    observations["forward_return"] = pd.to_numeric(observations["forward_return"], errors="coerce")
    observations["group"] = pd.Series(pd.NA, index=observations.index, dtype="Int64")
    daily, group_rows = [], []
    for (date, horizon), frame in observations.groupby(["decision_date", "horizon"], sort=True):
        valid_score = np.isfinite(frame["score"])
        score = frame.loc[valid_score, "score"]
        # Assign groups using all valid signal-date scores BEFORE excluding
        # unavailable future labels. Average ranks keep equal scores together.
        ranks = score.rank(method="average")
        groups = np.floor((ranks - 0.5) / len(score) * group_count).astype(int) + 1
        observations.loc[groups.index, "group"] = groups
        paired = frame.loc[valid_score & np.isfinite(frame["forward_return"])
                           & frame["label_status"].eq("valid")]
        rank_ic = np.nan
        if len(paired) >= min_pairs and paired["score"].nunique() > 1 and paired["forward_return"].nunique() > 1:
            rank_ic = float(paired["score"].rank(method="average").corr(
                paired["forward_return"].rank(method="average")))
        means = {}
        for group in range(1, group_count + 1):
            members = paired.loc[groups.reindex(paired.index).eq(group)]
            means[group] = float(members["forward_return"].mean()) if len(members) else np.nan
            group_rows.append({
                "decision_date": date, "horizon": horizon, "group": group,
                "count": len(members), "mean_return": means[group],
            })
        daily.append({
            "decision_date": date, "horizon": horizon,
            "entry_date": frame["entry_date"].iloc[0], "exit_date": frame["exit_date"].iloc[0],
            "score_count": len(score), "paired_count": len(paired),
            "missing_labels": int((valid_score & ~frame.index.isin(paired.index)).sum()),
            "rank_ic": rank_ic, "high_minus_low": means[group_count] - means[1],
        })
    return FactorEvaluation(observations, pd.DataFrame(daily), pd.DataFrame(group_rows), group_count)


def summarize_evaluation(result: FactorEvaluation, evaluation_start: pd.Timestamp) -> pd.DataFrame:
    """Equal-weight decision dates; half-year labels stay within their period."""
    daily = result.by_date
    masks = {
        "all": pd.Series(True, index=daily.index),
        "research": daily["exit_date"] < evaluation_start,
        "evaluation": daily["entry_date"] >= evaluation_start,
    }
    rows = []
    for period, mask in masks.items():
        for horizon, frame in daily.loc[mask].groupby("horizon", sort=True):
            valid_ic = frame["rank_ic"].dropna()
            spread = frame["high_minus_low"].dropna()
            rows.append({
                "period": period, "horizon": int(horizon), "decision_dates": len(frame),
                "paired_count": int(frame["paired_count"].sum()),
                "label_coverage": float(frame["paired_count"].sum() / frame["score_count"].sum())
                if frame["score_count"].sum() else np.nan,
                "ic_dates": len(valid_ic), "mean_rank_ic": float(valid_ic.mean()),
                "positive_ic_fraction": float((valid_ic > 0).mean()) if len(valid_ic) else np.nan,
                "spread_dates": len(spread), "mean_high_minus_low": float(spread.mean()),
                **{
                    f"group_{group}_mean_return": float(result.groups.loc[
                        result.groups["decision_date"].isin(frame["decision_date"])
                        & result.groups["horizon"].eq(horizon) & result.groups["group"].eq(group),
                        "mean_return",
                    ].mean())
                    for group in range(1, result.group_count + 1)
                },
            })
    return pd.DataFrame(rows)
