"""Coordinate real-data monthly research; formulas and reports live in separate modules."""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import tomllib
from uuid import uuid4

import numpy as np
import pandas as pd

from quantumn.data.forward_returns import build_forward_returns, read_evaluation_quotes
from quantumn.data.price_basis import audit_price_basis
from quantumn.data.quote_history import read_monthly_history
from quantumn.factors.evaluation import evaluate_factor
from quantumn.factors.incremental import conditional_rank_ic, weak_group_diagnostics
from quantumn.factors.monthly_trend import MonthlyTrendParameters, calculate_monthly_trends
from quantumn.factors.study_statistics import block_mean_interval, paired_increment, period_masks, summarize_periods
from quantumn.workflows.evaluate import write_evaluation


@dataclass(frozen=True)
class MonthlyStudySettings:
    start: pd.Timestamp
    end: pd.Timestamp
    evaluation_start: pd.Timestamp
    universe: str
    data_dir: Path
    output_dir: Path
    parameters: MonthlyTrendParameters
    horizons: tuple[int, ...]
    primary_horizon: int
    groups: int
    bootstrap_block: int
    bootstrap_trials: int
    seed: int

    @classmethod
    def read(cls, path: Path) -> "MonthlyStudySettings":
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
        study, evaluation = raw["study"], raw["evaluation"]
        root = path.resolve().parent.parent
        result = cls(pd.Timestamp(study["start"]), pd.Timestamp(study["end"]),
                     pd.Timestamp(study["evaluation_start"]), study["universe"],
                     (root / study["data_dir"]).resolve(), (root / study["output_dir"]).resolve(),
                     MonthlyTrendParameters(**raw["factor"]), tuple(evaluation["horizons"]),
                     evaluation["primary_horizon"], evaluation["groups"],
                     evaluation["bootstrap_block"], evaluation["bootstrap_trials"], evaluation["seed"])
        if not result.start < result.evaluation_start <= result.end:
            raise ValueError("study dates must satisfy start < split <= end")
        if (result.primary_horizon not in result.horizons or result.groups != 5
                or any(type(h) is not int or h < 1 for h in result.horizons)
                or result.bootstrap_block < 1 or result.bootstrap_trials < 100):
            raise ValueError("invalid horizons, fixed five groups, or bootstrap settings")
        return result

    def manifest(self) -> dict:
        result = asdict(self)
        for key in ("start", "end", "evaluation_start"):
            result[key] = str(getattr(self, key).date())
        for key in ("data_dir", "output_dir"):
            result[key] = str(getattr(self, key))
        return result


def _json(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def _source_hashes(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): sha256(p.read_bytes()).hexdigest()
            for folder in ("src/quantumn", "scripts") for p in sorted((root / folder).rglob("*.py"))}


def _save_scores(path: Path, scores: pd.Series) -> None:
    scores.rename("score").reset_index().rename(columns={"instrument": "symbol", "datetime": "asof_date"}).to_csv(
        path, index=False, encoding="utf-8-sig")


def _intervals(frame: pd.DataFrame, metrics: tuple[str, ...], settings: MonthlyStudySettings) -> pd.DataFrame:
    masks = period_masks(frame)
    masks["research"] = frame.exit_date < settings.evaluation_start
    masks["evaluation"] = frame.entry_date >= settings.evaluation_start
    rows = []
    for period, mask in masks.items():
        for metric in metrics:
            values = frame.loc[mask, metric].dropna()
            mean, low, high = block_mean_interval(values, settings.bootstrap_block,
                                                   settings.bootstrap_trials, settings.seed)
            rows.append({"period": period, "metric": metric, "dates": len(values),
                         "mean": mean, "ci_low": low, "ci_high": high})
    return pd.DataFrame(rows)


def _verify_previous_probe(root: Path, values: pd.DataFrame, output: Path) -> dict:
    source = root / "outputs/overnight_trend_proposal_20260929/snapshots.csv"
    if not source.exists():
        return {"available": False}
    old = pd.read_csv(source, parse_dates=["decision_date"]).rename(
        columns={"symbol": "instrument", "decision_date": "datetime"}).set_index(["instrument", "datetime"])
    paired = old[["ovnt_score"]].join(values[["overnight_score"]], how="left")
    paired["difference"] = paired.ovnt_score - paired.overnight_score
    paired.to_csv(output / "previous_probe_comparison.csv", encoding="utf-8-sig")
    same_validity = bool(paired.ovnt_score.notna().equals(paired.overnight_score.notna()))
    maximum = float(paired.difference.abs().max())
    if not same_validity or maximum > 1e-9:
        raise ValueError("formal calculator disagrees with the previous independent raw-binary probe")
    return {"available": True, "rows": len(paired), "valid_pairs": int(paired.difference.notna().sum()),
            "same_validity": same_validity, "max_score_error": maximum}


