"""Compare historical US CPI/2Y surprises with prior matched China trading windows."""
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from study_etf_fomc import OUT, SOURCES, event_window, market_prices
from study_etf_order_events import cached, five_days
from study_etf_policy_events import HISTORY
from study_etf_policy_matches import select_controls

DEST = OUT / "cpi_2022_24"
ETF_CODES = ("588060", "515050")
CALENDAR = Path(__file__).with_name("research_data") / "us_cpi_2022_2024.csv"
INDEX = ("https://www.csindex.com.cn/csindex-home/perf/index-perf?"
         "indexCode=000300&startDate=20210101&endDate=20241231")
RATE = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS2&cosd=2022-01-01&coed=2024-12-31"
# BLS release dates before the sample, used solely to exclude contaminated controls.
PRIOR_CPI = "01-13 02-10 03-10 04-13 05-12 06-10 07-13 08-11 09-14 10-13 11-10 12-10".split()


def shanghai_times(local_times):
    return pd.DatetimeIndex(local_times).tz_localize("America/New_York").tz_convert("Asia/Shanghai")


def study():
    DEST.mkdir(exist_ok=True, parents=True)
    events = pd.read_csv(CALENDAR, parse_dates=["us_date", "preview_date"])
    events["release"] = shanghai_times(events.us_date + pd.Timedelta(hours=8, minutes=30))
    events["surprise_pp"] = (events.actual_pct-events.expected_pct).round(1)
    market = market_prices(cached(INDEX, DEST/"csi300.json"))
    funds = {c: pd.read_csv(HISTORY/f"{c}_exchange.csv", parse_dates=["date"]).set_index("date")
             for c in ETF_CODES}
    # The index API can echo the first close on a requested holiday.
    days = market.index.intersection(funds["515050"].index).sort_values()
    market = market.loc[days]
    assert days.is_unique and market[["open","close"]].gt(0).all().all()
    rates = pd.read_csv(cached(RATE, DEST/"dgs2.csv"), index_col="observation_date", parse_dates=True).DGS2.dropna()
    events["yield_bp"] = rates.diff().mul(100).round().reindex(events.us_date).to_numpy()
    assert events.yield_bp.notna().all()
    events["signal"] = np.select([
        (events.surprise_pp > 0) & (events.yield_bp >= 5),
        (events.surprise_pp < 0) & (events.yield_bp <= -5),
    ], ["偏热同向","偏冷同向"], default="其余公布")
    fomc = shanghai_times(pd.read_excel(cached(SOURCES["USMPD.xlsx"], OUT/"USMPD.xlsx"),
                                       sheet_name="Statements", usecols=["date_time"]).date_time)
    prior = shanghai_times(pd.to_datetime(["2021-"+d+" 08:30" for d in PRIOR_CPI]))
    closes = days + pd.Timedelta(hours=15)
    blocked = np.zeros(len(days), dtype=bool)
    for t in [*prior, *events.release, *fomc]:
        if days[0] <= t.tz_localize(None) <= closes[-1]:
            i = closes.searchsorted(t.tz_localize(None))
            blocked[i:i+6] = True
    base = pd.DataFrame({"market":market.close.pct_change(20)*100,
                         "vol":market.close.pct_change().rolling(20).std()*100})
    results, controls = [], []
    for code, original in funds.items():
        fund = original.reindex(days)
        available = fund[["open","close"]].gt(0).all(axis=1).to_numpy()
        features = base.assign(**{code:fund.close.pct_change(20, fill_method=None)*100})
        for e in events.itertuples(index=False):
            w = event_window(e.release, fund, market)
            i = days.get_loc(w["decision"])
            eligible, selected = select_controls(features, i-1, 1, blocked, available)
            normal, normal_excess = [], []
            for distance,j in selected:
                k = j+1
                ret = five_days(fund,k)
                excess = ret-five_days(market,k)
                normal.append(ret)
                normal_excess.append(excess)
                controls.append(dict(etf=code, us_date=e.us_date, pre=days[j], decision=days[k],
                                     entry=days[k+1], end=days[k+5], distance=distance, etf_pct=ret,
                                     excess_pp=excess, **features.iloc[j].rename({code:"fund_trend"}).to_dict()))
            mean = np.mean(normal) if normal else np.nan
            mean_excess = np.mean(normal_excess) if normal else np.nan
            overlap = fomc[(fomc > e.release) & (fomc <= (w["end"]+pd.Timedelta(hours=15)).tz_localize("Asia/Shanghai"))]
            results.append(dict(etf=code, **e._asdict(), **w, normal_pct=mean, matched_gap_pp=w["etf_pct"]-mean,
                                normal_excess_pp=mean_excess, excess_gap_pp=w["excess_pp"]-mean_excess,
                                matches=len(selected), eligible=eligible, pre=days[i-1],
                                market_trend=features.market.iloc[i-1], market_vol=features.vol.iloc[i-1],
                                fund_trend=features[code].iloc[i-1],
                                delay_days=(w["decision"]-e.us_date).days,
                                fomc_cn=",".join(overlap.strftime("%Y-%m-%d %H:%M"))))
    return pd.DataFrame(results), pd.DataFrame(controls)


def figure(rows):
    plt.rcParams.update({"font.family":"Microsoft YaHei","axes.unicode_minus":False})
    fig, axes = plt.subplots(2,1,figsize=(10.5,6.6),layout="constrained")
    for ax, signal in zip(axes, ["偏热同向","偏冷同向"]):
        subset = rows.loc[rows.signal==signal]
        dates = sorted(subset.us_date.unique())
        for off, code, color in [(-.18,"588060","#247879"),(.18,"515050","#a36b39")]:
            group = subset[subset.etf==code].set_index("us_date").reindex(dates)
            xs=np.arange(len(dates))+off
            ax.bar(xs, group.matched_gap_pp, width=.33, label=code, color=color)
            for x in xs[group.matches.eq(0)]:
                ax.text(x,0,"×",ha="center",va="center",color=color)
        ax.axhline(0,color="#666",linewidth=.7)
        ax.set_xlim(-.65,len(dates)-.35)
        ax.set_xticks(range(len(dates)),[pd.Timestamp(d).strftime("%y/%m/%d") for d in dates],rotation=35,ha="right")
        ax.set(title=signal+"公布后，五日基金涨跌相比其历史对照均值",ylabel="百分点")
        ax.legend(ncol=2,frameon=False,loc="upper left")
    axes[1].set_xlabel("美国公布日期，× 表示该基金没有符合条件的历史对照")
    fig.savefig(DEST/"matched.png",dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    rows, controls = study()
    rows.to_csv(DEST/"windows.csv",index=False,encoding="utf-8-sig")
    controls.to_csv(DEST/"controls.csv",index=False,encoding="utf-8-sig")
    figure(rows)
