"""Fixed comparison: equal-weight pool, 20-day low volatility, stable strength, index."""

from __future__ import annotations

import argparse
from dataclasses import asdict, replace
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import tomllib
from uuid import uuid4

import numpy as np
import pandas as pd

from quantumn.backtest.benchmark import equal_weight_schedule, summarize_matched_accounts
from quantumn.backtest.qlib_runner import run_qlib_backtest
from quantumn.backtest.report import write_report
from quantumn.config import load_config
from quantumn.data.forward_returns import EvaluationQuotes, build_forward_returns
from quantumn.data.health import DataHealthReport, inspect_execution_prices
from quantumn.data.quote_history import read_monthly_history
from quantumn.factors.evaluation import evaluate_factor
from quantumn.factors.incremental import conditional_rank_ic
from quantumn.factors.relative_strength import RelativeStrengthParameters, calculate_relative_strength
from quantumn.factors.study_statistics import block_mean_interval, paired_increment, summarize_periods
from quantumn.strategies.rebalance import decision_schedule
from quantumn.workflows.relative_strength_study import _execution_audit


POOL = "pool_equal"
LOW = "low_volatility"
STABLE = "stable_strength"
SEEN_CUTOFF = date(2026, 9, 23)


def _write_json(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def _fingerprint(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): sha256(p.read_bytes()).hexdigest() for p in root.rglob("*.py")}


def _prediction_report(common, labels, targets, root, settings, split):
    results, tables, top_rows = {}, [], []
    block, trials, seed = (settings[k] for k in ("bootstrap_block", "bootstrap_trials", "seed"))
    outcome = labels.drop(columns="score")
    valid = outcome.loc[outcome.label_status.eq("valid")]
    mean_pool = valid.groupby("decision_date").forward_return.mean()
    for name in (LOW, STABLE):
        scores = common[name].rename("score").reset_index().rename(
            columns={"instrument": "symbol", "datetime": "decision_date"},
        )
        result = evaluate_factor(outcome.merge(scores, on=["symbol", "decision_date"], validate="one_to_one"),
                                 settings["groups"])
        results[name] = result
        table = summarize_periods(result, split)
        table.insert(0, "strategy", name)
        tables.append(table)
        result.by_date.to_csv(root / f"{name}_prediction_by_date.csv", index=False, encoding="utf-8-sig")
        result.groups.to_csv(root / f"{name}_prediction_groups.csv", index=False, encoding="utf-8-sig")
        for target in targets[name]:
            chosen = valid.loc[valid.decision_date.eq(target.decision_date) & valid.symbol.isin(target.weights)]
            top_rows.append({"strategy": name, "decision_date": target.decision_date,
                             "entry_date": target.effective_date,
                             "planned_count": len(target.weights), "valid_label_count": len(chosen),
                             "top_mean_return": chosen.forward_return.mean(),
                             "pool_mean_return": mean_pool.get(target.decision_date, np.nan)})
    pd.concat(tables, ignore_index=True).to_csv(root / "prediction_metrics.csv", index=False, encoding="utf-8-sig")
    top = pd.DataFrame(top_rows)
    top["top_minus_pool"] = top.top_mean_return - top.pool_mean_return
    top.to_csv(root / "top_basket_outcomes.csv", index=False, encoding="utf-8-sig")
    paired = paired_increment(results[STABLE], results[LOW], settings["horizon"], block, trials, seed, split)
    paired.to_csv(root / "paired_prediction_differences.csv", index=False, encoding="utf-8-sig")
    conditional = conditional_rank_ic(common, labels, STABLE, (LOW, "low_residual_risk"), settings["horizon"])
    conditional.to_csv(root / "conditional_ic_by_date.csv", index=False, encoding="utf-8-sig")
    mean, lo, hi = block_mean_interval(conditional.rank_ic, block, trials, seed)
    return {"conditional_ic": {"mean": mean, "interval": [lo, hi],
                                "valid_dates": int(conditional.rank_ic.notna().sum())},
            "valid_labels": int(outcome.label_status.eq("valid").sum()),
            "planned_labels": len(outcome),
            "full_prediction_dates": int(results[STABLE].by_date.rank_ic.notna().sum())}


