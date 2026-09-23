"""A simple price momentum expression evaluated at the decision close."""


def momentum_expression(lookback_days: int) -> str:
    if lookback_days < 2:
        raise ValueError("lookback_days must be >= 2")
    return f"$close / Ref($close, {lookback_days}) - 1"
