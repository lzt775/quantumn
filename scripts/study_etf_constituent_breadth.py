"""Paired historical allocation study using dated CSI constituent evidence."""
from pathlib import Path
import sys
from zipfile import ZipFile
from xml.etree import ElementTree

import numpy as np
import pandas as pd
from bs4 import BeautifulSoup
import qlib
from qlib.constant import REG_CN
from qlib.data import D

PROJECT = Path(__file__).resolve().parents[1]
OUT = PROJECT / "outputs/etf_constituent_breadth"
ARCHIVE = PROJECT / "outputs/01a0d206-1797-72e3-a158-b2dea8197a7e"
ALLOCATION = ARCHIVE / "etf_core_cash_20261118/allocation_signals"
sys.path.insert(0, str(ALLOCATION))
from study import CODES, HISTORY, scores, run_account, verify, summarize, plt

INDEX = {"588170": "950125", "588060": "000688", "515050": "931079"}
# Official 2026-08-28 notice, effective after the 2026-09-11 close.
REMOVED = {"688065", "688297", "688538", "688608", "688617"}
ADDED = {"688002", "688629", "688729", "688775", "688820"}
FIRST, SWITCH, LAST = "2026-06-30", "2026-09-14", "2026-11-16"


def dated_members():
    try:
        import xlrd
    except ImportError:
        sys.path.insert(0, str(next((ARCHIVE / "etf_three_way_20261117/tools").glob("xlrd-*.whl"))))
        import xlrd
    with ZipFile(OUT / "temp_change_20260909.xlsx") as book:
        strings = ElementTree.fromstring(book.read("xl/sharedStrings.xml"))
        assert not set(INDEX.values()).intersection("".join(item.itertext()) for item in strings)
    periods = []
    for etf, index in INDEX.items():
        snapshots = []
        for kind, day in (("closeweight", "20261030"), ("cons", "20261118")):
            sheet = xlrd.open_workbook(str(OUT / f"{index}_{kind}_{day}.xls")).sheet_by_index(0)
            assert set(sheet.col_values(0)[1:]) == {day} and set(sheet.col_values(1)[1:]) == {index}
            members = set(sheet.col_values(4)[1:])
            assert len(members) == sheet.nrows - 1 == (30 if index == "950125" else 50)
            snapshots.append(members)
        current, later = snapshots
        assert current == later
        earlier = current
        if index == "000688":
            assert ADDED <= current and not REMOVED.intersection(current)
            earlier = (current - ADDED) | REMOVED
        html = BeautifulSoup((OUT / f"{etf}_holdings_202606.html").read_text("utf8"), "html.parser")
        table = next(t for t in html.find_all("table") if FIRST in t.find_previous("h4").get_text())
        ranked = [row.select("td")[1].get_text(strip=True) for row in table.select("tbody tr")]
        assert set(ranked[:len(earlier)]) == earlier
        for start, end, stocks in [(FIRST, "2026-09-11", earlier), (SWITCH, LAST, current)]:
            periods.extend((etf, start, end, ("SH" if code.startswith("6") else "SZ") + code)
                           for code in sorted(stocks))
    return pd.DataFrame(periods, columns=["etf", "start", "end", "stock"])


def measure_breadth(periods):
    qlib.init(provider_uri=str(PROJECT / "qlib_data/cn_data_2026-11-16"), region=REG_CN, kernels=1)
    prices = D.features(sorted(set(periods.stock)), ["$close", "$volume"],
                        start_time="2026-05-15", end_time=LAST)
    close = prices["$close"].unstack("instrument")
    close = close.where(close.gt(0) & prices["$volume"].unstack("instrument").gt(0))
    calendar = D.calendar(start_time="2026-05-15", end_time=LAST)
    close = close.reindex(calendar)
    mean = close.rolling(20, min_periods=20).mean()
    frames = []
    for (etf, start, end), rows in periods.groupby(["etf", "start", "end"]):
        window = mean.loc[start:end, rows.stock]
        valid = window.notna().sum(axis=1)
        above = close.loc[window.index, rows.stock].gt(window).sum(axis=1)
        frames.append(pd.DataFrame(dict(etf=etf, members=len(rows), valid=valid, above=above,
                                        breadth=above/valid, coverage=valid/len(rows))))
    frame = pd.concat(frames).rename_axis("date").reset_index()
    frame["date"] = frame.date.dt.strftime("%Y-%m-%d")
    return frame.sort_values(["date", "etf"])


def simulate(breadth):
    participation = breadth.pivot(index="date", columns="etf", values="breadth")[list(CODES)]
    usable = breadth.groupby("date").coverage.min().ge(.95)
    return simulate_ranked_overlay(participation, usable, "breadth")


