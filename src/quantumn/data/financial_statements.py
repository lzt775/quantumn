"""Point-in-time selection and cash-flow reconciliation for reported statements."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal


@dataclass(frozen=True)
class Statement:
    symbol: str
    period_end: date
    published_on: date
    available_on: date
    version_rank: int
    operating_cash_flow: Decimal
    net_profit: Decimal
    assets: Decimal
    comparative_cash_flow: Decimal
    comparative_net_profit: Decimal
    comparative_assets: Decimal

    def __post_init__(self) -> None:
        if not self.period_end < self.published_on < self.available_on:
            raise ValueError("expected period end, disclosure date, then availability date")
        if self.version_rank < 1:
            raise ValueError("version_rank must be positive")


def statement_as_of(
    statements: Iterable[Statement], symbol: str, period_end: date, score_date: date,
) -> Statement | None:
    """Select the newest version already available on the scoring date."""
    candidates = [
        item for item in statements
        if item.symbol == symbol and item.period_end == period_end and item.available_on <= score_date
    ]
    if not candidates:
        return None
    selected = max(candidates, key=lambda item: (item.published_on, item.version_rank))
    for item in candidates:
        if (item.published_on, item.version_rank) == (selected.published_on, selected.version_rank):
            if item != selected:
                raise ValueError(f"conflicting filing versions for {symbol} {period_end}")
    return selected


@dataclass(frozen=True)
class QuarterTTM:
    available_on: date
    cash_flow_restated_by: Decimal
    net_profit_restated_by: Decimal
    assets_restated_by: Decimal
    operating_cash_flow: Decimal | None
    net_profit: Decimal | None
    assets: Decimal

    @property
    def cash_profit_gap_ratio(self) -> Decimal | None:
        if self.operating_cash_flow is None or self.net_profit is None:
            return None
        return (self.operating_cash_flow - self.net_profit) / self.assets


def reconcile_quarter_ttm(current: Statement, annual: Statement, prior: Statement) -> QuarterTTM:
    """Bridge the latest quarter YTD to TTM if published comparatives agree."""
    period = current.period_end
    if (period.month, period.day) not in {(3, 31), (6, 30), (9, 30)}:
        raise ValueError("current must be a non-year-end quarter")
    if (
        {current.symbol, annual.symbol, prior.symbol} != {current.symbol}
        or annual.period_end != date(period.year - 1, 12, 31)
        or prior.period_end != period.replace(year=period.year - 1)
    ):
        raise ValueError("TTM requires the same issuer, prior year-end, and prior-year same quarter")
    if current.assets <= 0:
        raise ValueError("current period assets must be positive")

    cash_diff = current.comparative_cash_flow - prior.operating_cash_flow
    profit_diff = current.comparative_net_profit - prior.net_profit
    assets_diff = current.comparative_assets - annual.assets
    cash_ttm = profit_ttm = None
    if cash_diff == profit_diff == assets_diff == 0:
        cash_ttm = annual.operating_cash_flow + current.operating_cash_flow - prior.operating_cash_flow
        profit_ttm = annual.net_profit + current.net_profit - prior.net_profit
    return QuarterTTM(
        available_on=max(item.available_on for item in (current, annual, prior)),
        cash_flow_restated_by=cash_diff,
        net_profit_restated_by=profit_diff,
        assets_restated_by=assets_diff,
        operating_cash_flow=cash_ttm,
        net_profit=profit_ttm,
        assets=current.assets,
    )
