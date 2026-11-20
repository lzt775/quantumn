"""Replay the archived daily three-ETF baseline with market-wide risk signals."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from quantumn.data.binary_quotes import read_binary_slice

PROJECT = Path(__file__).resolve().parents[1]
ARCHIVE = PROJECT / "outputs/01a0d206-1797-72e3-a158-b2dea8197a7e/etf_core_cash_20261118"
OUT = PROJECT / "outputs/etf_market_environment"
# Use the very same historical execution model as the published baseline.
sys.path.insert(0, str(ARCHIVE / "frequency"))
from frequency import CODES, HISTORY, INITIAL_CASH, dynamic, plt, run_account, summarize, verify


def signals():
    breadth = pd.read_csv(ARCHIVE / "breadth/breadth.csv", index_col="date")
    data_dir = PROJECT / "qlib_data/cn_data_2026-11-16"
    calendar = pd.Index((data_dir / "calendars/day.txt").read_text().split())
    start = calendar.get_loc(breadth.index[0]) - 272
    stop = calendar.get_loc(breadth.index[-1]) + 1
    close = pd.Series(read_binary_slice(data_dir, "sh000300", "close", start, stop),
                      index=calendar[start:stop])
    vol = close.pct_change(fill_method=None).rolling(20).std()
    breadth["vol20"] = vol
    breadth["prior_252_q75"] = vol.shift(1).rolling(252).quantile(.75)
    assert breadth.notna().all().all() and close.gt(0).all()
    np.testing.assert_allclose(close.pct_change(20).loc[breadth.index], breadth.index_return20, atol=1e-6)
    breadth["high_vol"] = breadth.vol20 > breadth.prior_252_q75
    breadth["either"] = breadth.weak | breadth.high_vol
    return breadth


def match_cash(simulate, goal):
    # Fit only the mean realized cash weight. Lots and the trading band make
    # exposure a step function, so retain the smallest observed cash mismatch.
    low, high = 0., 1.
    best_gap = float("inf")
    for _ in range(16):
        scale = (low + high) / 2
        account = simulate(scale)
        gap = account[0].cash_weight.mean() - goal
        if abs(gap) < best_gap:
            best_gap, best = abs(gap), (scale, account)
        if abs(gap) <= .0005:
            break
        if gap > 0:
            low = scale
        else:
            high = scale
    return best


def main():
    market = signals()
    nav = pd.read_csv(HISTORY / "common_adjusted_nav.csv", index_col="date")[list(CODES)]
    quotes = {c: pd.read_csv(HISTORY / f"{c}_exchange.csv", index_col="date") for c in CODES}
    opening, closing = [pd.DataFrame({c: q.loc[nav.index, f] for c,q in quotes.items()})
                        for f in ("open", "close")]
    days = set(market.index)
    base = {d: dynamic(nav, nav.index.get_loc(d), .10) for d in days}

    def simulate(key, factors):
        def policy(values, i, core):
            day = values.index[i]
            return core + (base[day] - core) * factors.at[day]
        return run_account(key, .10, nav, opening, closing, days, policy, band=.05)

    def constant(value):
        return pd.Series(value, index=market.index)

    summary, accounts, trades = [], [], []
    def save(key, result, multiplier=None):
        account, orders, _ = result
        verify(account, orders, closing)
        summary.append(dict(rule=key, constant_multiplier=multiplier, **summarize(account, orders)))
        accounts.append(account)
        trades.append(orders)

    save("baseline", simulate("baseline", constant(1.)))
    for key in ("weak", "high_vol", "either"):
        scale = 1. - .5 * market[key].astype(float)
        result = simulate(key, scale)
        save(key, result)
        matched = key + "_cash"
        mult, comparison = match_cash(lambda m: simulate(matched, constant(m)), result[0].cash_weight.mean())
        save(matched, comparison, mult)

    archived = pd.read_csv(ARCHIVE/"breadth/accounts.csv")
    records = pd.concat(accounts, ignore_index=True)
    eq = records.pivot(index="date", columns="scenario", values="equity")
    for key, old in [("baseline", "daily_0"), ("weak", "daily_1")]:
        archived_eq = archived.loc[archived.scenario==old].set_index("date").equity
        assert archived_eq.index.equals(eq.index)
        np.testing.assert_allclose(eq[key], archived_eq, atol=1e-6, rtol=0)

    daily_returns = eq.pct_change()
    daily_returns.iloc[0] = eq.iloc[0]/INITIAL_CASH-1
    results = pd.DataFrame(summary).set_index("rule")
    for key in results.index:
        ret = daily_returns[key]
        difference = (ret - daily_returns.baseline)*10000
        results.loc[key, "baseline_up_day_gap_bp"] = difference[daily_returns.baseline>0].mean()
        results.loc[key, "baseline_down_day_gap_bp"] = difference[daily_returns.baseline<0].mean()
        for year, group in ret.groupby(ret.index.str[:4]):
            results.loc[key, "net_"+year+"_pct"] = ((1+group).prod()-1)*100
    OUT.mkdir(exist_ok=True)
    for name, frame in [("summary", results), ("signals", market), ("accounts", records),
                        ("trades", pd.concat(trades, ignore_index=True))]:
        frame.to_csv(OUT/f"{name}.csv", index=name in ("summary","signals"), encoding="utf-8-sig")

    plt.rcParams.update({"font.family":"Microsoft YaHei", "axes.unicode_minus":False})
    fig, (a,b) = plt.subplots(1,2, figsize=(11,4), layout="constrained", width_ratios=[1.4,1])
    colors = ["#435363","#31806e","#be7646","#5f69a7"]
    labels = ["原策略","仅广度","仅波动","任一触发"]
    keys = ["baseline","weak","high_vol","either"]
    for k, label, color in zip(keys,labels,colors):
        a.plot(pd.to_datetime(eq.index),eq[k]/INITIAL_CASH,label=label,color=color,lw=1.4)
    a.set(ylabel="扣费净值（初始值为 1）",title="同一资金与交易条件")
    a.tick_params(axis="x",rotation=30)
    a.legend(frameon=False,ncols=2)
    ix=np.arange(3)
    for offset, suffix, label, color in [(-.19,"","环境信号","#31806e"),(.19,"_cash","近似同仓位对照","#9c896b")]:
        bars=b.bar(ix+offset,[results.at[k+suffix,"net_pct"] for k in keys[1:]],.36,label=label,color=color)
        b.bar_label(bars,fmt="%.1f",fontsize=9)
    b.set(xticks=ix,xticklabels=labels[1:],ylabel="累计净收益（%）",title="以相近的实际平均现金比较")
    b.margins(y=.2)
    b.legend(frameon=False,fontsize=8,loc="lower right")
    fig.savefig(OUT/"comparison.png",dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    main()
