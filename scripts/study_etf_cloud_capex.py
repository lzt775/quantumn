"""Quarterly Alphabet guidance and the subsequent executable return of 515050."""
import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from study_etf_cpi_yields import fund_prices
from study_etf_fomc import OUT as FOMC, SOURCES, event_window, market_prices
from study_etf_order_events import aligned_prices, cached, five_days
from study_etf_policy_events import FUNDS, HISTORY, PROJECT
from study_etf_policy_matches import select_controls

OUT = PROJECT / "outputs/etf_cloud_capex"
GUIDANCE = Path(__file__).with_name("research_data") / "alphabet_capex.csv"
INDEX = ("https://www.csindex.com.cn/csindex-home/perf/index-perf?"
         "indexCode=000300&startDate=20231201&endDate=20261117")
PRIOR_CALLS = ["2024-01-30", "2024-04-25", "2024-07-23", "2024-10-29"]


def guidance():
    rows = pd.read_csv(GUIDANCE, parse_dates=["us_date"])
    quarters = pd.PeriodIndex(rows.quarter, freq="Q")
    assert quarters.equals(pd.period_range(quarters[0], quarters[-1], freq="Q"))
    assert rows.us_date.is_monotonic_increasing and rows.us_date.is_unique
    assert rows.low_usd_bn.gt(0).all() and rows.high_usd_bn.ge(rows.low_usd_bn).all()
    rows["mid_usd_bn"] = (rows.low_usd_bn + rows.high_usd_bn) / 2
    rows["revision_pct"] = rows.groupby("target_year").mid_usd_bn.pct_change() * 100
    rows["category"] = np.select([rows.revision_pct.isna(), rows.revision_pct.gt(0),
                                  rows.revision_pct.lt(0)], ["首次", "上调", "下调"], default="维持")
    return rows


def exposure_history():
    records = [
        ("2024-12-31", "2025-01-22", 6.92, 5.12, "https://static.cninfo.com.cn/finalpage/2025-01-22/1222391092.PDF"),
        ("2025-03-31", "2025-04-22", 5.69, 4.47, "https://static.cninfo.com.cn/finalpage/2025-04-22/1223199047.PDF"),
    ]
    for report in json.loads((FUNDS / "fund_holdings.json").read_bytes()):
        if report["etf"] == "515050":
            weights = {v["stock"]: float(v["weight_pct"]) for v in report["holdings"]}
            records.append((report["period_end"], report["published_date"], weights["300308"],
                            weights["300502"], report["report_url"]))
    return pd.DataFrame(records, columns=["period_end", "publication", "innolight_pct",
                                          "eoptolink_pct", "holdings_source"]).sort_values("period_end")


def cn_call_times(us_dates):
    local = pd.DatetimeIndex(us_dates) + pd.Timedelta(hours=13, minutes=30)
    return local.tz_localize("America/Los_Angeles").tz_convert("Asia/Shanghai")