def _realized_targets(run, targets, daily, initial_cash, calendar):
    holdings = pd.read_csv(run / "holdings.csv", parse_dates=["date"])
    fills = pd.read_csv(run / "trades.csv", parse_dates=["trade_date"])
    held_value = holdings.groupby("date").market_value.sum().reindex(daily.index)
    cash_fees = fills.groupby("trade_date").cost.sum().reindex(daily.index, fill_value=0.)
    if not np.allclose(held_value, daily.account, rtol=1e-10, atol=1e-5) or not np.allclose(
        cash_fees, daily.cost_amount, rtol=1e-10, atol=1e-5,
    ) or not np.allclose(daily.net_equity_index, daily.account / initial_cash, rtol=1e-9, atol=1e-9):
        raise ValueError("holdings, fees or net equity do not reconcile")
    by_date = dict(tuple(holdings.groupby("date", sort=False)))
    rows = []
    for target in targets:
        actual = by_date[target.effective_date].set_index("symbol").weight
        expected = pd.Series({**target.weights, "CASH": target.cash_weight}, dtype=float)
        pool = actual.loc[actual.index != "CASH"]
        rows.append({"decision_date": target.decision_date, "effective_date": target.effective_date,
                     "target_stock_count": len(target.weights), "actual_stock_count": len(pool),
                     "target_stocks_held": len(pool.index.intersection(target.weights)),
                     "cash_weight": float(actual.loc["CASH"]), "target_cash_weight": target.cash_weight,
                     "account_weight_gap_l1": float(expected.sub(actual, fill_value=0.).abs().sum())})
    held = holdings.loc[holdings.symbol.ne("CASH")].sort_values(["symbol", "date"]).copy()
    held["day"] = calendar.get_indexer(held.date)
    grouped = held.groupby("symbol", sort=False)
    held["close_move"] = grouped.simulated_price.pct_change(fill_method=None)
    flagged = held.loc[grouped.day.diff().eq(1) & held.close_move.abs().gt(.5), ["date", "symbol", "close_move"]]
    flagged.to_csv(run / "large_held_price_moves.csv", index=False, encoding="utf-8-sig")
    known_events = []
    for symbol, day in (("SH600745", "2025-10-14"), ("SZ302132", "2025-02-24")):
        event = pd.Timestamp(day)
        if event not in daily.index:
            continue
        previous = calendar[calendar.get_loc(event) - 1]
        involved = held.loc[held.symbol.eq(symbol) & held.date.isin([previous, event])]
        traded = fills.loc[fills.symbol.eq(symbol) & fills.trade_date.eq(event)]
        known_events.append({"symbol": symbol, "date": day, "held_before_or_at_close": not involved.empty,
                             "fills_on_date": len(traded)})
    return pd.DataFrame(rows), {"account_and_fee_reconciled": True, "large_held_price_moves": len(flagged),
                               "known_price_events": known_events}


