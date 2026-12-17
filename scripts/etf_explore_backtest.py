"""Evaluate registered ETF expressions with the archived daily execution ledger."""
import argparse
import ast
import json
import operator
from pathlib import Path
import sys

import numpy as np
import pandas as pd

import matplotlib.pyplot as plt
from quantumn.strategies.etf_allocation import weights
from quantumn.strategies.etf_forward_v1 import CODES, close_location_scores
from quantumn.data.etf_sessions import FIRST_EXTENSION, market_cache
from rebuild_etf_inputs import SNAPSHOT, multiplier, read_snapshot
from etf_rebuilt_account import INITIAL_CASH, run_daily
from track_etf_forward import ARCHIVE as CORE


def signal(expression, fields):
    """Evaluate causal expressions independently for each ETF."""
    binary = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
    comparisons = {ast.Gt: operator.gt, ast.Lt: operator.lt, ast.GtE: operator.ge, ast.LtE: operator.le}
    tree = ast.parse(expression.replace("&&", " and ").replace("||", " or ").strip(), mode="eval")
    if len(list(ast.walk(tree))) > 100:
        raise ValueError("公式超过 100 个语法节点")

    def evaluate(n):
        if isinstance(n, ast.BoolOp):
            parts = [evaluate(v) for v in n.values]
            if not all(isinstance(v, pd.DataFrame) and all(v.dtypes == bool) for v in parts):
                raise ValueError("逻辑运算只接受布尔序列")
            combined = parts[0]
            for part in parts[1:]:
                combined = combined & part if isinstance(n.op, ast.And) else combined | part
            return combined
        if isinstance(n, ast.Name) and n.id in fields:
            return fields[n.id]
        if isinstance(n, ast.Constant) and type(n.value) in (float, int) and abs(n.value) <= 10000:
            return n.value
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -evaluate(n.operand)
        if isinstance(n, ast.BinOp) and type(n.op) in binary:
            result = binary[type(n.op)](evaluate(n.left), evaluate(n.right))
            return result.replace([np.inf, -np.inf], np.nan) if isinstance(result, pd.DataFrame) else result
        if isinstance(n, ast.Compare) and len(n.ops) == 1 and type(n.ops[0]) in comparisons:
            left, right = evaluate(n.left), evaluate(n.comparators[0])
            return comparisons[type(n.ops[0])](left, right)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and not n.keywords:
            name = n.func.id
            if name in ("ABS", "POS") and len(n.args) == 1:
                series = evaluate(n.args[0])
                if isinstance(series, pd.DataFrame):
                    return series.abs() if name == "ABS" else series.clip(lower=0)
            if name == "LAG" and len(n.args) == 2:
                width = n.args[1]
                if isinstance(width, ast.Constant) and type(width.value) is int and 1 <= width.value <= 20:
                    series = evaluate(n.args[0])
                    if isinstance(series, pd.DataFrame):
                        return series.shift(width.value)
            if name in ("SUM", "MAX", "MIN", "MEAN", "STD") and len(n.args) == 2:
                width = n.args[1]
                if isinstance(width, ast.Constant) and type(width.value) is int and 2 <= width.value <= 20:
                    series = evaluate(n.args[0])
                    if isinstance(series, pd.DataFrame):
                        return getattr(series.rolling(width.value), name.lower())()
        raise ValueError("不支持的公式语法：" + ast.dump(n)[:180])

    result = evaluate(tree.body)
    if not isinstance(result, pd.DataFrame) or not all(result.dtypes == bool):
        raise ValueError("减仓条件必须返回逐日布尔值")
    return result


def market_inputs(end):
    nav, days = None, None
    if (CORE / "frequency/frequency.py").is_file():
        from study_etf_trend_eligibility import HISTORY
        nav = pd.read_csv(HISTORY / "common_adjusted_nav.csv", index_col="date")[list(CODES)].loc[:end]
        quotes = {c: pd.read_csv(HISTORY / f"{c}_exchange.csv", index_col="date").loc[nav.index] for c in CODES}
        audit = pd.read_csv(CORE / "allocation_signals/close_signal/price_audit.csv", dtype={"etf": str})
        mult = audit.pivot(index="date", columns="etf", values="multiplier").loc[nav.index, list(CODES)]
        days = set(pd.read_csv(CORE / "breadth/breadth.csv").date) & set(nav.index)
        if end >= FIRST_EXTENSION:
            extension = market_cache(CORE.parents[1])["sessions"]
            if end not in extension:
                raise ValueError(f"三只 ETF 未同步至 {end}，请先同步收盘数据")
            for code in CODES:
                extra = pd.DataFrame.from_dict({d: q[code] for d, q in extension.items() if d <= end},
                                               orient="index").sort_index()
                extra["volume_lots"] = extra.shares / 100
                extra.index.name = "date"
                quotes[code] = pd.concat([quotes[code], extra[["open", "close", "high", "low", "volume_lots", "amount_cny"]]])
            mult = mult.reindex(quotes[CODES[0]].index).ffill()
            # run_account iterates the index. This policy uses observed price ranks only.
            days.update(extra.index)
            days.add(nav.index[-1])
            nav = nav.reindex(mult.index)
    else:
        full = read_snapshot()
        common = full[CODES[0]].loc[:end].index
        if common.empty or common[-1] != end:
            raise ValueError(f"重建行情未覆盖 {end}")
        quotes = {c: full[c].loc[common] for c in CODES}
        mult = pd.DataFrame({c: multiplier(common, c) for c in CODES})
    opening, closing = [pd.DataFrame({c: q[col] for c, q in quotes.items()}) for col in ("open", "close")]
    level = (closing * 1000).round() * mult
    return quotes, opening, closing, level, nav, days


def development_evidence(cutoff):
    quotes, _, _, level, _, _ = market_inputs(cutoff)
    window = level.tail(21)
    if len(window) != 21 or window.index[-1] != cutoff:
        raise ValueError("开发期末缺少完整的 20 日收益窗口")
    returns = window.pct_change(fill_method=None).iloc[1:]
    return dict(as_of=cutoff, first_close=window.index[0], sessions=20, etfs={
        c: dict(return_pct=round(float(100 * (window[c].iloc[-1] / window[c].iloc[0] - 1)), 3),
                largest_daily_return_pct=round(float(100 * returns[c].max()), 3),
                positive_days=int(returns[c].gt(0).sum()),
                mean_amount_cny=round(float(quotes[c].loc[returns.index, "amount_cny"].mean()), 2))
        for c in CODES})


def simulate(plan, dest, phase, predictions=None):
    if plan.get("strategy_mode") == "reports":
        raise ValueError("按最新报告登记的候选不能用于旧开发期或旧验证期")
    end = plan["cutoff"] if phase == "development" else plan["end"]
    quotes, opening, closing, level, nav, days = market_inputs(end)
    archived = nav is not None
    if archived:
        from study_etf_trend_eligibility import run_account, verify
    fields = {"r": level.pct_change(fill_method=None),
              "amount": pd.DataFrame({c: q.amount_cny for c, q in quotes.items()})}
    gain = level.pct_change(20, fill_method=None)
    cohort = ((gain >= plan["gain_low"]) & (gain <= plan["gain_high"]) if predictions is None
              else pd.DataFrame(True, index=gain.index, columns=gain.columns))
    if plan.get("ticker"):
        cohort.loc[:, cohort.columns != plan["ticker"]] = False
    ranks = close_location_scores(quotes).rank(axis=1)
    start_amount = INITIAL_CASH
    report, curves = [], {}
    refdir = CORE / "allocation_signals/trend_zone"
    dest.mkdir()
    for spec in [{"id": "baseline"}, *plan["candidates"]]:
        key = spec["id"]
        cut = cohort & False
        reductions = None
        if key != "baseline":
            try:
                if predictions is None:
                    cut = cohort & signal(spec["expression"], fields)
                else:
                    forecast = predictions.reindex(index=gain.index, columns=gain.columns)
                    if plan.get("rule"):
                        from quantumn.rd_policies import fraction
                        reductions = forecast.apply(lambda col: col.map(lambda score: fraction(score, plan["rule"])))
                        cut = cohort & reductions.gt(0)
                    else:
                        cut = cohort & forecast.lt(plan.get("threshold_bp", 0)/10000)
            except (SyntaxError, ValueError, ArithmeticError) as exc:
                report.append({"id": key, "error": str(exc)})
                continue

        def policy(values, i, core):
            base = weights("A", gain.iloc[i].gt(0).to_numpy(), ranks.iloc[i].to_numpy(), core)
            retained = 1-reductions.iloc[i].to_numpy() if reductions is not None else plan.get("retain_pct", 50)/100
            return np.where(cut.iloc[i], core + (base - core) * retained, base)

        if archived:
            daily, fills, targets = run_account(key, .10, nav, opening, closing, days, policy, band=.05)
            verify(daily, fills, closing)
        else:
            daily, fills, targets = run_daily(key, opening, closing, policy)
            if key == "baseline" and end == "2026-11-17":
                # Independent rounded checkpoints in docs/三只ETF分配信号.md.
                equity = daily.equity
                observed = [100*(equity.iloc[-1]/INITIAL_CASH-1),
                            100*(1-equity/equity.cummax().clip(lower=INITIAL_CASH)).max()]
                np.testing.assert_allclose(observed, [97.29, 35.49], rtol=0, atol=.005)
                if len(daily) != 367 or len(fills) != 345:
                    raise ValueError("重建基线与原文档的交易日数或成交笔数不符")
        if archived and key == "baseline":
            for actual, file, idx in ((daily, "accounts", ["date"]), (targets, "targets", ["execution_date", "etf"])):
                old = pd.read_csv(refdir / (file + ".csv"), dtype={"etf": str}).query("scenario=='daily_binary_0.00'")
                daycol = idx[0]
                old = old.loc[old[daycol] <= end]
                overlap = actual.loc[actual[daycol] <= old[daycol].max()]
                pd.testing.assert_frame_equal(overlap.set_index(idx).drop(columns="scenario"),
                                              old.set_index(idx).drop(columns="scenario"),
                                              check_dtype=False, atol=1e-6, rtol=0)
        ledger = daily.set_index("date")
        curves[key] = ledger.equity
        period = ledger if phase == "development" else ledger.loc[ledger.index > plan["cutoff"]]
        if period.empty:
            raise ValueError("研究区间没有交易日")
        equity = period.equity
        start_amount = INITIAL_CASH if phase == "development" else ledger.equity.loc[:plan["cutoff"]].iloc[-1]
        orders = fills.loc[fills.execution_date.isin(period.index)]
        quantities = orders.groupby(["execution_date","etf"]).shares.sum()
        if key == "baseline":
            baseline_quantities = quantities
        differences = quantities.sub(baseline_quantities, fill_value=0)
        changed_days = differences[differences.ne(0)].index.get_level_values("execution_date").nunique()
        contributions = {}
        for code in CODES:
            trades = orders.loc[orders.etf == code]
            initial_value = 0.
            if phase != "development":
                prev = ledger.loc[:plan["cutoff"]].iloc[-1]
                initial_value = prev["shares_" + code] * closing.at[prev.name, code]
            end_value = period.iloc[-1]["shares_" + code] * closing.at[equity.index[-1], code]
            contributions[code] = float(end_value - initial_value - (trades.shares * trades.fill_price + trades.commission).sum())
        np.testing.assert_allclose(sum(contributions.values()), equity.iloc[-1] - start_amount, atol=1e-6, rtol=0)
        ret = equity.pct_change()
        ret.iloc[0] = equity.iloc[0] / start_amount - 1
        monthly = (1 + ret).groupby(equity.index.str[:7]).prod() - 1
        used = targets.loc[~targets.initial & targets.execution_date.isin(period.index)]
        triggers = {code: int(cut.loc[used.loc[used.etf == code, "signal_date"], code].sum()) for code in CODES}
        source = CORE if archived else SNAPSHOT
        if archived and end >= FIRST_EXTENSION:
            source = CORE.parents[1] / "etf_market/closed.json"
        row = dict(id=key, changed_days=int(changed_days), data_source=str(source), from_day=period.index[0], to_day=period.index[-1],
                   net_pct=float(100*(equity.iloc[-1]/start_amount-1)),
                   max_drawdown_pct=float(100*(1-equity/equity.cummax().clip(lower=start_amount)).max()),
                   avg_invested_pct=float(100*(1-period.cash_weight.mean())), cost_cny=float((period.fees+period.slippage).sum()),
                   turnover=float(period.turnover.sum()), orders=len(orders), triggers=triggers,
                   worst_month=monthly.idxmin(), worst_month_pct=float(100*monthly.min()), pnl_cny=contributions)
        base = report[0] if report else row
        row["gain_pp"] = row["net_pct"] - base["net_pct"]
        row["pnl_delta_cny"] = {c: contributions[c] - base["pnl_cny"][c] for c in CODES}
        report.append(row)
        for fname, frame in (("account", daily), ("orders", fills), ("targets", targets)):
            frame.to_csv(dest / f"{key}_{fname}.csv", index=False)
    (dest / "metrics.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    equity = pd.DataFrame(curves) / INITIAL_CASH
    fig, axes = plt.subplots(2, 1, sharex=True, layout="constrained", figsize=(10, 6))
    equity.index = pd.to_datetime(equity.index)
    equity.plot(ax=axes[0], ylabel="Net equity")
    ((equity/equity.cummax().clip(lower=1)-1)*100).plot(ax=axes[1], ylabel="Drawdown (%)", legend=False)
    if phase != "development":
        for ax in axes:
            ax.axvline(pd.Timestamp(plan["cutoff"]), linestyle=":", color="gray")
    fig.savefig(dest / "comparison.png", dpi=140)
    plt.close(fig)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("plan", type=Path)
    parser.add_argument("phase", choices=("development", "validation", "evidence", "check-expression"))
    args = parser.parse_args()
    if args.phase == "check-expression":
        # Syntax and return type only. No market data is exposed to the proposer.
        series = pd.DataFrame({"ETF": np.linspace(.002, .02, 41)})
        try:
            signal(json.load(sys.stdin)["expression"], {"r": series, "amount": series * 1e9})
        except (SyntaxError, ArithmeticError, ValueError) as exc:
            print(json.dumps({"error": str(exc)}))
        else:
            print("{}")
        sys.exit()
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    if args.phase == "evidence":
        evidence = development_evidence(plan["cutoff"])
        if plan.get("ticker"):
            evidence["etfs"] = {plan["ticker"]: evidence["etfs"][plan["ticker"]]}
        print(json.dumps(evidence, allow_nan=False))
    else:
        simulate(plan, args.plan.parent / args.phase, args.phase)
