"""Run one reproducible daily research experiment."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
import subprocess
from uuid import uuid4

import pandas as pd

from quantumn.backtest.qlib_runner import run_qlib_backtest
from quantumn.backtest.report import write_report
from quantumn.config import load_config
from quantumn.data.health import inspect_execution_prices, inspect_market_data
from quantumn.data.qlib_provider import QlibMarketData
from quantumn.factors.factory import make_factor
from quantumn.portfolio.weights import make_target
from quantumn.risk.checks import validate_target
from quantumn.strategies.rebalance import monthly_decisions


def run(config_path: Path, overrides: dict | None = None) -> tuple[Path, dict]:
    config = load_config(config_path, overrides)
    factor = make_factor(config.factor_name, config.lookback_days)
    market = QlibMarketData(config, factor)
    calendar = market.calendar()
    decisions = monthly_decisions(calendar)
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid4().hex[:8]
    output_dir = config.output_dir / f"{config.name}_{run_id}"
    output_dir.mkdir(parents=True, exist_ok=False)
    features = market.universe_features()
    benchmark = market.benchmark_prices()
    health = inspect_market_data(
        calendar, decisions, features, benchmark,
        top_n=config.top_n, factor=market.factor, benchmark_symbol=config.benchmark,
    )
    if health.has_errors:
        health.write(output_dir)
        raise ValueError(f"数据体检未通过，详见 {output_dir / 'data_health.md'}")
    scores = market.decision_scores(list(decisions), features)

    targets = []
    for decision_date, trade_date in decisions.items():
        try:
            daily_scores = scores.xs(decision_date, level="datetime")
        except KeyError as exc:
            raise ValueError(f"no usable scores on {decision_date.date()}") from exc
        target = make_target(
            decision_date, trade_date, daily_scores, config.top_n, config.invested_fraction
        )
        validate_target(target, config.max_single_weight, config.top_n)
        targets.append(target)

    inspect_execution_prices(
        health, {target.effective_date: list(target.weights) for target in targets}, features
    )
    health.write(output_dir)
    if health.has_errors:
        raise ValueError(f"数据体检未通过，详见 {output_dir / 'data_health.md'}")

    result = run_qlib_backtest(
        config, scores, targets[0].decision_date, targets[0].effective_date
    )
    project_root = config_path.resolve().parent.parent
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=project_root, capture_output=True, text=True, check=False
    )
    git_status = subprocess.run(
        ["git", "status", "--porcelain"], cwd=project_root, capture_output=True, text=True, check=False
    )
    metadata = {
        "run_at_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": commit.stdout.strip() if commit.returncode == 0 else "unknown",
        "git_dirty": git_status.returncode != 0 or bool(git_status.stdout.strip()),
        "qlib_version": market.qlib_version,
        "last_data_date": market.last_data_date.date().isoformat(),
        "first_trade_date": targets[0].effective_date.date().isoformat(),
        "last_trade_date": pd.Timestamp(result.daily.index[-1]).date().isoformat(),
    }
    return output_dir, write_report(output_dir, config, scores, targets, result, metadata, health)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the A-share Qlib research baseline")
    parser.add_argument("--config", type=Path, default=Path("configs/research.toml"))
    args = parser.parse_args()
    output_dir, summary = run(args.config)
    print(f"报告：{output_dir / 'report.md'}")
    print(f"数据体检：{output_dir / 'data_health.md'}")
    print(f"目标调仓：{summary['decision_count']} 次；模拟成交：{summary['filled_trade_count']} 笔")


if __name__ == "__main__":
    main()