def run(config_path: Path) -> Path:
    settings = MonthlyStudySettings.read(config_path)
    root = config_path.resolve().parent.parent
    suffix = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid4().hex[:8]
    output = settings.output_dir / f"overnight_study_{suffix}"
    output.mkdir(parents=True, exist_ok=False)
    source_hashes = _source_hashes(root)
    registration = {
        "created_before_outcome_evaluation": True, "settings": settings.manifest(),
        "config_sha256": sha256(config_path.read_bytes()).hexdigest(), "source_sha256": source_hashes,
        "formula": "product(open[d]/close[d-1])-1, divided by lookback_months-skip_months",
        "direction": "higher overnight score predicts higher total returns; negative score is weakness risk",
        "controls": ["same-calendar-window compounded close trend", "negative 20-day close-return volatility"],
        "decisions": "confirmed calendar month-end; next trading-day open entry",
        "labels": "next open to open h trading days later; strictly complete positive finite O/C/V; no filling",
        "groups": "five score-ranked groups fixed before missing future labels; weakest group is bottom 20%",
        "uncertainty": "moving contiguous 3-month-date block bootstrap; fixed seed; exploratory intervals",
        "screening_conditions": ["overall primary-horizon IC interval lower > 0",
                                 "weak group minus pool interval upper < 0",
                                 "partial IC controlling total trend and low volatility interval lower > 0",
                                 "at least five of eight yearly primary-horizon IC means positive"],
        "data_use": "2018-2025 already seen in earlier research; exploratory, not an untouched holdout",
        "price_basis": "actual stored normalized adjusted open and close; no further adjustment or mixing",
        "portfolio_gate": "only research filtering portfolio after all fixed screening conditions pass",
    }
    _json(output / "pre_registered.json", registration)
    print(f"Reading actual history; preregistration saved: {output}", flush=True)
    history = read_monthly_history(settings.data_dir, settings.universe, settings.start, settings.end,
                                   settings.parameters.lookback_months)
    print(f"History: {len(history.prices):,} rows, {len(history.decisions)} decision dates", flush=True)
    price_audit = audit_price_basis(history.prices, history.calendar, output)
    _json(output / "price_basis.json", price_audit)
    if not price_audit["adjclose_consistency_passes"]:
        raise ValueError("stored close and adjusted-close fields are inconsistent; inspect saved audit")
    calculated = calculate_monthly_trends(history.prices, history.calendar, history.candidates, settings.parameters)
    calculated.values.to_csv(output / "calculation_snapshots.csv", encoding="utf-8-sig")
    calculated.coverage.reset_index().to_csv(output / "coverage.csv", index=False, encoding="utf-8-sig")
    previous_probe = _verify_previous_probe(root, calculated.values, output)
    shared = pd.concat(calculated.scores, axis=1).dropna()
    if shared.empty:
        raise ValueError("no complete shared candidates")
    shared.to_csv(output / "shared_scores.csv", encoding="utf-8-sig")
    print(f"Scores: {len(shared):,} shared candidates; reading actual future quotes through {settings.end.date()}", flush=True)
    quotes = read_evaluation_quotes(settings.data_dir, shared.index.get_level_values("instrument"),
                                    settings.start, settings.end)
    labels = build_forward_returns(shared.overnight.rename("score"), quotes, settings.horizons)
    results, summaries, confidence, evaluation_paths = {}, [], [], {}
    # Reuse exactly the same outcomes across controls, changing only the historical score.
    for name in shared.columns:
        signal_dir = output / name
        signal_dir.mkdir()
        _save_scores(signal_dir / "native_scores.csv", calculated.scores[name])
        _save_scores(signal_dir / "scores.csv", shared[name])
        config = {k: v for k, v in settings.manifest().items()
                  if k in ("start", "end", "evaluation_start", "data_dir", "universe")}
        config.update(factor_name=name)
        if name == "low_volatility":
            config["lookback_days"] = settings.parameters.volatility_days
        else:
            config.update(lookback_months=settings.parameters.lookback_months,
                          skip_months=settings.parameters.skip_months)
        source = {"kind": "signals_only", "config": config,
                  "metadata": {"factor_spec": {"calculator": "monthly_trend", "name": name,
                                               "parameters": asdict(settings.parameters)},
                               "score_frequency": "calendar_month_end", "qlib_version": history.qlib_version}}
        _json(signal_dir / "summary.json", source)
        scored_labels = labels.drop(columns="score").merge(
            shared[name].rename("score").reset_index().rename(
                columns={"instrument": "symbol", "datetime": "decision_date"}),
            on=["symbol", "decision_date"], validate="many_to_one")
        result = evaluate_factor(scored_labels, settings.groups)
        results[name] = result
        evaluation_paths[name] = str(write_evaluation(signal_dir, source, quotes, result,
                                                       settings.horizons, settings.groups))
        summary = summarize_periods(result, settings.evaluation_start)
        summary.insert(0, "factor", name)
        summaries.append(summary)
        interval = _intervals(result.by_date.loc[result.by_date.horizon.eq(settings.primary_horizon)],
                              ("rank_ic", "high_minus_low"), settings)
        interval.insert(0, "factor", name)
        confidence.append(interval)
    summary = pd.concat(summaries, ignore_index=True)
    intervals = pd.concat(confidence, ignore_index=True)
    summary.to_csv(output / "comparison.csv", index=False, encoding="utf-8-sig")
    intervals.to_csv(output / "confidence_intervals.csv", index=False, encoding="utf-8-sig")
    increment = paired_increment(results["overnight"], results["total"], settings.primary_horizon,
                                 settings.bootstrap_block, settings.bootstrap_trials, settings.seed,
                                 settings.evaluation_start)
    increment.to_csv(output / "paired_increment.csv", index=False, encoding="utf-8-sig")
    conditional = conditional_rank_ic(shared, labels, "overnight", ("total", "low_volatility"),
                                      settings.primary_horizon)
    conditional.to_csv(output / "conditional_ic_by_date.csv", index=False, encoding="utf-8-sig")
    partial_intervals = _intervals(conditional, ("rank_ic",), settings)
    partial_intervals.to_csv(output / "conditional_ic_summary.csv", index=False, encoding="utf-8-sig")
    weak = weak_group_diagnostics(results["overnight"], settings.primary_horizon)
    weak.to_csv(output / "weak_group_by_date.csv", index=False, encoding="utf-8-sig")
    weak_intervals = _intervals(weak, ("weak_minus_pool", "kept_minus_pool"), settings)
    weak_intervals.to_csv(output / "weak_group_summary.csv", index=False, encoding="utf-8-sig")
    ic = intervals.query("factor == 'overnight' and period == 'all' and metric == 'rank_ic'").iloc[0]
    partial = partial_intervals.query("period == 'all'").iloc[0]
    weak_ci = weak_intervals.query("period == 'all' and metric == 'weak_minus_pool'").iloc[0]
    years = summary.loc[summary.factor.eq("overnight") & summary.horizon.eq(settings.primary_horizon)
                        & summary.period.str.fullmatch(r"\d{4}")]
    conditions = {"ic_positive_interval": bool(ic.ci_low > 0),
                  "weak_group_lower_interval": bool(weak_ci.ci_high < 0),
                  "independent_information_interval": bool(partial.ci_low > 0),
                  "positive_years_at_least_five": bool(len(years) >= 8 and years.mean_rank_ic.gt(0).sum() >= 5)}
    source_unchanged = source_hashes == _source_hashes(root)
    if not source_unchanged:
        raise ValueError("research source changed while study was running")
    manifest = {"settings": settings.manifest(), "price_basis": price_audit,
                "previous_raw_probe": previous_probe, "shared_candidates": len(shared),
                "native_candidates": {k: len(v) for k, v in calculated.scores.items()},
                "decision_dates": len(history.decisions), "qlib_version": history.qlib_version,
                "data_last_date": str(history.last_data_date.date()), "outcome_quotes_end": str(settings.end.date()),
                "source_unchanged": source_unchanged, "screening_conditions": conditions,
                "screening_passed": all(conditions.values()), "portfolio_backtest_run": False,
                "evaluation_paths": evaluation_paths,
                "primary_coverage": json.loads(results["overnight"].by_date.query(
                    "horizon == @settings.primary_horizon").to_json(orient="records", date_format="iso"))}
    _json(output / "summary.json", manifest)
    from quantumn.reporting.overnight_study import write_report
    write_report(output, manifest, summary, intervals, partial_intervals, weak_intervals, results["overnight"])
    print(f"Screening conditions: {conditions}\nReport: {output / 'report.md'}", flush=True)
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description="Fixed monthly overnight study on actual historical data")
    parser.add_argument("--config", type=Path, default=Path("configs/overnight_study.toml"))
    args = parser.parse_args()
    run(args.config)


if __name__ == "__main__":
    main()