def study():
    OUT.mkdir(parents=True, exist_ok=True)
    events = guidance()
    times = cn_call_times(events.us_date)
    holdings = exposure_history()
    market = market_prices(cached(INDEX, OUT / "csi300.json"))
    dates = pd.DatetimeIndex(pd.read_csv(HISTORY / "515050_exchange.csv", parse_dates=["date"]).date)
    days = dates[(dates >= "2023-12-01") & (dates <= "2026-11-17")]
    assert days.is_unique and days.is_monotonic_increasing
    market = market.loc[days]
    assert market.index.equals(days) and market[["open", "close"]].gt(0).all().all()
    fund = fund_prices("515050", days)
    theme = aligned_prices(HISTORY / "931079_price_index.csv", days)
    fed = pd.read_excel(cached(SOURCES["USMPD.xlsx"], FOMC / "USMPD.xlsx"),
                        sheet_name="Statements", usecols=["date_time"]).date_time
    fed = pd.DatetimeIndex(fed).tz_localize("America/New_York").tz_convert("Asia/Shanghai")
    closes = (days + pd.Timedelta(hours=15)).tz_localize("Asia/Shanghai")
    blocked = np.zeros(len(days), dtype=bool)
    for t in [*cn_call_times(PRIOR_CALLS), *times, *fed]:
        if closes[0] <= t <= closes[-1]:
            i = closes.searchsorted(t)
            blocked[i:i+6] = True
    features = pd.DataFrame({"market": 100*market.close.pct_change(20),
                             "vol": 100*market.close.pct_change().rolling(20).std(),
                             "515050": 100*fund.close.pct_change(20, fill_method=None)})
    available = fund[["open", "close"]].gt(0).all(axis=1).to_numpy()
    rows, controls = [], []
    for e, t in zip(events.itertuples(index=False), times):
        window = event_window(t, fund, market)
        window["call_start_cn"] = window.pop("announced_cn")
        i = days.get_loc(window["decision"])
        pre = i - 1
        eligible, picks = select_controls(features, pre, 1, blocked, available)
        peers = []
        for distance, j in picks:
            ret = five_days(fund, j+1)
            peers.append(ret)
            controls.append(dict(quarter=e.quarter, pre=days[j], entry=days[j+2], end=days[j+6],
                                 distance=distance, etf_pct=ret, market_pct=five_days(market, j+1),
                                 **features.iloc[j].rename({"515050": "fund_trend"}).to_dict()))
        normal = np.mean(peers) if peers else np.nan
        report = holdings.loc[holdings.publication < t.strftime("%Y-%m-%d")].iloc[-1]
        overlaps = fed[(fed > closes[pre]) & (fed <= closes[i+5])]
        assert theme.iloc[i+1:i+6].gt(0).all().all()
        rows.append(dict(**e._asdict(), **window, **report.to_dict(), pre=days[pre],
                         optics_pct=report.innolight_pct + report.eoptolink_pct,
                         theme_pct=five_days(theme, i), matches=len(peers), eligible=eligible,
                         normal_pct=normal, matched_gap_pp=window["etf_pct"] - normal,
                         fomc_cn=",".join(overlaps.strftime("%Y-%m-%d %H:%M")),
                         **features.iloc[pre].rename({"515050": "fund_trend"}).to_dict()))
    return pd.DataFrame(rows), pd.DataFrame(controls)


def plot(rows):
    plt.rcParams.update({"font.family": "Microsoft YaHei", "axes.unicode_minus": False})
    fig, ax = plt.subplots(figsize=(10, 4.5), layout="constrained")
    xs = np.arange(len(rows))
    ax.bar(xs-.18, rows.etf_pct, width=.36, color="#1d736c", label="515050 五日收益")
    ax.bar(xs+.18, rows.normal_pct, width=.36, color="#bd915a", label="相似历史窗口的平均收益")
    for j in xs[rows.matches.eq(0)]:
        ax.annotate("无对照", (j+.18, 0), xytext=(0, 5), textcoords="offset points",
                    ha="center", fontsize=8, color="#825d36")
    ax.axhline(0, color="#505762", lw=.8)
    ax.set_xticks(xs, [f"{r.us_date:%y/%m/%d}\n{r.category}" for r in rows.itertuples()])
    ax.set(title="Alphabet 公布年度资本开支指引后，515050 的五日表现", ylabel="价格涨跌幅（%）",
           xlabel="美国财报日 · 中国首个收盘评估，次交易日开盘至第五个交易日收盘")
    ax.legend(frameon=False)
    fig.savefig(OUT / "windows.png", dpi=160)
    plt.close(fig)


if __name__ == "__main__":
    rows, controls = study()
    rows.to_csv(OUT / "windows.csv", index=False, encoding="utf-8-sig")
    controls.to_csv(OUT / "controls.csv", index=False, encoding="utf-8-sig")
    plot(rows)
