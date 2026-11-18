"""Past-only portfolio volatility estimates and unlevered account exposure."""
from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class ExposureEstimate:
    annualized_volatility: float
    exposure: float
    valid_history: bool


def volatility_exposure(closes: pd.DataFrame, date: pd.Timestamp, weights: dict[str,float],
                        *, window: int = 60, target: float = .10, maximum: float = .95) -> ExposureEstimate:
    """Equal/risk-weighted close return history through decision close only.

    Missing/nonpositive closes prevent an estimate; cash is the explicit
    conservative fallback. No quote padding or removal of selected stocks.
    """
    if window < 2 or not 0 < target <= 1 or not 0 < maximum <= 1:
        raise ValueError('invalid volatility budget')
    if not weights or any(not np.isfinite(w) or w < 0 for w in weights.values()) or not np.isclose(sum(weights.values()),1.):
        raise ValueError('relative stock weights must sum to one')
    if not closes.index.is_unique or not closes.index.is_monotonic_increasing or date not in closes.index:
        raise ValueError('decision must exist in the ordered calendar')
    history = closes.loc[:date].reindex(columns=list(weights)).tail(window+1)
    values = history.to_numpy()
    if len(history)!=window+1 or not np.isfinite(values).all() or not (values>0).all():
        return ExposureEstimate(float('nan'),0.,False)
    returns = values[1:]/values[:-1]-1
    portfolio = returns @ np.array(list(weights.values()))
    volatility = float(np.std(portfolio,ddof=1)*np.sqrt(252))
    exposure = maximum if volatility < 1e-12 else min(maximum,target/volatility)
    return ExposureEstimate(volatility,exposure,True)