def run(config_path: Path) -> Path:
    base = load_config(config_path)
    if base.end > SEEN_CUTOFF:
        raise ValueError("comparison must leave the newly added sessions unused")
    raw = tomllib.loads(config_path.read_text(encoding="utf-8"))
    settings = raw["comparison"]
    parameters = RelativeStrengthParameters(**raw["factor_parameters"])
    root = base.output_dir / ("common_benchmark_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                              + "_" + uuid4().hex[:8])
    root.mkdir(parents=True)
    package_root = Path(__file__).resolve().parents[1]
    hashes = _fingerprint(package_root)
    manifest = base.data_dir.parent / "archives" / base.data_release / "qlib_bin.manifest.json"
    snapshot = json.loads(manifest.read_text(encoding="utf-8")) if manifest.is_file() else None
    _write_json(root / "comparison_plan.json", {
        "registered_at_utc": datetime.now(timezone.utc).isoformat(), "status": "exploratory",
        "seen_cutoff": str(SEEN_CUTOFF), "base_config": base.to_manifest(), "parameters": asdict(parameters),
        "statistics": settings, "source_sha256": hashes, "published_data_manifest": snapshot,
        "rules": {POOL: "all common eligible stocks, equal account weights", LOW: "rank 20-day low volatility",
                  STABLE: "unchanged stable strength formula", "index": "supplied SH000300 close return"},
        "decision_inputs": "point-in-time csi300 and common valid scores; never filter with future labels",
        "same_execution": "first sample and month-end decisions, next open, same starting cash/stock exposure/fees/lots",
        "continuous_account": True, "parameter_search": False,
    })
    print(f"Comparison: {root}", flush=True)
    print(f"Reading {base.data_release} snapshot with quote end {base.end}", flush=True)
    history = read_monthly_history(base.data_dir, base.universe, base.start, base.end, 12, include_initial=True)
    from qlib.data import D

    benchmark = D.features([base.benchmark], ["$close"], start_time=history.calendar[0],
                           end_time=base.end.isoformat(), freq="day").iloc[:, 0].droplevel("instrument")
    computed = calculate_relative_strength(history.prices, history.calendar, history.candidates, benchmark, parameters)
    calendar = history.calendar[(history.calendar >= pd.Timestamp(base.start)) & (history.calendar <= pd.Timestamp(base.end))]
    decisions = decision_schedule(calendar, base.rebalance)
    shared = computed.scores.loc[computed.scores.index.get_level_values("datetime").isin(decisions),
                                 [LOW, STABLE, "low_residual_risk"]].sort_index()
    if base.rebalance != "monthly" or shared.empty or shared.index.get_level_values("datetime").max() >= calendar[-1]:
        raise ValueError("comparison requires scheduled monthly decision scores")
    shared.to_csv(root / "shared_scores.csv", encoding="utf-8-sig")
    coverage = computed.coverage.reindex(pd.DatetimeIndex(decisions, name="datetime"))
    coverage.to_csv(root / "coverage.csv", encoding="utf-8-sig")
    streams = {POOL: pd.Series(1., index=shared.index, name="score"), LOW: shared[LOW].rename("score"),
               STABLE: shared[STABLE].rename("score")}
    # Construct and freeze targets before loading any future labels from the quote table.
    schedule = {name: equal_weight_schedule(scores, decisions, top_n=None if name == POOL else base.top_n,
                                           invested_fraction=base.invested_fraction, max_single_weight=base.max_single_weight)
                for name, scores in streams.items()}
    print(f"{len(shared):,} common scores across {len(decisions)} decisions", flush=True)

    accounts, realized, audits, trade_counts = {}, [], {}, []
    project_root = config_path.resolve().parent.parent
    git_commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=project_root, text=True, capture_output=True)
    git_status = subprocess.run(["git", "status", "--porcelain"], cwd=project_root, text=True, capture_output=True)
    for name, scores in streams.items():
        print(f"Simulation: {name}", flush=True)
        config = replace(base, name=name, factor_name=name,
                         lookback_days=parameters.volatility_days if name == LOW else parameters.formation_days,
                         config_hash=sha256((base.config_hash + ":" + name).encode()).hexdigest())
        targets = schedule[name]
        health = DataHealthReport(len(history.prices), len(calendar), config.lookback_days)
        inspect_execution_prices(health, {item.effective_date: list(item.weights) for item in targets},
                                 history.prices, missing_policy=config.missing_execution_price_policy)
        if health.has_errors:
            raise ValueError(f"target quote health failed for {name}")
        destination = root / "backtests" / name
        health.write(destination)
        result = run_qlib_backtest(config, scores, targets[0].decision_date, targets[0].effective_date, targets=targets)
        metadata = {"git_commit": git_commit.stdout.strip() or "unknown", "git_dirty": bool(git_status.stdout.strip()),
                    "qlib_version": history.qlib_version, "last_data_date": str(history.last_data_date.date()),
                    "quote_cutoff": str(base.end), "common_candidate_pool": True,
                    "selection_rule": "all eligible (top_n ignored)" if name == POOL else f"top {base.top_n}"}
        backtest_summary = write_report(destination, config, scores, targets, result, metadata, health)
        audits[name] = _execution_audit(destination, history.prices, calendar)
        daily = pd.read_csv(destination / "daily.csv", index_col=0, parse_dates=True)
        if daily.index[-1].date() != base.end:
            raise ValueError("simulation ends on a different date from the configured cutoff")
        measured, audit = _realized_targets(destination, targets, daily, base.initial_cash, calendar)
        audits[name].update(audit)
        fills = pd.read_csv(destination / "trades.csv", parse_dates=["trade_date"])
        for period, subset in {"all": fills, "2018-2025": fills.loc[fills.trade_date.dt.year < 2026],
                               **{str(y): f for y, f in fills.groupby(fills.trade_date.dt.year)}}.items():
            trade_counts.append({"strategy": name, "period": period, "filled_orders": len(subset)})
        measured.insert(0, "strategy", name)
        realized.append(measured)
        accounts[name] = daily
        print(f"Done {name}: {backtest_summary['filled_trade_count']:,} trades, "
              f"{backtest_summary['periods']['all']['total_return']:.2%} net", flush=True)

    metrics, curves = summarize_matched_accounts(accounts, base.initial_cash, pool_key=POOL,
                                                additional_periods={"2018-2025": ("2018-01-01", "2025-12-31")})
    metrics.merge(pd.DataFrame(trade_counts), on=["strategy", "period"], how="left", validate="one_to_one").to_csv(
        root / "portfolio_metrics.csv", index=False, encoding="utf-8-sig")
    curves.to_csv(root / "daily_comparison.csv", index=False, encoding="utf-8-sig")
    execution = pd.concat(realized, ignore_index=True)
    execution.to_csv(root / "execution_by_rebalance.csv", index=False, encoding="utf-8-sig")
    returns = metrics.pivot(index="period", columns="strategy", values="total_return")
    returns.assign(pool_minus_index=returns[POOL] - returns["index"],
                   low_minus_pool=returns[LOW] - returns[POOL], stable_minus_low=returns[STABLE] - returns[LOW],
                   stable_minus_index=returns[STABLE] - returns["index"]).to_csv(
        root / "return_differences.csv", encoding="utf-8-sig")
    overlap = [{"decision_date": a.decision_date, "overlapping_stocks": len(a.weights.keys() & b.weights.keys())}
               for a, b in zip(schedule[LOW], schedule[STABLE], strict=True)]
    pd.DataFrame(overlap).to_csv(root / "selection_overlap.csv", index=False, encoding="utf-8-sig")

    print("Evaluating fixed 20-day predictions", flush=True)
    labels = build_forward_returns(shared[STABLE], EvaluationQuotes(calendar, history.prices, history.qlib_version),
                                   [settings["horizon"]])
    if labels.exit_date.dropna().max() > pd.Timestamp(base.end):
        raise ValueError("future label crossed the agreed cutoff")
    labels.to_csv(root / "forward_labels.csv", index=False, encoding="utf-8-sig")
    predictive = _prediction_report(shared, labels, schedule, root, settings, pd.Timestamp(base.evaluation_start))
    if hashes != _fingerprint(package_root):
        raise ValueError("research source changed during the comparison")
    pool = execution.loc[execution.strategy.eq(POOL)]
    summary = {"price_cutoff": str(base.end), "data_release": base.data_release, "new_32_sessions_used": False,
               "shared_scores": len(shared), "decisions": len(decisions), "top_n": base.top_n,
               "minimum_common_candidates": min(len(t.weights) for t in schedule[POOL]),
               "maximum_common_candidates": max(len(t.weights) for t in schedule[POOL]),
               "median_pool_target_count": float(pool.target_stock_count.median()),
               "median_pool_actual_count": float(pool.actual_stock_count.median()),
               "median_pool_target_stocks_held": float(pool.target_stocks_held.median()),
               "average_top_selection_overlap": float(pd.DataFrame(overlap).overlapping_stocks.mean()),
               "prediction": predictive, "audits": audits, "source_unchanged": True}
    _write_json(root / "summary.json", summary)
    from quantumn.reporting.common_benchmark import render
    render(root)
    print(f"Report: {root / 'report.html'}", flush=True)
    return root


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("configs/common_benchmark.toml"))
    run(parser.parse_args().config)


if __name__ == "__main__":
    main()
