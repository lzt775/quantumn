"""Explain saved simulation costs without changing scores or outcomes."""

import numpy as np
import pandas as pd


def fee_breakdown(trades: pd.DataFrame, buy_cost: float, sell_cost: float, min_cost: float) -> dict:
    """Qlib saves negative sell values; fees use the absolute traded value."""
    if not trades["side"].isin(["buy", "sell"]).all():
        raise ValueError("unknown trade side")
    values = trades["trade_value"].abs()
    rates = trades["side"].map({"buy": buy_cost, "sell": sell_cost})
    base = np.maximum(values * rates, min_cost)
    residual = trades["cost"] - base
    if (residual < -1e-6).any():
        raise ValueError("recorded cost is lower than the configured commission floor")
    return {"filled_trades": len(trades), "buy_value": float(values[trades["side"].eq("buy")].sum()),
            "sell_value": float(values[trades["side"].eq("sell")].sum()),
            "total_traded_value": float(values.sum()), "total_cost": float(trades["cost"].sum()),
            "base_commission_with_floor": float(base.sum()),
            "impact_residual": float(residual.sum())}


def saved_path_returns(daily: pd.DataFrame) -> dict:
    """Gross compounding on a saved path is distinct from a new zero-fee replay."""
    gross = (1 + daily["return"]).prod() - 1
    net = (1 + daily["return"] - daily["cost"]).prod() - 1
    return {"saved_path_gross_return": float(gross), "saved_path_net_return": float(net),
            "saved_path_fee_gap": float(gross - net)}
