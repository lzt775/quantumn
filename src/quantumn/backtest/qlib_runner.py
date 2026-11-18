"""Connect the project's target-weight rule to Qlib's daily simulator."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
from qlib.backtest import backtest
from qlib.backtest.executor import SimulatorExecutor
from qlib.contrib.strategy import WeightStrategyBase

from quantumn.config import ResearchConfig
from quantumn.backtest.exchange import ValidQuoteExchange
from quantumn.portfolio.weights import ranked_equal_weights
from quantumn.portfolio.weights import TargetPortfolio


class RankedWeightStrategy(WeightStrategyBase):
    """Qlib requests yesterday's sparse signal before today's trade."""

    def __init__(self, *, top_n: int, **kwargs):
        super().__init__(**kwargs)
        self.top_n = top_n

    def generate_target_weight_position(self, score, current, trade_start_time, trade_end_time):
        if isinstance(score, pd.DataFrame):
            score = score.iloc[:, 0]
        # Qlib applies risk_degree to these stock-only weights when creating orders.
        return ranked_equal_weights(score, self.top_n)


class ScheduledWeightStrategy(WeightStrategyBase):
    """Execute validated account weights on their prescribed next-day dates."""

    def __init__(self, *, targets: list[TargetPortfolio], **kwargs):
        super().__init__(risk_degree=1., **kwargs)
        self.weights_by_date = {}
        for target in targets:
            if target.effective_date <= target.decision_date or target.effective_date in self.weights_by_date:
                raise ValueError('invalid or duplicate target execution date')
            values = list(target.weights.values()) + [target.cash_weight]
            if any(not pd.notna(v) or v < 0 or v > 1 for v in values):
                raise ValueError('target weights must be finite long-only fractions')
            if abs(sum(values)-1.) > 1e-8:
                raise ValueError('stock and cash weights must sum to one')
            self.weights_by_date[pd.Timestamp(target.effective_date)] = dict(target.weights)

    def generate_target_weight_position(self, score, current, trade_start_time, trade_end_time):
        date = pd.Timestamp(trade_start_time).normalize()
        if date not in self.weights_by_date:
            raise ValueError(f'no prescribed target on signal execution date {date}')
        return dict(self.weights_by_date[date])


@dataclass
class BacktestResult:
    daily: pd.DataFrame
    positions: dict
    indicator: object


def run_qlib_backtest(
    config: ResearchConfig,
    scores: pd.Series,
    first_decision_date: pd.Timestamp,
    first_trade_date: pd.Timestamp,
    *, targets: list[TargetPortfolio] | None = None,
) -> BacktestResult:
    strategy = (RankedWeightStrategy(signal=scores, top_n=config.top_n, risk_degree=config.invested_fraction)
                if targets is None else ScheduledWeightStrategy(signal=scores, targets=targets))
    executor = SimulatorExecutor(time_per_step="day", generate_portfolio_metrics=True, verbose=False)
    exchange_kwargs = {
        "freq": "day", "codes": config.universe, "deal_price": config.deal_price,
        "open_cost": config.buy_cost, "close_cost": config.sell_cost, "min_cost": config.min_cost,
        "impact_cost": config.impact_cost, "limit_threshold": config.limit_threshold,
        "trade_unit": config.trade_unit,
    }
    if config.missing_execution_price_policy == "skip_missing":
        # Membership determines signals, not availability of quotes for a
        # position already bought. Departed constituents must remain sellable.
        exchange_kwargs["codes"] = sorted(set(scores.index.get_level_values("instrument")))
        exchange_kwargs = {"exchange": ValidQuoteExchange(
            start_time=first_decision_date, end_time=config.end.isoformat(), **exchange_kwargs)}
    portfolios, indicators = backtest(
        # Include the first decision day so Qlib can shift one day back for
        # the first execution day.
        start_time=first_decision_date,
        end_time=config.end.isoformat(),
        strategy=strategy,
        executor=executor,
        benchmark=config.benchmark,
        account=config.initial_cash,
        exchange_kwargs=exchange_kwargs,
    )
    daily, positions = portfolios["1day"]
    _, indicator = indicators["1day"]
    # The decision-only day is needed by Qlib's one-day signal shift, but it
    # must not add an uninvested day to the strategy/benchmark comparison.
    daily = daily.loc[daily.index >= first_trade_date]
    positions = {date: position for date, position in positions.items() if date >= first_trade_date}
    if daily.empty:
        raise ValueError("Qlib returned an empty backtest report")
    return BacktestResult(daily=daily, positions=positions, indicator=indicator)
