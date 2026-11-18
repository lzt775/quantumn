"""Build matched target schedules and describe accounts on identical dates."""

from dataclasses import asdict
from typing import Mapping

import numpy as np
import pandas as pd

from quantumn.backtest.report import calculate_metrics
from quantumn.portfolio.weights import TargetPortfolio, make_target
from quantumn.risk.checks import validate_target


def equal_weight_schedule(
    scores: pd.Series,
    decisions: Mapping[pd.Timestamp, pd.Timestamp],
    *,
    top_n: int | None,
    invested_fraction: float,
    max_single_weight: float,
) -> list[TargetPortfolio]:
    """Use the whole eligible pool when top_n is None; labels are not inputs."""
    if scores.index.names != ["instrument", "datetime"] or not scores.index.is_unique:
        raise ValueError("scores must have unique instrument/datetime keys")
    if not np.isfinite(scores.to_numpy(dtype=float)).all():
        raise ValueError("common scores must already be eligible and finite")
    if set(scores.index.get_level_values("datetime")) != set(decisions):
        raise ValueError("scores must cover exactly the scheduled decisions")
    targets = []
    for decision, execution in decisions.items():
        today = scores.xs(decision, level="datetime")
        count = len(today) if top_n is None else top_n
        target = make_target(decision, execution, today, count, invested_fraction)
        validate_target(target, max_single_weight, count)
        targets.append(target)
    return targets


def summarize_matched_accounts(
    accounts: Mapping[str, pd.DataFrame], initial_cash: float, *, pool_key: str,
    additional_periods: Mapping[str, tuple[str, str]] | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Compound net returns on matched calendars and start each yearly window at one."""
    if pool_key not in accounts or "index" in accounts:
        raise ValueError("accounts require the pool and exclude the synthetic index key")
    reference = accounts[pool_key]
    if reference.empty or not reference.index.is_unique or not reference.index.is_monotonic_increasing:
        raise ValueError("expected an ordered nonempty simulation calendar")
    for name, daily in accounts.items():
        if not daily.index.equals(reference.index) or not np.allclose(daily.bench, reference.bench, rtol=0, atol=1e-12):
            raise ValueError(f"calendar or benchmark changed for {name}")
        if not np.isfinite(daily[["return", "cost", "account", "bench", "cost_amount", "cash", "turnover"]].to_numpy()).all():
            raise ValueError(f"nonfinite account data for {name}")
        if (daily.account <= 0).any() or not np.allclose(
            (1 + daily["return"] - daily.cost).cumprod(), daily.account / initial_cash,
            rtol=1e-9, atol=1e-9,
        ):
            raise ValueError(f"net returns do not reconcile to account values for {name}")

    index = pd.DataFrame(index=reference.index).assign(
        **{"return": reference.bench, "bench": reference.bench, "cost": 0., "cost_amount": 0.,
           "turnover": 0., "cash": np.nan, "account": (1 + reference.bench).cumprod() * initial_cash},
    )
    rows, curves = [], []
    for strategy, daily in {**accounts, "index": index}.items():
        net = daily["return"] - daily.cost
        equity = (1 + net).cumprod()
        peaks = equity.cummax().clip(lower=1.)
        cash_weight = daily.cash / daily.account
        curves.append(pd.DataFrame({"strategy": strategy, "net_return": net, "equity": equity,
                                    "drawdown": equity / peaks - 1., "cash_weight": cash_weight,
                                    "fee_amount": daily.cost_amount, "turnover": daily.turnover}))
        windows = {"all": daily}
        windows.update({str(year): frame for year, frame in daily.groupby(daily.index.year)})
        for label, (start, end) in (additional_periods or {}).items():
            if label in windows:
                raise ValueError(f"duplicate period label {label}")
            windows[label] = daily.loc[start:end]
        for period, frame in windows.items():
            if frame.empty:
                continue
            values = asdict(calculate_metrics(frame))
            rows.append({"strategy": strategy, "period": period, **values,
                         "first_date": frame.index[0].date().isoformat(),
                         "last_date": frame.index[-1].date().isoformat(),
                         "net_excess_vs_index": values["total_return"] - values["benchmark_return"],
                         "mean_cash_weight": cash_weight.loc[frame.index].mean()})
    metrics = pd.DataFrame(rows)
    pool_returns = metrics.loc[metrics.strategy.eq(pool_key)].set_index("period").total_return
    metrics["net_excess_vs_pool"] = metrics.total_return - metrics.period.map(pool_returns)
    # The index is a quote series and generates no orders or fees.
    metrics.loc[metrics.strategy.eq("index"), ["total_turnover", "total_cost"]] = np.nan
    return metrics, pd.concat(curves).rename_axis("date").reset_index()
