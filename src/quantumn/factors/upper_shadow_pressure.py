"""Continuously volume-weighted upper shadows using only past daily bars."""

from __future__ import annotations

from dataclasses import dataclass

from quantumn.factors.base import FactorFeature, FactorSpec
from quantumn.factors.expressions import complete_history_expression, valid_ohlcv_expression


@dataclass(frozen=True)
class UpperShadowPressureParameters:
    """Keep the score window separate from the volume reference window."""

    pressure_window: int = 5
    volume_window: int = 20

    def __post_init__(self) -> None:
        if self.pressure_window < 2 or self.volume_window < 2:
            raise ValueError("pressure_window and volume_window must be >= 2")

    @property
    def required_history_days(self) -> int:
        return self.pressure_window + self.volume_window - 1


def make_upper_shadow_pressure(window: int) -> FactorSpec:
    parameters = UpperShadowPressureParameters(pressure_window=window)
    volume_mean = f"Mean($volume,{parameters.volume_window})"
    shadow = "(($high-Greater($open,$close))/($high-$low+1e-12))"
    # Below-average volume still carries information. Including today's volume
    # in the reference mean bounds this positive ratio by volume_window.
    relative_volume = f"($volume/{volume_mean})"
    daily_pressure = f"{shadow}*{relative_volume}"
    history_days = parameters.required_history_days
    return FactorSpec(
        name="upper_shadow_pressure", window=window,
        score_expression=f"0-Mean({daily_pressure},{window})",
        history_expression=complete_history_expression(valid_ohlcv_expression(), history_days),
        history_field="valid_bar_count", history_kind="complete_count",
        history_min_count=history_days, version="2",
        components=(
            FactorFeature("high", "$high"),
            FactorFeature("low", "$low"),
            FactorFeature("volume_mean", volume_mean),
            FactorFeature("upper_shadow_ratio", shadow),
            FactorFeature("relative_volume", relative_volume),
            FactorFeature("daily_pressure", daily_pressure),
        ),
    )
