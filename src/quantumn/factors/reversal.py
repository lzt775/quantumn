"""Fixed short-term reversal hypotheses, independent of execution rules."""

from dataclasses import dataclass

from quantumn.factors.base import FactorFeature, FactorSpec
from quantumn.factors.expressions import complete_history_expression, valid_price_volume_expression
from quantumn.factors.low_volatility import daily_return_expression


@dataclass(frozen=True)
class ReversalParameters:
    return_window: int
    volume_window: int = 20

    def __post_init__(self) -> None:
        if self.return_window < 2 or self.volume_window < 2:
            raise ValueError("return and volume windows must be >= 2")


def make_short_term_reversal(window: int) -> FactorSpec:
    parameters = ReversalParameters(window)
    returns = daily_return_expression()
    # N returns require N+1 consecutive closing prices. Volume validity avoids
    # treating a zero-volume bar as a tradable observation.
    history = parameters.return_window + 1
    return FactorSpec(
        name="short_term_reversal", window=window,
        score_expression=f"0-Mean({returns},{window})",
        history_expression=complete_history_expression(valid_price_volume_expression(), history),
        history_field="valid_price_volume_count", history_kind="complete_count", history_min_count=history,
        components=(FactorFeature("previous_close", "Ref($close,1)"),
                    FactorFeature("daily_return", returns)),
    )


def make_volume_weighted_reversal(window: int) -> FactorSpec:
    parameters = ReversalParameters(window)
    returns = daily_return_expression()
    volume_mean = f"Mean($volume,{parameters.volume_window})"
    relative_volume = f"($volume/{volume_mean})"
    weighted_return = f"{returns}*{relative_volume}"
    history = max(window + 1, window + parameters.volume_window - 1)
    return FactorSpec(
        name="volume_weighted_reversal", window=window,
        score_expression=f"0-Mean({weighted_return},{window})",
        history_expression=complete_history_expression(valid_price_volume_expression(), history),
        history_field="valid_price_volume_count", history_kind="complete_count", history_min_count=history,
        components=(FactorFeature("previous_close", "Ref($close,1)"),
                    FactorFeature("daily_return", returns), FactorFeature("volume_mean", volume_mean),
                    FactorFeature("relative_volume", relative_volume),
                    FactorFeature("weighted_return", weighted_return)),
    )
