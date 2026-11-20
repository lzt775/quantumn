"""Compare ETF-specific eligibility for the discretionary sleeve with the frozen daily rule."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from quantumn.strategies.etf_forward_v1 import close_location_scores

PROJECT = Path(__file__).resolve().parents[1]
CORE = PROJECT / "outputs/01a0d206-1797-72e3-a158-b2dea8197a7e/etf_core_cash_20261118"
OUT = PROJECT / "outputs/etf_trend_eligibility"
sys.path.insert(0, str(CORE / "frequency"))
from frequency import CODES, HISTORY, INITIAL_CASH, plt, run_account, summarize, verify

LABELS = {"A": "原规则", "B": "弱势额度转给强势", "C": "弱势额度留现金"}


def weights(rule, positive, ranks, core):
    # Match the frozen order of operations at whole-lot rounding boundaries.
    base = np.full(3, core + (1-3*core)*positive.sum()/9)
    fraction = ranks / ranks.sum()
    if rule == "B" and positive.any():
        fraction = ranks * positive / ranks[positive].sum()
    if rule == "C":
        fraction = fraction * positive
    return core + (base.sum()-3*core)*fraction


def marginal_fills(trades, op, cl, multiplier, initial_date):
    """Signed cash-versus-fill P&L at a mark, charging the observed trade once."""
    records = []
    for code, orders in trades.groupby("etf"):
        orders = orders.sort_values("execution_date")
        next_dates = orders.execution_date.shift(-1)
        for t, next_date in zip(orders.itertuples(), next_dates):
            if t.execution_date == initial_date:
                continue
            i = cl.index.get_loc(t.execution_date)
            for horizon in ("1日", "5日", "下次成交"):
                if horizon == "下次成交":
                    end = next_date
                    prices = op
                else:
                    j = i + (4 if horizon == "5日" else 0)
                    end = cl.index[j] if j < len(cl) else None
                    prices = cl
                pnl = np.nan
                if pd.notna(end):
                    mark = prices.at[end, code] * multiplier.at[end, code] / multiplier.at[t.execution_date, code]
                    pnl = t.shares * (mark - t.fill_price) - t.commission
                records.append(dict(scenario=t.scenario, etf=code, side="加仓" if t.shares>0 else "减仓",
                                    signal=t.signal_date, entry=t.execution_date, shares=t.shares, open=t.raw_open,
                                    commission=t.commission, slippage=t.slippage, horizon=horizon, end=end,
                                    marginal_cny=pnl))
    return pd.DataFrame(records)


def study():
    nav = pd.read_csv(HISTORY/"common_adjusted_nav.csv", index_col="date")[list(CODES)]
    quotes = {c: pd.read_csv(HISTORY/f"{c}_exchange.csv", index_col="date").loc[nav.index] for c in CODES}
    op, cl = (pd.DataFrame({c:q[col] for c,q in quotes.items()}) for col in ("open", "close"))
    audit = pd.read_csv(CORE/"allocation_signals/close_signal/price_audit.csv", dtype={"etf":str})
    mult = audit.pivot(index="date", columns="etf", values="multiplier").loc[nav.index, list(CODES)]
    levels = (cl * 1000).round() * mult
    ret = levels.pct_change(20, fill_method=None)
    ranks = close_location_scores(quotes).rank(axis=1)
    dates = set(pd.read_csv(CORE/"breadth/breadth.csv").date)
    assert ret.loc[sorted(dates)].notna().all().all() and ranks.loc[sorted(dates)].notna().all().all()
    trend = ret.gt(0)
    refdir = CORE/"allocation_signals/trend_zone"
    ref = pd.read_csv(refdir/"accounts.csv").query("scenario=='daily_binary_0.00'")
    refplans = pd.read_csv(refdir/"targets.csv", dtype={"etf":str}).query("scenario=='daily_binary_0.00'")
    tables = {k:[] for k in ("summary","accounts","targets","fills","trade_windows","contribution_daily")}
    for rule in LABELS:
        def policy(values, i, core):
            return weights(rule, trend.iloc[i].to_numpy(), ranks.iloc[i].to_numpy(), core)
        daily, trades, plans = run_account(rule, .10, nav, op, cl, dates, policy, band=.05)
        verify(daily, trades, cl)
        if rule == "A":
            for actual, saved, keys in ((daily, ref, ["date"]), (plans, refplans, ["execution_date","etf"])):
                left, right = [v.set_index(keys).drop(columns="scenario") for v in (actual, saved)]
                pd.testing.assert_frame_equal(left, right, check_dtype=False, rtol=0, atol=1e-6)
        plans["trend_pct"] = [100*ret.at[d,c] for d,c in zip(plans.signal_date,plans.etf)]
        active = plans.loc[~plans.initial]
        total = active.groupby("signal_date").target_weight.sum()
        expected = .3 + .7*trend.loc[total.index].mean(axis=1)
        if rule == "C":
            assert (total <= expected+1e-12).all()
        else:
            np.testing.assert_allclose(total, expected, rtol=0, atol=1e-12)
        if rule != "A":
            np.testing.assert_allclose(active.loc[active.trend_pct<=0,"target_weight"], .1)
        ledger = daily.set_index("date")
        marked = pd.DataFrame(index=ledger.index)
        for code in CODES:
            t = trades.loc[trades.etf==code]
            cash_flow = (-t.shares*t.fill_price-t.commission).groupby(t.execution_date).sum()
            marked[code] = ledger["shares_"+code]*cl.loc[ledger.index,code]+cash_flow.reindex(ledger.index,fill_value=0).cumsum()
        np.testing.assert_allclose(marked.sum(axis=1), ledger.equity-INITIAL_CASH, atol=1e-6,rtol=0)
        marks = marked.rename_axis(columns="etf").stack().rename("net_pnl_cny").reset_index().assign(scenario=rule)
        results = {"summary":pd.DataFrame([dict(scenario=rule, **summarize(daily,trades))]),
                   "accounts":daily, "targets":plans, "fills":trades, "contribution_daily":marks,
                   "trade_windows":marginal_fills(trades,op,cl,mult,ledger.index[0])}
        for k,v in results.items():
            tables[k].append(v)
    return {k:pd.concat(v,ignore_index=True) for k,v in tables.items()}


def main():
    tables = study()
    active = tables["trade_windows"]
    tables["trade_summary"] = active.groupby(["scenario","etf","side","horizon"]).marginal_cny.agg(
        valid="count", total="size", median_cny="median", mean_cny="mean",
        positive=lambda s:int(s.gt(0).sum())).reset_index()
    pnl = tables["contribution_daily"].pivot(index=["date","etf"],columns="scenario",values="net_pnl_cny")
    final = pnl.loc[pnl.index.get_level_values("date").max()].copy()
    for name in ("B","C"):
        final[name+"-A"] = final[name]-final.A
    tables["contributions"] = final.reset_index()
    nav = tables["accounts"].pivot(index="date",columns="scenario",values="equity")/INITIAL_CASH
    returns = nav.pct_change()
    returns.iloc[0] = nav.iloc[0]-1
    # Reuse the September comparison date already documented in the ETF study.
    cutoff = "2026-09-16"
    tables["periods"] = pd.DataFrame({
        "first_session_to_cutoff_pct": (nav.loc[cutoff] - 1) * 100,
        "after_cutoff_to_end_pct": (nav.iloc[-1] / nav.loc[cutoff] - 1) * 100,
    }).rename_axis("scenario").reset_index().assign(cutoff=cutoff)
    tables["market_days"] = returns.groupby(np.where(returns.A>=0,"基线上涨或持平日","基线下跌日")).mean().mul(100).rename_axis("condition").reset_index()
    plt.rcParams.update({"font.family":"Microsoft YaHei","axes.unicode_minus":False})
    fig,(a,b) = plt.subplots(2,1,sharex=True,figsize=(9.5,5.6),layout="constrained")
    nav.index = pd.to_datetime(nav.index)
    dd = (nav/nav.cummax().clip(lower=1)-1)*100
    for name,color in zip(LABELS,("#515f72","#ba641e","#18786d")):
        a.plot(nav.index,nav[name],label=name+" "+LABELS[name],color=color)
        b.plot(nav.index,dd[name],color=color)
    a.set(title="弱趋势 ETF 如何分配机动仓 · 三组同成本日频模拟",ylabel="扣费净值")
    b.set(ylabel="回撤（%）")
    a.legend(frameon=False,ncol=3)
    OUT.mkdir(exist_ok=True,parents=True)
    fig.savefig(OUT/"comparison.png",dpi=150)
    plt.close(fig)
    for k,v in tables.items():
        v.to_csv(OUT/f"{k}.csv",index=False,encoding="utf-8-sig")
    print(tables["summary"].round(2).to_string(index=False))
    print(final.round(2))


if __name__ == "__main__":
    main()