def simulate_ranked_overlay(participation, usable, signal_name):
    """Run the same two allocation baselines with an equal-rank signal overlay."""
    quotes = {c: pd.read_csv(HISTORY / f"{c}_exchange.csv", index_col="date") for c in CODES}
    levels = pd.read_csv(ALLOCATION / "close_signal/price_audit.csv", dtype={"etf": str})
    levels = levels.pivot(index="date", columns="etf", values="comparable_close")[list(CODES)]
    levels = levels.loc[:"2026-11-17"]
    quotes = {c: q.loc[levels.index] for c, q in quotes.items()}
    opening, closing = [pd.DataFrame({c: q[field] for c, q in quotes.items()}) for field in ("open", "close")]
    change = levels.pct_change(20, fill_method=None)
    exposure = change.gt(0).sum(axis=1)/3
    strength = scores(levels, quotes, location_only=True)["pressure"]
    decisions = list(levels.loc[FIRST:LAST].index)
    assert list(participation.index) == decisions and levels.index[-2] == LAST
    summaries, accounts, trades, plans = [], [], [], []
    for name, score in (("trend", change), ("pressure", strength)):
        ranks = score.loc[decisions, list(CODES)].rank(axis=1)
        assert ranks.notna().all().all()
        combined = (ranks + participation.rank(axis=1))/2
        combined.loc[~usable] = ranks.loc[~usable]
        for label, rank in ((name, ranks), (name + "_" + signal_name, combined)):
            def weights(frame, i, core):
                date = frame.index[i]
                return core + (1-3*core)*exposure[date]*rank.loc[date].to_numpy()/6
            daily, orders, targets = run_account(label, .10, levels, opening, closing, set(decisions), weights, band=.05)
            verify(daily, orders, closing)
            summaries.append(dict(strategy=label, **summarize(daily, orders)))
            accounts.append(daily)
            trades.append(orders)
            plans.append(targets)
    plans = pd.concat(plans)
    cash_targets = plans.pivot_table(index="execution_date", columns="scenario", values="target_cash_weight")
    np.testing.assert_allclose(cash_targets.sub(cash_targets.iloc[:, 0], axis=0), 0, atol=1e-12)
    return pd.DataFrame(summaries), pd.concat(accounts), pd.concat(trades), plans


def paired_attribution(accounts, trades, signal_name="breadth"):
    rows = []
    curve = accounts.pivot(index="date", columns="scenario", values="equity")
    terminal = accounts.groupby("scenario").last()
    for base in ("trend", "pressure"):
        added = base + "_" + signal_name
        difference = curve[added] - curve[base]
        monthly = difference.diff().fillna(difference.iloc[0]).groupby(difference.index.str[:7]).sum()
        rows.extend((base, "month", month, value) for month, value in monthly.items())
        stock_total = 0
        for code in CODES:
            price = pd.read_csv(HISTORY / f"{code}_exchange.csv", index_col="date").at[curve.index[-1], "close"]
            fills = trades.loc[trades.etf == code]
            cashflows = (-fills.shares*fills.fill_price-fills.commission).groupby(fills.scenario).sum()
            pnl = terminal["shares_"+code]*price + cashflows
            delta = pnl[added] - pnl[base]
            rows.append((base, "etf", code, delta))
            stock_total += delta
        np.testing.assert_allclose([stock_total, monthly.sum()], difference.iloc[-1], atol=1e-6)
    return pd.DataFrame(rows, columns=["baseline", "dimension", "label", "increment_cny"])


def main():
    members = dated_members()
    breadth = measure_breadth(members)
    summary, accounts, trades, plans = simulate(breadth)
    for name, frame in (("members", members), ("breadth", breadth), ("summary", summary),
                        ("accounts", accounts), ("trades", trades), ("plans", plans),
                        ("attribution", paired_attribution(accounts, trades))):
        frame.to_csv(OUT / f"{name}.csv", index=False, encoding="utf-8-sig")
    plt.rcParams.update({"font.family": "Microsoft YaHei", "axes.unicode_minus": False})
    fig, axes = plt.subplots(2, 1, figsize=(9, 6), layout="constrained", sharex=True)
    labels = {"trend": "趋势", "pressure": "收盘位置"}
    for key, group in accounts.groupby("scenario"):
        base, _, addition = key.partition("_")
        axes[0].plot(pd.to_datetime(group.date), group.equity/100000,
                     label=labels[base] + ("＋参与度" if addition else ""),
                     color="#00776b" if base == "trend" else "#aa570e", ls="-" if addition else "--")
    for code, group in breadth.groupby("etf"):
        axes[1].plot(pd.to_datetime(group.date), 100*group.breadth, label=code, lw=1.3)
    for ax, ylabel in zip(axes, ("扣费净值（初始 1）", "站上 20 日均线的成份股（%）")):
        ax.set_ylabel(ylabel)
        ax.legend(ncol=4, fontsize=9, frameon=False)
        ax.grid(alpha=.2)
    axes[0].set_title("保持总目标仓位相同，比较机动资金的分配方式")
    fig.savefig(OUT / "comparison.png", dpi=150)
    print(summary.round(3).to_string(index=False))
    print(breadth.groupby("etf").agg(days=("date", "size"), min_coverage=("coverage", "min")))


if __name__ == "__main__":
    main()
