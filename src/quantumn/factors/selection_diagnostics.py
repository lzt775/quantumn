"""Inspect concentrated targets on already-saved future labels."""

import numpy as np
import pandas as pd


def selection_by_date(observations: pd.DataFrame, targets: pd.DataFrame, horizon: int = 5) -> pd.DataFrame:
    stocks = targets.loc[targets["symbol"].ne("CASH"), ["symbol", "decision_date"]]
    if stocks.duplicated(["symbol", "decision_date"]).any():
        raise ValueError("duplicate target keys")
    frame = observations.loc[observations["horizon"].eq(horizon)
                             & observations["decision_date"].isin(stocks["decision_date"])].copy()
    frame = frame.merge(stocks.assign(selected=True), on=["symbol", "decision_date"], how="left", validate="one_to_one")
    rows = []
    for date, group in frame.groupby("decision_date"):
        valid = group["label_status"].eq("valid") & np.isfinite(group["forward_return"])
        selected = group["selected"].eq(True)
        highest = group["group"].eq(group["group"].max())
        rows.append({"decision_date": date, "entry_date": group["entry_date"].iloc[0],
                     "exit_date": group["exit_date"].iloc[0],
                     "target_count": int(selected.sum()), "valid_target_count": int((selected & valid).sum()),
                     "top10_return": float(group.loc[selected & valid, "forward_return"].mean()),
                     "highest_group_return": float(group.loc[highest & valid, "forward_return"].mean()),
                     "universe_mean_return": float(group.loc[valid, "forward_return"].mean())})
    return pd.DataFrame(rows)
