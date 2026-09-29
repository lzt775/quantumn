"""Explain a completed study using fixed signals and zero-fee counterfactuals."""

from __future__ import annotations

import argparse
from dataclasses import replace
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4

import numpy as np
import pandas as pd

from quantumn.backtest.diagnostics import fee_breakdown, saved_path_returns
from quantumn.backtest.qlib_runner import run_qlib_backtest
from quantumn.backtest.report import calculate_metrics, extract_holdings, extract_trades
from quantumn.config import ResearchConfig
from quantumn.data.qlib_provider import QlibMarketData
from quantumn.factors.factory import make_factor
from quantumn.factors.selection_diagnostics import selection_by_date
from quantumn.factors.study_statistics import block_mean_interval
from quantumn.portfolio.weights import TargetPortfolio


def _config(manifest: dict) -> ResearchConfig:
    fields = dict(manifest)
    for name in ("start", "end", "evaluation_start"):
        fields[name] = date.fromisoformat(fields[name])
    for name in ("data_dir", "output_dir"):
        fields[name] = Path(fields[name])
    return ResearchConfig(**fields)


def _targets(frame: pd.DataFrame) -> list[TargetPortfolio]:
    return [TargetPortfolio(pd.Timestamp(d), pd.Timestamp(g["effective_date"].iloc[0]),
                            g.loc[g["symbol"].ne("CASH")].set_index("symbol")["target_weight"].to_dict(),
                            float(g.loc[g["symbol"].eq("CASH"), "target_weight"].iloc[0]))
            for d, g in frame.groupby("decision_date", sort=True)]


