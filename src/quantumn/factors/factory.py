"""Build factor specifications from a small explicit registry."""

from __future__ import annotations

from collections.abc import Callable

from quantumn.factors.base import FactorSpec
from quantumn.factors.low_volatility import (
    complete_return_count_expression,
    low_volatility_expression,
)
from quantumn.factors.momentum import momentum_expression


def _momentum(window: int) -> FactorSpec:
    return FactorSpec(
        name="momentum", window=window,
        score_expression=momentum_expression(window),
        history_expression=f"Ref($close, {window})",
        history_field="lookback_close", history_kind="positive_price",
    )


def _low_volatility(window: int) -> FactorSpec:
    return FactorSpec(
        name="low_volatility", window=window,
        score_expression=low_volatility_expression(window),
        history_expression=complete_return_count_expression(window),
        history_field="return_count", history_kind="complete_count",
    )


_FACTORIES: dict[str, Callable[[int], FactorSpec]] = {
    "momentum": _momentum,
    "low_volatility": _low_volatility,
}

_FACTOR_INFO = {
    "momentum": {
        "label": "价格动量",
        "description": "过去 N 个交易日涨幅越大，评分越高。",
        "default_window": 20,
    },
    "low_volatility": {
        "label": "低波动",
        "description": "过去 N 个日收益率的波动越小，评分越高。",
        "default_window": 20,
    },
}


def available_factors() -> list[dict]:
    """Public catalogue shared by configuration, API, and the user interface."""
    return [{"name": name, **_FACTOR_INFO[name]} for name in _FACTORIES]


def make_factor(name: str, window: int) -> FactorSpec:
    if name not in _FACTORIES:
        raise ValueError(f"unknown factor {name!r}; choose from {', '.join(sorted(_FACTORIES))}")
    return _FACTORIES[name](window)
