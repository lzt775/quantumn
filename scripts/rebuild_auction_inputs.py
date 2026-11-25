"""Rebuild auction research inputs from saved SSE daily and Sina five-minute responses."""
import json

import numpy as np
import pandas as pd

from etf_rebuilt_account import run_daily
from rebuild_etf_inputs import multiplier, read_snapshot
from track_etf_forward import CODES, FIELDS
from quantumn.strategies.etf_allocation import weights
from quantumn.strategies.etf_forward_v1 import close_location_scores


def load_inputs(folder, end, anchor):
    frozen = read_snapshot()
    frames = {}
    for code in CODES:
        payload = json.loads((folder / f"{code}.json").read_bytes())
        if payload["code"] != code:
            raise ValueError(f"Wrong SSE symbol for {code}")
        daily = pd.DataFrame(payload["kline"], columns=["date", "open", "high", "low", "close", "shares", "amount_cny"])
        daily["date"] = pd.to_datetime(daily.date.astype(str), format="%Y%m%d").dt.strftime("%Y-%m-%d")
        daily = daily.set_index("date", verify_integrity=True).sort_index().loc[:end].apply(pd.to_numeric)
        if daily.index[-1] != end or not np.isfinite(daily).all().all():
            raise ValueError(f"Incomplete daily data for {code}")
        reference = frozen[code].loc[:end, FIELDS]
        np.testing.assert_allclose(daily.loc[reference.index, FIELDS], reference, rtol=0, atol=1e-6)
        frames[code] = daily
    days = frames["588170"].index
    for code in CODES:
        frames[code] = frames[code].loc[days]
    closing = pd.DataFrame({c: q.close for c, q in frames.items()})
    opening = pd.DataFrame({c: q.open for c, q in frames.items()})
    mult = pd.DataFrame({c: multiplier(days, c) for c in CODES})
    trend = ((closing * 1000).round() * mult).pct_change(20).gt(0)
    ranks = close_location_scores(frames).rank(axis=1)
    ledger, _, _ = run_daily("baseline", opening, closing,
                             lambda _, i, core: weights("A", trend.iloc[i].to_numpy(), ranks.iloc[i].to_numpy(), core))
    bars = json.loads((folder / "minute.json").read_bytes())
    if pd.Index([row["day"] for row in bars]).has_duplicates:
        raise ValueError("Duplicate minute timestamps")
    return frames, frames["588170"].shares, mult, ledger.set_index("date").loc[anchor], bars
