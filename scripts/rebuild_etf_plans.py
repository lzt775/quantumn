"""Reconstruct the first two paper sessions from archived rules and dated exchange bars."""
from datetime import datetime, timezone
import json

import numpy as np
import pandas as pd

from quantumn.strategies.etf_allocation import weights
from quantumn.strategies.etf_forward_v1 import CODES, LOT, close_location_scores, weekly_direction
from rebuild_etf_inputs import ROOT, SNAPSHOT, multiplier, read_snapshot
from track_etf_forward import FIRST, publish, settle


def main():
    frames = read_snapshot()
    closes = pd.DataFrame({c: q.close for c, q in frames.items()}).dropna()
    levels = pd.DataFrame({c: (closes[c] * 1000).round() * multiplier(closes.index, c) for c in CODES})
    trend = levels.pct_change(20, fill_method=None)
    scores = close_location_scores(frames)
    calendar = (ROOT / "qlib_data/cn_data_2026-11-16/calendars/day_future.txt").read_text().split()
    subsequent = dict(zip(calendar, calendar[1:]))
    weeks = [day for day in trend.dropna().loc["2025-05-16":].index
             if pd.Period(day, "W-FRI") != pd.Period(subsequent[day], "W-FRI")]
    hold = weekly_direction(trend.loc[weeks], .02)
    folder = ROOT / "outputs/etf_rebuilt/plans"
    folder.mkdir(exist_ok=True, parents=True)
    accounts = {}
    for day in closes.loc[FIRST:].index:
        opening = np.array([frames[c].at[day, "open"] for c in CODES])
        price = closes.loc[day].to_numpy()
        for key in ("daily_binary", "weekly_binary", "weekly_hold"):
            prev = accounts.get(key, {})
            pending = prev.get("plan") or {}
            if pending and pending["execute_on"] != day:
                raise ValueError("Missing session between signal and execution")
            cash, shares, fill = settle(prev.get("cash", 100_000.), np.array(prev.get("shares", [0, 0, 0])),
                                        np.array(pending.get("request_shares", [0, 0, 0])), opening)
            equity = cash + shares @ price
            plan = None
            if day == FIRST or day in weeks or key == "daily_binary":
                signal = day if key == "daily_binary" else max(d for d in weeks if d <= day)
                state = hold.loc[signal] if key == "weekly_hold" else trend.loc[signal].gt(0).astype(float)
                target = weights("A", state.to_numpy(), scores.loc[signal, list(CODES)].rank().to_numpy(), .10)
                ideal = np.maximum(1, np.floor(target * equity / price / LOT)).astype(int) * LOT
                orders = np.where(abs(shares * price / equity - target) < .05, 0, ideal - shares)
                plan = dict(signal_date=signal, execute_on=subsequent[day], target_weight=target.tolist(),
                            state=state.to_dict(), request_shares=orders.tolist())
            accounts[key] = dict(cash=cash, shares=shares.tolist(), fill=fill, equity=equity, plan=plan)
        record = dict(date=day, provenance="reconstructed", codes=list(CODES), accounts=accounts,
                      sources=str(SNAPSHOT / "sources.json"))
        path = folder / (day + ".json")
        if path.is_file():
            saved = json.loads(path.read_bytes())
            if any(saved[k] != v for k, v in record.items()):
                raise ValueError(f"Rebuilt plan differs from {path}")
        else:
            publish(path, dict(record, generated_at=datetime.now(timezone.utc).isoformat()))
        print(path)


if __name__ == "__main__":
    main()