def run(study_dir: Path) -> Path:
    study_dir = study_dir.resolve()
    suffix = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid4().hex[:8]
    output = study_dir / f"diagnostics_{suffix}"
    output.mkdir()
    registration = {"created_at_utc": datetime.now(timezone.utc).isoformat(), "source": str(study_dir),
                    "purpose": "diagnose existing results; 2025 already seen, not a fresh holdout",
                    "counterfactual": "same saved scores, targets, ranking, dates, exchange rules; buy/sell/min/impact costs all zero",
                    "selection_diagnostic": "5-day saved labels on actual rebalance decision dates; no fill restrictions or fees; retain missing counts"}
    (output / "diagnostic_plan.json").write_text(json.dumps(registration, ensure_ascii=False, indent=2), encoding="utf-8")
    rows, selection_rows, hashes = [], [], []
    for phase in ("exploration", "holdout"):
        source = json.loads((study_dir / phase / "summary.json").read_text(encoding="utf-8"))
        for variant, record in source["runs"].items():
            source_dir = Path(record["backtest"])
            metadata = json.loads((source_dir / "summary.json").read_text(encoding="utf-8"))
            config = _config(metadata["config"])
            score_path = source_dir / "scores.csv"
            original_hash = sha256(score_path.read_bytes()).hexdigest()
            signals = pd.read_csv(score_path, parse_dates=["asof_date"]).rename(
                columns={"symbol": "instrument", "asof_date": "datetime"}).set_index(["instrument", "datetime"])["score"]
            target_table = pd.read_csv(source_dir / "targets.csv", parse_dates=["decision_date", "effective_date"])
            targets = _targets(target_table)
            baseline = pd.read_csv(source_dir / "daily.csv", index_col=0, parse_dates=True)
            trades = pd.read_csv(source_dir / "trades.csv")
            fees = fee_breakdown(trades, config.buy_cost, config.sell_cost, config.min_cost)
            print(f"零费用固定信号重放：{phase} / {variant}", flush=True)
            zero_config = replace(config, buy_cost=0., sell_cost=0., min_cost=0., impact_cost=0.,
                                  name=config.name + "_zero_fees",
                                  config_hash=sha256((config.config_hash + ":zero_fees").encode()).hexdigest())
            QlibMarketData(zero_config, make_factor(config.factor_name, config.lookback_days))
            result = run_qlib_backtest(zero_config, signals, targets[0].decision_date, targets[0].effective_date)
            zero = result.daily.copy()
            zero["cost_amount"] = zero["total_cost"].diff().fillna(zero["total_cost"])
            zero["net_return"] = zero["return"] - zero["cost"]
            zero["net_equity_index"] = (1 + zero["net_return"]).cumprod()
            zero_trades = extract_trades(result.indicator, targets)
            if not zero["cost"].eq(0).all() or not zero_trades["cost"].eq(0).all():
                raise ValueError("zero-fee counterfactual still has fees")
            if not zero.index.equals(baseline.index) or not np.allclose(zero["bench"], baseline["bench"], atol=1e-12):
                raise ValueError("counterfactual date/benchmark alignment changed")
            replay_dir = output / "replays" / phase / variant
            replay_dir.mkdir(parents=True)
            zero.to_csv(replay_dir / "daily.csv")
            zero_trades.to_csv(replay_dir / "trades.csv", index=False)
            extract_holdings(result.positions).to_csv(replay_dir / "holdings.csv", index=False)
            (replay_dir / "config.json").write_text(json.dumps(zero_config.to_manifest(), ensure_ascii=False, indent=2), encoding="utf-8")
            periods = {"all": baseline, "research": baseline.loc[baseline.index < pd.Timestamp(config.evaluation_start)],
                       "evaluation": baseline.loc[baseline.index >= pd.Timestamp(config.evaluation_start)]}
            periods.update({str(year): frame for year, frame in baseline.groupby(baseline.index.year)})
            for period, frame in periods.items():
                if frame.empty:
                    continue
                actual = calculate_metrics(frame)
                free = calculate_metrics(zero.loc[frame.index])
                rows.append({"phase": phase, "variant": variant, "period": period,
                             **saved_path_returns(frame), "zero_fee_replay_return": free.total_return,
                             "zero_fee_max_drawdown": free.max_drawdown, "actual_max_drawdown": actual.max_drawdown,
                             "benchmark_return": actual.benchmark_return,
                             "fee_replay_difference": free.total_return - actual.total_return,
                             "turnover": actual.total_turnover, "trading_days": actual.trading_days,
                             "actual_cost_amount": actual.total_cost})
            # Read only columns required for the diagnostic; keep original
            # labels and groups rather than recomputing or replacing outcomes.
            observations = pd.read_csv(Path(record["evaluation"]) / "observations.csv", usecols=[
                "symbol", "decision_date", "horizon", "entry_date", "exit_date", "forward_return", "label_status", "group"],
                parse_dates=["decision_date", "entry_date", "exit_date"])
            selected = selection_by_date(observations, target_table)
            selected.to_csv(replay_dir / "selection_by_date.csv", index=False)
            masks = {"all": pd.Series(True, index=selected.index),
                     "research": selected["exit_date"] < pd.Timestamp(config.evaluation_start),
                     "evaluation": selected["entry_date"] >= pd.Timestamp(config.evaluation_start)}
            for period, mask in masks.items():
                group = selected.loc[mask]
                if group.empty:
                    continue
                difference = group["top10_return"] - group["highest_group_return"]
                mean, low, high = block_mean_interval(difference, block=4, trials=2000)
                selection_rows.append({"phase": phase, "variant": variant, "period": period,
                                       "rebalance_dates": len(group), "target_count": int(group["target_count"].sum()),
                                       "valid_target_count": int(group["valid_target_count"].sum()),
                                       "top10_mean_return": float(group["top10_return"].mean()),
                                       "highest_group_mean_return": float(group["highest_group_return"].mean()),
                                       "universe_mean_return": float(group["universe_mean_return"].mean()),
                                       "top10_minus_highest": mean, "ci_low": low, "ci_high": high})
            after_hash = sha256(score_path.read_bytes()).hexdigest()
            if after_hash != original_hash:
                raise ValueError("source scores changed")
            hashes.append({"phase": phase, "variant": variant, "source_score_sha256": original_hash,
                           "scores_unchanged": True, **fees})
    pd.DataFrame(rows).to_csv(output / "cost_comparison.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(selection_rows).to_csv(output / "selection_comparison.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(hashes).to_csv(output / "fee_breakdown.csv", index=False, encoding="utf-8-sig")
    from quantumn.reporting.cost_diagnostics import write_report
    write_report(output)
    return output


def main():
    parser = argparse.ArgumentParser(description="Diagnose saved results with fixed signals")
    parser.add_argument("--study-dir", type=Path, required=True)
    args = parser.parse_args()
    print(f"诊断报告：{run(args.study_dir) / 'report.md'}", flush=True)


if __name__ == "__main__":
    main()
