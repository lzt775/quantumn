"""Fixed multi-year signal study with a separately unlocked holdout period."""

from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import tomllib
from uuid import uuid4

import pandas as pd

from quantumn.backtest.report import calculate_metrics
from quantumn.config import load_config
from quantumn.data.forward_returns import build_forward_returns, read_evaluation_quotes
from quantumn.data.study_audit import audit_formulas
from quantumn.factors.evaluation import evaluate_factor
from quantumn.factors.factory import make_factor
from quantumn.factors.study_statistics import paired_increment, summarize_periods
from quantumn.workflows.compare import load_comparison
from quantumn.workflows.evaluate import write_evaluation
from quantumn.workflows.research import run_from_market
from quantumn.workflows.scoring import prepare, save


def write_json(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def shared_candidates(markets) -> pd.MultiIndex:
    """Intersection of contemporaneously available scores, independent of labels."""
    index = markets[0].scores.index
    for market in markets[1:]:
        index = index.intersection(market.scores.index)
    if index.empty:
        raise ValueError("no shared signal-date candidates")
    return index.sort_values()


def run_period(root: Path, base_path: Path, variants: list[dict], settings: dict,
               overrides: dict | None = None) -> dict:
    root.mkdir(parents=True, exist_ok=False)
    markets = []
    for variant in variants:
        print(f"准备每日评分：{root.name} / {variant['name']}", flush=True)
        markets.append(prepare(load_config(base_path, {**(overrides or {}), **variant})))
    index = shared_candidates(markets)
    coverage = pd.DataFrame({"common": pd.Series(1, index=index).groupby(level="datetime").sum()})
    for variant, data in zip(variants, markets):
        coverage[variant["name"]] = data.scores.groupby(level="datetime").size()
    coverage.to_csv(root / "candidate_counts.csv")
    print(f"共同评分 {len(index):,} 条；读取共用未来标签", flush=True)
    scores = markets[0].scores.reindex(index)
    quotes = read_evaluation_quotes(markets[0].config.data_dir, index.get_level_values("instrument"),
                                    str(markets[0].config.start), str(markets[0].config.end))
    horizons = tuple(settings["horizons"])
    labels = build_forward_returns(scores, quotes, horizons)
    keys = pd.MultiIndex.from_frame(labels[["symbol", "decision_date"]]).set_names(["instrument", "datetime"])
    predictive, portfolio, evaluations, runs, audits = [], [], {}, {}, {}
    for variant, data in zip(variants, markets):
        name = variant["name"]
        print(f"评估与模拟：{root.name} / {name}", flush=True)
        source_dir = root / "signals" / name
        source = save(data, source_dir, index)
        factor_labels = labels.copy()
        factor_labels["score"] = data.scores.reindex(keys).to_numpy()
        result = evaluate_factor(factor_labels, settings["groups"])
        evaluation_dir = write_evaluation(source_dir, source, quotes, result, horizons, settings["groups"])
        table = summarize_periods(result, pd.Timestamp(data.config.evaluation_start))
        table.insert(0, "variant", name)
        predictive.append(table)
        backtest_dir, backtest_summary = run_from_market(data, root / "backtests" / name,
                                                        index, base_path.parent.parent)
        daily = pd.read_csv(backtest_dir / "daily.csv", index_col=0, parse_dates=True)
        periods = {"all": daily,
                   "research": daily.loc[daily.index < pd.Timestamp(data.config.evaluation_start)],
                   "evaluation": daily.loc[daily.index >= pd.Timestamp(data.config.evaluation_start)]}
        periods.update({str(year): frame for year, frame in daily.groupby(daily.index.year)})
        for period, frame in periods.items():
            if frame.empty:
                continue
            metrics = calculate_metrics(frame)
            portfolio.append({"variant": name, "period": period, **asdict(metrics),
                              "excess_return": metrics.total_return - metrics.benchmark_return})
        audit_dir = root / "audits" / name
        audit_dir.mkdir(parents=True)
        audits[name] = audit_formulas(data, quotes, result, backtest_dir, audit_dir)
        write_json(audit_dir / "summary.json", audits[name])
        evaluations[name] = result
        runs[name] = {"signals": str(source_dir), "evaluation": str(evaluation_dir),
                      "backtest": str(backtest_dir), "audit": audits[name],
                      "filled_trades": backtest_summary["filled_trade_count"],
                      "scores_sha256": sha256((source_dir / "scores.csv").read_bytes()).hexdigest()}
        print(f"完成 {name}；原始行情公式检查最大误差 {audits[name]['formula_max_error']:.2g}", flush=True)
    predictive_table = pd.concat(predictive, ignore_index=True)
    predictive_table.to_csv(root / "predictive.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(portfolio).to_csv(root / "portfolio.csv", index=False, encoding="utf-8-sig")
    new = evaluations["volume_reversal_5"]
    control = evaluations["simple_reversal_5"]
    increment = paired_increment(new, control, settings["primary_horizon"],
                                 settings["bootstrap_block"], settings["bootstrap_trials"],
                                 settings["bootstrap_seed"], pd.Timestamp(markets[0].config.evaluation_start))
    increment.to_csv(root / "increment.csv", index=False, encoding="utf-8-sig")
    overlap = []
    aligned_scores = pd.DataFrame({v["name"]: m.scores.reindex(index) for v, m in zip(variants, markets)})
    for date, daily_scores in aligned_scores.groupby(level="datetime"):
        corr = daily_scores.corr(method="spearman")
        overlap.append({"date": date, "volume_vs_simple": corr.loc["volume_reversal_5", "simple_reversal_5"],
                        "volume_vs_lowvol": corr.loc["volume_reversal_5", "low_volatility_20"]})
    pd.DataFrame(overlap).to_csv(root / "factor_overlap.csv", index=False)
    manifest = {"completed_at_utc": datetime.now(timezone.utc).isoformat(), "runs": runs,
                "common_score_count": len(index), "decision_dates": len(coverage),
                "min_candidates": int(coverage["common"].min()),
                "max_candidates": int(coverage["common"].max()),
                "native_counts": {v["name"]: len(m.scores) for v, m in zip(variants, markets)}}
    write_json(root / "summary.json", manifest)
    return manifest


def lock_exploration(root: Path) -> dict:
    """Write the development verdict BEFORE accessing holdout outcomes."""
    increment = pd.read_csv(root / "exploration/increment.csv", dtype={"period": str})
    research = increment.query("period == 'research'").set_index("metric")
    annual = increment.loc[increment["period"].isin([str(y) for y in range(2018, 2024)])]
    positive_years = int((annual.query("metric == 'rank_ic'")["mean_difference"] > 0).sum())
    retain = bool(research.loc["rank_ic", "ci_low"] > 0
                  and research.loc["high_minus_low", "mean_difference"] > 0 and positive_years >= 4)
    conclusion = {"locked_at_utc": datetime.now(timezone.utc).isoformat(),
                  "candidate_passes_research_rule": retain, "positive_increment_ic_years": positive_years,
                  "rule": "2018-2023 paired 5-day IC lower 95% block interval > 0; spread increment > 0; at least 4/6 positive IC years",
                  "decision": "keep for further research, pending holdout" if retain else "do not promote volume weighting; run holdout as a fixed diagnostic",
                  "parameter_changes": [], "holdout_has_not_been_evaluated": True,
                  "exploration_increment_sha256": sha256((root / "exploration/increment.csv").read_bytes()).hexdigest()}
    write_json(root / "exploration_locked.json", conclusion)
    return conclusion


def run(config_path: Path) -> Path:
    name, base_path, variants = load_comparison(config_path)
    settings = tomllib.loads(config_path.read_text(encoding="utf-8"))["evaluation"]
    base = load_config(base_path)
    suffix = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid4().hex[:8]
    root = base.output_dir / f"{name}_{suffix}"
    root.mkdir(parents=True)
    source_root = Path(__file__).resolve().parents[1]
    hashes = {str(p.relative_to(source_root)): sha256(p.read_bytes()).hexdigest()
              for p in sorted(source_root.rglob("*.py"))}
    write_json(root / "pre_registered.json", {
        "registered_at_utc": datetime.now(timezone.utc).isoformat(), "base_config": base.to_manifest(),
        "variants": [{**v, "formula": asdict(make_factor(v["factor"], v["lookback_days"]))} for v in variants],
        "settings": settings, "source_sha256": hashes,
        "candidate_policy": "intersection of valid contemporaneous factor scores; no outcome filtering",
        "year_policy": "continuous 2018-2024 account; yearly labels entirely within each year; 2025 independent account",
        "holdout_policy": "user confirms 2025 unused; exploration verdict saved before holdout evaluation; formulas stay fixed",
        "missing_execution_policy": "block invalid original open/close/volume; read explicit symbols after membership exits; audit held valuations",
        "selection_rule": "paired primary 5-day IC increment lower 95% block interval >0, positive spread increment, >=4/6 positive IC years in 2018-2023"})
    print(f"预登记与输出目录：{root}", flush=True)
    run_period(root / "exploration", base_path, variants, settings)
    conclusion = lock_exploration(root)
    print(f"研究结论已锁定：{conclusion['decision']}；现在打开 2025 检验期", flush=True)
    run_period(root / "holdout", base_path, variants, settings,
               {"start": settings["holdout_start"], "end": settings["holdout_end"],
                "evaluation_start": "2025-01-02"})
    from quantumn.reporting.factor_study import write_study_report
    write_study_report(root)
    return root


def main() -> None:
    parser = argparse.ArgumentParser(description="Fixed reversal factor study and independent holdout")
    parser.add_argument("--config", type=Path, default=Path("configs/reversal_study.toml"))
    args = parser.parse_args()
    print(f"比较报告：{run(args.config) / 'report.md'}", flush=True)


if __name__ == "__main__":
    main()
