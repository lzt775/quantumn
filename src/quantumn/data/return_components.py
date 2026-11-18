"""Daily price-return components with one explicit adjustment basis."""

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class ReturnComponents:
    overnight_log: np.ndarray
    intraday_log: np.ndarray
    total_log: np.ndarray
    complete: np.ndarray
    close_return: np.ndarray
    close_return_valid: np.ndarray
    quote_valid: np.ndarray


def split_price_returns(bars: pd.DataFrame) -> ReturnComponents:
    """Bars must first be aligned to the trading calendar; no fill or date skipping."""
    values = bars[["open", "close", "volume"]].to_numpy(dtype=np.float64)
    quote_valid = (np.isfinite(values) & (values > 0)).all(axis=1)
    op, close, volume = values.T
    prior = np.r_[np.nan, close[:-1]]
    prior_valid = np.isfinite(prior) & (prior > 0)
    complete = quote_valid & prior_valid
    close_valid = prior_valid & np.isfinite(close) & (close > 0)
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        night = np.where(complete, np.log(op / prior), np.nan)
        day = np.where(complete, np.log(close / op), np.nan)
        total = np.where(complete, np.log(close / prior), np.nan)
        returns = np.where(close_valid, close / prior - 1, np.nan)
    return ReturnComponents(night, day, total, complete, returns, close_valid, quote_valid)
