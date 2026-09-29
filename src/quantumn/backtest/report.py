"""Convert Qlib's simulation results into auditable research artifacts."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path

import pandas as pd

from quantumn.backtest.qlib_runner import BacktestResult
from quantumn.config import ResearchConfig
from quantumn.data.health import DataHealthReport
from quantumn.portfolio.weights import TargetPortfolio


@dataclass(frozen=True)
class PeriodMetrics:
    trading_days: int
    total_return: float
    benchmark_return: float
    annualized_return: float
    max_drawdown: float
    total_turnover: float
    total_cost: float


def calculate_metrics(daily: pd.DataFrame) -> PeriodMetrics:
    if daily.empty:
        raise ValueError("cannot calculate metrics for an empty period")
    net = daily["return"].fillna(0.0) - daily["cost"].fillna(0.0)
    bench = daily["bench"].fillna(0.0)
    if (net <= -1).any() or (bench <= -1).any():
        raise ValueError("a daily return is outside the compounding range")
    equity = (1.0 + net).cumprod()
    peak = pd.concat([pd.Series([1.0]), equity.reset_index(drop=True)]).cummax().iloc[1:].to_numpy()
    drawdown = equity.to_numpy() / peak - 1.0
    total = float(equity.iloc[-1] - 1.0)
    return PeriodMetrics(
        trading_days=len(daily),
        total_return=total,
        benchmark_return=float((1.0 + bench).prod() - 1.0),
        annualized_return=float(equity.iloc[-1] ** (252.0 / len(daily)) - 1.0),
        max_drawdown=float(drawdown.min()),
        total_turnover=float(daily["turnover"].fillna(0.0).sum()),
        total_cost=float(daily["cost_amount"].fillna(0.0).sum()),
    )


def extract_trades(indicator: object, targets: list[TargetPortfolio]) -> pd.DataFrame:
    decision_by_trade_date = {target.effective_date: target.decision_date for target in targets}
    rows = []
    for trade_date, order_indicator in indicator.order_indicator_his.items():
        # Qlib 0.9.7's SingleData.to_series passes its custom Index to pandas;
        # pandas 3 rejects it. to_dict avoids the incompatible conversion.
        metrics = {name: values.to_dict() for name, values in order_indicator.data.items()}
        for symbol, amount in metrics.get("deal_amount", {}).items():
            if pd.isna(amount) or amount == 0:
                continue
            decision_date = decision_by_trade_date.get(pd.Timestamp(trade_date))
            if decision_date is None:
                raise ValueError(f"unexpected trade outside rebalance dates: {trade_date}")
            direction = metrics["trade_dir"].get(symbol)
            rows.append(
                {
                    "decision_date": decision_date.date().isoformat(),
                    "trade_date": pd.Timestamp(trade_date).date().isoformat(),
                    "symbol": symbol,
                    "side": "buy" if int(direction) == 1 else "sell",
                    "requested_amount": float(metrics["amount"].get(symbol, 0.0)),
                    "filled_amount": abs(float(amount)),
                    "simulated_price": float(metrics["trade_price"].get(symbol, 0.0)),
                    "trade_value": float(metrics["trade_value"].get(symbol, 0.0)),
                    "cost": float(metrics["trade_cost"].get(symbol, 0.0)),
                }
            )
    columns = [
        "decision_date", "trade_date", "symbol", "side", "requested_amount",
        "filled_amount", "simulated_price", "trade_value", "cost",
    ]
    return pd.DataFrame(rows, columns=columns).sort_values(["trade_date", "symbol"]).reset_index(drop=True)


def extract_holdings(positions: dict) -> pd.DataFrame:
    rows = []
    for trade_date, position in positions.items():
        weights = position.get_stock_weight_dict(only_stock=False)
        account_value = position.calculate_value()
        for symbol in sorted(position.get_stock_list()):
            amount = float(position.get_stock_amount(symbol))
            price = float(position.get_stock_price(symbol))
            rows.append(
                {
                    "date": pd.Timestamp(trade_date).date().isoformat(),
                    "symbol": symbol,
                    "amount": amount,
                    "simulated_price": price,
                    "market_value": amount * price,
                    "weight": float(weights[symbol]),
                }
            )
        rows.append(
            {
                "date": pd.Timestamp(trade_date).date().isoformat(),
                "symbol": "CASH",
                "amount": float(position.get_cash(include_settle=True)),
                "simulated_price": 1.0,
                "market_value": float(position.get_cash(include_settle=True)),
                "weight": float(position.get_cash(include_settle=True) / account_value),
            }
        )
    return pd.DataFrame(rows)


def write_report(
    output_dir: Path,
    config: ResearchConfig,
    scores: pd.Series,
    targets: list[TargetPortfolio],
    result: BacktestResult,
    metadata: dict,
    health: DataHealthReport,
) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    score_table = scores.rename("score").reset_index().rename(
        columns={"instrument": "symbol", "datetime": "asof_date"}
    )
    score_table.to_csv(output_dir / "scores.csv", index=False)

    target_rows = []
    for target in targets:
        daily_scores = scores.xs(target.decision_date, level="datetime")
        for rank, (symbol, weight) in enumerate(target.weights.items(), start=1):
            target_rows.append(
                {
                    "decision_date": target.decision_date.date().isoformat(),
                    "effective_date": target.effective_date.date().isoformat(),
                    "rank": rank,
                    "symbol": symbol,
                    "score": float(daily_scores[symbol]),
                    "target_weight": weight,
                }
            )
        target_rows.append(
            {
                "decision_date": target.decision_date.date().isoformat(),
                "effective_date": target.effective_date.date().isoformat(),
                "rank": 0,
                "symbol": "CASH",
                "score": None,
                "target_weight": target.cash_weight,
            }
        )
    pd.DataFrame(target_rows).to_csv(output_dir / "targets.csv", index=False)

    daily = result.daily.copy()
    # Qlib's total_cost is cumulative cash spent on fees, not a daily fee.
    daily["cost_amount"] = daily["total_cost"].diff().fillna(daily["total_cost"])
    daily["net_return"] = daily["return"].fillna(0.0) - daily["cost"].fillna(0.0)
    daily["net_equity_index"] = (1.0 + daily["net_return"]).cumprod()
    daily.to_csv(output_dir / "daily.csv")
    trades = extract_trades(result.indicator, targets)
    trades.to_csv(output_dir / "trades.csv", index=False)
    extract_holdings(result.positions).to_csv(output_dir / "holdings.csv", index=False)

    evaluation_start = pd.Timestamp(config.evaluation_start)
    periods = {
        "all": calculate_metrics(daily),
    }
    for name, mask in (("research", daily.index < evaluation_start),
                       ("evaluation", daily.index >= evaluation_start)):
        if mask.any():
            periods[name] = calculate_metrics(daily.loc[mask])
    health_summary = health.summary()
    summary = {
        "metadata": metadata,
        "config": config.to_manifest(),
        "decision_count": len(targets),
        "filled_trade_count": len(trades),
        "data_health": health_summary,
        "periods": {name: vars(metrics) for name, metrics in periods.items()},
    }
    (output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    lines = [
        f"# {config.name} 回测报告",
        "",
        f"数据版本：{config.data_release}；代码提交：{metadata['git_commit']}"
        f"（{'有未提交修改' if metadata['git_dirty'] else '工作区干净'}）；配置 SHA256：{config.config_hash}。",
        f"因子：{config.factor_name}（窗口 {config.lookback_days} 个交易日）；股票池：{config.universe}；基准：{config.benchmark}；调仓频率：{config.rebalance}；信号在收盘后计算，次交易日按模拟开盘价执行。",
        f"研究段：{config.start} 至 {config.evaluation_start} 前；检验段：{config.evaluation_start} 至 {config.end}。",
        f"数据体检：关键错误 {health_summary['error_count']} 项、其他异常 "
        f"{health_summary['warning_count']} 项；明细见 [data_health.md](data_health.md) 和 `data_health.csv`。",
        "",
        "| 时段 | 交易日 | 净收益 | 基准收益 | 年化收益 | 最大回撤 | 换手率合计 | 模拟费用 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, metrics in periods.items():
        lines.append(
            f"| {name} | {metrics.trading_days} | {metrics.total_return:.2%} | "
            f"{metrics.benchmark_return:.2%} | {metrics.annualized_return:.2%} | "
            f"{metrics.max_drawdown:.2%} | {metrics.total_turnover:.2f} | {metrics.total_cost:,.2f} |"
        )
    lines += [
        "",
        f"目标持仓次数：{len(targets)}；实际模拟成交：{len(trades)} 笔。",
        "",
        "本报告使用示例费用和统一涨跌停阈值；不同股票及日期的真实交易限制、实际成交价格和银河证券费用需要另行核对。",
        f"缺失执行行情策略：{config.missing_execution_price_policy}；skip_missing 允许模拟器跳过无法成交的订单，异常保留在体检报告中。",
        "逐日净值、股票评分、目标持仓、实际模拟成交和每日持仓见同目录 CSV。",
    ]
    (output_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary
