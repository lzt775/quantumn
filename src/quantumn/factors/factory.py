"""Build factor specifications from a small explicit registry."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from quantumn.factors.base import FactorSpec
from quantumn.factors.low_volatility import (
    complete_return_count_expression,
    low_volatility_expression,
)
from quantumn.factors.momentum import momentum_expression
from quantumn.factors.reversal import make_short_term_reversal, make_volume_weighted_reversal
from quantumn.factors.upper_shadow_pressure import make_upper_shadow_pressure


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


@dataclass(frozen=True)
class FactorDefinition:
    """The catalogue and builder share one registration to avoid drift."""

    label: str
    description: str
    default_window: int
    build: Callable[[int], FactorSpec]


_REGISTRY: dict[str, FactorDefinition] = {
    "momentum": FactorDefinition("价格动量", "过去 N 个交易日涨幅越大，评分越高。", 20, _momentum),
    "low_volatility": FactorDefinition("低波动", "过去 N 个日收益率的波动越小，评分越高。", 20, _low_volatility),
    "short_term_reversal": FactorDefinition(
        "普通短期反转", "最近 N 个日收益率均值取负；作为量价冲击反转的对照。", 5, make_short_term_reversal,
    ),
    "volume_weighted_reversal": FactorDefinition(
        "量价冲击反转", "最近 N 日收益乘以相对 20 日均量的成交量后取均值的负数；预测作用需检验。",
        5, make_volume_weighted_reversal,
    ),
    "upper_shadow_pressure": FactorDefinition(
        "量能加权上影线压力",
        "过去 N 日上影线比例乘以相对成交量后取均值的负数；参照固定 20 日均量，缩量也保留权重。评分越高表示压力越小，零分不代表买入信号。",
        5, make_upper_shadow_pressure,
    ),
}


def available_factors() -> list[dict]:
    """Public catalogue shared by configuration, API, and the user interface."""
    return [
        {"name": name, "label": item.label, "description": item.description,
         "default_window": item.default_window}
        for name, item in _REGISTRY.items()
    ]


def make_factor(name: str, window: int) -> FactorSpec:
    if name not in _REGISTRY:
        raise ValueError(f"unknown factor {name!r}; choose from {', '.join(sorted(_REGISTRY))}")
    return _REGISTRY[name].build(window)
