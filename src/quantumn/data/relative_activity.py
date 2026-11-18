"""Unit-independent activity relative to strictly earlier observations."""
import numpy as np
import pandas as pd


def relative_log_activity(values: pd.Series, window: int = 20) -> pd.Series:
    """log(current / prior geometric mean); no missing-value padding.

    Values are observed volume, not buy orders or free-float turnover. Constant
    changes in measurement units cancel; changing adjustment factors may not.
    """
    if type(window) is not int or window < 2:
        raise ValueError('activity window must be an integer >=2')
    numeric = pd.to_numeric(values, errors='coerce').astype(float)
    valid = np.isfinite(numeric) & numeric.gt(0)
    logs = np.log(numeric.where(valid))
    return logs - logs.shift(1).rolling(window, min_periods=window).mean()
