"""Conditional ranking diagnostics and fixed-group filtering, not fitted trading scores."""

import numpy as np
import pandas as pd

from quantumn.factors.evaluation import FactorEvaluation


def conditional_rank_ic(scores: pd.DataFrame, labels: pd.DataFrame, signal: str,
                        controls: tuple[str, ...], horizon: int, min_pairs: int = 20) -> pd.DataFrame:
    """Residual correlation of ranks; outcome residuals are for association testing only."""
    if signal in controls or not controls:
        raise ValueError("controls must be nonempty and exclude the signal")
    inputs = scores.reset_index().rename(columns={"instrument": "symbol", "datetime": "decision_date"})
    frame = labels.loc[labels.horizon.eq(horizon)].merge(
        inputs[["symbol", "decision_date", signal, *controls]],
        on=["symbol", "decision_date"], how="left", validate="one_to_one")
    rows = []
    for date, daily in frame.groupby("decision_date", sort=True):
        selected = daily.loc[daily.label_status.eq("valid"), [signal, *controls, "forward_return"]]
        selected = selected.replace([np.inf, -np.inf], np.nan).dropna()
        value = np.nan
        if len(selected) >= min_pairs:
            ranks = selected.rank(method="average")
            ranks = ranks - ranks.mean()
            x = np.column_stack([np.ones(len(ranks)), ranks[list(controls)].to_numpy()])
            a, b = ranks[signal].to_numpy(), ranks.forward_return.to_numpy()
            a = a - x @ np.linalg.lstsq(x, a, rcond=None)[0]
            b = b - x @ np.linalg.lstsq(x, b, rcond=None)[0]
            if np.linalg.norm(a) > 1e-8 and np.linalg.norm(b) > 1e-8:
                value = float(np.corrcoef(a, b)[0, 1])
        rows.append({"decision_date": date, "horizon": horizon, "paired_count": len(selected),
                     "rank_ic": value, "entry_date": daily.entry_date.iloc[0],
                     "exit_date": daily.exit_date.iloc[0]})
    return pd.DataFrame(rows)


def weak_group_diagnostics(result: FactorEvaluation, horizon: int) -> pd.DataFrame:
    """Groups are assigned before missing-label exclusion; no replacement members."""
    rows = []
    for date, frame in result.observations.loc[result.observations.horizon.eq(horizon)].groupby("decision_date"):
        paired = frame.loc[frame.label_status.eq("valid") & np.isfinite(frame.forward_return)]
        weak, kept = paired.loc[paired.group.eq(1)], paired.loc[paired.group.gt(1)]
        pool_return, weak_return, kept_return = (float(x.forward_return.mean()) for x in (paired, weak, kept))
        rows.append({"decision_date": date, "horizon": horizon, "entry_date": frame.entry_date.iloc[0],
                     "exit_date": frame.exit_date.iloc[0], "weak_planned": int(frame.group.eq(1).sum()),
                     "weak_valid": len(weak), "kept_planned": int(frame.group.gt(1).sum()),
                     "kept_valid": len(kept), "pool_return": pool_return, "weak_return": weak_return,
                     "kept_return": kept_return, "weak_minus_pool": weak_return - pool_return,
                     "kept_minus_pool": kept_return - pool_return})
    return pd.DataFrame(rows)
