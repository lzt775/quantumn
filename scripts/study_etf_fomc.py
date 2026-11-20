"""Measure scheduled FOMC surprises, China opening gaps and subsequent ETF returns."""
import json

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from study_etf_order_events import cached, five_days
from study_etf_policy_events import CODES, HISTORY, PROJECT

OUT = PROJECT / "outputs/etf_fomc"
SOURCES = {
    "USMPD.xlsx": "https://www.frbsf.org/wp-content/uploads/USMPD.xlsx",
    "upper.csv": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DFEDTARU&cosd=2025-04-01&coed=2026-11-01",
    "csi300.json": "https://www.csindex.com.cn/csindex-home/perf/index-perf?indexCode=000300&startDate=20250401&endDate=20261117",
}


def market_prices(path):
    raw = pd.DataFrame(json.loads(path.read_bytes())["data"])
    return raw.set_index(pd.to_datetime(raw.tradeDate, format="%Y%m%d")).sort_index()


def event_window(t, fund, market):
    days = market.index
    i = (days + pd.Timedelta(hours=15)).searchsorted(t.tz_localize(None))
    assert 0 < i and i + 5 < len(days)
    assert t.tz_localize(None) < days[i] + pd.Timedelta(hours=9, minutes=30)
    window = fund.iloc[i-1:i+6]
    assert window[["open", "close"]].gt(0).all().all()
    np.testing.assert_allclose(window.close.pct_change().iloc[1:] * 100,
                               window.return_pct.iloc[1:], atol=.012)
    etf_pct, broad_pct = five_days(fund, i), five_days(market, i)
    return dict(announced_cn=t.isoformat(), decision=days[i], entry=days[i+1], end=days[i+5],
                gap_pct=100*(fund.open.iloc[i]/fund.close.iloc[i-1]-1),
                market_gap_pct=100*(market.open.iloc[i]/market.close.iloc[i-1]-1),
                etf_pct=etf_pct, market_pct=broad_pct, excess_pp=etf_pct-broad_pct)


def study(start="2025-04-08", end="2026-10-31", codes=CODES, prefix="", sources=SOURCES):
    OUT.mkdir(exist_ok=True, parents=True)
    for name, url in sources.items():
        cached(url, OUT / (name if name.endswith(".xlsx") else prefix + name))
    events = pd.read_excel(OUT / "USMPD.xlsx", sheet_name="Statements")
    events = events.loc[events.Date.between(start, end) & events.Unscheduled.eq(0)]
    rates = pd.read_csv(OUT / (prefix+"upper.csv"), index_col="observation_date", parse_dates=True).DFEDTARU
    market = market_prices(OUT / (prefix+"csi300.json"))
    days = market.index
    assert days.is_unique and events.Date.is_unique and events.MP1.notna().all()
    rows = []
    for code in codes:
        fund = pd.read_csv(HISTORY / f"{code}_exchange.csv", parse_dates=["date"]).set_index("date").reindex(days)
        for e in events.itertuples():
            t = e.date_time.tz_localize("America/New_York").tz_convert("Asia/Shanghai")
            next_day = e.Date + pd.Timedelta(days=1)
            delta = round(100 * (rates.at[next_day] - rates.at[e.Date]))
            rows.append(dict(etf=code, us_date=e.Date.date(), **event_window(t, fund, market),
                             action_bp=delta, upper_pct=rates.at[next_day], surprise_bp=100*e.MP1))
    return pd.DataFrame(rows)


def save_figure(rows):
    plt.rcParams.update({"font.family": "Microsoft YaHei", "axes.unicode_minus": False})
    returns = rows.pivot(index="us_date", columns="etf", values="excess_pp")[list(CODES)]
    events = rows.drop_duplicates("us_date").set_index("us_date").loc[returns.index]
    fig, ax = plt.subplots(figsize=(9, 5), layout="constrained")
    for code in CODES:
        ax.plot(range(len(returns)), returns[code], marker="o", label=code)
    ax.set_xticks(range(len(events)), [f"{d:%y/%m/%d}\n{n:+d} bp" for d,n in events.action_bp.items()],
                  rotation=35, ha="right")
    ax.axhline(0, color="#777", linewidth=.8)
    ax.set(title="美联储决议后的五日表现", ylabel="ETF 相对沪深 300（百分点）",
           xlabel="美国决议日期与实际利率变化（0 表示维持）")
    ax.legend(frameon=False)
    fig.savefig(OUT / "fomc_windows.png", dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    rows = study()
    rows.to_csv(OUT / "windows.csv", index=False, encoding="utf-8-sig")
    save_figure(rows)
