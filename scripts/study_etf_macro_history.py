"""Extend FOMC coverage and study the first six CPI releases shared by all three ETFs."""
from decimal import Decimal, ROUND_HALF_UP

import matplotlib.pyplot as plt
import pandas as pd

from study_etf_fomc import OUT, SOURCES, event_window, market_prices, study
from study_etf_order_events import cached
from study_etf_policy_events import CODES, HISTORY

CYCLE = {
    "USMPD.xlsx": SOURCES["USMPD.xlsx"],
    "upper.csv": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DFEDTARU&cosd=2022-01-01&coed=2023-08-15",
    "csi300.json": "https://www.csindex.com.cn/csindex-home/perf/index-perf?indexCode=000300&startDate=20211201&endDate=20230815",
}
# Release date, dated preview, MNI analyst estimate, first BLS headline SA monthly print.
CPI = [
    ("2025-04-10", "2025-04-09", ".07", "-.1", "https://media.marketnews.com/USCPI_Prev_Apr2025_de0699a656.pdf"),
    ("2025-05-13", "2025-05-12", ".28", ".2", "https://media.marketnews.com/USCPI_Prev_May2025_7caf3ac611.pdf"),
    ("2025-06-11", "2025-06-10", ".16", ".1", "https://media.marketnews.com/USCPI_Prev_Jun2025_a86717a017.pdf"),
    ("2025-07-15", "2025-07-14", ".25", ".3", "https://media.marketnews.com/USCPI_Prev_Jul2025_07eaecc8d6.pdf"),
    ("2025-08-12", "2025-08-11", ".24", ".2", "https://www.mnimarkets.com/articles/core-cpi-estimates-see-031percent-mm-for-july-1754910624297"),
    ("2025-09-11", "2025-09-09", ".36", ".4", "https://www.mnimarkets.com/articles/cleveland-fed-nowcast-cpi-tracker-points-to-august-pickup-1757446089054"),
]


def cpi_windows(market):
    records = []
    for code in CODES:
        fund = pd.read_csv(HISTORY / f"{code}_exchange.csv", parse_dates=["date"]).set_index("date").reindex(market.index)
        for date, preview, estimate, actual, source in CPI:
            assert preview < date
            release = pd.Timestamp(date + " 08:30", tz="America/New_York")
            expected = Decimal(estimate).quantize(Decimal(".1"), rounding=ROUND_HALF_UP)
            bls = f"https://www.bls.gov/news.release/archives/cpi_{release:%m%d%Y}.htm"
            records.append(dict(etf=code, us_date=date, reference_month=str(pd.Period(date, "M")-1),
                                preview=preview, estimate_pct=float(estimate),
                                comparable_pct=float(expected), actual_pct=float(actual),
                                surprise_pp=float(Decimal(actual)-expected), forecast_source=source,
                                actual_source=bls, **event_window(release.tz_convert("Asia/Shanghai"), fund, market)))
    return pd.DataFrame(records)


def reference_windows(sample, market, codes, additional_dates=()):
    """Same-period descriptive reference; exclude days touched by registered events."""
    days = market.index
    blocked = set()
    for date in [*sample.decision.unique(), *additional_dates]:
        i = days.get_loc(pd.Timestamp(date))
        blocked.update(days[i:i+6])
    rows = []
    for code in codes:
        fund = pd.read_csv(HISTORY / f"{code}_exchange.csv", parse_dates=["date"]).set_index("date").reindex(days)
        for day in days[(days >= sample.decision.min()) & (days <= sample.decision.max())]:
            i = days.get_loc(day)
            if blocked.isdisjoint(days[i:i+6]):
                # Use the same close-decision/next-open execution rhythm as for releases.
                t = day.tz_localize("Asia/Shanghai")
                rows.append(dict(etf=code, **event_window(t, fund, market)))
    return pd.DataFrame(rows).drop(columns="announced_cn")


def figure(hikes, cpi):
    plt.rcParams.update({"font.family": "Microsoft YaHei", "axes.unicode_minus": False})
    fig, axes = plt.subplots(2, 1, figsize=(10, 6.8), layout="constrained")
    for ax, data, note, title in [
        (axes[0], hikes, "action_bp", "美国上轮加息：两只当时已上市的 ETF"),
        (axes[1], cpi, "surprise_pp", "三只 ETF 共同上市后最早六次美国 CPI 公布"),
    ]:
        matrix = data.pivot(index="us_date", columns="etf", values="excess_pp")
        values = data.drop_duplicates("us_date").set_index("us_date")[note]
        matrix.plot.bar(ax=ax, width=.74, rot=0, color=[{"515050":"#b57530","588060":"#357083","588170":"#73569b"}[c] for c in matrix])
        labels = [f"{pd.Timestamp(d):%y/%m/%d}\n{values[d]:+.0f}bp" if note=="action_bp"
                  else f"{pd.Timestamp(d):%m/%d}\n{values[d]:+.1f}pp" for d in matrix.index]
        ax.set_xticklabels(labels, fontsize=8)
        ax.set(title=title, xlabel="", ylabel="相对沪深 300（百分点）")
        ax.axhline(0,color="#555",lw=.8)
        ax.legend(title="",frameon=False,ncol=3)
    fig.savefig(OUT / "macro_history.png", dpi=150)
    plt.close(fig)


def main():
    cycle = study("2022-03-01", "2023-07-31", ("588060","515050"), "cycle_", CYCLE)
    common_market = market_prices(cached(SOURCES["csi300.json"], OUT / "csi300.json"))
    cpi = cpi_windows(common_market)
    common_fed = study()
    controls = pd.concat([
        reference_windows(cycle, market_prices(OUT / "cycle_csi300.json"), ("588060","515050")).assign(sample="cycle"),
        reference_windows(cpi, common_market, CODES, common_fed.decision.unique()).assign(sample="cpi"),
    ])
    for name, data in [("cycle_windows", cycle), ("cpi_windows", cpi), ("macro_reference", controls)]:
        data.to_csv(OUT / f"{name}.csv", index=False, encoding="utf-8-sig")
    figure(cycle.loc[cycle.action_bp > 0], cpi)


if __name__ == "__main__":
    main()
