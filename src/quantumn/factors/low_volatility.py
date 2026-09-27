"""Prefer stocks with smaller daily return variation over a fixed window."""


def daily_return_expression() -> str:
    return "($close/Ref($close,1)-1)"


def low_volatility_expression(window: int) -> str:
    if window < 2:
        raise ValueError("window must be >= 2")
    # Qlib 0.9.7 does not parse unary minus on an operator expression.
    return f"0-Std({daily_return_expression()},{window})"


def complete_return_count_expression(window: int) -> str:
    if window < 2:
        raise ValueError("window must be >= 2")
    return f"Count({daily_return_expression()},{window})"
