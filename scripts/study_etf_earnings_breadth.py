"""Study operating-profit breadth using disclosed top holdings and dated filings."""
from decimal import Decimal
import json

import numpy as np
import pandas as pd
from study_etf_constituent_breadth import (
    ARCHIVE, CODES, FIRST, LAST, PROJECT, OUT as PRIOR_OUT, paired_attribution, plt,
    simulate_ranked_overlay,
)

OUT = PROJECT / "outputs/etf_earnings_breadth"
FUND = ARCHIVE / "etf_three_way_20261117"
PREVIOUS = {"2026-03-31": None, "2026-06-30": "2026-03-31", "2026-09-30": "2026-06-30"}


def latest_filing(versions, code, period, day):
    usable = [r for r in versions.get((code, period), []) if r["published_date"] < day]
    if not usable:
        return None
    latest_date = max(r["published_date"] for r in usable)
    latest = [r for r in usable if r["published_date"] == latest_date]
    assert len({(r.get("current"), r.get("prior")) for r in latest}) == 1
    return latest[0] if "current" in latest[0] else None


def signal_history(days):
    funds = json.loads((FUND / "fund_holdings.json").read_text("utf8"))
    reports = json.loads((OUT / "reports.json").read_text("utf8"))
    versions = {}
    for r in reports:
        versions.setdefault((r["code"], r["period_end"]), []).append(r)
    details, totals = [], []
    for day in days:
        period = "2026-03-31" if day < "2026-09-01" else "2026-06-30" if day < "2026-11-01" else "2026-09-30"
        for etf in CODES:
            fund = max((f for f in funds if f["etf"] == etf and f["published_date"] < day),
                       key=lambda f: (f["period_end"], f["published_date"]))
            disclosed = known = improving = Decimal(0)
            holdings = fund["holdings"]
            assert len({h["stock"] for h in holdings}) == len(holdings) == 10
            for h in holdings:
                stock = h["stock"]
                weight = Decimal(h["weight_pct"])
                disclosed += weight
                row = dict(date=day, etf=etf, stock=stock, weight=weight, fund_date=fund["published_date"],
                           fund_period=fund["period_end"], period=period)
                current = latest_filing(versions, stock, period, day)
                earlier = latest_filing(versions, stock, PREVIOUS[period], day)
                if current and (earlier or PREVIOUS[period] is None):
                    now, prior = [Decimal(current[k]) - (Decimal(earlier[k]) if earlier else 0)
                                  for k in ("current", "prior")]
                    known += weight
                    improving += weight * int(now > prior)
                    row.update(single_cny=now, prior_single_cny=prior, improved=now>prior,
                               filing=current["sha256"], previous_filing=earlier["sha256"] if earlier else "",
                               filing_date=current["published_date"])
                details.append(row)
            totals.append(dict(date=day, etf=etf, period=period, fund_period=fund["period_end"],
                               disclosed_pct=float(disclosed), matched_pct=float(known), improved_pct=float(improving),
                               breadth=float(improving/known) if known else np.nan,
                               eligible=known>=50 and known>=Decimal(".9")*disclosed))
    return pd.DataFrame(totals), pd.DataFrame(details)


def main():
    days = pd.read_csv(PRIOR_OUT/"accounts.csv").date.drop_duplicates()
    days = days[(days>=FIRST) & (days<=LAST)]
    history, details = signal_history(days)
    ranks_input = history.pivot(index="date", columns="etf", values="breadth")[list(CODES)]
    usable = history.groupby("date").eligible.all()
    summary, accounts, trades, plans = simulate_ranked_overlay(ranks_input, usable, "earnings")
    prior = pd.read_csv(PRIOR_OUT/"accounts.csv")
    for base in ("trend", "pressure"):
        original = prior.loc[prior.scenario==base].set_index("date")
        current = accounts.loc[accounts.scenario==base].set_index("date")
        pd.testing.assert_index_equal(original.index, current.index)
        np.testing.assert_allclose(original.equity, current.equity, rtol=0, atol=1e-6)
    attribution = paired_attribution(accounts, trades, "earnings")
    for name, frame in (("daily_signal", history), ("stock_evidence", details), ("summary", summary),
                        ("attribution", attribution), ("accounts", accounts), ("trades", trades), ("plans", plans)):
        frame.to_csv(OUT/f"{name}.csv", index=False, encoding="utf-8-sig")
    plt.rcParams.update({"font.family": "Microsoft YaHei", "axes.unicode_minus": False})
    fig, axes = plt.subplots(2, 1, figsize=(9, 6), sharex=True, layout="constrained")
    for name, label, color in (("trend", "趋势", "#00776b"), ("pressure", "收盘位置", "#aa570e")):
        for add, style in (("", "--"), ("_earnings", "-")):
            group = accounts[accounts.scenario == name+add]
            axes[0].plot(pd.to_datetime(group.date), group.equity/100000, color=color, ls=style,
                         label=label + ("＋盈利改善" if add else ""))
    for etf, group in history.groupby("etf"):
        axes[1].step(pd.to_datetime(group.date), 100*group.breadth, label=etf, where="post")
    axes[0].set(title="加入单季营业利润改善信号前后", ylabel="扣费净值（初始 1）")
    axes[1].set(ylabel="已匹配持仓中\n盈利改善的权重（%）", ylim=(0, 105))
    for ax in axes:
        ax.grid(alpha=.2)
        ax.legend(ncol=4, frameon=False, fontsize=9)
    fig.savefig(OUT/"comparison.png", dpi=150)
    print(summary.round(3).to_string(index=False))
    print("eligible dates", usable.sum(), "/", len(usable))
    print(attribution.round(2).to_string(index=False))
    print(history.tail(3).round(3).to_string(index=False))


if __name__ == "__main__":
    main()
